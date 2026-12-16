"""Build and verify the live-view and playback film icons off camera."""

import struct
from pathlib import Path

from xt30_film_color import assemble
from xt30_film_memory import ARENAS, branch_link, prepare_film_memory
from xt30_film_menus import ASSETS
from xt30_film_modes import replace
from xt30_film_text_hooks import absolute_jump
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
    UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9, UC_ARM_REG_SP,
)


CODE = 0x014B3000
DECODER = 0x03A4C510
DECODER_HOOK = 0x03B31C00
PLAYBACK_STATE = 0x0169DEC0
CHECK = 0x0342546C
DRAW = 0x03422448
Shooting = (
    (0x034BCCC4, 0, 1, 0x0379CE10, 0x034BCCF0, "main"),
    (0x035FE9D0, 8, 9, 0x038A04D8, 0x035FE9FC, "hud"),
    (0x035FF270, 8, 9, 0x038A09C4, 0x035FF2A0, "hud"),
    (0x035FF73C, 6, 7, 0x0389FB00, 0x035FF768, "hud"),
    (0x035FFEAC, 6, 7, 0x0389FFEC, 0x035FFED8, "hud"),
)
Playback = (
    (0x0347F0B8, 0x03482C70, 0x0375DA74, "hud"), (0x034849B8, 0x0348850C, 0x03764908, "hud"),
    (0x0348A1C0, 0x0348DDD0, 0x0376B79C, "hud"), (0x0348FAA0, 0x03493760, 0x03772684, "hud"),
    (0x03495C0C, 0x0349A150, 0x0377BFC0, "main"), (0x0349D378, 0x034A1A7C, 0x037853BC, "main"),
)
FILMS = (0x15, 0x16, 0x19, 0x02)
WIDGET_SIZE = 0x54
WIDGETS = 0x014D0100


def prepare_overlays(image: bytearray) -> None:
    code = bytearray()
    widgets = bytearray()

    def write_region(at: int, data: bytes, limit: int) -> None:
        end = at + len(data)
        if end > limit or any(image[at:end]):
            raise ValueError(f"Occupied overlay region at {at:#x}")
        image[at:end] = data

    def patch_branch(at: int, expected_target: int, new_target: int) -> None:
        original = branch_link(at, expected_target) & ~0x01000000
        new = branch_link(at, new_target) & ~0x01000000
        replace(image, at, original, new)

    def make_widgets(template: int, size: str, draw: int) -> int:
        word = struct.unpack_from("<I", image, draw - 4)[0]
        if (word & ~0x00800FFF) != 0xE51F0000:
            raise ValueError(f"Missing stock widget pointer at {draw - 4:#x}")
        add = 1 if word & 0x00800000 else -1
        literal = draw + 4 + add * (word & 0xFFF)
        if struct.unpack_from("<I", image, literal)[0] != template:
            raise ValueError(f"Widget template mismatch at {draw:#x}")
        row_start = WIDGETS + len(widgets)
        for mode in FILMS:
            block = bytearray(image[template:template + WIDGET_SIZE])
            struct.pack_into("<I", block, 4, ASSETS[mode][size])
            widgets.extend(block)
        return row_start

    decoder_checks = "\n".join(
        f"cmp r1, #{tag:#x}; moveq r3, #{0x0e + i}; strbeq r3, [r0, #0x3a3]; beq 0x03a4c4e4"
        for i, tag in enumerate((0x0800, 0x0900, 0x0A00, 0x0B00))
    )
    decoder = assemble(f"{decoder_checks}; b 0x03a4c4b4", DECODER_HOOK)
    write_region(DECODER_HOOK, decoder, DECODER_HOOK + 96)
    patch_branch(DECODER, 0x03A4C4B4, DECODER_HOOK)

    check_wrap = CODE
    code += assemble(f"""
        push {{r4, lr}}
        mov r4, #0x0d
    next:
        mov r0, r4
        bl {CHECK:#x}
        cmp r0, #0
        popne {{r4, pc}}
        add r4, r4, #1
        cmp r4, #0x11
        bls next
        pop {{r4, pc}}
    """, check_wrap)

    for check, draw, template, kind in Playback:
        address = CODE + len(code)
        base = make_widgets(template, kind, draw)
        code += assemble(f"""
            movw ip, #{PLAYBACK_STATE & 0xffff:#x}
            movt ip, #{PLAYBACK_STATE >> 16:#x}
            ldr ip, [ip]
            add ip, ip, #0x400
            ldrsb ip, [ip, #0x37]
            sub ip, ip, #0x0e
            cmp ip, #3
            bhi {DRAW:#x}
            movw r0, #{base & 0xffff:#x}
            movt r0, #{base >> 16:#x}
            add r0, r0, ip, lsl #6
            add r0, r0, ip, lsl #4
            add r0, r0, ip, lsl #2
            b {DRAW:#x}
        """, address)
        if struct.unpack_from("<I", image, check - 4)[0] != 0xE3A0000D:
            raise ValueError(f"Unexpected playback check argument at {check:#x}")
        replace(image, check, branch_link(check, CHECK), branch_link(check, check_wrap))
        replace(image, draw, branch_link(draw, DRAW), branch_link(draw, address))

    for site, lo, hi, template, draw, kind in Shooting:
        address = CODE + len(code)
        base = make_widgets(template, kind, draw)
        eq_cmp = 0x0350000F | (lo << 16)
        if struct.unpack_from("<I", image, site - 4)[0] != (0xE3500000 | (hi << 16)):
            raise ValueError(f"Unexpected shooting mode check at {site:#x}")
        cases = []
        for i, film in enumerate(FILMS):
            ptr = base + i * WIDGET_SIZE
            cases.append(f"cmp r{lo}, #{film}; movweq ip, #{ptr & 0xffff:#x}; movteq ip, #{ptr >> 16:#x}; beq new_icon")
        # The EQ flag on entry comes from the original high-word check.
        # Stock paths repeat the overwritten condition and keep their original drawing code.
        scratch = "\n".join(cases)
        args = bytes(image[site + 16:draw - 4])
        head = assemble(f"""
            bne stock
            cmp r3, #0
            beq stock
            {scratch}
        stock:
            cmp r{hi}, #0
            cmpeq r{lo}, #0x0f
            movne r3, #0
            ldr pc, [pc, #-4]
            nop
        new_icon:
            mov r0, ip
        """, address)
        code += head[:-8] + struct.pack("<I", site + 8) + head[-4:] + args + absolute_jump(draw)
        jump, pointer = struct.unpack("<2I", absolute_jump(address))
        replace(image, site, eq_cmp, jump)
        replace(image, site + 4, 0x13A03000, pointer)

    write_region(CODE, code, ARENAS[0][1])
    write_region(WIDGETS, widgets, ARENAS[2][1])


