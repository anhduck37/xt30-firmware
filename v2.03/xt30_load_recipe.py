"""v2.03: LOAD RECIPE for X-T30 FW 2.01 (on top of v2.02).

Adds a LOAD RECIPE row to I.Q. (below SMOOTH SKIN EFFECT). It opens a list: NONE + up to 54 film
recipes. Choosing a recipe applies it to the CURRENT settings by calling the stock UI setter
SET (0x01CD917C) once per setting, exactly as if the user picked each value in its own menu.
C1-C7 are not touched; the user saves with EDIT/SAVE CUSTOM SETTING as usual.

New resources (continuing docs/DEV_CONTEXT.md section 4):
  property 0x068A        LOAD RECIPE (value 0 = NONE, 1..N = recipe), stored in RW byte 0x014D1108
  text IDs 0x106D        "LOAD RECIPE"
           0x106E        "NONE"
           0x106F..      recipe names
  I.Q. CID 0x19B
  RO data  0x014AF030..  text, menus, recipe op lists
  RX code  0x014B5EA0 (352 B) hooks, 0x014B4000 (256 B) text hooks

Every setting value is a ROW INDEX of the stock conversion table (0x01486530): SET(prop, row) does
convert(prop, row, index -> col0/col1/col2). Rows are looked up from the engine value column (col3)
inside the image, so nothing is hard-coded except the engine codes, which are Fujifilm's own codes
(film 1=PROVIA ... 20=REALA ACE, WB 2=AUTO, 4=DAYLIGHT, 0x8006=SHADE ..., NR 0x2000 = 0).
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM

END = 0x7FFFFFFE
INVALID = 0x7FFFFFFE
_KS = Ks(KS_ARCH_ARM, KS_MODE_ARM)

# ---- verified addresses (X-T30 FW 2.01 + v2.02 hook chain) --------------------------------------
CONVERSION = 0x01486530
SET = 0x01CD917C
SET_DISPATCH = 0x01CD9208
SET_REFRESH = 0x01CDB850
SET_FINISH = 0x01CDAC80
SAVE_PROPERTY = 0x00F21098
READ_PROPERTY = 0x00F210B8
RAW_GET = 0x00FE4300
RAW_SET = 0x00FA55EC
GET = 0x01CE34A4
CONVERT = 0x00FF41A8
CONVERT_ERROR = 0x01501470
MODE_VALID = 0x00FF4420
AVAILABLE = 0x01CEAC58
IQ_MENU = 0x0135E8BC
IQ_SKIN_CHILD = 0x014AE67C
MENU_CACHE_BOUNDS = (0x00F219AC, 0x00F21A14, 0x00F21A7C)
TEXT_ACCESSORS = (
    (0x036E45D4, "mov r0, r3"),
    (0x036E4354, "ldrsb r0, [r3, #2]"),
    (0x036E4568, "ldrsh r0, [r3]"),
)
TEXT_GATES = (0x014B2928, 0x014B295C)
TEXT_LIMITS = (
    0x033EA1BC, 0x033EA214, 0x033EA50C, 0x033EAD08, 0x033EBD98, 0x033EC2E0,
    0x033EC538, 0x033ECA3C, 0x033ECDC8, 0x0340B3E4, 0x0340B704, 0x036DEC38,
    0x036DEEF0, 0x036DF92C, 0x036DF9A4, 0x036DFE00, 0x036E0A24, 0x036E43F4,
    0x036E4508, 0x036E491C, 0x036E4A4C,
)
V202_IQ_VALS = 0x014AE69C
V202_IQ_ROWS = 0x014AE75C
V202_TEXT_LAST = 0x106C
V202_CACHE_BOUND = 0x0689

# ---- new resources ---------------------------------------------------------------------------------
PROP = 0x068A
TITLE_ID = 0x106D
NONE_ID = 0x106E
FIRST_NAME_ID = 0x106F
IQ_CID = 0x19B
SETTING = 0x014D1108
RO_BASE, RO_LIMIT = 0x014AF030, 0x014B2000
RX_MAIN = (0x014B5EA0, 0x014B6000)
RX_TEXT = (0x014B4000, 0x014B4100)
MAX_RECIPES = 54
TITLE = "LOAD RECIPE"
NONE = "NONE"

# ---- property IDs (fujimod catalog ui-setting-names, xt30-201) ------------------------------------
P_WB, P_KELVIN, P_NR = 0x284, 0x286, 0x288
P_FILM, P_ACROS, P_MONO = 0x2EF, 0x2F0, 0x2F1
P_DR, P_COLOR, P_SHARP = 0x300, 0x30D, 0x30F
P_HIGHLIGHT, P_SHADOW = 0x311, 0x313
P_SHIFT_R, P_SHIFT_B = 0x317, 0x331
P_GRAIN, P_CHROME = 0x31, 0x32
P_FX_BLUE, P_SKIN = 0x684, 0x689

FILM_CODES = {
    "provia": 1, "standard": 1, "velvia": 2, "vivid": 2, "astia": 3, "soft": 3,
    "pro neg. hi": 4, "pro neg hi": 4, "pro neg. std": 5, "pro neg std": 5,
    "monochrome": 6, "monochrome yellow": 7, "monochrome red": 8, "monochrome green": 9,
    "sepia": 10, "classic chrome": 11, "acros": 12, "acros yellow": 13, "acros red": 14,
    "acros green": 15, "eterna": 16, "classic negative": 17, "classic neg.": 17,
    "classic neg": 17, "eterna bleach bypass": 18, "nostalgic neg.": 19, "nostalgic neg": 19,
    "reala ace": 20,
}
WB_CODES = {
    "auto": 2, "daylight": 4, "incandescent": 6, "underwater": 8, "fluorescent_1": 0x8001,
    "fluorescent_2": 0x8002, "fluorescent_3": 0x8003, "shade": 0x8006, "kelvin": 0x8007,
    "auto_white": 0x8020, "auto_ambience": 0x8021,
}
DR_CODES = {"dr_auto": 0xFFFF, "dr100": 100, "dr200": 200, "dr400": 400}
NR_CODES = {4: 0x5000, 3: 0x6000, 2: 0x0000, 1: 0x1000, 0: 0x2000,
            -1: 0x3000, -2: 0x4000, -3: 0x7000, -4: 0x8000}
LEVEL_CHROME = {"off": 1, "weak": 2, "strong": 3}   # engine codes in col3 (0x31 and 0x32)
LEVEL_ROW = {"off": 0, "weak": 1, "strong": 2}      # FX Blue / Smooth Skin rows (via 0x32 table)


def assemble(source: str, address: int) -> bytes:
    encoding, _ = _KS.asm(source, address)
    if not encoding:
        raise ValueError(f"Keystone failed at {address:#x}")
    return bytes(encoding)


def mov16(reg: int, imm: int) -> int:
    return 0xE3000000 | ((imm & 0xF000) << 4) | (reg << 12) | (imm & 0x0FFF)


def mov32(reg: str, value: int) -> str:
    return f"movw {reg}, #{value & 0xFFFF:#x}; movt {reg}, #{value >> 16:#x}"


def word(image: bytes, at: int) -> int:
    return struct.unpack_from("<I", image, at)[0]


def replace(image: bytearray, at: int, old: int, new: int) -> None:
    actual = word(image, at)
    if actual != old:
        raise ValueError(f"At {at:#x}: expected {old:#010x}, got {actual:#010x}")
    struct.pack_into("<I", image, at, new)


def branch(at: int, target: int, link: bool = False) -> int:
    delta = target - at - 8
    if delta % 4 or not -(1 << 25) <= delta < (1 << 25):
        raise ValueError(f"Cannot branch {at:#x} -> {target:#x}")
    return (0xEB000000 if link else 0xEA000000) | ((delta // 4) & 0xFFFFFF)


def branch_target(image: bytes, at: int) -> int:
    w = word(image, at)
    if (w & 0x0F000000) != 0x0A000000:
        raise ValueError(f"No branch at {at:#x}: {w:#010x}")
    disp = ((w & 0xFFFFFF) ^ 0x800000) - 0x800000
    return at + 8 + disp * 4


# ---- conversion table lookups ----------------------------------------------------------------------
def conversion_rows(image: bytes, prop: int) -> list[tuple[int, int, int, int]]:
    table = word(image, CONVERSION + prop * 4)
    rows = []
    for i in range(128):
        row = struct.unpack_from("<4i", image, table + 16 * i)
        if row[0] == 0xFFFF and row[1] == 0xFFFF and row[2] == 0xFFFF:
            break
        rows.append(row)
    else:
        raise ValueError(f"Unterminated conversion table for {prop:#x}")
    return rows


def row_for(image: bytes, prop: int, engine: int, column: int = 3) -> int:
    hits = [i for i, r in enumerate(conversion_rows(image, prop)) if r[column] == engine and r[0] != INVALID]
    if len(hits) != 1:
        raise ValueError(f"Prop {prop:#x}: engine value {engine} matches rows {hits}")
    return hits[0]


# ---- recipe conversion -----------------------------------------------------------------------------
def recipe_ops(image: bytes, data: dict) -> tuple[list[tuple[int, int]], list[str]]:
    """Return [(prop, row)] in apply order, plus notes on what could not be kept."""
    notes: list[str] = []
    ops: list[tuple[int, int]] = []

    film = FILM_CODES[str(data["film_simulation"]).strip().lower()]
    film_row = row_for(image, P_FILM, film)
    if 12 <= film <= 15:
        ops.append((P_ACROS, film_row))
    elif 6 <= film <= 9:
        ops.append((P_MONO, film_row))
    else:
        ops.append((P_FILM, film_row))

    ops.append((P_DR, row_for(image, P_DR, DR_CODES[data.get("dynamic_range", "dr100")])))

    wb = data.get("white_balance", "auto")
    ops.append((P_WB, row_for(image, P_WB, WB_CODES[wb])))
    if wb == "kelvin":
        ops.append((P_KELVIN, row_for(image, P_KELVIN, int(data["wb_kelvin"]))))
    ops.append((P_SHIFT_R, row_for(image, P_SHIFT_R, int(data.get("white_balance_red", 0)))))
    ops.append((P_SHIFT_B, row_for(image, P_SHIFT_B, int(data.get("white_balance_blue", 0)))))

    for prop, key in ((P_HIGHLIGHT, "highlight"), (P_SHADOW, "shadow")):
        value = float(data.get(key, 0))
        ops.append((prop, row_for(image, prop, int(round(value * 10)))))
    ops.append((P_COLOR, row_for(image, P_COLOR, int(data.get("color", 0)) * 10)))
    ops.append((P_SHARP, row_for(image, P_SHARP, int(data.get("sharpness", 0)) * 10)))
    ops.append((P_NR, row_for(image, P_NR, NR_CODES[int(data.get("high_iso_nr", 0))])))

    grain = data.get("grain_roughness", "off")
    if grain != "off" and data.get("grain_size") == "large":
        if grain != "strong":
            notes.append("Grain WEAK+LARGE -> STRONG")
        grain = "strong"                      # X-T30 has no grain size: LARGE becomes STRONG
    ops.append((P_GRAIN, row_for(image, P_GRAIN, LEVEL_CHROME[grain])))
    ops.append((P_CHROME, row_for(image, P_CHROME, LEVEL_CHROME[data.get("color_chrome_effect", "off")])))
    ops.append((P_FX_BLUE, LEVEL_ROW[data.get("color_chrome_fx_blue", "off")]))
    skin = data.get("smooth_skin", "off")
    if skin == "off" and "smooth skin weak" in str(data.get("description", "")).lower():
        skin = "weak"
        notes.append("Smooth Skin WEAK added")
    ops.append((P_SKIN, LEVEL_ROW[skin]))

    if data.get("clarity", 0):
        notes.append(f"Clarity {data['clarity']:+d} dropped")
    if data.get("grain_size") == "large" and data.get("grain_roughness", "off") != "off":
        notes.append("Grain size LARGE -> grain STRONG")
    return ops, notes


def display_name(name: str) -> str:
    text = name.replace(" (Fuji X Weekly)", "").strip()
    text = text.encode("ascii", "ignore").decode()
    return text[:26]


def load_recipes(folder: Path, image: bytes) -> list[dict]:
    recipes = []
    for path in sorted(p for p in folder.iterdir() if p.suffix.upper() == ".JSN" and not p.name.startswith(".")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        data = dict(raw)
        data.update(raw.get("overrides", {}).get("xprocessor4", {}))
        ops, notes = recipe_ops(image, data)
        recipes.append({"file": path.name, "name": display_name(raw["name"]), "ops": ops, "notes": notes,
                        "author": raw.get("author", ""), "source": raw.get("source_url", "")})
    recipes.sort(key=lambda r: r["name"].lower())
    names = [r["name"] for r in recipes]
    if len(set(names)) != len(names):
        raise ValueError("Duplicate recipe names")
    if not 1 <= len(recipes) <= MAX_RECIPES:
        raise ValueError(f"Need 1..{MAX_RECIPES} recipes, got {len(recipes)}")
    return recipes


# ---- installer -------------------------------------------------------------------------------------
def install_load_recipe(image: bytearray, recipes: list[dict]) -> dict:
    count = len(recipes)
    last_id = FIRST_NAME_ID + count - 1

    for start, end in ((RO_BASE, RO_LIMIT), RX_MAIN, RX_TEXT, (SETTING, SETTING + 4)):
        if any(image[start:end]):
            raise ValueError(f"Region {start:#x}..{end:#x} is not empty")
    for site in MENU_CACHE_BOUNDS:
        replace(image, site, mov16(3, V202_CACHE_BOUND), mov16(3, V202_CACHE_BOUND))
    for gate in TEXT_GATES:
        replace(image, gate, mov16(12, V202_TEXT_LAST), mov16(12, V202_TEXT_LAST))
    if word(image, IQ_MENU + 20) != V202_IQ_VALS or word(image, IQ_MENU + 24) != V202_IQ_ROWS:
        raise ValueError("I.Q. menu is not the v2.02 table")

    prev = {name: branch_target(image, site) for name, site in (
        ("raw_get", RAW_GET), ("raw_set", RAW_SET), ("get", GET), ("dispatch", SET_DISPATCH),
        ("convert", CONVERT), ("mode_valid", MODE_VALID), ("available", AVAILABLE))}
    prev_text = []
    for site, insn in TEXT_ACCESSORS:
        op, target = struct.unpack_from("<II", image, site)
        if op != 0xE51FF004:
            raise ValueError(f"Text accessor {site:#x} is not redirected")
        prev_text.append((site, insn, target))

    # --- RO data ---
    ro = bytearray()

    def put(blob: bytes, align: int = 4) -> int:
        while len(ro) % align:
            ro.append(0)
        at = RO_BASE + len(ro)
        ro.extend(blob)
        if RO_BASE + len(ro) > RO_LIMIT:
            raise ValueError("RO data overflow")
        return at

    labels = [TITLE, NONE] + [r["name"] for r in recipes]
    line_ptrs = []
    for label in labels:
        text = put((label + "\0").encode("utf-16le"), 2)
        line_ptrs.append(put(struct.pack("<IhhI", text, 100, 100, 0)))
    entries = put(b"".join(struct.pack("<HBBI", 540, 1, 0, lp) for lp in line_ptrs))

    op_lists = []
    for r in recipes:
        blob = b"".join(struct.pack("<HH", p, row) for p, row in r["ops"]) + struct.pack("<HH", 0, 0)
        op_lists.append(put(blob))
    op_table = put(struct.pack(f"<{count}I", *op_lists))

    list_vals = [(0, 0)] + [(i + 1, 0) for i in range(count)] + [(END, 0)]
    list_rows = [struct.pack("<12I", 0, NONE_ID, NONE_ID, *([0] * 9))]
    list_rows += [struct.pack("<12I", 0, FIRST_NAME_ID + i, FIRST_NAME_ID + i, *([0] * 9)) for i in range(count)]
    list_rows.append(b"\xff" * 48)
    vals_at = put(b"".join(struct.pack("<II", *v) for v in list_vals))
    rows_at = put(b"".join(list_rows))
    skin_child = list(struct.unpack_from("<8I", image, IQ_SKIN_CHILD))
    if skin_child[1] != 0x0689 or skin_child[4] != IQ_MENU:
        raise ValueError("Unexpected Smooth Skin I.Q. child")
    child = skin_child[:]
    child[1], child[5], child[6] = PROP, vals_at, rows_at
    child_at = put(struct.pack("<8I", *child))

    iq_vals = list(struct.iter_unpack("<II", image[V202_IQ_VALS:V202_IQ_ROWS]))
    skin_index = iq_vals.index((0x19A, IQ_SKIN_CHILD))
    if iq_vals[-1] != (END, 0):
        raise ValueError("Unexpected I.Q. table end")
    iq_rows = [bytes(image[V202_IQ_ROWS + 48 * i:V202_IQ_ROWS + 48 * (i + 1)]) for i in range(len(iq_vals))]
    new_row = bytearray(iq_rows[skin_index])
    if word(new_row, 4) != 0x106C:
        raise ValueError("Unexpected Smooth Skin I.Q. row")
    struct.pack_into("<I", new_row, 4, TITLE_ID)
    iq_vals.insert(skin_index + 1, (IQ_CID, child_at))
    iq_rows.insert(skin_index + 1, bytes(new_row))
    new_iq_vals = put(b"".join(struct.pack("<II", *v) for v in iq_vals))
    new_iq_rows = put(b"".join(iq_rows))

    # --- RX code ---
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

    main, emit = block(RX_MAIN)
    dispatch = emit(f"""
        movw ip, #{PROP:#x}
        cmp r4, ip
        bne {prev['dispatch']:#x}
        cmp r7, #{count}
        bhi {SET_FINISH:#x}
        push {{r3, r4, r5, r6, r7, r8, r9, r10, r11, lr}}
        subs r5, r7, #1
        bmi lr_done
        {mov32('r8', op_table)}
        ldr r8, [r8, r5, lsl #2]
    lr_loop:
        ldrh r0, [r8], #2
        ldrh r1, [r8], #2
        cmp r0, #0
        beq lr_done
        bl {SET:#x}
        b lr_loop
    lr_done:
        pop {{r3, r4, r5, r6, r7, r8, r9, r10, r11, lr}}
        mov r0, r4
        mov r1, r6
        mov r2, #0
        bl {SAVE_PROPERTY:#x}
        b {SET_REFRESH:#x}
    """)
    raw_get = emit(f"""
        movw ip, #{PROP:#x}
        cmp r0, ip
        bne {prev['raw_get']:#x}
        {mov32('ip', SETTING)}
        ldrb r0, [ip]
        cmp r0, #{count}
        movhi r0, #0
        bx lr
    """)
    raw_set = emit(f"""
        movw ip, #{PROP:#x}
        cmp r0, ip
        bne {prev['raw_set']:#x}
        cmp r1, #{count}
        movhi r1, #0
        {mov32('ip', SETTING)}
        strb r1, [ip]
        mov r0, #1
        bx lr
    """)
    get = emit(f"""
        movw ip, #{PROP:#x}
        cmp r0, ip
        moveq r1, #0
        beq {READ_PROPERTY:#x}
        b {prev['get']:#x}
    """)
    convert = emit(f"""
        movw ip, #{PROP:#x}
        cmp r0, ip
        bne {prev['convert']:#x}
        {mov32('ip', CONVERT_ERROR)}
        cmp r1, #{count}
        movls r0, r1
        movls r2, #0
        movhi r0, #0
        movhi r2, #1
        strb r2, [ip]
        bx lr
    """)
    mode_valid = emit(f"""
        movw ip, #{PROP:#x}
        cmp r1, ip
        moveq r1, #0x32
        b {prev['mode_valid']:#x}
    """)
    available = emit(f"""
        movw ip, #{PROP:#x}
        cmp r0, ip
        moveq r0, #0x32
        cmp r0, #9
        bne {prev['available']:#x}
        movw ip, #{IQ_CID:#x}
        cmp r1, ip
        moveq r1, #0xF3
        b {prev['available']:#x}
    """)

    text_buf, emit_text = block(RX_TEXT)
    text_hooks = []
    for site, insn, target in prev_text:
        text_hooks.append((site, target, emit_text(f"""
            movw ip, #{TITLE_ID:#x}
            sub ip, r0, ip
            cmp ip, #{last_id - TITLE_ID}
            bhi {target:#x}
            {mov32('r3', entries)}
            add r3, r3, ip, lsl #3
            {insn}
            bx lr
        """)))

    # --- commit ---
    image[RO_BASE:RO_BASE + len(ro)] = ro
    image[RX_MAIN[0]:RX_MAIN[0] + len(main)] = main
    image[RX_TEXT[0]:RX_TEXT[0] + len(text_buf)] = text_buf
    for name, site, hook in (("raw_get", RAW_GET, raw_get), ("raw_set", RAW_SET, raw_set), ("get", GET, get),
                             ("dispatch", SET_DISPATCH, dispatch), ("convert", CONVERT, convert),
                             ("mode_valid", MODE_VALID, mode_valid), ("available", AVAILABLE, available)):
        replace(image, site, branch(site, prev[name]), branch(site, hook))
    for site, target, hook in text_hooks:
        replace(image, site + 4, target, hook)
    replace(image, IQ_MENU + 20, V202_IQ_VALS, new_iq_vals)
    replace(image, IQ_MENU + 24, V202_IQ_ROWS, new_iq_rows)
    for site in MENU_CACHE_BOUNDS:
        replace(image, site, mov16(3, V202_CACHE_BOUND), mov16(3, PROP))
    for gate in TEXT_GATES:
        replace(image, gate, mov16(12, V202_TEXT_LAST), mov16(12, last_id))
    for at in TEXT_LIMITS:
        orig = word(image, at)
        cond, reg = orig & 0xF0000000, (orig >> 12) & 0xF
        replace(image, at, (mov16(reg, V202_TEXT_LAST) & 0x0FFFFFFF) | cond,
                (mov16(reg, last_id) & 0x0FFFFFFF) | cond)

    return {
        "written": [(RO_BASE, RO_BASE + len(ro)), (RX_MAIN[0], RX_MAIN[0] + len(main)),
                    (RX_TEXT[0], RX_TEXT[0] + len(text_buf))],
        "patched": [RAW_GET, RAW_SET, GET, SET_DISPATCH, CONVERT, MODE_VALID, AVAILABLE,
                    IQ_MENU + 20, IQ_MENU + 24, *MENU_CACHE_BOUNDS, *TEXT_GATES, *TEXT_LIMITS,
                    *(s + 4 for s, _ in TEXT_ACCESSORS)],
        "dispatch": dispatch, "raw_get": raw_get, "raw_set": raw_set, "get": get, "convert": convert,
        "mode_valid": mode_valid, "available": available, "child": child_at, "entries": entries,
        "op_table": op_table, "last_id": last_id, "count": count, "ro_used": len(ro),
        "rx_used": (len(main), len(text_buf)), "prev": prev,
    }
