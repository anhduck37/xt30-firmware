"""v2.10: CLARITY (-5..+5) in place of Smooth Skin (applied after the v2.08c installer).

The v2.02 Smooth Skin property 0x0689 already has everything a setting needs: per-slot storage
(C1..C7, live, backup), boot restore, C1..C7 copy, dirty check, I.Q. row (CID 0x19A) and EDIT/SAVE
Cn row (CID 0x11), and a JPEG hook at the compress call 0x01E553EC. v2.10 keeps that plumbing and
changes what it means:
  - title text "SMOOTH SKIN EFFECT" -> "CLARITY" (same UTF-16 slot);
  - value list +5..-5 (stored codes 0, 1..5 = +1..+5, 6..10 = -1..-5; 0 = off, so old slots read 0);
  - the seven "value <= 2" clamps of the v2.02 code become "<= 10"; convert is an identity 0..10
    (v2.08 convert hook); availability follows SHARPNESS instead of COLOR CHROME (works in B&W);
  - the JPEG hook calls clarity_pass (clarity/clarity.c) instead of the two bilateral passes; its
    code goes into the dead bilateral code areas, its tables into the dead reciprocal table.
"""
from __future__ import annotations

import struct
import subprocess
from pathlib import Path

import xt30_load_recipe as L
import xt30_load_recipe_v208 as S

PROP = 0x0689
SETTING = 0x014D1104
TITLE_UTF16 = 0x014AE440                       # "SMOOTH SKIN EFFECT\0" (v2.02 RO data)
IQ_CHILD, EDIT_CHILD = 0x014AE67C, 0x014AEBDC  # skin child descriptors (I.Q., Cn page)
OLD_LISTS = {0x014AE67C: (0x013593CC, 0x013593EC),   # stock OFF/WEAK/STRONG lists the skin children use
             0x014AEBDC: (0x0132C59C, 0x0132C5BC)}
COLOR_VALS, COLOR_ROWS = 0x0137583C, 0x0137588C  # stock COLOR list: rows 0..8 = +4..-4
CODE_AREAS = {                                  # dead v2.02 bilateral code / table areas
    "clarity": (0x014B3910, 0x014B3AC0),        # clarity_pass + udiv
    "crow": (0x014B8F70, 0x014B9174),           # apply_row (SIMD)
    "cgrid": (0x014B47C0, 0x014B4900),
    "cv": (0x014B5D0C, 0x014B5E00),
    "rodata": (0x014AE47C, 0x014AE67C),
}
HOOK_LEVEL_CMP = 0x014B4DC4                     # cmp ip, #2 (setting 1..2 -> run)
HOOK_CALL_1, HOOK_CALL_2 = 0x014B4E80, 0x014B4E94
HORIZ, VERT = 0x014B3910, 0x014B8F70
CLAMPS = (0x014B8808, 0x014B884C, 0x014B88C0, 0x014BBE70, 0x014BBEB8, 0x014BBF0C)
AVAIL_PROP_SITES = (0x014B8900, 0x014B8910)     # moveq r1/r0, #0x32 (map 0x689 -> COLOR CHROME)
AVAIL_CID_SITE = 0x014B8924                     # moveq r1, #0xF3 (I.Q. CID 0x19A -> COLOR CHROME row)
SHARP_PROP, SHARP_CID = 0x030F, 0x29
LIST_VALUES = (5, 4, 3, 2, 1, 0, 6, 7, 8, 9, 10)  # menu order +5 .. -5
NOP = 0xE1A00000


def word(image, at):
    return struct.unpack_from("<I", image, at)[0]


def put_word(image, at, old, new):
    if word(image, at) != old:
        raise ValueError(f"{at:#x}: {word(image, at):#010x} != expected {old:#010x}")
    struct.pack_into("<I", image, at, new)


def build_code(src: Path, work: Path) -> dict:
    work.mkdir(parents=True, exist_ok=True)
    ld = work / "clarity.ld"
    ld.write_text("SECTIONS {\n" + "".join(
        f"  .{n} {lo:#x} : {{ *(.text.{n}) {'*(.text.cdiv)' if n == 'clarity' else ''} "
        f"{'*(.rodata*)' if n == 'rodata' else ''} }}\n" for n, (lo, _) in CODE_AREAS.items())
        + "  /DISCARD/ : { *(.ARM.*) *(.comment) *(.data*) *(.bss*) *(.text) }\n}\n")
    flags = ["--target=armv7a-none-eabi", "-mthumb", "-mcpu=cortex-a7", "-mfloat-abi=soft", "-mfpu=none",
             "-Os", "-ffreestanding", "-fno-builtin", "-nostdlib", "-fno-pic", "-fno-stack-protector",
             "-mno-unaligned-access", "-fno-jump-tables", "-Wall", "-Werror", "-Wconstant-conversion"]
    subprocess.run(["clang", *flags, "-c", str(src), "-o", str(work / "c.o")], check=True)
    subprocess.run(["ld.lld", "-T", str(ld), "--no-undefined", "-e", "0", "-o", str(work / "c.elf"),
                    str(work / "c.o")], check=True)
    dis = subprocess.run(["llvm-objdump", "-d", str(work / "c.elf")], capture_output=True, text=True).stdout
    for bad in ("\tudiv", "\tsdiv", "\tvmov", "\tvld", "\tvst", "\tvpush", "__aeabi", "memset", "memcpy"):
        if bad in dis:
            raise ValueError(f"clarity code uses {bad.strip()}")
    out = {}
    for n, (lo, hi) in CODE_AREAS.items():
        subprocess.run(["llvm-objcopy", "-O", "binary", "-j", f".{n}", str(work / "c.elf"), str(work / f"{n}.bin")],
                       check=True)
        blob = (work / f"{n}.bin").read_bytes()
        if not blob or lo + len(blob) > hi:
            raise ValueError(f".{n}: {len(blob)} B does not fit {hi - lo} B")
        out[n] = blob
    nm = subprocess.run(["llvm-nm", str(work / "c.elf")], capture_output=True, text=True).stdout
    sym = {l.split()[-1]: int(l.split()[0], 16) for l in nm.splitlines()}
    out["entry"] = sym["clarity_pass"] | 1
    return out


