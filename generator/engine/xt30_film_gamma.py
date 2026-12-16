"""Verify the expanded gamma table and split-tone hook off camera."""

import hashlib
import struct
from pathlib import Path

from verify_film_sources import X30_III_SHA256, read_range
from xt3_build import X4, decode_packed
from xt30_film_color import assemble
from xt30_film_memory import ARENAS, branch_link, mov16, prepare_film_memory
from xt30_film_modes import replace
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_SP,
)


STOCK_CURVES = 0x0148C464
CURVE_COUNT = 0x01493140
CURVE_SIZE = 76
CURVES = 0x014C5800
LOOKUP = 0x0105E438
SPLIT_HOOK = 0x014B2400
SPLIT_CALL = 0x01D0A1DC
COPY_BASE = 0x01D09610
COPY_CHANNEL = 0x0105E604


def prepare_gamma(image: bytearray, new_table: bytes) -> None:
    if len(new_table) != 34 * CURVE_SIZE or not new_table.startswith(image[STOCK_CURVES:STOCK_CURVES + 19 * CURVE_SIZE]):
        raise ValueError("Donor gamma table changes stock gamma entries")
    for i in range(34):
        if struct.unpack_from("<I", new_table, i * CURVE_SIZE)[0] != i:
            raise ValueError(f"Donor gamma ID changed at index {i}")

    hook = assemble(f"""
        push {{r4, r5, r6, lr}}
        bl {COPY_BASE:#x}
        ldrb r3, [r5, #0x9e]
        cmp r3, #0x14
        moveq r0, #0x13
        moveq r5, #0x15
        beq split
        cmp r3, #0x1c
        popne {{r4, r5, r6, pc}}
        mov r0, #0x1b
        mov r5, #0x1d
    split:
        mov r1, #0
        mov r2, r4
        bl {COPY_CHANNEL:#x}
        mov r0, r5
        mov r1, #0
        add r2, r4, #0x7c
        bl {COPY_CHANNEL:#x}
        pop {{r4, r5, r6, pc}}
    """, SPLIT_HOOK)

    for start, block, limit in ((CURVES, new_table, ARENAS[1][1]), (SPLIT_HOOK, hook, ARENAS[0][1])):
        end = start + len(block)
        if end > limit or any(image[start:end]):
            raise ValueError(f"Gamma destination is occupied at {start:#x}")
        image[start:end] = block
    for site, reg, condition in ((0x0105E454, 3, 0xE), (0x0105E464, 3, 0x1), (0x0105E4CC, 1, 0xE)):
        for offset, shift in ((0, 0), (4, 16)):
            old = mov16(reg, (STOCK_CURVES >> shift) & 0xFFFF, top=bool(shift)) & 0x0FFFFFFF
            new = mov16(reg, (CURVES >> shift) & 0xFFFF, top=bool(shift)) & 0x0FFFFFFF
            replace(image, site + offset, old | (condition << 28), new | (condition << 28))
    replace(image, CURVE_COUNT, 19, 34)
    replace(image, 0x0105E51C, STOCK_CURVES + 3, CURVES + 3)
    replace(image, SPLIT_CALL, branch_link(SPLIT_CALL, COPY_BASE), branch_link(SPLIT_CALL, SPLIT_HOOK))


def verify_gamma(image: bytearray, table: bytes) -> None:
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for start, size in ((LOOKUP & ~0xFFF, 0x1000), (CURVE_COUNT & ~0xFFF, 0x1000), (CURVES & ~0xFFF, 0x2000)):
        emu.mem_map(start, size)
        emu.mem_write(start, bytes(image[start:start + size]))
    emu.mem_map(0x20000, 0x2000)
    for i in range(34):
        aux, channel, stop = 0x20000, 0x20100, 0x21000
        for reg, val in ((UC_ARM_REG_R0, i), (UC_ARM_REG_R1, aux), (UC_ARM_REG_R2, channel),
                         (UC_ARM_REG_LR, stop), (UC_ARM_REG_SP, 0x21800)):
            emu.reg_write(reg, val)
        emu.emu_start(LOOKUP, stop, count=2000)
        assert emu.reg_read(UC_ARM_REG_PC) == stop and emu.reg_read(UC_ARM_REG_R0) == 1
        row = table[i * CURVE_SIZE:(i + 1) * CURVE_SIZE]
        assert bytes(emu.mem_read(aux, 10)) == row[4:14]
        assert bytes(emu.mem_read(channel, 62)) == row[14:]

    for page in (SPLIT_HOOK & ~0xFFF, SPLIT_CALL & ~0xFFF, COPY_BASE & ~0xFFF):
        emu.mem_map(page, 0x1000)
        emu.mem_write(page, bytes(image[page:page + 0x1000]))

    marker = b"\xA5" * 62

    def simulate_base(cpu: Uc, _address: int, _size: int, _data: object) -> None:
        cpu.mem_write(0x20000, marker * 3)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    emu.hook_add(UC_HOOK_CODE, simulate_base, begin=COPY_BASE, end=COPY_BASE)
    for mode, red, blue in ((0x14, 0x13, 0x15), (0x1C, 0x1B, 0x1D), (0x19, None, None), (0x01, None, None)):
        emu.mem_write(0x2059E, bytes([mode]))
        emu.reg_write(UC_ARM_REG_R4, 0x20000)
        emu.reg_write(UC_ARM_REG_R5, 0x20500)
        emu.reg_write(UC_ARM_REG_SP, 0x21800)
        emu.emu_start(SPLIT_CALL, SPLIT_CALL + 4, count=5000)
        assert emu.reg_read(UC_ARM_REG_PC) == SPLIT_CALL + 4
        expected_red = marker if red is None else table[red * CURVE_SIZE + 14:(red + 1) * CURVE_SIZE]
        expected_blue = marker if blue is None else table[blue * CURVE_SIZE + 14:(blue + 1) * CURVE_SIZE]
        assert bytes(emu.mem_read(0x20000, 62 * 3)) == expected_red + marker + expected_blue


if __name__ == "__main__":
    image, _ = prepare_film_memory(Path("work/xt30-stage01/ffboot.bin").read_bytes())
    raw = Path("H:/Download/FWUP0037.DAT").read_bytes()
    if hashlib.sha256(raw).hexdigest() != X30_III_SHA256:
        raise ValueError("X-T30 III input hash mismatch")
    p = 0x09C02BC
    curves = read_range(decode_packed(raw, p, p + 0x7BD1AE), 0x00BF6CB8, 34 * CURVE_SIZE)
    x4 = X4(Path("H:/Download/FWUP0024.DAT"))
    if not curves.startswith(read_range(x4.src("x4obj5"), 0x006E9C14, 27 * CURVE_SIZE)):
        raise ValueError("X-T4 and X-T30 III curves do not match")
    prepare_gamma(image, curves)
    verify_gamma(image, curves)
    print("All 34 gamma entries read correctly by the actual ARM lookup function in the PC test.")