def verify_overlays(image: bytearray) -> None:
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    starts = [CODE, DECODER, DECODER_HOOK, PLAYBACK_STATE, DRAW, CHECK, WIDGETS, WIDGETS + 0x1000]
    starts += [site - 4 for site, *_ in Shooting] + [draw for _, _, _, draw, *_ in Shooting]
    starts += [at for check, draw, *_ in Playback for at in (check, draw)]
    for page in {addr & ~0xFFF for addr in starts}:
        emu.mem_map(page, 0x1000)
        emu.mem_write(page, bytes(image[page:page + 0x1000]))
    emu.mem_map(0x20000, 0x2000)
    emu.mem_write(PLAYBACK_STATE, struct.pack("<I", 0x20000))
    registers = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                 None, None, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9)

    def run(start: int, stop: int, args: dict[int, int]) -> None:
        emu.reg_write(UC_ARM_REG_SP, 0x21800)
        emu.reg_write(UC_ARM_REG_LR, 0x21000)
        for reg, value in args.items():
            emu.reg_write(reg, value)
        emu.emu_start(start, stop, count=200)
        assert emu.reg_read(UC_ARM_REG_PC) == stop

    def get_icon() -> int:
        widget = emu.reg_read(UC_ARM_REG_R0)
        return struct.unpack("<I", emu.mem_read(widget + 4, 4))[0]

    probes = []

    def simulate_check(cpu: Uc, _address: int, _size: int, _data: object) -> None:
        mode = cpu.reg_read(UC_ARM_REG_R0)
        probes.append(mode)
        cpu.reg_write(UC_ARM_REG_R0, int(mode == cpu.mem_read(0x20437, 1)[0]))
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    emu.hook_add(UC_HOOK_CODE, simulate_check, begin=CHECK, end=CHECK)

    for i, film in enumerate(FILMS):
        run(DECODER, 0x03A4C4E4, {UC_ARM_REG_R0: 0x20000, UC_ARM_REG_R1: 0x800 + i * 0x100})
        assert emu.mem_read(0x203A3, 1)[0] == 0x0E + i
        emu.mem_write(0x20437, bytes([0x0E + i]))
        for check, draw, stock_template, kind in Playback:
            probes.clear()
            run(check, check + 4, {UC_ARM_REG_R0: 0x0D})
            assert emu.reg_read(UC_ARM_REG_R0) == 1 and probes == list(range(0x0D, 0x0F + i))
            run(draw, DRAW, {UC_ARM_REG_R0: stock_template})
            assert get_icon() == ASSETS[film][kind]
        for site, lo, hi, _, draw, kind in Shooting:
            run(site - 4, draw, {registers[lo]: film, registers[hi]: 0, UC_ARM_REG_R3: 1})
            assert get_icon() == ASSETS[film][kind]
            assert struct.unpack("<3I", emu.mem_read(0x21800, 12)) == (0x4f,) * 3
    for site, lo, hi, _, _, _ in Shooting:
        for value, high, expected in ((0x0F, 0, 1), (0x15, 1, 0), (0x12, 0, 0)):
            run(site - 4, site + 8, {registers[lo]: value, registers[hi]: high, UC_ARM_REG_R3: 1})
            assert emu.reg_read(UC_ARM_REG_R3) == expected


if __name__ == "__main__":
    image, _ = prepare_film_memory(Path("work/xt30-stage01/ffboot.bin").read_bytes())
    prepare_overlays(image)
    verify_overlays(image)
    print("Four modes passed the playback tag decoder and all 11 icon paths in the ARM test.")
