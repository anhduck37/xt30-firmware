"""v2.11: GRAIN SIZE (SMALL / LARGE) for the X-T30, ported from xt3-cfw 0.2.0 "large grain".

How xt3-cfw does it on the X-T3 (X-Processor 4, same engine code as the X-T30 2.01):
  - the capture copy writes a grain-size flag into the engine parameters (stock always writes 0);
  - the grain parameter builder, when that flag is 1, takes the strength from a 60-entry table
    computed from the X-T4 2.12 firmware (x4derive "grain") and writes the large-grain size bytes
    0x30 / 0x1C / 0x0C instead of the stock ones.
The same four places exist in X-T30 2.01 (found by matching the X-T3 code; struct offsets are 4
lower): see ENGINE_SITES. The X-T4 table is derived from the user's FWUP0024.DAT exactly as xt3-cfw
does (same SHA-256 as its recipe).

UI (X-T30): a separate GRAIN SIZE row under GRAIN EFFECT (I.Q. and EDIT/SAVE Cn), like newer bodies.
Storage follows the FX Blue design of the X-T30 cfw: the stock grain settings byte holds
strength + 3 * size (0..5); RAW_GET of GRAIN EFFECT (0x31) returns the strength only, so every stock
reader (menus, icons, EXIF, capture gather) still sees 0..2; RAW_GET of GRAIN SIZE (0x68B) returns
the size. C1..C7 copies move the whole byte, so the size travels with the slot.
"""
from __future__ import annotations

import struct
import sys
from pathlib import Path

import xt30_load_recipe as L
import xt30_load_recipe_v208 as S

sys.path.insert(0, str(Path(__file__).resolve().parent / "ext"))

GRAIN = 0x31
PROP = 0x068B                 # GRAIN SIZE only (0/1): recipes, C1..C7 copy, dirty check, engine
PROP_C = 0x068C               # v2.12 menu: GRAIN EFFECT with 5 choices (0 OFF, 1 WEAK SMALL, 2 STRONG SMALL,
                              #             3 WEAK LARGE, 4 STRONG LARGE)
ENCODE_C = (2, 1, 0, 4, 3)    # choice -> raw grain byte (stored strength STRONG 0 / WEAK 1 / OFF 2, + 3 * size)
MENU_ORDER = (4, 2, 3, 1, 0)  # STRONG LARGE, STRONG SMALL, WEAK LARGE, WEAK SMALL, OFF
IQ_GRAIN_CID, IQ_CID = 0xF2, 0x19C
EDIT_GRAIN_KEY, EDIT_CID = 0x06, 0x13
CODE_AREA = (0x014B7868, 0x014B7D70)      # old FX-era I.Q. tables (unreferenced since v2.02 Smooth Skin)
RAW_GET, RAW_SET = 0x00FE4300, 0x00FA55EC
GET, SET_DISPATCH = 0x01CE34A4, 0x01CD9208
CONVERT, MODE_VALID, AVAILABLE = 0x00FF41A8, 0x00FF4420, 0x01CEAC58
SET_FINISH, SET_REFRESH = 0x01CDAC80, 0x01CDB850
SAVE_PROPERTY, READ_PROPERTY = 0x00F21098, 0x00F210B8
CONVERT_ERROR = 0x01501470
DIRTY_BRANCH, DIRTY_EPILOGUE = 0x01CCFAE0, 0x01CCF500
# engine (X-T30 2.01 address: X-T3 5.11 address in xt3-cfw)
G1_GATHER = 0x01E1375C        # ldrb r3,[r5,#0x728]  (X-T3 0x1E884AC)  grain byte -> capture params
G3_COPY = 0x01D15CD8          # strb r6,[r4,#0x138]  (X-T3 0x1D87BC8)  grain size flag (stock: 0)
G4_STRENGTH = 0x01D0D674      # movw r2,#0x9c78      (X-T3 0x1D7F600)  strength table lookup
G5_SIZE = 0x01D0D8E4          # ldrb r3,[r5,#0x58]   (X-T3 0x1D7F870)  size bytes 0x1F4..0x1F6
ENGINE_WORDS = {G1_GATHER: 0xE5D53728, G3_COPY: 0xE5C46138, G4_STRENGTH: 0xE3092C78, G5_SIZE: 0xE5D53058}
G4_RESUME, G4_CONVERT = 0x01D0D6A0, 0x0110CDA8
G5_RESUME, G5_EPILOGUE = 0x01D0D8E8, 0x01D0D944
G1_RESUME = 0x01E13760
G3_RESUME = 0x01D15CDC
COPY_GRAIN_SET = 0x00FF23CC   # bl RAW_SET(0x31, v, 0, dst) inside COPY (r4 = dst, r5 = src, r6 = defaults flag)
STOCK_GRAIN_TABLE = 0x02169C78


