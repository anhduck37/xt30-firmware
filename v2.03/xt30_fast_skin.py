"""v2.06: faster Smooth Skin (bit-exact with v2.02).

Replaces, in place, the v2.02 filter loops and bilateral helper:
  0x014B3910 (432 B)  ss_pass_horiz      -> Thumb-2 C loop with inline chroma reject
  0x014B8F70 (516 B)  ss_pass_vert       -> Thumb-2 C loop, 16-column strips (cache friendly)
  0x014B5D0C (244 B)  free gap           -> vert_word helper
  0x014B4864 (156 B)  ss_bilat_5tap_px   -> ARMv6 SIMD (integer media instructions) version
and turns the two `bl` in ss_compress_hook into `blx` (the loops are Thumb code).
The skin mask helper (0x014B47C0), the hook itself, D-cache handling and the setting are unchanged.
No VFP/NEON instruction anywhere (the JPEG task runs with FPEXC.EN = 0).
"""

from __future__ import annotations

import struct
import subprocess
from pathlib import Path

from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM

HORIZ, HORIZ_SIZE = 0x014B3910, 432
VERT, VERT_SIZE = 0x014B8F70, 516
VHELP, VHELP_SIZE = 0x014B5D0C, 244
BILAT, BILAT_END = 0x014B4864, 0x014B4900
CALL_HORIZ, CALL_VERT = 0x014B4E80, 0x014B4E94
RECIP_LUT = 0x014AE47C


def _bl(at: int, target: int) -> int:
    return 0xEB000000 | (((target - at - 8) >> 2) & 0xFFFFFF)


def _blx_thumb(at: int, target: int) -> int:
    off = target - at - 8
    return 0xFA000000 | (((off >> 1) & 1) << 24) | ((off >> 2) & 0xFFFFFF)


BILAT_SRC = f"""
    cmp r2, #0
    bxeq lr
    push {{r4, r5, r6, r7}}
    and r4, r3, #0xff
    orr r5, r0, r0, lsl #8
    orr r5, r5, r5, lsl #16
    uqsub8 r6, r1, r5
    uqsub8 r7, r5, r1
    orr r6, r6, r7
    orr r7, r4, r4, lsl #8
    orr r7, r7, r7, lsl #16
    uqsub8 r6, r7, r6
    mov r7, #0
    usad8 r7, r6, r7
    add r7, r7, r4
    uxtb16 r5, r6
    uxtb16 ip, r1
    smuad r5, r5, ip
    uxtb16 r6, r6, ror #8
    uxtb16 ip, r1, ror #8
    smlad r5, r6, ip, r5
    mla r5, r4, r0, r5
    movw ip, #{RECIP_LUT & 0xFFFF:#x}
    movt ip, #{RECIP_LUT >> 16:#x}
    lsl r7, r7, #1
    ldrh r7, [ip, r7]
    mul r5, r5, r7
    add r5, r5, #0x8000
    lsr r5, r5, #16
    lsr r3, r3, #8
    mul r2, r2, r3
    rsb r3, r2, #64
    mul r0, r0, r3
    mla r0, r2, r5, r0
    add r0, r0, #32
    lsr r0, r0, #6
    pop {{r4, r5, r6, r7}}
    bx lr
"""

LINK = f"""
SECTIONS {{
  .horiz {HORIZ:#x} : {{ *(.text.horiz) }}
  .vhelp {VHELP:#x} : {{ *(.text.vhelp) }}
  .vert  {VERT:#x} : {{ *(.text.vert) }}
  /DISCARD/ : {{ *(.ARM.*) *(.comment) *(.data*) *(.bss*) *(.text) }}
}}
"""


def build(src: Path, work: Path) -> dict[str, bytes]:
    work.mkdir(parents=True, exist_ok=True)
    (work / "link.ld").write_text(LINK)
    flags = ["--target=armv7a-none-eabi", "-mthumb", "-mcpu=cortex-a7", "-mfloat-abi=soft", "-mfpu=none", "-Os",
             "-ffreestanding", "-fno-builtin", "-nostdlib", "-fno-pic", "-fno-stack-protector",
             "-mno-unaligned-access", "-fno-jump-tables", "-Wall", "-Werror"]
    subprocess.run(["clang", *flags, "-c", str(src), "-o", str(work / "ss.o")], check=True)
    subprocess.run(["ld.lld", "-T", str(work / "link.ld"), "--no-undefined", "-e", "0",
                    "-o", str(work / "ss.elf"), str(work / "ss.o")], check=True)
    dis = subprocess.run(["llvm-objdump", "-d", str(work / "ss.elf")], check=True, capture_output=True, text=True).stdout
    for bad in ("vld", "vst", "vmov", "vadd", "vmul", "vpush", "vpop", "sdiv", "udiv", "__aeabi"):
        if f"\t{bad}" in dis or f" {bad}" in dis:
            raise ValueError(f"forbidden instruction/call in Smooth Skin code: {bad}")
    out = {}
    for name in ("horiz", "vhelp", "vert"):
        subprocess.run(["llvm-objcopy", "-O", "binary", "-j", f".{name}", str(work / "ss.elf"), str(work / f"{name}.bin")], check=True)
        out[name] = (work / f"{name}.bin").read_bytes()
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_ARM).asm(BILAT_SRC, BILAT)
    out["bilat"] = bytes(enc)
    return out


def install(image: bytearray, blobs: dict[str, bytes]) -> dict:
    word = lambda a: struct.unpack_from("<I", image, a)[0]
    if word(CALL_HORIZ) != _bl(CALL_HORIZ, HORIZ) or word(CALL_VERT) != _bl(CALL_VERT, VERT):
        raise ValueError("ss_compress_hook is not the v2.02 one")
    if any(image[VHELP:VHELP + VHELP_SIZE]):
        raise ValueError("vert_word gap is not free")
    if word(BILAT) != 0xE3520000:                      # cmp r2, #0
        raise ValueError("bilateral helper not at the v2.02 address")
    for name, at, size in (("horiz", HORIZ, HORIZ_SIZE), ("vert", VERT, VERT_SIZE), ("vhelp", VHELP, VHELP_SIZE),
                           ("bilat", BILAT, BILAT_END - BILAT)):
        blob = blobs[name]
        if len(blob) > size:
            raise ValueError(f"{name}: {len(blob)} B > {size} B")
        image[at:at + size] = bytes(size)
        image[at:at + len(blob)] = blob
    struct.pack_into("<I", image, CALL_HORIZ, _blx_thumb(CALL_HORIZ, HORIZ))
    struct.pack_into("<I", image, CALL_VERT, _blx_thumb(CALL_VERT, VERT))
    return {"written": [(HORIZ, HORIZ + HORIZ_SIZE), (VERT, VERT + VERT_SIZE), (VHELP, VHELP + VHELP_SIZE),
                        (BILAT, BILAT_END)],
            "patched": [CALL_HORIZ, CALL_VERT],
            "sizes": {k: len(v) for k, v in blobs.items()}}
