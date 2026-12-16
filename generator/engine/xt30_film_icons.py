"""Check the X-T30 film icons and their lookup table without writing firmware."""

import hashlib
import struct
import sys
from pathlib import Path

from verify_film_sources import read_range
from film_icons import load_templates_image, make_icons
from xt30_film_memory import ARENAS, mov16, prepare_film_memory
from xt30_film_menus import ASSETS


X3_BOOT_SHA = "f6663ddab658b9bcdff2cb43e91697e475965ed2682fe4571bab2ac3d4ed57df"
FILM_LABELS = {0x15: "NC", 0x16: "EB", 0x19: "NN", 0x02: "RA"}
ICON_STYLES = (("hud", "pb36"), ("pill", "list"), ("banner", "caption"), ("q", "q"), ("main", "pb60"))
SIZES = ((36, 36),) * 4 + ((150, 42),) * 2 + ((80, 48),) * 2 + ((60, 30),) * 2
STOCK_TABLE = 0x00684338
STOCK_FIRST = 0x0CE5
STOCK_LIMIT = 0x0CF0
FILM_FIRST = 0x0D10
FILM_LIMIT = 0x0D30
ROW = struct.Struct("<HHII")
LOADERS = (
    (0x036E479C, 0x036E47B4, 1),
    (0x036E47F4, 0x036E480C, 2),
    (0x036E484C, 0x036E4864, 2),
    (0x036E48A4, 0x036E48BC, 2),
)
RENDER_LIMITS = (
    0x033EA200, 0x033EBD84, 0x033EC0C0, 0x033EC324, 0x033ECA80,
    0x036DF950, 0x036DF9CC, 0x036E4534, 0x036E49F4, 0x036E4AE0,
)


def generate_film_icons(xt3_stock: bytes) -> list[bytes]:
    if hashlib.sha256(xt3_stock).hexdigest() != X3_BOOT_SHA:
        raise ValueError("X-T3 icon template input differs from the pinned official image")
    templates = load_templates_image(xt3_stock)
    icons = {}
    for mode, letters in FILM_LABELS.items():
        glyphs = make_icons(*letters, templates)
        for surface, style in ICON_STYLES:
            index = ASSETS[mode][surface] & 0xFFFFFF
            if index in icons:
                raise ValueError(f"Duplicate film icon assignment {index:#x}")
            icons[index] = glyphs[style]
    return [icons[index] for index in range(FILM_FIRST, FILM_FIRST + len(SIZES) * 2)]


def prepare_film_icons(image: bytearray, icons: list[bytes]) -> tuple[int, int]:
    start, limit, _ = ARENAS[1]
    table_size = (FILM_LIMIT - STOCK_FIRST) * ROW.size
    stock_size = (STOCK_LIMIT - STOCK_FIRST) * ROW.size
    original = read_range(image, STOCK_TABLE, stock_size)
    if ROW.unpack_from(original) != (20, 24, 1, 0x006843C8) or any(original[ROW.size:]):
        raise ValueError("Unexpected stock icon table")

    assets = bytearray(original + bytes(table_size - stock_size))
    pointers: dict[bytes, int] = {}
    for index, (data, (width, height)) in enumerate(zip(icons, SIZES * 2, strict=True)):
        if data[:4] != b"GVFF" or struct.unpack_from("<I", data, 8)[0] != 0x10002:
            raise ValueError(f"Invalid generated icon at index {index}")
        if struct.unpack_from("<ff", data, 0x30) != (width, -height):
            raise ValueError(f"Generated icon dimensions do not match slot {index}")
        if data not in pointers:
            assets.extend(bytes((-len(assets)) % 4))
            pointers[data] = start + len(assets)
            assets.extend(data)
        row = (FILM_FIRST - STOCK_FIRST + index) * ROW.size
        ROW.pack_into(assets, row, width, height, 1, pointers[data])
    end = start + len(assets)
    if end > limit or any(image[start:end]):
        raise ValueError("Film icons exceed the available space")

    # The renderer can reject an icon before it reaches one of the four table loaders.
    changes = [(check, 0xE3530ECF, 0xE3530ED3) for check in RENDER_LIMITS]
    for check, pointer, reg in LOADERS:
        # Keep existing IDs and a padded upper bound that ARM can encode in one instruction.
        changes.append((check, 0xE3530ECF, 0xE3530ED3))
        for address, top in ((pointer, False), (pointer + 4, True)):
            old = STOCK_TABLE >> 16 if top else STOCK_TABLE & 0xFFFF
            new = start >> 16 if top else start & 0xFFFF
            changes.append((address, mov16(reg, old, top=top) - 0x60000000, mov16(reg, new, top=top) - 0x60000000))
    for address, original_word, _ in changes:
        if struct.unpack_from("<I", image, address)[0] != original_word:
            raise ValueError(f"Unexpected stock icon loader at {address:#x}")

    for address, _, new_word in changes:
        struct.pack_into("<I", image, address, new_word)
    image[start:end] = assets
    return start, end


