"""v2.04: LOAD RECIPE with recipes read from the SD card at power-on.

Firmware side (ffboot.bin): same LOAD RECIPE row/list/property as v2.03, but recipes live in fixed
slots (CAP names + CAP 16-byte records) that ffinit.bin may overwrite at boot. The built-in 54
recipes are the default slot contents.

Loader side (ffinit.bin): recipe_loader.c, compiled with clang, placed in the unused loader area
0xFFF11E60..0xFFF13000 and called instead of the final `bl 0xFFF13028` (jump into firmware) at
0xFFF142EC, i.e. after ffboot.bin was read and its checksum verified.

Record (16 bytes, all SET row indices, 0xFF = skip):
  0 film prop selector (0 FILM_SIM 0x2EF, 1 ACROS 0x2F0, 2 MONO 0x2F1)   1 film row
  2 DR  3 WB  4 Kelvin  5 shift R  6 shift B  7 highlight  8 shadow  9 color  10 sharpness
  11 NR  12 grain  13 Color Chrome  14 FX Blue  15 Smooth Skin
"""

from __future__ import annotations

import json
import struct
import subprocess
from pathlib import Path

import xt30_load_recipe as L
from xt30_load_recipe import (
    END, assemble, branch, branch_target, mov16, mov32, replace, row_for, word,
)

CAP = 64
NAME_CHARS = 31
NAME_STRIDE = 64
STATUS_CHARS = 31
TITLE_ID, NONE_ID, FIRST_NAME_ID = L.TITLE_ID, L.NONE_ID, L.FIRST_NAME_ID
LAST_ID = FIRST_NAME_ID + CAP - 1
COUNT_ADDR = 0x014D1109

RECORD_PROPS = (None, None, L.P_DR, L.P_WB, L.P_KELVIN, L.P_SHIFT_R, L.P_SHIFT_B, L.P_HIGHLIGHT,
                L.P_SHADOW, L.P_COLOR, L.P_SHARP, L.P_NR, L.P_GRAIN, L.P_CHROME, L.P_FX_BLUE, L.P_SKIN)
FILM_PROPS = (L.P_FILM, L.P_ACROS, L.P_MONO)

# loader integration
PROGRAM = 0xFFF10000
LOADER_BASE, LOADER_LIMIT = 0xFFF11E60, 0xFFF13000
BOOT_CALL = 0xFFF142EC          # bl 0xFFF13028 (jump into firmware)
BOOT_TARGET = 0xFFF13028
ROM_TABLE = 0xFFF14780

FILM_NAMES = [
    ("provia", 1), ("velvia", 2), ("astia", 3), ("pro neg. hi", 4), ("pro neg. std", 5),
    ("monochrome", 6), ("monochrome yellow", 7), ("monochrome red", 8), ("monochrome green", 9),
    ("sepia", 10), ("classic chrome", 11), ("acros", 12), ("acros yellow", 13), ("acros red", 14),
    ("acros green", 15), ("eterna", 16), ("classic negative", 17), ("eterna bleach bypass", 18),
    ("nostalgic neg.", 19), ("reala ace", 20),
]
WB_NAMES = ["auto", "auto_white", "auto_ambience", "daylight", "shade", "fluorescent_1",
            "fluorescent_2", "fluorescent_3", "incandescent", "underwater", "kelvin"]
DR_NAMES = ["dr_auto", "dr100", "dr200", "dr400"]
LEVELS = ["off", "weak", "strong"]


