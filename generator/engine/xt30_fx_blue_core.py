"""Port and exercise the X-T3 FX Blue parameter builders on X-T30 2.01."""

import hashlib
import struct
import sys
from pathlib import Path

from xt30_film_color import assemble
from xt30_film_memory import branch_link, mov16
from xt30_film_modes import replace
from xt3_build import X4, load_recipe, x4_derive
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_SP,
)


WORK = Path(__file__).resolve().parent
X3_SHA = "8c4c5b931d3ccef1dd71f44bb38c2691b1e7bb502465d1ddfff2830903875b90"
X3_BUILDERS = 0x0150D000
X30_BUILDERS = 0x014B4000
X3_WRAPPER = 0x0150DB00
X30_WRAPPER = 0x014B5E00
X30_SITE = 0x01D09530
X30_NATIVE = 0x01D08E44
RESUME_ORDINARY = 0x01D09534
RESUME_BLUE = 0x01D0954C
SLOT_CHROME = 0x55
SLOT_BLUE = 0x56


def relocated(address: int) -> int:
    return X30_BUILDERS + address - X3_BUILDERS


def install_fx_core(image: bytearray, xt3: bytes, donor: X4) -> None:
    if hashlib.sha256(xt3).hexdigest() != X3_SHA:
        raise ValueError("X-T3 FX reference differs from the tested recipe")
    if any(image[X30_BUILDERS:X30_WRAPPER + 0x100]):
        raise ValueError("The X-T30 FX space is occupied")

    for start, end in ((0x0150D100, 0x0150D7B4), (0x0150D900, 0x0150D904)):
        image[relocated(start):relocated(end)] = xt3[start:end]
    for at, reg, old in (
        (0x0150D38C, 2, 0x0150E000), (0x0150D45C, 2, 0x0150ED00),
        (0x0150D480, 3, 0x0150E200), (0x0150D638, 3, 0x0150E200),
        (0x0150D728, 3, 0x0150EC00),
    ):
        for offset, shift in ((0, 0), (4, 16)):
            address = relocated(at) + offset
            expected = mov16(reg, (old >> shift) & 0xFFFF, top=bool(shift))
            actual = struct.unpack_from("<I", image, address)[0]
            if (actual & 0x0FFFFFFF) != (expected & 0x0FFFFFFF):
                raise ValueError(f"Unexpected FX table reference at {at + offset:#x}")
            new = mov16(reg, (relocated(old) >> shift) & 0xFFFF, top=bool(shift))
            replace(image, address, actual, (actual & 0xF0000000) | (new & 0x0FFFFFFF))

    recipe = load_recipe(WORK / "xt3-cfw" / "firmware" / "recipes" / "firmware.json.xz")
    for operation in recipe["ops"]:
        if operation.get("what", "").startswith("fx_"):
            block = x4_derive(donor, operation["what"])
            if len(block) != operation["n"] or hashlib.sha256(block).hexdigest() != operation["sha256"]:
                raise ValueError(f"Official donor table did not match: {operation['what']}")
            start = relocated(operation["at"])
            image[start:start + len(block)] = block

    wrapper = assemble(f"""
        ldrb r3, [r0, #{SLOT_CHROME:#x}]
        cmp r3, #2
        bls ordinary
        cmp r3, #8
        bhi ordinary
        push {{r4, r5, r6, r7, fp, lr}}
        mov r4, r0
        mov r5, r1
        mov r6, #0
    decode:
        cmp r3, #3
        subhs r3, r3, #3
        addhs r6, r6, #1
        bhs decode
        mov r7, r3
        sub sp, sp, #0x140
        mov r0, #0
        mov r1, #0
    zero:
        str r0, [sp, r1]
        add r1, r1, #4
        cmp r1, #0x140
        blo zero
        strb r7, [sp, #{SLOT_CHROME:#x}]
        strb r6, [sp, #{SLOT_BLUE:#x}]
        ldrb r3, [r4, #0x13a]
        strb r3, [sp, #0x13a]
        mov r0, sp
        mov r1, r5
        bl {relocated(0x0150D100):#x}
        mov r0, sp
        mov r1, r5
        bl {relocated(0x0150D450):#x}
        mov r0, sp
        mov r1, r5
        bl {relocated(0x0150D6F0):#x}
        add sp, sp, #0x140
        pop {{r4, r5, r6, r7, fp, lr}}
        b {RESUME_BLUE:#x}
    ordinary:
        bl {X30_NATIVE:#x}
        b {RESUME_ORDINARY:#x}
    """, X30_WRAPPER)
    if len(wrapper) > 0x100:
        raise ValueError("FX dispatcher exceeds its reserved space")
    image[X30_WRAPPER:X30_WRAPPER + len(wrapper)] = wrapper
    replace(image, X30_SITE, branch_link(X30_SITE, X30_NATIVE), branch_link(X30_SITE, X30_WRAPPER) & ~0x01000000)


