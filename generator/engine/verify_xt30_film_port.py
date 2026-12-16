"""Run off-camera checks for the working parts of the film-only port."""

import argparse
import hashlib
import struct
import sys
import zlib
from pathlib import Path

from verify_film_sources import X30_III_SHA256, read_range
from xt3_build import X4, apply, decode_packed, load_recipe
from xt30_build_inputs import OFFICIAL_DIR, REFERENCE_DIR
from xt30_film_color import film_parameter_rows, stage_color_lookup, verify_color_lookup
from xt30_film_exif import TAGS, prepare_exif, verify_exif
from xt30_film_gamma import CURVE_SIZE, prepare_gamma, verify_gamma
from xt30_film_icons import FILM_LABELS, STOCK_FIRST, ROW as ICON_RECORD, generate_film_icons, prepare_film_icons, verify_icon_lookup
from xt30_film_memory import ARENAS, prepare_film_memory
from xt30_film_menus import ASSETS, MENUS, ROW as MENU_ROW, VALUE, prepare_film_menus
from xt30_film_modes import CONVERSION, END, prepare_film_modes
from xt30_film_names import ENTRY, LANGUAGES, LINE, prepare_film_names, read_text
from xt30_film_overlays import prepare_overlays, verify_overlays
from xt30_film_text_hooks import FIRST_ID, LANGUAGE, TEXT_ACCESSORS, TEXT_CODE, prepare_text_hooks
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "outputs"))
from xt30_stage01 import HEADER, HEADER_OFFSET, IMAGE_LIMIT, INPUTS, write_pair


NAMES = 0x014C6220
ASPECT_RANGES = (
    (0x0145A4C4, 0xB4), (0x0145A794, 0xB4), (0x01E4E614, 20),
    (0x0394A4C8, 0x104), (0x0394A5CC, 0x80), (0x0343CF74, 16),
    (0x01CE34A4, 8), (0x01CD917C, 8), (0x01CEAC58, 8), (0x0134C754, 8),
)


def verify_text_lookup(image: bytearray, expected_table: bytes, extra_code_pages: tuple[tuple[int, int], ...] = ()) -> None:
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for start, size in ((TEXT_CODE & ~0xFFF, 0x1000), (NAMES & ~0xFFF, 0xA000),
                        (LANGUAGE, 0x1000), (0x036E4000, 0x1000), *extra_code_pages):
        emu.mem_map(start, size)
        emu.mem_write(start, bytes(image[start:start + size]))
    emu.mem_map(0x20000, 0x2000)

    def run(address: int, text_id: int, line: int = 0) -> int:
        for reg, value in ((UC_ARM_REG_R0, text_id), (UC_ARM_REG_R1, line), (UC_ARM_REG_R2, 0x20000),
                           (UC_ARM_REG_R3, 0x20002), (UC_ARM_REG_LR, 0x21000), (UC_ARM_REG_SP, 0x21800)):
            emu.reg_write(reg, value)
        emu.emu_start(address, 0x21000, count=100)
        assert emu.reg_read(UC_ARM_REG_PC) == 0x21000
        return emu.reg_read(UC_ARM_REG_R0)

    for language in range(LANGUAGES):
        emu.mem_write(LANGUAGE, struct.pack("<H", language * 12 + 12))
        rows = struct.unpack_from("<I", expected_table, language * 12)[0]
        for index in range(8):
            ptr = rows + index * ENTRY.size
            width, count, _, lines = ENTRY.unpack_from(expected_table, ptr - NAMES)
            for (address, _), expected in zip(TEXT_ACCESSORS, (ptr, count, width), strict=True):
                assert run(address, FIRST_ID + index) == expected
            for line in range(count):
                text, x, y, _ = LINE.unpack_from(expected_table, lines - NAMES + LINE.size * line)
                assert run(0x036E4604, FIRST_ID + index, line) == text
                run(0x036E46FC, FIRST_ID + index, line)
                assert struct.unpack("<HH", emu.mem_read(0x20000, 4)) == (x, y)
    english_rows = struct.unpack_from("<I", expected_table, 12)[0]
    for language_state in (0, 36 * 12):
        emu.mem_write(LANGUAGE, struct.pack("<H", language_state))
        assert run(0x036E45D4, FIRST_ID) == english_rows


def verify_film_cross_references(image: bytearray) -> None:
    # Independently lock the expected UI IDs, actual modes, photo tags, display
    # names and icon labels together. This catches crossed donor assignments.
    expected = (
        (0x15, (0x13, 0x10, 0x13, 0x11), 0x0800, 0x105B, "NC", "CLASSIC Neg."),
        (0x16, (0x14, 0x11, 0x14, 0x12), 0x0900, 0x105D, "EB", "ETERNA BLEACH BYPASS"),
        (0x19, (0x15, 0x12, 0x15, 0x13), 0x0A00, 0x105F, "NN", "NOSTALGIC Neg."),
        (0x02, (0x02, 0x13, 0x02, 0x14), 0x0B00, 0x1061, "RA", "REALA ACE"),
    )
    main = struct.unpack_from("<I", image, CONVERSION + 4 * 0x2EF)[0]
    bracket = struct.unpack_from("<I", image, CONVERSION + 4 * 0x2F7)[0]
    names = struct.unpack_from("<I", image, NAMES + 12)[0]
    icons = ARENAS[1][0]
    for ui, property_row, tag, name_id, letters, english in expected:
        assert struct.unpack_from("<4I", image, main + ui * 16) == property_row
        assert struct.unpack_from("<4I", image, bracket + ui * 16) == (property_row[0], END, property_row[2], END)
        assert (property_row[0], tag) in TAGS
        assert ASSETS[ui]["name"] == name_id and FILM_LABELS[ui] == letters
        _, _, _, lines = ENTRY.unpack_from(image, names + (name_id - FIRST_ID) * ENTRY.size)
        ptr, _, _, _ = LINE.unpack_from(image, lines)
        assert read_text(image, ptr)[:-2].decode("utf-16le") == english

    for surface in ("pill", "q", "banner", "hud", "main"):
        pointers = {ICON_RECORD.unpack_from(image, icons + ((assets[surface] & 0xFFFFFF) - STOCK_FIRST) * ICON_RECORD.size)[3]
                    for assets in ASSETS.values()}
        assert len(pointers) == len(expected), f"Film icons share artwork for {surface}"

    for _, _, descriptors, template in MENUS:
        for descriptor in descriptors:
            start, rows = struct.unpack_from("<II", image, descriptor + 20)
            ids = [key for key, _ in VALUE.iter_unpack(image[start:rows])]
            for ui, *_ in expected:
                assert ids.count(ui) == 1
                row = MENU_ROW.unpack_from(image, rows + ids.index(ui) * MENU_ROW.size)
                for index, field in enumerate(template):
                    if isinstance(field, str):
                        assert row[index] == ASSETS[ui][field]


