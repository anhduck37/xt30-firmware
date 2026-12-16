"""Exercise the film parameter and recording hooks on the PC."""

import hashlib
import struct
import sys
from pathlib import Path

from verify_film_sources import X30_III_SHA256, read_range
from xt3_build import X4
from xt30_film_memory import ARENAS, prepare_film_memory
from xt30_film_modes import replace

sys.path.insert(0, str(Path(__file__).parent / "xt30-analysis"))
from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP,
)


CONFIG_READER = 0x0110CA98
FILM_TO_RAF = 0x01D14B74
FILM_MODE = 0x014D0004
STOCK_SLOTS = bytes.fromhex("00 05 00 04 02 03 01 02 02 02 02 06 07 08 0c 0e 0d 0f 09")
CODE = ARENAS[0][0]
DATA = 0x014C5400
DATA_LIMIT = 0x014C5800
STOP = 0x20010


def film_parameter_rows(x4: bytes, x30_iii: bytes) -> list[tuple[int, tuple[bytes, bytes, bytes]]]:
    def shared(value: bytes) -> tuple[bytes, bytes, bytes]:
        return value, value, value

    def rgb(cn: int, nn: int, ra: int, size: int) -> tuple[bytes, bytes, bytes]:
        return read_range(x4, cn, size), read_range(x30_iii, nn, size), read_range(x30_iii, ra, size)

    nostalgic = read_range(x30_iii, 0x066C2C4, 24)
    return [
        (0x0A118, rgb(0x0A156, 0x066AF70, 0x066AF94, 18)),
        (0x0A12A, shared(read_range(x4, 0x0A168, 18))),
        (0x0A275, shared(b"\x0d\x0e")),
        (0x0A408, rgb(0x0A468, 0x066B334, 0x066B364, 8)),
        (0x0A410, shared(read_range(x4, 0x0A470, 8))),
        (0x0A44F, shared(b"\x08\x09")),
        (0x0A5D0, rgb(0x0A630, 0x066B6CC, 0x066B6FC, 48)),
        (0x0AD87, shared(b"\x07")), (0x0ADA1, shared(b"\x07")),
        (0x0AF98, shared(read_range(x4, 0x0AFE0, 24))),
        (0x0AFB0, (nostalgic, nostalgic, read_range(x30_iii, 0x066C2F4, 24))),
        *[(addr, (b"\0", b"\x09", b"\x09")) for addr in (0x0B11F, 0x0B131, 0x0B143)],
        *[(addr, shared(b"\x08")) for addr in (0x0B120, 0x0B132, 0x0B144)],
        (0x0F883, (b"\x14" * 6, b"\x1c" * 6, b"\x01" * 6)),
        (0x0F889, shared(b"\x19" * 6)), (0x0F8BF, shared(b"\x0e\x0f")),
    ]


def assemble(assembly: str, address: int) -> bytes:
    data = bytes(Ks(KS_ARCH_ARM, KS_MODE_ARM).asm(assembly, addr=address)[0])
    if not data or 4 * len(list(Cs(CS_ARCH_ARM, CS_MODE_ARM).disasm(data, address))) != len(data):
        raise ValueError(f"Incomplete ARM disassembly at {address:#x}")
    return data


