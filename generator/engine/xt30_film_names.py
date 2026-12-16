"""Check and repack the film simulation names and descriptions in memory."""

import hashlib
import struct
from pathlib import Path

from verify_film_sources import X30_III_SHA256, read_range
from xt3_build import X4, apply, load_recipe


LANGUAGES = 35
LANGUAGE_TABLE = 0x03DA0130
LANG_SIZE = 0x60000
X30_III_LANG = 0x031002BC
X30_III_VA = 0x00F41000
TEXT_IDS = (0x0CDE, 0x0CDD, 0x1173, 0x1172)
ENTRY = struct.Struct("<HbbI")
LINE = struct.Struct("<IHHI")


def read_text(data: bytes, address: int) -> bytes:
    if address < 0 or address >= len(data) or address % 2:
        raise ValueError(f"Invalid text pointer {address:#x}")
    for end in range(address, min(address + 512, len(data) - 1), 2):
        if data[end:end + 2] == b"\0\0":
            return data[address:end + 2]
    raise ValueError(f"Unterminated text at {address:#x}")


def read_entries(data: bytes, records: tuple[int, ...], wide: bool) -> list[tuple[int, list[tuple[bytes, int, int]]]]:
    pointer_layout = "<Q" if wide else "<I"
    pointer_size = 8 if wide else 4
    va = X30_III_VA if wide else 0
    entries = []
    for record in records:
        width, count = struct.unpack_from("<Hb", data, record)
        line_ptr = struct.unpack_from(pointer_layout, data, record + pointer_size)[0] - va
        if not width or not 1 <= count <= 8 or not 0 <= line_ptr <= len(data) - count * (pointer_size + 8):
            raise ValueError(f"Invalid film text entry at {record:#x}")
        lines = []
        for i in range(count):
            line_at = line_ptr + i * (pointer_size + 8)
            text_at = struct.unpack_from(pointer_layout, data, line_at)[0] - va
            x, y = struct.unpack_from("<HH", data, line_at + pointer_size)
            lines.append((read_text(data, text_at), x, y))
        entries.append((width, lines))
    return entries


def prepare_film_names(xt3: bytes, x30_iii: bytes, base: int, limit: int) -> bytes:
    data = bytearray(LANGUAGES * 12)
    strings = {}

    def allocate(size: int, align: int = 4) -> int:
        data.extend(bytes((-len(data)) % align))
        start = len(data)
        if base + start + size > limit:
            raise ValueError("Film translation table exceeds the available space")
        data.extend(bytes(size))
        return start

    for lang in range(LANGUAGES):
        xt3_records = struct.unpack_from("<I", xt3, LANGUAGE_TABLE + lang * 12)[0]
        wide = read_range(x30_iii, X30_III_LANG + lang * LANG_SIZE, LANG_SIZE)
        entries = read_entries(xt3, tuple(xt3_records + 8 * i for i in range(4)), False)
        entries += read_entries(wide, tuple(sid * 16 for sid in TEXT_IDS), True)
        entry_start = allocate(8 * ENTRY.size)
        struct.pack_into("<III", data, lang * 12, base + entry_start, 0, 0)
        for n, (width, lines) in enumerate(entries):
            if lang == 5 and n in (5, 7):
                first, x, y = lines[0]
                if n == 5:
                    second, second_x, second_y = lines[1]
                    if len(lines) != 3 or (x, y) != (second_x, second_y):
                        raise ValueError("Unexpected Simplified Chinese Nostalgic Negative layout")
                    lines = [(first[:-2] + second, x, y), lines[2]]
                elif len(lines) == 1:
                    sentence = first[:-2].decode("utf-16le")
                    midpoint = len(sentence) // 2
                    breaks = [i + 1 for i, char in enumerate(sentence) if char in "，、；" and 0 < i < len(sentence) - 1]
                    split = min(breaks, key=lambda i: abs(i - midpoint), default=midpoint)
                    lines = [((part + "\0").encode("utf-16le"), x, y) for part in (sentence[:split], sentence[split:])]
            line_start = allocate(len(lines) * LINE.size)
            ENTRY.pack_into(data, entry_start + n * ENTRY.size, width, len(lines), 0, base + line_start)
            for i, (text, x, y) in enumerate(lines):
                if text not in strings:
                    start = allocate(len(text), align=2)
                    data[start:start + len(text)] = text
                    strings[text] = base + start
                LINE.pack_into(data, line_start + i * LINE.size, strings[text], x, y, 0)
    return bytes(data)


if __name__ == "__main__":
    xt3 = apply(load_recipe(Path("work/xt3-cfw/firmware/recipes/firmware.json.xz")),
                Path("work/film-xt3-reference/ffboot.bin").read_bytes(),
                X4(Path("H:/Download/FWUP0024.DAT")))
    raw = Path("H:/Download/FWUP0037.DAT").read_bytes()
    if hashlib.sha256(raw).hexdigest() != X30_III_SHA256:
        raise ValueError("X-T30 III input hash mismatch")
    base = 0x014C6220
    table = prepare_film_names(xt3, raw.translate(bytes(reversed(range(256)))), base, 0x014D0000)
    for lang in range(LANGUAGES):
        entry_ptr, _, _ = struct.unpack_from("<III", table, 12 * lang)
        for index in range(8):
            width, count, _, line_ptr = ENTRY.unpack_from(table, entry_ptr - base + ENTRY.size * index)
            assert width > 0 and 1 <= count <= 8
            for i in range(count):
                text_ptr, _, _, _ = LINE.unpack_from(table, line_ptr - base + LINE.size * i)
                read_text(table, text_ptr - base)
    print(f"All 280 film name and description entries checked in {len(table)} bytes.")