# ---- row tables (from the image's conversion tables) -----------------------------------------------
def tables(image: bytes) -> dict:
    t = {}
    t["film_sel"], t["film_row"] = [], []
    for _, code in FILM_NAMES:
        t["film_row"].append(row_for(image, L.P_FILM, code))
        t["film_sel"].append(1 if 12 <= code <= 15 else 2 if 6 <= code <= 9 else 0)
    t["wb_rows"] = [row_for(image, L.P_WB, L.WB_CODES[n]) for n in WB_NAMES]
    t["dr_rows"] = [row_for(image, L.P_DR, L.DR_CODES[n]) for n in DR_NAMES]
    t["kelvin_values"] = sorted(r[3] for r in L.conversion_rows(image, L.P_KELVIN) if r[0] != L.INVALID)
    t["kelvin_rows"] = [row_for(image, L.P_KELVIN, k) for k in t["kelvin_values"]]
    t["shift_r_rows"] = [row_for(image, L.P_SHIFT_R, v) for v in range(-9, 10)]
    t["shift_b_rows"] = [row_for(image, L.P_SHIFT_B, v) for v in range(-9, 10)]
    t["hl_rows"] = [row_for(image, L.P_HIGHLIGHT, v * 5) for v in range(-4, 9)]
    t["sh_rows"] = [row_for(image, L.P_SHADOW, v * 5) for v in range(-4, 9)]
    t["color_rows"] = [row_for(image, L.P_COLOR, v * 10) for v in range(-4, 5)]
    t["sharp_rows"] = [row_for(image, L.P_SHARP, v * 10) for v in range(-4, 5)]
    t["nr_rows"] = [row_for(image, L.P_NR, L.NR_CODES[v]) for v in range(-4, 5)]
    t["grain_rows"] = [row_for(image, L.P_GRAIN, L.LEVEL_CHROME[n]) for n in LEVELS]
    t["cce_rows"] = [row_for(image, L.P_CHROME, L.LEVEL_CHROME[n]) for n in LEVELS]
    if len(t["kelvin_values"]) != 31:
        raise ValueError("Unexpected Kelvin table")
    return t


# ---- Python twin of the C parser (for built-ins and cross-checks) ---------------------------------
def clean_name(name: str) -> str:
    out = "".join(c for c in name if 0x20 <= ord(c) < 0x7F and c != "\\")[:47]
    if len(out) >= 16 and out[-16:].lower() == " (fuji x weekly)":
        out = out[:-16]
    return out[:NAME_CHARS]


def record_from(data_raw: dict, t: dict) -> tuple[str, bytes] | None:
    data = dict(data_raw)
    data.update(data_raw.get("overrides", {}).get("xprocessor4", {}))
    names = [n for n, _ in FILM_NAMES]
    film = str(data.get("film_simulation", "")).lower()
    if film not in names:
        return None
    fi = names.index(film)
    name = clean_name(str(data_raw.get("name", "")))
    if not name:
        return None
    clamp = lambda v, lo, hi: max(lo, min(hi, v))
    trunc = lambda v: int(v)                                     # C: toward zero on halves
    half = lambda v: clamp(int(float(v) * 2) if float(v) >= 0 else -int(-float(v) * 2), -4, 8)
    dr = DR_NAMES.index(data["dynamic_range"]) if data.get("dynamic_range") in DR_NAMES else 1
    wb = WB_NAMES.index(data["white_balance"]) if data.get("white_balance") in WB_NAMES else 0
    lvl = lambda k: LEVELS.index(data[k]) if data.get(k) in LEVELS else 0
    grain = lvl("grain_roughness")
    if grain and data.get("grain_size") == "large":
        grain = 2
    skin = lvl("smooth_skin")
    if not skin and "smooth skin weak" in str(data.get("description", "")).lower():
        skin = 1
    kelvin = 0xFF
    if WB_NAMES[wb] == "kelvin":
        k = int(data.get("wb_kelvin", 0)) or 5500
        best = min(range(31), key=lambda i: (abs(k - t["kelvin_values"][i]), i))
        kelvin = t["kelvin_rows"][best]
    rec = bytes([
        t["film_sel"][fi], t["film_row"][fi], t["dr_rows"][dr], t["wb_rows"][wb], kelvin,
        t["shift_r_rows"][clamp(trunc(data.get("white_balance_red", 0)), -9, 9) + 9],
        t["shift_b_rows"][clamp(trunc(data.get("white_balance_blue", 0)), -9, 9) + 9],
        t["hl_rows"][half(data.get("highlight", 0)) + 4], t["sh_rows"][half(data.get("shadow", 0)) + 4],
        t["color_rows"][clamp(trunc(data.get("color", 0)), -4, 4) + 4],
        t["sharp_rows"][clamp(trunc(data.get("sharpness", 0)), -4, 4) + 4],
        t["nr_rows"][clamp(trunc(data.get("high_iso_nr", 0)), -4, 4) + 4],
        t["grain_rows"][grain], t["cce_rows"][lvl("color_chrome_effect")], lvl("color_chrome_fx_blue"), skin,
    ])
    return name, rec


def record_ops(rec: bytes) -> list[tuple[int, int]]:
    ops = [(FILM_PROPS[rec[0]], rec[1])]
    for i in range(2, 16):
        if rec[i] != 0xFF:
            ops.append((RECORD_PROPS[i], rec[i]))
    return ops