def stage_color_lookup(image: bytearray, rows: list[tuple[int, tuple[bytes, bytes, bytes]]]) -> None:
    descriptor = struct.Struct("<5I")
    data = bytearray((len(rows) + 1) * descriptor.size)
    pointers = {}
    for i, (key, variants) in enumerate(rows):
        if len({len(v) for v in variants}) != 1:
            raise ValueError(f"Inconsistent parameter length for {key:#x}")
        for value in variants:
            if value not in pointers:
                pointers[value] = DATA + len(data)
                data.extend(value)
        descriptor.pack_into(data, i * descriptor.size, key, len(variants[0]), *(pointers[v] for v in variants))

    slots = bytearray(STOCK_SLOTS) + bytes(4)
    for value, slot in ((2, 10), (0x13, 10), (0x14, 11), (0x15, 10)):
        slots[value] = slot
    slots_address = DATA + len(data)
    data += slots

    cfg = assemble(f"""
        push {{r4, r5}}
        movw r3, #0xa118
        sub r2, r0, r3
        movw r3, #0x102d
        cmp r2, r3
        blo search
        movw r3, #0xf883
        sub r2, r0, r3
        cmp r2, #0x3e
        bhs fallback
    search:
        movw r3, #{DATA & 0xffff:#x}
        movt r3, #{DATA >> 16:#x}
    next_row:
        ldm r3, {{r2, r4}}
        cmp r4, #0
        beq fallback
        sub r2, r0, r2
        cmp r2, r4
        addhs r3, r3, #20
        bhs next_row
        movw ip, #{FILM_MODE & 0xffff:#x}
        movt ip, #{FILM_MODE >> 16:#x}
        ldrb ip, [ip]
        cmp ip, #0x15
        moveq r4, #12
        beq fetch
        cmp ip, #2
        moveq r4, #16
        movne r4, #8
    fetch:
        ldr r3, [r3, r4]
        ldrb r0, [r3, r2]
        pop {{r4, r5}}
        bx lr
    fallback:
        pop {{r4, r5}}
        push {{r4, r5, fp, lr}}
        b {CONFIG_READER + 4:#x}
    """, CODE)
    record_addr = CODE + len(cfg)
    recording = assemble(f"""
        movw r2, #{FILM_MODE & 0xffff:#x}
        movt r2, #{FILM_MODE >> 16:#x}
        strb r1, [r2]
        cmp r1, #0x16
        movhi r3, #0
        movwls ip, #{slots_address & 0xffff:#x}
        movtls ip, #{slots_address >> 16:#x}
        ldrbls r3, [ip, r1]
        strb r3, [r0]
        add sp, fp, #0
        ldr fp, [sp], #4
        bx lr
    """, record_addr)

    for start, code, limit in ((CODE, cfg + recording, ARENAS[0][1]), (DATA, data, DATA_LIMIT)):
        end = start + len(code)
        if end > limit or any(image[start:end]):
            raise ValueError(f"Film color region is occupied at {start:#x}")
        image[start:end] = code
    for at, expected, dest in ((CONFIG_READER, 0xE92D4830, CODE), (FILM_TO_RAF + 8, 0xE2411001, record_addr)):
        word = struct.unpack("<I", assemble(f"b {dest:#x}", at))[0]
        replace(image, at, expected, word)


def verify_color_lookup(image: bytearray, rows: list[tuple[int, tuple[bytes, bytes, bytes]]]) -> int:
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    for page in (CODE, DATA & ~0xFFF, FILM_MODE & ~0xFFF, CONFIG_READER & ~0xFFF, FILM_TO_RAF & ~0xFFF):
        emu.mem_map(page, 0x1000)
        emu.mem_write(page, bytes(image[page:page + 0x1000]))
    emu.mem_map(0x20000, 0x2000)

    def call(start: int, r0: int, r1: int, end: int = STOP) -> None:
        for reg, value in ((UC_ARM_REG_R0, r0), (UC_ARM_REG_R1, r1), (UC_ARM_REG_LR, STOP), (UC_ARM_REG_SP, 0x21800)):
            emu.reg_write(reg, value)
        emu.emu_start(start, end, count=500)
        assert emu.reg_read(UC_ARM_REG_PC) == end

    checked = 0
    for mode, index, slot in ((0x13, 0, 10), (0x14, 0, 11), (0x15, 1, 10), (0x02, 2, 10)):
        call(FILM_TO_RAF, 0x20000, mode)
        assert emu.mem_read(0x20000, 1)[0] == slot
        assert emu.mem_read(FILM_MODE, 1)[0] == mode
        for key, variants in rows:
            for offset, expected in enumerate(variants[index]):
                call(CONFIG_READER, key + offset, 0xBADA55)
                assert emu.reg_read(UC_ARM_REG_R0) == expected
                assert emu.reg_read(UC_ARM_REG_R1) == 0xBADA55
                checked += 1
    for key in (0xA117, 0xA14C, 0xB145, 0xF882, 0xF8C1):
        call(CONFIG_READER, key, 0xBADA55, CONFIG_READER + 4)
        assert emu.reg_read(UC_ARM_REG_R0) == key
        assert emu.reg_read(UC_ARM_REG_R1) == 0xBADA55
    return checked


if __name__ == "__main__":
    boot, _ = prepare_film_memory(Path("work/xt30-stage01/ffboot.bin").read_bytes())
    x4 = X4(Path("H:/Download/FWUP0024.DAT")).cfg()
    raw = Path("H:/Download/FWUP0037.DAT").read_bytes()
    if hashlib.sha256(raw).hexdigest() != X30_III_SHA256:
        raise ValueError("X-T30 III input hash mismatch")
    sources = film_parameter_rows(x4, raw.translate(bytes(reversed(range(256)))))
    stage_color_lookup(boot, sources)
    print(f"Simulated all four film modes and {verify_color_lookup(boot, sources)} parameter reads in ARM.")