def verify_icon_lookup(image: bytearray) -> None:
    sys.path.insert(0, str(Path(__file__).parent / "xt30-analysis"))
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP

    # Call the original width, height, type and bitmap code, plus the renderer's
    # flag, classification, pointer and dimension helpers. A valid table alone
    # previously passed checks while these helper paths returned no icon.
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    emu.mem_map(0x20000, 0x2000)
    for start, size in ((0x036DF000, 0x6000), (ARENAS[1][0], ARENAS[1][1] - ARENAS[1][0])):
        emu.mem_map(start, size)
        emu.mem_write(start, bytes(image[start:start + size]))

    def call(at: int, icon: int) -> int:
        for reg, value in ((UC_ARM_REG_R0, 0xFF000000 | icon), (UC_ARM_REG_R1, 0x20000),
                           (UC_ARM_REG_SP, 0x21800), (UC_ARM_REG_LR, 0x21000)):
            emu.reg_write(reg, value)
        emu.emu_start(at, 0x21000, count=200)
        if emu.reg_read(UC_ARM_REG_PC) != 0x21000:
            raise ValueError(f"Icon lookup at {at:#x} did not return")
        return emu.reg_read(UC_ARM_REG_R0)

    table = ARENAS[1][0]
    for icon in range(FILM_FIRST, FILM_FIRST + len(SIZES) * 2):
        width, height, flag, ptr = ROW.unpack_from(image, table + (icon - STOCK_FIRST) * ROW.size)
        for at, expected in ((0x036E4790, width), (0x036E47E8, height), (0x036E4840, flag), (0x036E4898, ptr),
                             (0x036E4508, 1), (0x036DF94C, 5), (0x036DF99C, ptr)):
            if call(at, icon) != expected:
                raise ValueError(f"Renderer lookup at {at:#x} rejected film icon {icon:#x}")
        call(0x036E48F0, icon)
        if struct.unpack("<HH", emu.mem_read(0x20000, 4)) != (width, height):
            raise ValueError(f"Renderer returned wrong dimensions for film icon {icon:#x}")
        if image[ptr:ptr + 4] != b"GVFF":
            raise ValueError(f"Renderer pointed outside the film icon {icon:#x}")

    if call(0x036DF99C, FILM_LIMIT) != 0 or call(0x036E4790, FILM_LIMIT) != 0:
        raise ValueError("Renderer accepted an icon outside the table")
    if (call(0x036E4790, STOCK_FIRST), call(0x036E47E8, STOCK_FIRST), call(0x036DF99C, STOCK_FIRST)) != (20, 24, 0x006843C8):
        raise ValueError("Stock extension icon changed")


if __name__ == "__main__":
    stock = Path("work/xt30-stage01/ffboot.bin").read_bytes()
    rom, _ = prepare_film_memory(stock)
    icons = generate_film_icons(Path("work/film-xt3-reference/ffboot.bin").read_bytes())
    start, end = prepare_film_icons(rom, icons)
    for index, blob in enumerate(icons):
        width, height, flag, pointer = ROW.unpack_from(rom, start + (FILM_FIRST - STOCK_FIRST + index) * ROW.size)
        if (width, height) != SIZES[index % len(SIZES)] or flag != 1:
            raise ValueError(f"Unexpected icon slot at index {index}")
        if rom[pointer:pointer + len(blob)] != blob:
            raise ValueError(f"Icon changed at index {index}")
    verify_icon_lookup(rom)
    print(f"All {len(icons)} film icons and the stock lookup passed the ARM renderer checks ({end - start} bytes).")
