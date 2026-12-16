"""Prepare the X-T30 film mode tables and check their original references."""

import struct
from pathlib import Path

from xt30_film_memory import ARENAS, branch_link, mov16, prepare_film_memory


END = 0x7FFFFFFE
ROW = struct.Struct("<4I")
CONVERSION = 0x01486530
MAIN = 0x01318AA0
BRACKET = 0x013188D0
MODE_TABLES = (
    (0x0127BD98, 0x2EF, 0x0127E52C),
    (0x0127C028, 0x2F7, 0x0127E724),
    (0x0127C030, 0x2F8, 0x0127E91C),
    (0x0127C038, 0x2F9, 0x0127EB14),
)
COLOR_BRANCHES = (
    (0x01E12DA8, 0x01E12DB4, 0x01E12F98, 0x01E12EF8),
    (0x01E12E3C, 0x01E12E48, 0x01E12EDC, 0x01E12E9C),
    (0x01E61C00, 0x01E61C0C, 0x01E61DA4, 0x01E61C58),
)
COLOR_ROWS = (
    (0x021672A8, 0xF4A0, 0xF4A9, 0xF4A6), (0x021672C8, 0xF4AA, 0xF4B3, 0xF4B0),
    (0x021672E8, 0xF4BE, 0xF4C7, 0xF4C4), (0x02167308, 0xF4B4, 0xF4BD, 0xF4BA),
    (0x02167328, 0xF4CA, 0xF4D3, 0xF4D0), (0x02167348, 0xF4D6, 0xF4DF, 0xF4DC),
    (0x02167368, 0xF4E0, 0xF4E9, 0xF4E6), (0x021673A8, 0xF4EA, 0xF4F3),
    (0x021674DC, 0xF64E, 0xF657, 0xF654), (0x021684BE, 0xF99D, 0xF8BF, 0xF8C0),
    (0x021684E2, 0xF9D0, 0xF8BF, 0xF8C0), (0x02168506, 0xFA36, 0xF8BF, 0xF8C0),
    (0x0216852A, 0xFA03, 0xF8BF, 0xF8C0), (0x0216854E, 0xFA69, 0xF8BF, 0xF8C0),
)


def replace(image: bytearray, at: int, old: int, new: int, width: str = "I") -> None:
    layout = "<" + width
    actual = struct.unpack_from(layout, image, at)[0]
    if actual != old:
        raise ValueError(f"At {at:#x}: expected {old:#x}, got {actual:#x}")
    struct.pack_into(layout, image, at, new)


def prepare_film_modes(image: bytearray, cursor: int) -> int:
    data_start, limit, _ = ARENAS[1]

    def place(table: bytes) -> int:
        nonlocal cursor
        start = (cursor + 3) & ~3
        end = start + len(table)
        if start < data_start or end > limit or any(image[start:end]):
            raise ValueError("Insufficient empty film data space")
        image[start:end] = table
        cursor = end
        return start

    additions = (
        (0x13, 0x10, 0x13, 0x11), (0x14, 0x11, 0x14, 0x12),
        (END,) * 4, (END,) * 4, (0x15, 0x12, 0x15, 0x13), (0x16, 0x14, 0x16, 0x15),
    )
    for original, prop_start in ((MAIN, 0x2EF), (BRACKET, 0x2F7)):
        end = original + 21 * ROW.size
        marker = image[end:end + ROW.size]
        if ROW.unpack(marker) != (0xFFFF,) * 4:
            raise ValueError(f"Missing film property terminator at {end:#x}")
        table = bytearray(image[original:end])
        if original == MAIN:
            ROW.pack_into(table, 2 * ROW.size, 2, 0x13, 2, 0x14)
        for first, second, third, fourth in additions:
            if original == BRACKET:
                second = fourth = END
            table += ROW.pack(first, second, third, fourth)
        target = place(table + marker)
        for prop in range(prop_start, prop_start + 6):
            replace(image, CONVERSION + prop * 4, original, target)

    for record, expected_property, original in MODE_TABLES:
        row_size = 0x1C
        rows = [image[original + row_size * i:original + row_size * (i + 1)] for i in range(18)]
        ids = [struct.unpack_from("<I", row)[0] for row in rows]
        if ids[-1] != END or ids.count(0x12) != 1 or struct.unpack_from("<I", image, record)[0] != expected_property:
            raise ValueError(f"Unexpected film support table at {original:#x}")
        index = ids.index(0x12)
        flags = rows[index][4:]
        rows[index:index + 1] = [struct.pack("<I", mode) + flags for mode in (0x13, 0x15, 0x02, 0x12, 0x14)]
        replace(image, record + 4, original, place(b"".join(rows)))

    compat_flags = 0x0126F534
    compat_ids = 0x0126F624
    flags = b"".join(bytes(image[compat_flags + i:compat_flags + i + 80]) + bytes(24)
                     for i in range(0, 240, 80))
    ids = bytes(image[compat_ids:compat_ids + 80]) + struct.pack("<8I", 0x15, 0x16, 0x19, 0x1A, 0x02, 0x06, 0, 0)
    for at, reg, old, new in ((0x00F254FC, 3, compat_flags, place(flags)), (0x00F25504, 2, compat_ids, place(ids))):
        replace(image, at, mov16(reg, old & 0xFFFF), mov16(reg, new & 0xFFFF))
        replace(image, at + 4, mov16(reg, old >> 16, top=True), mov16(reg, new >> 16, top=True))
    replace(image, 0x00F254EC, 0xE3A03014, 0xE3A0301A)

    for address in (0x01CEB5BC, 0x01CEB5D0, 0x01CEBEC4):
        replace(image, address, 0xE3A01015, 0xE3A0101B)
    replace(image, 0x01CF0120, 0xE3540015, 0xE354001B)
    replace(image, 0x03441E78, 0xE3520015, 0xE352001B)
    replace(image, 0x02165954, 0x13, 0x1B)
    for address in (0x00F2C5A0, 0x00F56C70):
        replace(image, address, 0x13A00000, 0x11A00003)
    for address, expected, *values in COLOR_ROWS:
        for offset, value in enumerate(values):
            replace(image, address + 2 * offset, expected, value, "H")
    for instruction, entry, previous, target in COLOR_BRANCHES:
        replace(image, instruction, branch_link(instruction, previous) & ~0x01000000,
                branch_link(instruction, target) & ~0x01000000)
        replace(image, entry, previous, target)
    return cursor


if __name__ == "__main__":
    stock = Path("work/xt30-stage01/ffboot.bin").read_bytes()
    image, _ = prepare_film_memory(stock)
    start = 0x014C4000
    end = prepare_film_modes(image, start)
    assert len(image) == len(stock)
    print(f"In-memory film mode table preparation checked ({end - start} bytes).")
