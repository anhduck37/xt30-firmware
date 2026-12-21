"""Checks for v2.12 (v2.10 + GRAIN EFFECT with SMALL/LARGE choices): LOAD RECIPE row in EDIT/SAVE CUSTOM SETTING -> Cn, rename on stock save (Unicorn)."""
from __future__ import annotations

import struct

import xt30_load_recipe as L
import xt30_load_recipe_v208 as S
from verify_v203 import check
from verify_v207 import _emu, _name, _slot_values

SLOT_BYTE = 0x0186FD19          # [0x0186F828 + 0x4F1] = Cn being edited (read by enter/save code)
EVENT = 0x01CCFB28              # Cn page event handler: 1 open, 2 close, 0x1B close w/o save,
EV_OPEN, EV_CLOSE, EV_DISCARD, EV_RESET, EV_SAVE_CURRENT = 1, 2, 0x1B, 0x5D, 0x5E


def _table(image, menu, key_off):
    w = lambda a: struct.unpack_from("<I", image, a)[0]
    vals, rows = w(menu + 20), w(menu + 24)
    out, i = [], 0
    while True:
        k, child = struct.unpack_from("<II", image, vals + 8 * i)
        out.append((k, child, w(rows + 48 * i + key_off)))
        if k == L.END:
            return out
        i += 1


def verify_menu(image: bytes, info: dict, recipes: list[dict]) -> None:
    w = lambda a: struct.unpack_from("<I", image, a)[0]
    iq = _table(image, L.IQ_MENU, 4)
    at = [e[0] for e in iq].index(L.IQ_CID)
    check(iq[at - 1][0] == 0x19A and iq[at][1] == info["child"] and iq[at][2] == S.TITLE_ID, "I.Q. row")
    check(len(iq) == 23 + 1 + 1, "I.Q.: only LOAD RECIPE added")
    child = struct.unpack_from("<8I", image, info["child"])
    lv, lr = child[5], child[6]
    entry = lambda n: (struct.unpack_from("<II", image, lv + 8 * n), w(lr + 48 * n + 4))
    check(entry(0) == ((0, 0), S.NONE_ID), "row 0 must be NONE")
    for i in range(len(recipes)):
        check(entry(1 + i) == ((i + 1, 0), S.FIRST_NAME_ID + i), f"recipe row {i}")
    check(w(lv + 8 * (1 + len(recipes))) == L.END, "list END")
    ed = _table(image, S.EDIT_MENU, 8)
    k = [e[0] for e in ed].index(S.EDIT_CID)
    check(k == 1 and ed[0][0] == 0 and ed[k][1] == info["edit_child"] and ed[k][2] == S.TITLE_ID,
          "Cn page row right under SAVE CURRENT SETTINGS")
    check(len(ed) == 19 + 1 and ed[0][0] == 0, "Cn page: SAVE CURRENT SETTINGS first, LOAD RECIPE added")
    ec = struct.unpack_from("<8I", image, info["edit_child"])
    sk = struct.unpack_from("<8I", image, S.EDIT_SKIN_CHILD)
    check(ec[0] == sk[0] and ec[4] == S.EDIT_MENU and ec[7] == sk[7] and ec[1] == L.PROP and (ec[5], ec[6]) == (lv, lr),
          "Cn LOAD RECIPE child = Smooth Skin child with the LOAD RECIPE list")
    print(f"  [PASS] menus: I.Q. LOAD RECIPE and EDIT/SAVE Cn -> LOAD RECIPE (NONE + {len(recipes)} recipes)")