def x4_grain_table(x4_path: Path) -> bytes:
    from xt3_build import X4, x4_derive
    import hashlib
    t = x4_derive(X4(x4_path), "grain")
    if hashlib.sha256(t).hexdigest() != "fd2d2c16f96d08293e569fea9e2b7796aa595e2c0dca02233192457031b31327":
        raise ValueError("X-T4 large-grain table differs from xt3-cfw's")
    return t


def table_hook(texts: dict):
    """v2.12: the GRAIN EFFECT rows (I.Q. CID 0xF2, Cn key 6) open a 5-choice list of PROP_C.
    texts = {"STRONG LARGE": id, "STRONG SMALL": id, "WEAK LARGE": id, "WEAK SMALL": id}."""
    shared = {}
    label = {4: "STRONG LARGE", 2: "STRONG SMALL", 3: "WEAK LARGE", 1: "WEAK SMALL"}

    def lists(image, put, grain_child):
        if not shared:
            gv, gr = grain_child[5], grain_child[6]
            off_row = None
            for j in range(4):
                v = struct.unpack_from("<I", image, gv + 8 * j)[0]
                if v == 2:                                   # stock OFF (stored 2)
                    off_row = bytes(image[gr + 48 * j:gr + 48 * (j + 1)])
            if off_row is None:
                raise ValueError("GRAIN EFFECT OFF row not found")
            row = lambda tid: struct.pack("<12I", 0, tid, tid, *([0] * 9))
            shared["vals"] = put(b"".join(struct.pack("<II", c, 0) for c in MENU_ORDER) + struct.pack("<II", L.END, 0))
            shared["rows"] = put(b"".join(off_row if c == 0 else row(texts[label[c]]) for c in MENU_ORDER) + b"\xff" * 48)
        return shared["vals"], shared["rows"]

    def hook(kind, image, put, vals, rows):
        keys = [k for k, _ in vals]
        i = keys.index(IQ_GRAIN_CID if kind == "iq" else EDIT_GRAIN_KEY)
        child = list(struct.unpack_from("<8I", image, vals[i][1]))
        if child[1] != GRAIN:
            raise ValueError(f"{kind}: GRAIN EFFECT child not found")
        child[5], child[6] = lists(image, put, child)
        child[1] = PROP_C
        vals[i] = (vals[i][0], put(struct.pack("<8I", *child)))
        shared[kind] = vals[i][1]
    hook.shared = shared
    return hook


