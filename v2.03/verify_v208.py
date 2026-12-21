"""Checks for v2.08: LOAD RECIPE row in EDIT/SAVE CUSTOM SETTING -> Cn, rename on stock save (Unicorn)."""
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
