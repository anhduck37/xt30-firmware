"""Checks for v2.10 (v2.08c + CLARITY in place of Smooth Skin): LOAD RECIPE row in EDIT/SAVE CUSTOM SETTING -> Cn, rename on stock save (Unicorn)."""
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
    check(len(iq) == 23 + 1 + 1, "I.Q. has exactly one new row (no SAVE TO C1-C7)")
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
    check(len(ed) == 19 + 1 and ed[0][0] == 0, "Cn page: SAVE CURRENT SETTINGS first, one new row")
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
