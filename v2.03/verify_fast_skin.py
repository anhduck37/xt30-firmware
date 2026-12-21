"""End-to-end check of the faster Smooth Skin through the real JPEG hook (0x01E553EC), old vs new image."""
from __future__ import annotations

import random
import struct

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm_const import (UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
                               UC_ARM_REG_R3, UC_ARM_REG_SP)

RECBF_COMPRESS_CALL = 0x01E553EC
UNI_JPEG_START = 0x01DFE79C
DCACHE_CLEAN_INV, DCACHE_CLEAN = 0x00058C3C, 0x00058C44
SETTING = 0x014D1104
YUV = 0x10100000
DESC, CFG, ERR = 0x10000100, 0x10000200, 0x10000300
STACK = 0x100F0000


def frame(width: int, rows: int, seed: int) -> bytes:
    rng = random.Random(seed)
    out = bytearray()
    for y in range(rows):
        for x in range(0, width, 2):
            face = ((x - width * .5) / (width * .3)) ** 2 + ((y - rows * .5) / (rows * .35)) ** 2 < 1
            if face:
                b = 150 + (25 if (x * 3 + y) % 23 < 2 else 0) - (35 if (x // 9 + y // 7) % 13 == 0 else 0)
                cb, cr = 105 + rng.randrange(-20, 21), 152 + rng.randrange(-20, 21)
            else:
                b = (x + 3 * y) % 220 + 20
                cb, cr = rng.choice([(128, 128), (150, 110), (100, 115), (110, 140), (126, 131)])
            out += bytes([max(0, min(255, b + rng.randrange(-9, 10))), max(0, min(255, b + rng.randrange(-9, 10))), cb, cr])
    return bytes(out)


def run(image: bytes, level: int, cfg_type: int, buf: bytes, width: int, rows: int):
    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    u.mem_map(0, 0x04000000)
    u.mem_write(0, image)
    u.mem_map(0x10000000, 0x01000000)
    stride = width * 2
    u.mem_write(YUV, buf)
    u.mem_write(SETTING, bytes([level]))
    desc = bytearray(28)
    struct.pack_into("<IIII", desc, 0x04, YUV, 0, stride, stride)
    struct.pack_into("<I", desc, 0x14, rows)
    u.mem_write(DESC, bytes(desc))
    u.mem_write(CFG, bytes([cfg_type, 0, 0, 0]))
    trace, jpeg = [], []

    def hook(uc, address, _s, _d):
        if address in (DCACHE_CLEAN_INV, DCACHE_CLEAN):
            trace.append((address, uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
        elif address == UNI_JPEG_START:
            jpeg.append(tuple(uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
                        + (uc.reg_read(UC_ARM_REG_SP),))
            uc.emu_stop()
    u.hook_add(UC_HOOK_CODE, hook)
    for reg, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), (0x10200000, CFG, DESC, 0x10300000)):
        u.reg_write(reg, v)
    u.mem_write(STACK, struct.pack("<II", ERR, 0xABCD1234))
    u.reg_write(UC_ARM_REG_SP, STACK)
    u.reg_write(UC_ARM_REG_LR, 0x10E00000)
    u.emu_start(RECBF_COMPRESS_CALL, 0x10E00000, count=3_000_000_000)
    return bytes(u.mem_read(YUV, len(buf))), trace, jpeg


def verify(old_image: bytes, new_image: bytes) -> None:
    cases = 0
    for width, rows, seed in ((160, 64, 1), (322, 71, 2), (128, 96, 3)):
        buf = frame(width, rows, seed)
        for level, cfg in ((0, 0), (2, 1), (1, 0), (2, 0)):
            a = run(old_image, level, cfg, buf, width, rows)
            b = run(new_image, level, cfg, buf, width, rows)
            assert a == b, f"differs: {width}x{rows} level {level} cfg {cfg}"
            if level and not cfg:
                assert a[0] != buf, "filter did nothing"
            else:
                assert a[0] == buf, "OFF/thumbnail must not change the frame"
            assert len(a[2]) == 1 and a[2][0][4] == STACK, "JPEG start not reached with original registers"
            cases += 1
    print(f"  [PASS] Smooth Skin via the real JPEG hook: {cases} runs (OFF, thumbnail, WEAK, STRONG) give the same "
          "frame, D-cache calls and JPEG hand-off as v2.02")