def install(image: bytearray, info: dict, x4_path: Path) -> dict:
    code = bytearray()
    lo, hi = CODE_AREA

    def emit(src: str) -> int:
        at = lo + len(code)
        code.extend(L.assemble(src, at))
        while len(code) % 4:
            code.append(0)
        return at

    prev = {n: L.branch_target(image, a) for n, a in (("raw_get", RAW_GET), ("raw_set", RAW_SET), ("get", GET),
                                                     ("dispatch", SET_DISPATCH), ("convert", CONVERT),
                                                     ("mode_valid", MODE_VALID), ("available", AVAILABLE),
                                                     ("dirty", DIRTY_BRANCH))}
    for at, w in ENGINE_WORDS.items():
        if L.word(image, at) != w:
            raise ValueError(f"engine site {at:#x}: {L.word(image, at):#010x} != {w:#010x}")
    if L.word(image, RAW_GET + 4) != 0xE28DB004 or L.word(image, RAW_SET + 4) != 0xE28DB01C:
        raise ValueError("stock RAW_GET/RAW_SET bodies changed")

    table = emit(".byte " + ",".join(str(b) for b in x4_grain_table(x4_path)))
    raw_get_stock = emit(f"push {{fp, lr}}\n b {RAW_GET + 4:#x}")
    raw_set_stock = emit(f"push {{r4, r5, r6, r7, r8, sb, fp, lr}}\n b {RAW_SET + 4:#x}")
    # decode r0 = raw byte -> r0 = strength, ip = size (raw > 5 -> 0)
    decode = emit("""
        cmp r0, #5
        movhi r0, #0
        cmp r0, #3
        movhs ip, #1
        movlo ip, #0
        subhs r0, r0, #3
        bx lr
    """)
    enc = emit(".byte " + ",".join(str(b) for b in ENCODE_C))
    raw_get = emit(f"""
        cmp r0, #{GRAIN}
        beq rg
        movw ip, #{PROP:#x}
        cmp r0, ip
        beq rg
        movw ip, #{PROP_C:#x}
        cmp r0, ip
        bne {prev['raw_get']:#x}
        push {{r4, lr}}
        mov r0, #{GRAIN}
        bl {raw_get_stock:#x}
        bl {decode:#x}
        cmp r0, #2
        moveq r0, #0
        rsbne r0, r0, #2
        addne r0, r0, ip, lsl #1
        pop {{r4, pc}}
    rg:
        push {{r4, lr}}
        mov r4, r0
        mov r0, #{GRAIN}
        bl {raw_get_stock:#x}
        bl {decode:#x}
        cmp r4, #{GRAIN}
        movne r0, ip
        pop {{r4, pc}}
    """)
    raw_set = emit(f"""
        cmp r0, #{GRAIN}
        beq rs
        movw ip, #{PROP:#x}
        cmp r0, ip
        beq rs
        movw ip, #{PROP_C:#x}
        cmp r0, ip
        bne {prev['raw_set']:#x}
        mov r0, #{GRAIN}
        {L.mov32('ip', 0x1AFFFFFF)}
        cmp r1, ip
        beq rsc_default
        cmp r1, #4
        movhi r0, #0
        bxhi lr
        {L.mov32('ip', enc)}
        ldrb r1, [ip, r1]
        b {raw_set_stock:#x}
    rsc_default:
        push {{r2, r3, r4, lr}}
        mov r4, r3
        mov r1, #0
        mov r2, #1
        bl {raw_get_stock:#x}
        mov r1, r0
        mov r0, #{GRAIN}
        pop {{r2, r3, r4, lr}}
        b {raw_set_stock:#x}
    rs:
        push {{r4, r5, r6, r7, r8, lr}}
        mov r4, r0
        mov r5, r1
        mov r6, r2
        mov r7, r3
        {L.mov32('ip', 0x1AFFFFFF)}
        cmp r5, ip
        bne rs_value
        cmp r4, #{GRAIN}
        movne r5, #0
        bne rs_value
        mov r0, #{GRAIN}
        mov r1, #0
        mov r2, #1
        mov r3, r7
        bl {raw_get_stock:#x}
        bl {decode:#x}
        mov r5, r0
    rs_value:
        mov r0, #{GRAIN}
        mov r1, r6
        mov r2, #0
        mov r3, r7
        bl {raw_get_stock:#x}
        bl {decode:#x}
        cmp r4, #{GRAIN}
        bne rs_size
        cmp r5, #2
        movhi r5, #0
        mov r0, r5
        b rs_join
    rs_size:
        cmp r5, #1
        movhi r5, #0
        mov ip, r5
    rs_join:
        add r1, r0, ip
        add r1, r1, ip, lsl #1
        mov r0, #{GRAIN}
        mov r2, r6
        mov r3, r7
        pop {{r4, r5, r6, r7, r8, lr}}
        b {raw_set_stock:#x}
    """)
    get = emit(f"""
        movw ip, #{PROP:#x}
        cmp r0, ip
        movwne ip, #{PROP_C:#x}
        cmpne r0, ip
        moveq r1, #0
        beq {READ_PROPERTY:#x}
        b {prev['get']:#x}
    """)
    dispatch = emit(f"""
        movw ip, #{PROP:#x}
        cmp r4, ip
        moveq ip, #1
        beq ds
        movw ip, #{PROP_C:#x}
        cmp r4, ip
        bne {prev['dispatch']:#x}
        mov ip, #4
    ds:
        cmp r7, ip
        bhi {SET_FINISH:#x}
        mov r0, r4
        mov r1, r6
        mov r2, #0
        bl {SAVE_PROPERTY:#x}
        b {SET_REFRESH:#x}
    """)
    convert = emit(f"""
        movw ip, #{PROP:#x}
        cmp r0, ip
        moveq ip, #1
        beq cv
        movw ip, #{PROP_C:#x}
        cmp r0, ip
        bne {prev['convert']:#x}
        mov ip, #4
    cv:
        cmp r1, ip
        {L.mov32('ip', CONVERT_ERROR)}
        mov r0, r1
        movls r2, #0
        movhi r2, #1
        strb r2, [ip]
        bx lr
    """)
    mode_valid = emit(f"""
        movw ip, #{PROP:#x}
        cmp r1, ip
        movwne ip, #{PROP_C:#x}
        cmpne r1, ip
        moveq r1, #{GRAIN}
        b {prev['mode_valid']:#x}
    """)
    available = emit(f"""
        movw ip, #{PROP:#x}
        cmp r0, ip
        movwne ip, #{PROP_C:#x}
        cmpne r0, ip
        moveq r0, #{GRAIN}
        cmp r0, #9
        bne av_edit
        movw ip, #{IQ_CID:#x}
        cmp r1, ip
        moveq r1, #{IQ_GRAIN_CID}
        b {prev['available']:#x}
    av_edit:
        cmp r0, #0x2F
        bne {prev['available']:#x}
        cmp r1, #{EDIT_CID}
        moveq r1, #{EDIT_GRAIN_KEY}
        b {prev['available']:#x}
    """)
    dirty = emit(f"""
        cmp r0, #0
        bne {DIRTY_EPILOGUE:#x}
        push {{r4, r5, r6, r7, r8, lr}}
        movw r0, #{PROP:#x}
        mov r1, r6
        mov r2, #0
        mov r3, r4
        bl {RAW_GET:#x}
        mov r8, r0
        movw r0, #{PROP:#x}
        mov r1, r7
        mov r2, #0
        mov r3, r5
        bl {RAW_GET:#x}
        cmp r0, r8
        movne r0, #1
        popne {{r4, r5, r6, r7, r8, lr}}
        bne {DIRTY_EPILOGUE:#x}
        mov r0, #0
        pop {{r4, r5, r6, r7, r8, lr}}
        b {prev['dirty']:#x}
    """)
    copy_grain = emit(f"""
        push {{r4, r5, r6, r7, r8, lr}}
        bl {RAW_SET:#x}
        mov r8, r0
        movw r0, #{PROP:#x}
        mov r1, #0
        mov r2, r6
        mov r3, r5
        bl {RAW_GET:#x}
        mov r1, r0
        movw r0, #{PROP:#x}
        mov r2, #0
        mov r3, r4
        bl {RAW_SET:#x}
        mov r0, r8
        pop {{r4, r5, r6, r7, r8, pc}}
    """)
    # ---- engine ----
    g1 = emit(f"""
        ldrb r3, [r5, #0x728]
        cmp r3, #5
        movhi r3, #0
        cmp r3, #3
        subhs r3, r3, #3
        b {G1_RESUME:#x}
    """)
    g3 = emit(f"""
        ldrb r3, [r4, #0x124]
        cmp r3, #0
        moveq r6, #0
        beq g3_store
        push {{r0, r1, r2, lr}}
        movw r0, #{PROP:#x}
        mov r1, #0
        mov r2, #0
        mov r3, #7
        bl {RAW_GET:#x}
        cmp r0, #1
        movhi r0, #0
        mov r3, r0
        pop {{r0, r1, r2, lr}}
        strb r3, [r4, #0x138]
        mov r6, #0
        b {G3_RESUME:#x}
    g3_store:
        strb r6, [r4, #0x138]
        b {G3_RESUME:#x}
    """)
    g4 = emit(f"""
        ldrb r3, [r5, #0x138]
        cmp r3, #1
        bne g4_stock
        cmp r8, #2
        movlo r0, #0
        blo g4_done
        mov r3, #0x14
        mul r1, r3, sl
        mov r3, #5
        mla r3, r3, r8, r1
        ldrb r0, [r5, #0x124]
        add r3, r3, r0
        lsl r3, r3, #1
        {L.mov32('r2', table)}
        ldrsh r0, [r2, r3]
        b g4_done
    g4_stock:
        {L.mov32('r2', STOCK_GRAIN_TABLE)}
        ldrb r0, [r5, #0x124]
        mov r3, #0x14
        mul r1, r3, sl
        mov r3, #5
        mla r3, r3, r8, r1
        add r3, r3, r0
        lsl r3, r3, #1
        ldrh r0, [r2, r3]
        bl {G4_CONVERT:#x}
    g4_done:
        b {G4_RESUME:#x}
    """)
    g5 = emit(f"""
        ldrb r3, [r5, #0x138]
        cmp r3, #1
        beq g5_large
        ldrb r3, [r5, #0x58]
        b {G5_RESUME:#x}
    g5_large:
        mov r0, #0x30
        strb r0, [r4, #0x1f4]
        mov r0, #0x1c
        strb r0, [r4, #0x1f5]
        mov r0, #0xc
        strb r0, [r4, #0x1f6]
        b {G5_EPILOGUE:#x}
    """)
    if lo + len(code) > hi:
        raise ValueError(f"GRAIN SIZE code {len(code)} B does not fit {hi - lo} B")
    image[lo:hi] = bytes(code).ljust(hi - lo, b"\0")
    patched = []
    for site, new in ((RAW_GET, raw_get), (RAW_SET, raw_set), (GET, get), (SET_DISPATCH, dispatch),
                      (CONVERT, convert), (MODE_VALID, mode_valid), (AVAILABLE, available), (DIRTY_BRANCH, dirty),
                      (G1_GATHER, g1), (G3_COPY, g3), (G4_STRENGTH, g4), (G5_SIZE, g5)):
        struct.pack_into("<I", image, site, L.branch(site, new))
        patched.append(site)
    L.replace(image, COPY_GRAIN_SET, L.branch(COPY_GRAIN_SET, RAW_SET, link=True),
              L.branch(COPY_GRAIN_SET, copy_grain, link=True))
    patched.append(COPY_GRAIN_SET)
    info["written"].append((lo, hi))
    info["patched"] += patched
    return {"code": len(code), "table": table, "raw_get_stock": raw_get_stock, "g": (g1, g3, g4, g5)}