def builtin_recipes(folder: Path, image: bytes) -> list[dict]:
    t = tables(image)
    out = []
    for path in sorted(p for p in folder.iterdir() if p.suffix.upper() == ".JSN" and not p.name.startswith(".")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        res = record_from(raw, t)
        if res is None:
            raise ValueError(f"{path.name}: not loadable")
        out.append({"file": path.name, "name": res[0], "record": res[1], "ops": record_ops(res[1]),
                    "raw": raw})
    out.sort(key=lambda r: r["name"].lower())
    if len(out) > CAP:
        raise ValueError("too many built-in recipes")
    return out


# ---- C header generation and loader build -----------------------------------------------------
def c_header(layout: dict, t: dict, builtin_count: int) -> str:
    arr = lambda name, ctype, vals: f"static const {ctype} {name}[] = {{{', '.join(str(v) for v in vals)}}};\n"
    strs = lambda name, vals: f"static const char *const {name}[] = {{{', '.join(json.dumps(v) for v in vals)}}};\n"
    h = [
        "#pragma once\n",
        f"#define CAP {CAP}\n#define NAME_CHARS {NAME_CHARS}\n#define NAME_STRIDE {NAME_STRIDE}\n",
        f"#define STATUS_CHARS {STATUS_CHARS}\n#define BUILTIN_COUNT {builtin_count}\n",
        f"#define NAMES {layout['names']:#x}u\n#define RECORDS {layout['records']:#x}u\n",
        f"#define VALS {layout['vals']:#x}u\n#define NONE_TEXT {layout['none_text']:#x}u\n",
        f"#define COUNT_ADDR {COUNT_ADDR:#x}u\n#define END_MARK {END:#x}u\n",
        f"#define FILM_COUNT {len(FILM_NAMES)}\n#define WB_COUNT {len(WB_NAMES)}\n",
        f"#define WB_AUTO 0\n#define WB_KELVIN {WB_NAMES.index('kelvin')}\n#define DR_DEFAULT 1\n",
        strs("film_names", [n for n, _ in FILM_NAMES]), strs("wb_names", WB_NAMES),
        strs("dr_names", DR_NAMES), strs("level_names", LEVELS),
        arr("film_sel", "unsigned char", t["film_sel"]), arr("film_row", "unsigned char", t["film_row"]),
        arr("wb_rows", "unsigned char", t["wb_rows"]), arr("dr_rows", "unsigned char", t["dr_rows"]),
        arr("kelvin_values", "unsigned short", t["kelvin_values"]), arr("kelvin_rows", "unsigned char", t["kelvin_rows"]),
    ]
    emitted: dict[tuple, str] = {}
    for k in ("shift_r_rows", "shift_b_rows", "hl_rows", "sh_rows", "color_rows", "sharp_rows",
              "nr_rows", "grain_rows", "cce_rows"):
        key = tuple(t[k])
        if key in emitted:
            h.append(f"#define {k} {emitted[key]}\n")
        else:
            emitted[key] = k
            h.append(arr(k, "unsigned char", t[k]))
    return "".join(h)


def build_loader(src_dir: Path, work: Path, layout: dict, t: dict, builtin_count: int) -> bytes:
    work.mkdir(parents=True, exist_ok=True)
    (work / "recipe_tables.h").write_text(c_header(layout, t, builtin_count))
    (work / "entry.s").write_text(f"""
        .syntax unified
        .arm
        .section .text.entry,"ax"
        .global _start
    _start:
        ldr r0, ={ROM_TABLE:#x}
        bl recipe_loader
        ldr pc, =boot
        .ltorg
        .set boot, {BOOT_TARGET:#x}
    """)
    (work / "link.ld").write_text(f"""
        SECTIONS {{
            . = {LOADER_BASE:#x};
            .text : {{ KEEP(*(.text.entry)) *(.text*) *(.rodata*) }}
            /DISCARD/ : {{ *(.data*) *(.bss*) *(.ARM.*) *(.comment) }}
        }}
    """)
    flags = ["--target=armv7a-none-eabi", "-mthumb", "-mcpu=cortex-a7", "-mfloat-abi=soft", "-mfpu=none",
             "-Oz", "-ffreestanding", "-fno-builtin", "-nostdlib", "-fno-pic", "-fno-stack-protector",
             "-mno-unaligned-access", "-fno-jump-tables", "-ffunction-sections", "-fdata-sections", "-Wall", "-Werror",
             f"-I{work}"]
    subprocess.run(["clang", *flags, "-c", str(src_dir / "recipe_loader.c"), "-o", str(work / "loader.o")], check=True)
    subprocess.run(["clang", "--target=armv7a-none-eabi", "-c", str(work / "entry.s"), "-o", str(work / "entry.o")], check=True)
    subprocess.run(["ld.lld", "-T", str(work / "link.ld"), "--no-undefined", "--gc-sections", "--icf=all", "-o", str(work / "loader.elf"),
                    str(work / "entry.o"), str(work / "loader.o")], check=True)
    sections = subprocess.run(["llvm-objdump", "-h", str(work / "loader.elf")], check=True, capture_output=True, text=True).stdout
    for bad in (".data", ".bss", ".got"):
        for line in sections.splitlines():
            parts = line.split()
            if len(parts) > 2 and parts[1].startswith(bad) and int(parts[2], 16):
                raise ValueError(f"loader has non-empty {parts[1]}")
    subprocess.run(["llvm-objcopy", "-O", "binary", "-j", ".text", str(work / "loader.elf"), str(work / "loader.bin")], check=True)
    blob = (work / "loader.bin").read_bytes()
    if LOADER_BASE + len(blob) > LOADER_LIMIT:
        raise ValueError(f"loader too big: {len(blob)} B")
    return blob


def patch_init(init: bytes, blob: bytes) -> bytearray:
    out = bytearray(init)
    start, end = LOADER_BASE - PROGRAM, LOADER_BASE - PROGRAM + len(blob)
    if any(out[start:LOADER_LIMIT - PROGRAM]):
        raise ValueError("loader area is not empty")
    out[start:end] = blob
    at = BOOT_CALL - PROGRAM
    replace(out, at, branch(BOOT_CALL, BOOT_TARGET, link=True), branch(BOOT_CALL, LOADER_BASE, link=True))
    return out


# ---- firmware installer ----------------------------------------------------------------------------
def install(image: bytearray, recipes: list[dict]) -> dict:
    count = len(recipes)
    for start, end in ((L.RO_BASE, L.RO_LIMIT), L.RX_MAIN, L.RX_TEXT, (L.SETTING, L.SETTING + 4)):
        if any(image[start:end]):
            raise ValueError(f"Region {start:#x}..{end:#x} is not empty")
    if word(image, L.IQ_MENU + 20) != L.V202_IQ_VALS or word(image, L.IQ_MENU + 24) != L.V202_IQ_ROWS:
        raise ValueError("I.Q. menu is not the v2.02 table")
    prev = {name: branch_target(image, site) for name, site in (
        ("raw_get", L.RAW_GET), ("raw_set", L.RAW_SET), ("get", L.GET), ("dispatch", L.SET_DISPATCH),
        ("convert", L.CONVERT), ("mode_valid", L.MODE_VALID), ("available", L.AVAILABLE))}
    prev_text = []
    for site, insn in L.TEXT_ACCESSORS:
        op, target = struct.unpack_from("<II", image, site)
        if op != 0xE51FF004:
            raise ValueError(f"Text accessor {site:#x} is not redirected")
        prev_text.append((site, insn, target))

    ro = bytearray()

    def put(blob: bytes, align: int = 4) -> int:
        while len(ro) % align:
            ro.append(0)
        at = L.RO_BASE + len(ro)
        ro.extend(blob)
        if L.RO_BASE + len(ro) > L.RO_LIMIT:
            raise ValueError("RO data overflow")
        return at

    title_text = put((L.TITLE + "\0").encode("utf-16le"))
    none_text = put(("NONE".ljust(0) + "\0").encode("utf-16le").ljust((STATUS_CHARS + 1) * 2, b"\0"))
    names = put(b"".join(
        (recipes[i]["name"] + "\0").encode("utf-16le").ljust(NAME_STRIDE, b"\0") if i < count else bytes(NAME_STRIDE)
        for i in range(CAP)))
    texts = [title_text, none_text] + [names + i * NAME_STRIDE for i in range(CAP)]
    lines = [put(struct.pack("<IhhI", tx, 100, 100, 0)) for tx in texts]
    entries = put(b"".join(struct.pack("<HBBI", 540, 1, 0, lp) for lp in lines))
    records = put(b"".join(recipes[i]["record"] if i < count else b"\xff" * 16 for i in range(CAP)))
    props = put(struct.pack("<16H", *[p or 0 for p in RECORD_PROPS]))
    film_props = put(struct.pack("<4H", *FILM_PROPS, 0))
    vals = [(0, 0)] + [(i + 1, 0) for i in range(count)] + [(END, 0)]
    vals += [(0, 0)] * (CAP + 2 - len(vals))
    vals_at = put(b"".join(struct.pack("<II", *v) for v in vals))
    rows = [struct.pack("<12I", 0, NONE_ID, NONE_ID, *([0] * 9))]
    rows += [struct.pack("<12I", 0, FIRST_NAME_ID + i, FIRST_NAME_ID + i, *([0] * 9)) for i in range(CAP)]
    rows.append(b"\xff" * 48)
    rows_at = put(b"".join(rows))
    skin_child = list(struct.unpack_from("<8I", image, L.IQ_SKIN_CHILD))
    if skin_child[1] != 0x0689 or skin_child[4] != L.IQ_MENU:
        raise ValueError("Unexpected Smooth Skin I.Q. child")
    child = skin_child[:]
    child[1], child[5], child[6] = L.PROP, vals_at, rows_at
    child_at = put(struct.pack("<8I", *child))
    iq_vals = list(struct.iter_unpack("<II", image[L.V202_IQ_VALS:L.V202_IQ_ROWS]))
    skin_index = iq_vals.index((0x19A, L.IQ_SKIN_CHILD))
    iq_rows = [bytes(image[L.V202_IQ_ROWS + 48 * i:L.V202_IQ_ROWS + 48 * (i + 1)]) for i in range(len(iq_vals))]
    new_row = bytearray(iq_rows[skin_index])
    if word(new_row, 4) != 0x106C:
        raise ValueError("Unexpected Smooth Skin I.Q. row")
    struct.pack_into("<I", new_row, 4, TITLE_ID)
    iq_vals.insert(skin_index + 1, (L.IQ_CID, child_at))
    iq_rows.insert(skin_index + 1, bytes(new_row))
    new_iq_vals = put(b"".join(struct.pack("<II", *v) for v in iq_vals))
    new_iq_rows = put(b"".join(iq_rows))

    def block(bounds):
        base, limit = bounds
        buf = bytearray()

        def emit(src: str) -> int:
            at = base + len(buf)
            enc = assemble(src, at)
            if at + len(enc) > limit:
                raise ValueError(f"RX overflow at {at:#x}")
            buf.extend(enc)
            return at
        return buf, emit

    main, emit = block(L.RX_MAIN)
    dispatch = emit(f"""
        movw ip, #{L.PROP:#x}
        cmp r4, ip
        bne {prev['dispatch']:#x}
        cmp r7, #{CAP}
        bhi {L.SET_FINISH:#x}
        push {{r3, r4, r5, r6, r7, r8, r9, r10, r11, lr}}
        subs r5, r7, #1
        bmi lr_done
        {mov32('r8', records)}
        add r8, r8, r5, lsl #4
        ldrb r0, [r8]
        cmp r0, #2
        bhi lr_done
        ldrb r1, [r8, #1]
        cmp r1, #0xff
        beq lr_done
        {mov32('r9', film_props)}
        lsl r0, r0, #1
        ldrh r0, [r9, r0]
        bl {L.SET:#x}
        {mov32('r9', props)}
        mov r10, #2
    lr_loop:
        ldrb r1, [r8, r10]
        cmp r1, #0xff
        beq lr_next
        lsl r0, r10, #1
        ldrh r0, [r9, r0]
        bl {L.SET:#x}
    lr_next:
        add r10, r10, #1
        cmp r10, #16
        blo lr_loop
    lr_done:
        pop {{r3, r4, r5, r6, r7, r8, r9, r10, r11, lr}}
        mov r0, r4
        mov r1, r6
        mov r2, #0
        bl {L.SAVE_PROPERTY:#x}
        b {L.SET_REFRESH:#x}
    """)
    raw_get = emit(f"""
        movw ip, #{L.PROP:#x}
        cmp r0, ip
        bne {prev['raw_get']:#x}
        {mov32('ip', L.SETTING)}
        ldrb r0, [ip]
        cmp r0, #{CAP}
        movhi r0, #0
        bx lr
    """)
    raw_set = emit(f"""
        movw ip, #{L.PROP:#x}
        cmp r0, ip
        bne {prev['raw_set']:#x}
        cmp r1, #{CAP}
        movhi r1, #0
        {mov32('ip', L.SETTING)}
        strb r1, [ip]
        mov r0, #1
        bx lr
    """)
    get = emit(f"""
        movw ip, #{L.PROP:#x}
        cmp r0, ip
        moveq r1, #0
        beq {L.READ_PROPERTY:#x}
        b {prev['get']:#x}
    """)
    convert = emit(f"""
        movw ip, #{L.PROP:#x}
        cmp r0, ip
        bne {prev['convert']:#x}
        {mov32('ip', L.CONVERT_ERROR)}
        cmp r1, #{CAP}
        movls r0, r1
        movls r2, #0
        movhi r0, #0
        movhi r2, #1
        strb r2, [ip]
        bx lr
    """)
    text_buf, emit_text = block(L.RX_TEXT)
    mode_valid = emit_text(f"""
        movw ip, #{L.PROP:#x}
        cmp r1, ip
        moveq r1, #0x32
        b {prev['mode_valid']:#x}
    """)
    available = emit_text(f"""
        movw ip, #{L.PROP:#x}
        cmp r0, ip
        moveq r0, #0x32
        cmp r0, #9
        bne {prev['available']:#x}
        movw ip, #{L.IQ_CID:#x}
        cmp r1, ip
        moveq r1, #0xF3
        b {prev['available']:#x}
    """)
    text_hooks = []
    for site, insn, target in prev_text:
        text_hooks.append((site, target, emit_text(f"""
            movw ip, #{TITLE_ID:#x}
            sub ip, r0, ip
            cmp ip, #{LAST_ID - TITLE_ID}
            bhi {target:#x}
            {mov32('r3', entries)}
            add r3, r3, ip, lsl #3
            {insn}
            bx lr
        """)))

    image[L.RO_BASE:L.RO_BASE + len(ro)] = ro
    image[L.RX_MAIN[0]:L.RX_MAIN[0] + len(main)] = main
    image[L.RX_TEXT[0]:L.RX_TEXT[0] + len(text_buf)] = text_buf
    for name, site, hook in (("raw_get", L.RAW_GET, raw_get), ("raw_set", L.RAW_SET, raw_set), ("get", L.GET, get),
                             ("dispatch", L.SET_DISPATCH, dispatch), ("convert", L.CONVERT, convert),
                             ("mode_valid", L.MODE_VALID, mode_valid), ("available", L.AVAILABLE, available)):
        replace(image, site, branch(site, prev[name]), branch(site, hook))
    for site, target, hook in text_hooks:
        replace(image, site + 4, target, hook)
    replace(image, L.IQ_MENU + 20, L.V202_IQ_VALS, new_iq_vals)
    replace(image, L.IQ_MENU + 24, L.V202_IQ_ROWS, new_iq_rows)
    for site in L.MENU_CACHE_BOUNDS:
        replace(image, site, mov16(3, L.V202_CACHE_BOUND), mov16(3, L.PROP))
    for gate in L.TEXT_GATES:
        replace(image, gate, mov16(12, L.V202_TEXT_LAST), mov16(12, LAST_ID))
    for at in L.TEXT_LIMITS:
        orig = word(image, at)
        cond, reg = orig & 0xF0000000, (orig >> 12) & 0xF
        replace(image, at, (mov16(reg, L.V202_TEXT_LAST) & 0x0FFFFFFF) | cond,
                (mov16(reg, LAST_ID) & 0x0FFFFFFF) | cond)
    return {
        "written": [(L.RO_BASE, L.RO_BASE + len(ro)), (L.RX_MAIN[0], L.RX_MAIN[0] + len(main)),
                    (L.RX_TEXT[0], L.RX_TEXT[0] + len(text_buf))],
        "patched": [L.RAW_GET, L.RAW_SET, L.GET, L.SET_DISPATCH, L.CONVERT, L.MODE_VALID, L.AVAILABLE,
                    L.IQ_MENU + 20, L.IQ_MENU + 24, *L.MENU_CACHE_BOUNDS, *L.TEXT_GATES, *L.TEXT_LIMITS,
                    *(s + 4 for s, _ in L.TEXT_ACCESSORS)],
        "child": child_at, "entries": entries, "names": names, "records": records, "vals": vals_at,
        "none_text": none_text, "last_id": LAST_ID, "count": count, "cap": CAP, "ro_used": len(ro),
        "rx_used": (len(main), len(text_buf)),
    }