def blx_thumb(at: int, target: int) -> int:
    target &= ~1
    off = target - (at + 8)
    return 0xFA000000 | (((off >> 1) & 1) << 24) | ((off >> 2) & 0xFFFFFF)


def movw(cond: int, reg: int, imm: int) -> int:
    return (cond << 28) | 0x03000000 | ((imm & 0xF000) << 4) | (reg << 12) | (imm & 0xFFF)


def install(image: bytearray, info: dict, code: dict, plus5_id: int, minus5_id: int,
            list_area: tuple | None = None) -> dict:
    written, patched = [], []
    # 1. title text
    old = "SMOOTH SKIN EFFECT\0".encode("utf-16le")
    if bytes(image[TITLE_UTF16:TITLE_UTF16 + len(old)]) != old:
        raise ValueError("Smooth Skin title text not found")
    image[TITLE_UTF16:TITLE_UTF16 + len(old)] = "CLARITY\0".encode("utf-16le").ljust(len(old), b"\0")
    written.append((TITLE_UTF16, TITLE_UTF16 + len(old)))
    # 2. clamps 2 -> 10 (cmp rN, #2)
    for at in (*CLAMPS, HOOK_LEVEL_CMP):
        w = word(image, at)
        if (w & 0x0FF0FFFF) != 0x03500002:
            raise ValueError(f"{at:#x} is not cmp rN, #2 ({w:#010x})")
        put_word(image, at, w, (w & ~0xFFF) | 10)
        patched.append(at)
    # 3. availability like SHARPNESS
    for at in AVAIL_PROP_SITES:
        w = word(image, at)
        if (w & 0xFFFF0FFF) != 0x03A00032:
            raise ValueError(f"{at:#x} is not moveq rN, #0x32")
        put_word(image, at, w, movw(0, (w >> 12) & 0xF, SHARP_PROP))
        patched.append(at)
    put_word(image, AVAIL_CID_SITE, 0x03A010F3, 0x03A01000 | SHARP_CID)
    patched.append(AVAIL_CID_SITE)
    # 4. value list +5..-5 (rows copied from the stock COLOR list; +-5 get new labels)
    color_rows = [bytes(image[COLOR_ROWS + 48 * i:COLOR_ROWS + 48 * (i + 1)]) for i in range(9)]
    for i in range(9):
        if struct.unpack_from("<II", image, COLOR_VALS + 8 * i) != (i, 0):
            raise ValueError("Unexpected COLOR list")
    rows = []
    for v in LIST_VALUES:
        if v == 5 or v == 10:
            r = bytearray(color_rows[0 if v == 5 else 8])
            struct.pack_into("<II", r, 4, plus5_id if v == 5 else minus5_id, plus5_id if v == 5 else minus5_id)
            rows.append(bytes(r))
        else:
            n = v if v <= 4 else 5 - v                    # code -> value -4..+4 (6..9 -> -1..-4)
            rows.append(color_rows[4 - n])                # COLOR row = 4 - value
    vals = b"".join(struct.pack("<II", v, 0) for v in LIST_VALUES) + struct.pack("<II", L.END, 0)
    rows_blob = b"".join(rows) + b"\xff" * 48
    base, limit = list_area or ((L.RO_BASE + info["ro_used"] + 3) & ~3, L.RO_LIMIT)
    if base + len(vals) + len(rows_blob) > limit:
        raise ValueError("CLARITY list area full")
    if list_area and any(image[base:limit]) and bytes(image[base:base + 8]) != struct.pack("<II", 0, 0):
        pass
    image[base:base + len(vals)] = vals
    image[base + len(vals):base + len(vals) + len(rows_blob)] = rows_blob
    written.append((base, base + len(vals) + len(rows_blob)))
    for child in (IQ_CHILD, EDIT_CHILD):
        if word(image, child + 4) != PROP:
            raise ValueError(f"{child:#x} is not the Smooth Skin child")
        put_word(image, child + 20, OLD_LISTS[child][0], base)
        put_word(image, child + 24, OLD_LISTS[child][1], base + len(vals))
        patched += [child + 20, child + 24]
    # 5. code + JPEG hook
    for n, (lo, hi) in CODE_AREAS.items():
        image[lo:hi] = code[n].ljust(hi - lo, b"\0")
        written.append((lo, hi))
    put_word(image, HOOK_CALL_1, L.branch(HOOK_CALL_1, HORIZ, link=True), blx_thumb(HOOK_CALL_1, code["entry"]))
    put_word(image, HOOK_CALL_2, L.branch(HOOK_CALL_2, VERT, link=True), NOP)
    patched += [HOOK_CALL_1, HOOK_CALL_2]
    info["written"] += written
    info["patched"] += patched
    return {"list_vals": base, "list_rows": base + len(vals), "ro_end": base + len(vals) + len(rows_blob)}