def verify_save(image: bytes, info: dict, recipes: list[dict]) -> None:
    flag = lambda e: e.u.mem_read(S.FLAG, 1)[0]
    ev = lambda e, n: e.call(EVENT, n, count=200_000_000)

    def fresh(slot):
        emu, persist = _emu(image)
        emu.u.mem_write(SLOT_BYTE, bytes([slot]))
        emu.call(L.SET, L.P_COLOR, 1, count=50_000_000)        # shooting settings differ from the slot
        emu.call(L.SET, L.P_SHARP, 7, count=50_000_000)
        return emu, persist

    av = _emu(image)[0]
    check(av.call(L.AVAILABLE, 0x2F, S.EDIT_CID) == av.call(L.AVAILABLE, 0x2F, 0x11), "AVAILABLE(0x2F, new row)")
    check(av.call(L.AVAILABLE, 9, L.IQ_CID) == av.call(L.AVAILABLE, 9, 0xF3), "AVAILABLE(I.Q. row)")

    pick = lambda f: recipes.index(next(r for r in recipes if r["file"] == f)) + 1
    for index, slot, event in ((pick("CUBANNEG.JSN"), 2, EV_SAVE_CURRENT), (pick("LEICAX.JSN"), 6, EV_SAVE_CURRENT),
                               (len(recipes), 0, EV_SAVE_CURRENT)):
        emu, persist = fresh(slot)
        shoot = _slot_values(emu, 7)
        others = {s: _slot_values(emu, s) for s in range(7) if s != slot}
        ev(emu, EV_OPEN)
        check(_slot_values(emu, 7) == _slot_values(emu, slot), "open: Cn copied to the working settings")
        slot_before = _slot_values(emu, slot)
        emu.call(L.SET, L.PROP, index, count=50_000_000)
        work = _slot_values(emu, 7)
        check(_slot_values(emu, slot) == slot_before and _name(emu, slot) == "", "pick alone does not save")
        check(flag(emu) == 1 and work != shoot, "LOAD RECIPE applied in the Cn page")
        persist.clear()
        ev(emu, event)
        name = recipes[index - 1]["name"][:24]
        check(_slot_values(emu, slot) == work, f"C{slot + 1} = recipe settings")
        check(_name(emu, slot) == name, f"C{slot + 1} name {_name(emu, slot)!r} != {name!r}")
        check(persist and persist[-1] == (0x017C7894 + slot * 0x100, slot), f"persist {persist}")
        check(_slot_values(emu, 7) == shoot, "shooting settings restored after save")
        check(all(_slot_values(emu, s) == v and _name(emu, s) == "" for s, v in others.items()), "other slots")
        check(flag(emu) == 0, "flag cleared")
        # before OK: the slot itself is still untouched (only the working copy changed)

    # stock save without LOAD RECIPE in the page: no rename (even if a recipe was loaded in I.Q. before)
    emu, persist = fresh(3)
    emu.call(L.SET, L.PROP, 5, count=50_000_000)              # I.Q. LOAD before opening C4
    ev(emu, EV_OPEN)
    check(flag(emu) == 0, "opening Cn clears the flag")
    emu.call(L.SET, L.P_COLOR, 0, count=50_000_000)
    work = _slot_values(emu, 7)
    ev(emu, EV_SAVE_CURRENT)
    check(_slot_values(emu, 3) == work and _name(emu, 3) == "", "plain save: values saved, name untouched")

    # LOAD in the page, then leave without saving -> nothing saved, later saves do not rename
    emu, persist = fresh(4)
    before = _slot_values(emu, 4)
    ev(emu, EV_OPEN)
    emu.call(L.SET, L.PROP, 7, count=50_000_000)
    ev(emu, EV_DISCARD)
    check(flag(emu) == 0 and _slot_values(emu, 4) == before and _name(emu, 4) == "", "discard")
    ev(emu, EV_OPEN)
    ev(emu, EV_SAVE_CURRENT)
    check(_name(emu, 4) == "", "no rename after discard")
    ev(emu, EV_OPEN)
    emu.call(L.SET, L.PROP, 7, count=50_000_000)
    ev(emu, EV_CLOSE)
    check(flag(emu) == 0, "close clears the flag")
    # RESET after LOAD: slot reset, never renamed
    ev(emu, EV_OPEN)
    emu.call(L.SET, L.PROP, 7, count=50_000_000)
    ev(emu, EV_RESET)
    check(_name(emu, 4) == "" and flag(emu) == 0, "RESET does not rename")
    # NONE clears the flag
    ev(emu, EV_OPEN)
    emu.call(L.SET, L.PROP, 7, count=50_000_000)
    emu.call(L.SET, L.PROP, 0, count=50_000_000)
    ev(emu, EV_SAVE_CURRENT)
    check(_name(emu, 4) == "", "NONE before save: no rename")
    print("  [PASS] Cn page (real firmware events): LOAD RECIPE -> SAVE CHANGES? OK (event 0x5E) saves the "
          "recipe into Cn and names it; shooting settings restored; plain save/discard/close/RESET/NONE never rename")