def pack_pair(stock: bytes, image: bytearray) -> dict[str, bytes]:
    loader = (REFERENCE_DIR / "xt30-stage01" / "ffinit.bin").read_bytes()
    expected_size, expected_hash = INPUTS["ffinit.bin"]
    if len(loader) != expected_size or hashlib.sha256(loader).hexdigest() != expected_hash:
        raise ValueError("The stock X-T30 loader did not match its pinned input")
    length, crc, allocation = HEADER.unpack_from(loader, HEADER_OFFSET)
    if (length, crc) != (len(stock), zlib.crc32(stock)) or len(image) > min(allocation, IMAGE_LIMIT):
        raise ValueError("The stock loader header or final image length is invalid")
    header = HEADER.pack(len(image), zlib.crc32(image), allocation)
    loader = loader[:HEADER_OFFSET] + header + loader[HEADER_OFFSET + HEADER.size:]
    return {"ffboot.bin": bytes(image), "ffinit.bin": loader}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline-output", type=Path, help="Save an experimental pair after all PC checks")
    args = parser.parse_args()
    stock = (REFERENCE_DIR / "xt30-stage01" / "ffboot.bin").read_bytes()
    image, _ = prepare_film_memory(stock)
    x4 = X4(OFFICIAL_DIR / "FWUP0024.DAT")
    recipe = load_recipe(Path("work/xt3-cfw/firmware/recipes/firmware.json.xz"))
    xt3_boot = (REFERENCE_DIR / "film-xt3-reference" / "ffboot.bin").read_bytes()
    xt3 = apply(recipe, xt3_boot, x4)
    raw = (OFFICIAL_DIR / "FWUP0037.DAT").read_bytes()
    if hashlib.sha256(raw).hexdigest() != X30_III_SHA256:
        raise ValueError("X-T30 III input hash mismatch")
    donor = raw.translate(bytes(reversed(range(256))))
    _, icons_end = prepare_film_icons(image, generate_film_icons(xt3_boot))
    prepare_film_modes(image, icons_end)
    colors = film_parameter_rows(x4.cfg(), donor)
    stage_color_lookup(image, colors)
    p = 0x09C02BC
    curves = read_range(decode_packed(raw, p, p + 0x7BD1AE), 0x00BF6CB8, 34 * CURVE_SIZE)
    if not curves.startswith(read_range(x4.src("x4obj5"), 0x006E9C14, 27 * CURVE_SIZE)):
        raise ValueError("X-T4 and X-T30 III curves do not match")
    prepare_gamma(image, curves)
    names = prepare_film_names(xt3, donor, NAMES, ARENAS[1][1])
    names_end = NAMES + len(names)
    if any(image[NAMES:names_end]):
        raise ValueError("The film language table overlaps another component")
    image[NAMES:names_end] = names
    finish = prepare_film_menus(image, names_end)
    prepare_text_hooks(image, NAMES)
    finish = prepare_exif(image, finish)
    prepare_overlays(image)

    print(f"Color parameters: {verify_color_lookup(image, colors)} ARM reads verified.")
    verify_gamma(image, curves)
    print("Color curves: 34 lookups and both RGB split-tone paths verified in ARM.")
    verify_text_lookup(image, names)
    print(f"Film names and descriptions: {LANGUAGES * 8} entries and their lines verified in ARM.")
    verify_icon_lookup(image)
    print("All 20 icons pass the original renderer's ARM lookup and type checks.")
    verify_exif(image)
    verify_overlays(image)
    print("Four film modes passed EXIF/RAF and all 11 shooting/playback icon paths in ARM.")
    verify_film_cross_references(image)
    print("All 52 new menu rows, distinct icons, English names, photo tags and bracket modes agree.")
    print(f"Menu and resource tables coexist in RAM with {ARENAS[1][1] - finish} bytes after the last table.")
    for start, size in ASPECT_RANGES:
        if image[start:start + size] != stock[start:start + size]:
            raise ValueError(f"Original aspect ratio bytes changed at {start:#x}")
    print("All 10 stock aspect-ratio and JPEG crop regions are unchanged.")

    if args.offline_output is not None:
        files = pack_pair(stock, image)
        write_pair(args.offline_output.resolve(), files)
        for name, data in files.items():
            saved = (args.offline_output / name).read_bytes()
            if saved != data:
                raise ValueError(f"Offline output changed after write: {name}")
            print(f"{name} {len(saved)} bytes SHA-256 {hashlib.sha256(saved).hexdigest()}")
    print("PC-only validation. Camera startup, live view, JPEG output and playback remain untested.")


if __name__ == "__main__":
    main()
