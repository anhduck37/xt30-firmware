"""Preserve the stock EXIF paths and extend them for four additional films."""

import struct
from pathlib import Path

from xt30_film_color import assemble
from xt30_film_memory import ARENAS, prepare_film_memory
from xt30_film_modes import replace
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_SP


EXIF_CODE = 0x014B2C00
SECOND_TAG = 0x01E60D8C
FILM_TAG = 0x01E622A0
RAF_ENCODE = 0x01E7BBD4
RAF_DECODE = 0x01E7C730
SHORT_NAME = 0x01E7DF10
TAGS = ((0x13, 0x0800), (0x14, 0x0900), (0x15, 0x0A00), (0x02, 0x0B00))
RAF_IDS = ((0x13, 0x11), (0x14, 0x12), (0x15, 0x13), (0x02, 0x14))


def prepare_exif(image: bytearray, strings: int) -> int:
    code = bytearray()

    def install(site: int, expected: int, assembly: str) -> None:
        target = EXIF_CODE + len(code)
        code.extend(assemble(assembly, target))
        jump = struct.unpack("<I", assemble(f"b {target:#x}", site))[0]
        replace(image, site, expected, jump)

    install(SECOND_TAG, 0xE2433001, f"""
        cmp r3, #2
        beq extra
        sub ip, r3, #0x13
        cmp ip, #2
        bls extra
        sub r3, r3, #1
        b {SECOND_TAG + 4:#x}
    extra:
        add r1, r1, #0x134
        mvn r3, #0
        strh r3, [r1]
        b 0x01e60e5c
    """)
    film_cases = "\n".join(f"cmp r3, #{mode}; movweq r0, #{tag}; beq 0x01e62364" for mode, tag in TAGS)
    install(FILM_TAG, 0xE2433001, f"{film_cases}; sub r3, r3, #1; b {FILM_TAG + 4:#x}")

    raf_cases = "\n".join(f"cmp r3, #{mode}; moveq ip, #{value}; beq extra" for mode, value in RAF_IDS)
    install(RAF_ENCODE, 0xE3530012, f"""
        {raf_cases}
        cmp r3, #0x12
        b {RAF_ENCODE + 4:#x}
    extra:
        str ip, [r4, #0x21d]
        b 0x01e7bcd8
    """)

    decoded_cases = "\n".join(f"cmp r1, #{value}; moveq r3, #{mode}; beq extra" for mode, value in RAF_IDS)
    install(RAF_DECODE, 0xE2413001, f"""
        {decoded_cases}
        sub r3, r1, #1
        b {RAF_DECODE + 4:#x}
    extra:
        strb r3, [r4, #5]
        b 0x01e7c794
    """)

    raw = bytearray()
    name_cases = []
    for mode, name in ((0x13, b"CN\0"), (0x14, b"ETRBB\0"), (0x15, b"NN\0"), (0x02, b"RA\0")):
        ptr = strings + len(raw)
        name_cases.append(f"cmp r3, #{mode}; movweq r1, #{ptr & 0xffff:#x}; movteq r1, #{ptr >> 16:#x}; beq extra")
        raw.extend(name)
    install(SHORT_NAME, 0xE2433001, f"""
        {'; '.join(name_cases)}
        sub r3, r3, #1
        b {SHORT_NAME + 4:#x}
    extra:
        mov r0, r5
        bl 0x01124a04
        pop {{r4, r5, fp, pc}}
    """)

    for at, end, base, limit in ((EXIF_CODE, EXIF_CODE + len(code), ARENAS[0][0], ARENAS[0][1]),
                                 (strings, strings + len(raw), ARENAS[1][0], ARENAS[1][1])):
        if at < base or end > limit or any(image[at:end]):
            raise ValueError(f"The film EXIF region at {at:#x} is occupied")
    image[EXIF_CODE:EXIF_CODE + len(code)] = code
    image[strings:strings + len(raw)] = raw
    return (strings + len(raw) + 3) & ~3


def verify_exif(image: bytearray) -> None:
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for start in {p & ~0xFFF for p in (SECOND_TAG, FILM_TAG, RAF_ENCODE, RAF_DECODE, SHORT_NAME, EXIF_CODE)}:
        emu.mem_map(start, 0x1000)
        emu.mem_write(start, bytes(image[start:start + 0x1000]))
    emu.mem_map(0x20000, 0x2000)

    def call(address: int, stop: int, r1: int, r3: int) -> None:
        for reg, value in ((UC_ARM_REG_R0, 0), (UC_ARM_REG_R1, r1), (UC_ARM_REG_R3, r3), (UC_ARM_REG_R4, 0x20000),
                         (UC_ARM_REG_LR, 0x21000), (UC_ARM_REG_SP, 0x21800)):
            emu.reg_write(reg, value)
        emu.emu_start(address, stop, count=250)
        assert emu.reg_read(UC_ARM_REG_PC) == stop

    names = (b"CN\0", b"ETRBB\0", b"NN\0", b"RA\0")
    for (mode, tag), (raf_mode, raf_value), name in zip(TAGS, RAF_IDS, names, strict=True):
        assert mode == raf_mode
        call(FILM_TAG, 0x01E62364, 0, mode)
        assert emu.reg_read(UC_ARM_REG_R0) == tag
        call(SECOND_TAG, 0x01E60E5C, 0x20000, mode)
        assert bytes(emu.mem_read(0x20134, 2)) == b"\xff\xff"
        call(RAF_ENCODE, 0x01E7BCD8, 0, mode)
        assert struct.unpack("<I", emu.mem_read(0x2021D, 4))[0] == raf_value
        call(RAF_DECODE, 0x01E7C794, raf_value, 0)
        assert emu.mem_read(0x20005, 1)[0] == mode
        call(SHORT_NAME, 0x01124A04, 0, mode)
        pointer = emu.reg_read(UC_ARM_REG_R1)
        assert image[pointer:pointer + len(name)] == name
    for addr in (FILM_TAG, SECOND_TAG, RAF_ENCODE, RAF_DECODE, SHORT_NAME):
        call(addr, addr + 4, 3, 3)


if __name__ == "__main__":
    image, _ = prepare_film_memory(Path("work/xt30-stage01/ffboot.bin").read_bytes())
    prepare_exif(image, 0x014CFB80)
    verify_exif(image)
    print("Four EXIF modes and their RAF round trips passed the ARM test.")