def verify_fx_core(image: bytearray, xt3: bytes) -> None:
    def create(firmware: bytes, regions: tuple[tuple[int, int], ...]) -> Uc:
        emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        emu.mem_map(0x20000, 0x4000)
        for address, size in regions:
            emu.mem_map(address, size)
            emu.mem_write(address, bytes(firmware[address:address + size]))
        return emu

    x3 = create(xt3, ((0x0150D000, 0x2000),))
    x30 = create(image, ((0x014B4000, 0x2000), (0x01D08000, 0x2000)))

    def run(emu: Uc, address: int, stop: int, combined: int, state: int) -> bytes:
        source, target, stack = 0x20000, 0x21000, 0x23800
        emu.mem_write(source, bytes(0x140))
        emu.mem_write(source + SLOT_CHROME, bytes([combined]))
        emu.mem_write(source + 0x13A, bytes([state]))
        emu.mem_write(target, bytes([0xA5]) * 0xA0)
        for reg, value in ((UC_ARM_REG_R0, source), (UC_ARM_REG_R1, target), (UC_ARM_REG_R4, source),
                           (UC_ARM_REG_R5, target), (UC_ARM_REG_SP, stack), (UC_ARM_REG_LR, stop)):
            emu.reg_write(reg, value)
        emu.emu_start(address, stop, count=10000)
        if emu.reg_read(UC_ARM_REG_PC) != stop or emu.reg_read(UC_ARM_REG_SP) != stack:
            raise ValueError(f"FX mode {combined}, state {state} did not restore the call frame")
        return bytes(emu.mem_read(target, 0xA0))

    for combined in range(3, 9):
        for state in range(3):
            expected = run(x3, X3_WRAPPER, 0x23000, combined, state)
            actual = run(x30, X30_SITE, RESUME_BLUE, combined, state)
            if actual != expected or actual == bytes([0xA5]) * len(actual):
                raise ValueError(f"X-T30 FX output differs from X-T3 for mode {combined}, state {state}")

    native_calls = []

    def native(cpu: Uc, _address: int, _size: int, _data: object) -> None:
        native_calls.append((cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1)))
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    x30.hook_add(UC_HOOK_CODE, native, begin=X30_NATIVE, end=X30_NATIVE)
    for combined in range(3):
        run(x30, X30_SITE, RESUME_ORDINARY, combined, 0)
    if native_calls != [(0x20000, 0x21000)] * 3:
        raise ValueError("Ordinary Color Chrome no longer reaches the stock renderer")


if __name__ == "__main__":
    image = bytearray((WORK / "xt30-film-audit-standard" / "ffboot.bin").read_bytes())
    if hashlib.sha256(image).hexdigest() != "587345447935c183f5359f2c049f5b006439d1b96872d302d48a35f7144234e9":
        sys.exit("X-T30 film baseline differs from the tested image")
    xt3 = (WORK / "xt3-fx-reference.bin").read_bytes()
    install_fx_core(image, xt3, X4(Path("H:/Download/FWUP0024.DAT")))
    verify_fx_core(image, xt3)
    print("18 FX Blue buffer comparisons match the X-T3 reference; all three ordinary modes call stock.")