def _texts(emu, ids):
    return [emu.utf16(emu.word(emu.word(emu.call(0x036E45D4, i) + 4))) for i in ids]


def verify_clarity(before: bytes, image: bytes, info: dict, builtin: list) -> None:
    import numpy as np
    import xt30_clarity as C
    import verify_fast_skin as VF
    import sys
    sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parent / "clarity"))
    from model import clarity as model
    w = lambda a: struct.unpack_from("<I", image, a)[0]
    emu, persist = _emu(image)
    check(_texts(emu, [0x106C, info["plus5"], info["minus5"]]) == ["CLARITY", "+5", "-5"], "CLARITY texts")
    # value lists of both CLARITY rows
    color_rows = C.COLOR_ROWS
    want_labels = [info["plus5"]] + [w(color_rows + 48 * i + 4) for i in range(9)] + [info["minus5"]]
    for child in (C.IQ_CHILD, C.EDIT_CHILD):
        d = struct.unpack_from("<8I", image, child)
        vals = [struct.unpack_from("<II", image, d[5] + 8 * i) for i in range(12)]
        check([v for v, _ in vals[:11]] == list(C.LIST_VALUES) and vals[11][0] == L.END, f"{child:#x} values")
        check([w(d[6] + 48 * i + 4) for i in range(11)] == want_labels, f"{child:#x} labels")
    check(w(0x0135E8BC + 20) != 0, "I.Q.")
    # property: every code 0..10 is stored, read back, mirrored in the filter setting, and kept per slot
    for code in range(11):
        emu.call(L.SET, C.PROP, code, count=50_000_000)
        check(emu.call(L.READ_PROPERTY, C.PROP, 0) == code and emu.u.mem_read(C.SETTING, 1)[0] == code,
              f"SET/READ CLARITY code {code}")
        check(emu.call(0x00F22778, C.PROP, code, 0, 1) == code, f"convert {code}")
    emu.call(L.SET, C.PROP, 11, count=50_000_000)
    check(emu.call(L.READ_PROPERTY, C.PROP, 0) == 10, "code 11 rejected")
    emu.call(L.SET, C.PROP, 7, count=50_000_000)                   # -2
    emu.call(0x00F211E8, 8, 3, 0, count=200_000_000)                # COPY(current -> C4)
    check(emu.call(L.RAW_GET, C.PROP, 0, 0, 3) == 7, "C4 keeps CLARITY -2 after COPY")
    emu.call(L.SET, C.PROP, 0, count=50_000_000)
    emu.call(0x00F211E8, 3, 8, 0, count=200_000_000)                # recall C4 -> current
    check(emu.call(L.READ_PROPERTY, C.PROP, 0) == 7 and emu.u.mem_read(C.SETTING, 1)[0] == 7, "recall C4")
    av = _emu(image)[0]
    check(av.call(L.AVAILABLE, 9, 0x19A) == av.call(L.AVAILABLE, 9, C.SHARP_CID), "availability like SHARPNESS")
    # recipes: CLARITY code from the JSON
    for r in builtin:
        raw = dict(r["raw"], **r["raw"].get("overrides", {}).get("xprocessor4", {}))
        cl = max(-5, min(5, int(raw.get("clarity", 0))))
        check(r["record"][15] == (cl if cl >= 0 else 5 - cl), f"{r['file']} clarity byte")
    # nothing else uses the replaced code/table areas
    areas = list(C.CODE_AREAS.values())
    refs = []
    for a in range(0x00F21000, 0x03800000, 4):
        if any(lo <= a < hi for lo, hi in areas):
            continue
        x = w(a)
        if (x >> 28) != 0xF and (x & 0x0E000000) == 0x0A000000:
            t = (a + 8 + ((((x & 0xFFFFFF) ^ 0x800000) - 0x800000) * 4)) & 0xFFFFFFFF
        elif (x >> 25) == 0x7D:                                        # blx imm
            t = (a + 8 + ((((x & 0xFFFFFF) ^ 0x800000) - 0x800000) * 4) + ((x >> 23) & 2)) & 0xFFFFFFFF
        else:
            t = x
        if any(lo <= (t & ~1) < hi for lo, hi in areas) and a != C.HOOK_CALL_1:
            # stock words that only look like references (checked by hand): a data word that decodes
            # as blne, and two "strheq r3, [fp, #-0x92]" instructions (0x014B39B2)
            if (a, x) in ((0x01475A44, 0x1B00F800), (0x020B4AA4, 0x014B39B2), (0x020B4AD8, 0x014B39B2)):
                continue
            refs.append(hex(a))
    check(not refs, f"other references into the CLARITY areas: {refs[:6]}")
    check(w(C.HOOK_CALL_1) == C.blx_thumb(C.HOOK_CALL_1, info["clarity_code"]["entry"]) and w(C.HOOK_CALL_2) == C.NOP,
          "JPEG hook calls clarity_pass once")
    # real JPEG hook: output == model for every level, OFF/thumbnail untouched, JPEG start reached unchanged
    runs = 0
    for width, rows, seed in ((160, 64, 1), (322, 71, 2), (1600, 96, 3)):
        buf = VF.frame(width, rows, seed)
        a = np.frombuffer(buf, np.uint8).reshape(rows, width // 2, 4)
        Y = np.empty((rows, width), np.uint8)
        Y[:, 0::2], Y[:, 1::2] = a[:, :, 0], a[:, :, 1]
        for code, cfg in ((0, 0), (5, 1), (5, 0), (10, 0), (1, 0), (7, 0)):
            out, trace, jpeg = VF.run(image, code, cfg, buf, width, rows)
            b = np.frombuffer(out, np.uint8).reshape(rows, width // 2, 4)
            got = np.empty((rows, width), np.uint8)
            got[:, 0::2], got[:, 1::2] = b[:, :, 0], b[:, :, 1]
            want = model(Y, code) if code and not cfg else Y
            check(np.array_equal(got, want) and np.array_equal(a[:, :, 2:], b[:, :, 2:]),
                  f"hook {width}x{rows} code {code} cfg {cfg}")
            check(len(jpeg) == 1 and jpeg[0][4] == VF.STACK, "JPEG start reached with original registers")
            if code and not cfg:
                check(len(trace) == 2 and trace[0][0] == VF.DCACHE_CLEAN_INV and trace[1][0] == VF.DCACHE_CLEAN,
                      "D-cache clean+invalidate before, clean after")
            runs += 1
    print(f"  [PASS] CLARITY: texts, +5..-5 lists (I.Q. + Cn), codes 0..10 stored/converted/kept per slot, "
          f"recipes, no stray references, {runs} real JPEG-hook runs == model (OFF/thumbnail untouched)")


def verify_grain_size(before: bytes, image: bytes, info: dict, builtin: list) -> None:
    import xt30_grain_size as G
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
    from unicorn.arm_const import (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5,
                                   UC_ARM_REG_R6, UC_ARM_REG_R8, UC_ARM_REG_R10, UC_ARM_REG_SP, UC_ARM_REG_LR,
                                   UC_ARM_REG_PC)
    w = lambda a: struct.unpack_from("<I", image, a)[0]
    t = info["gs_texts"]
    emu, persist = _emu(image)
    names = ["STRONG LARGE", "STRONG SMALL", "WEAK LARGE", "WEAK SMALL"]
    check(_texts(emu, [t[n] for n in names]) == names, "GRAIN EFFECT choice texts")
    label = {4: t["STRONG LARGE"], 2: t["STRONG SMALL"], 3: t["WEAK LARGE"], 1: t["WEAK SMALL"]}
    for menu, key in ((0x0135E8BC, G.IQ_GRAIN_CID), (S.EDIT_MENU, G.EDIT_GRAIN_KEY)):
        vals = w(menu + 20)
        keys = []
        while True:
            k = w(vals + 8 * len(keys))
            keys.append(k)
            if k == L.END:
                break
        i = keys.index(key)
        child = struct.unpack_from("<8I", image, w(vals + 8 * i + 4))
        old = struct.unpack_from("<8I", before, w(w(menu + 20) + 8 * i + 4)) if False else None
        check(child[1] == G.PROP_C, f"{menu:#x}: GRAIN EFFECT row opens the 5-choice list")
        got = [struct.unpack_from("<II", image, child[5] + 8 * j) for j in range(6)]
        check([v for v, _ in got[:5]] == list(G.MENU_ORDER) and got[5][0] == L.END, f"{menu:#x}: choice values")
        labels = [w(child[6] + 48 * j + 4) for j in range(5)]
        check(labels[:4] == [label[c] for c in G.MENU_ORDER[:4]], f"{menu:#x}: choice labels")
        check(not any(k in keys for k in (G.IQ_CID, G.EDIT_CID)), "no separate GRAIN SIZE row")
    # storage: strength and size independent, kept per slot, stock readers see the strength only
    rows = S.tables(before)["grain_rows"]            # OFF, WEAK, STRONG rows (stored 2, 1, 0)
    raw = lambda e, slot=7: e.call(info["grain"]["raw_get_stock"], 0x31, 0, 0, slot)
    for g, row in enumerate(rows):
        for size in (0, 1, 0, 1):
            emu.call(L.SET, 0x31, row, count=50_000_000)
            emu.call(L.SET, G.PROP, size, count=50_000_000)
            stored = emu.call(L.RAW_GET, 0x31, 0, 0, 7)
            check(stored == row and emu.call(L.READ_PROPERTY, 0x31, 0) == row, f"grain {g} reads {stored}")
            check(emu.call(L.RAW_GET, G.PROP, 0, 0, 7) == size == emu.call(L.READ_PROPERTY, G.PROP, 0), "size")
            check(raw(emu) == row + 3 * size, f"raw byte {raw(emu)} != {row + 3 * size}")
    # 5-choice property <-> strength + size
    combos = {0: (rows[0], None), 1: (rows[1], 0), 2: (rows[2], 0), 3: (rows[1], 1), 4: (rows[2], 1)}
    for c, (row, size) in combos.items():
        emu.call(L.SET, G.PROP_C, c, count=50_000_000)
        check(emu.call(L.RAW_GET, G.PROP_C, 0, 0, 7) == c == emu.call(L.READ_PROPERTY, G.PROP_C, 0), f"choice {c}")
        check(emu.call(L.RAW_GET, 0x31, 0, 0, 7) == row, f"choice {c} strength")
        if size is not None:
            check(emu.call(L.RAW_GET, G.PROP, 0, 0, 7) == size, f"choice {c} size")
        check(emu.call(0x00F22778, G.PROP_C, c, 0, 1) == c, "convert identity")
    emu.call(L.SET, G.PROP_C, 5, count=50_000_000)
    check(emu.call(L.RAW_GET, G.PROP_C, 0, 0, 7) == 4, "choice 5 rejected")
    for g, row in enumerate(rows):                                  # stock GRAIN + size -> choice
        for size in (0, 1):
            emu.call(L.SET, 0x31, row, count=50_000_000)
            emu.call(L.SET, G.PROP, size, count=50_000_000)
            want = 0 if g == 0 else g + 2 * size
            check(emu.call(L.RAW_GET, G.PROP_C, 0, 0, 7) == want, f"grain {g} size {size} -> choice {want}")
    emu.call(L.SET, 0x31, rows[1], count=50_000_000)           # WEAK
    emu.call(L.SET, G.PROP, 1, count=50_000_000)               # LARGE
    emu.call(L.SET, G.PROP, 2, count=50_000_000)               # out of range: ignored
    check(emu.call(L.RAW_GET, G.PROP, 0, 0, 7) == 1, "size 2 rejected")
    check(emu.call(0x00F22778, G.PROP, 1, 0, 1) == 1, "convert identity")
    emu.call(0x00F211E8, 8, 4, 0, count=200_000_000)            # COPY current -> C5
    check(emu.call(L.RAW_GET, G.PROP, 0, 0, 4) == 1 and emu.call(L.RAW_GET, 0x31, 0, 0, 4) == rows[1], "C5 keeps WEAK/LARGE")
    emu.call(L.SET, G.PROP, 0, count=50_000_000)
    emu.call(L.SET, 0x31, rows[0], count=50_000_000)
    emu.call(0x00F211E8, 4, 8, 0, count=200_000_000)            # recall C5
    check(emu.call(L.RAW_GET, G.PROP, 0, 0, 7) == 1 and emu.call(L.RAW_GET, 0x31, 0, 0, 7) == rows[1], "recall C5")
    # dirty check: live == C5, then change only the size
    check(emu.call(0x01CCF4A4, 7, 0, 4, 0, count=200_000_000) == 0, "identical slot not dirty")
    emu.call(L.SET, G.PROP, 0, count=50_000_000)
    check(emu.call(0x01CCF4A4, 7, 0, 4, 0, count=200_000_000) == 1, "size-only change is dirty")
    av = _emu(image)[0]
    check(av.call(L.AVAILABLE, G.PROP_C, 0) == av.call(L.AVAILABLE, 0x31, 0), "availability like GRAIN")
    # recipes: GRAIN SIZE from "grain_size"
    for r in builtin:
        raw_j = dict(r["raw"], **r["raw"].get("overrides", {}).get("xprocessor4", {}))
        check((r["record"][12] >> 7) == (1 if raw_j.get("grain_size") == "large" else 0), f"{r['file']} size bit")

    # ---- engine sites, run on the real code ----
    table = struct.unpack("<60h", image[info["grain"]["table"]:info["grain"]["table"] + 120])
    stock_table = info["grain"]["table"]

    def cpu():
        u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        u.mem_map(0, 0x04000000)
        u.mem_write(0, image)
        u.mem_map(0x10000000, 0x100000)
        u.reg_write(UC_ARM_REG_SP, 0x100F0000)
        return u

    def run(u, start, stops, stubs=()):
        def hook(uc, addr, _s, _d):
            if addr in stubs:
                uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            elif addr in stops:
                uc.emu_stop()
        u.hook_add(UC_HOOK_CODE, hook)
        u.emu_start(start, 0xFFFFFFF0, count=200000)
        return u.reg_read(UC_ARM_REG_PC)

    S5, S4 = 0x10001000, 0x10002000
    # G1: capture gather keeps 0..2, decodes combined values
    for v, want in ((0, 0), (1, 1), (2, 2), (3, 0), (4, 1), (5, 2), (7, 0)):
        u = cpu()
        u.mem_write(S5 + 0x728, bytes([v]))
        u.mem_write(S4 + 0xFA, b"\xEE")
        u.reg_write(UC_ARM_REG_R5, S5)
        u.reg_write(UC_ARM_REG_R4, S4)
        pc = run(u, G.G1_GATHER, {0x01E137E8})
        check(pc == 0x01E137E8 and u.mem_read(S4 + 0xFA, 1)[0] == want, f"G1 {v}")
    # G3: size flag = live GRAIN SIZE when the grain is on
    for strength in (0, 1, 2):
        for size in (0, 1):
            e2, _ = _emu(image)
            e2.call(L.SET, G.PROP, size, count=50_000_000)
            u = e2.u
            u.mem_write(S4 + 0x124, bytes([strength]))
            u.mem_write(S4 + 0x138, b"\xEE")
            u.reg_write(UC_ARM_REG_R4, S4)
            u.reg_write(UC_ARM_REG_R6, 0)
            u.reg_write(UC_ARM_REG_SP, 0x100F0000 if False else u.reg_read(UC_ARM_REG_SP))
            pc = run(u, G.G3_COPY, {G.G3_RESUME})
            check(pc == G.G3_RESUME and u.mem_read(S4 + 0x138, 1)[0] == (size if strength else 0)
                  and u.reg_read(UC_ARM_REG_R6) == 0, f"G3 strength {strength} size {size}")
    # G4: strength term; LARGE -> X-T4 table (0 for the first two passes), SMALL -> stock path
    for size in (0, 1):
        for strength in (0, 1, 2):
            for r8 in range(4):
                for sl in range(3):
                    u = cpu()
                    u.mem_write(S5 + 0x138, bytes([size]))
                    u.mem_write(S5 + 0x124, bytes([strength]))
                    u.reg_write(UC_ARM_REG_R5, S5)
                    u.reg_write(UC_ARM_REG_R8, r8)
                    u.reg_write(UC_ARM_REG_R10, sl)
                    pc = run(u, G.G4_STRENGTH, {G.G4_RESUME}, stubs={G.G4_CONVERT})
                    got = u.reg_read(UC_ARM_REG_R0) & 0xFFFFFFFF
                    i = 20 * sl + 5 * r8 + strength
                    if size:
                        want = 0 if r8 < 2 else table[i] & 0xFFFFFFFF
                    else:
                        want = struct.unpack_from("<H", image, G.STOCK_GRAIN_TABLE + 2 * i)[0]
                    check(pc == G.G4_RESUME and got == want, f"G4 size {size} s {strength} r8 {r8} sl {sl}: {got:#x} {want:#x}")
    # G5: LARGE writes 0x30/0x1C/0x0C and returns; SMALL continues the stock code
    for size in (0, 1, 2):
        u = cpu()
        u.mem_write(S5 + 0x138, bytes([size]))
        u.mem_write(S5 + 0x58, b"\x0D")
        u.mem_write(S4 + 0x1F4, b"\xEE\xEE\xEE")
        u.reg_write(UC_ARM_REG_R5, S5)
        u.reg_write(UC_ARM_REG_R4, S4)
        pc = run(u, G.G5_SIZE, {G.G5_RESUME, G.G5_EPILOGUE})
        if size == 1:
            check(pc == G.G5_EPILOGUE and bytes(u.mem_read(S4 + 0x1F4, 3)) == b"\x30\x1c\x0c", "G5 large")
        else:
            check(pc == G.G5_RESUME and u.reg_read(UC_ARM_REG_R3) == 0x0D and
                  bytes(u.mem_read(S4 + 0x1F4, 3)) == b"\xEE\xEE\xEE", f"G5 size {size}")
    print("  [PASS] GRAIN EFFECT 5 choices: texts, I.Q. + Cn lists, choice <-> strength/size in the grain byte "
          "(stock readers see 0..2), kept by C1..C7 copy/recall, dirty check, recipes; engine: gather, size "
          "flag, X-T4 large strength table (72 cases), large size bytes")
