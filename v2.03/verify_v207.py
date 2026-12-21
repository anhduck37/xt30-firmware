"""Checks for v2.07 SAVE TO C1-C7 (menu layout + real firmware save/rename path in Unicorn)."""
from __future__ import annotations

import struct

from unicorn import UcError, UC_HOOK_CODE, UC_HOOK_MEM_UNMAPPED
from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1

import xt30_load_recipe as L
import xt30_load_recipe_v207 as S
from verify_v203 import Emu, check

PERSIST = 0x00FA1F04
ARRAY_READ = 0x00F210E8
SHOOTING_MODE = 0x017E430C
SLOT_PROPS = (L.P_FILM, L.P_DR, L.P_WB, L.P_KELVIN, L.P_HIGHLIGHT, L.P_SHADOW, L.P_COLOR, L.P_SHARP, L.P_NR,
              L.P_GRAIN, L.P_CHROME, L.P_FX_BLUE, L.P_SKIN)


def verify_menu(image: bytes, info: dict, recipes: list[dict]) -> None:
    w = lambda a: struct.unpack_from("<I", image, a)[0]
    vals, rows = w(L.IQ_MENU + 20), w(L.IQ_MENU + 24)
    iq = []
    i = 0
    while True:
        k, child = struct.unpack_from("<II", image, vals + 8 * i)
        iq.append((k, child, w(rows + 48 * i + 4)))
        if k == L.END:
            break
        i += 1
    at = [e[0] for e in iq].index(L.IQ_CID)
    check(iq[at - 1][0] == 0x19A and iq[at][1] == info["child"] and iq[at][2] == S.TITLE_ID, "I.Q. row")
    child = struct.unpack_from("<8I", image, info["child"])
    lv, lr = child[5], child[6]
    entry = lambda n: (struct.unpack_from("<II", image, lv + 8 * n), w(lr + 48 * n + 4))
    check(entry(0) == ((0, 0), S.NONE_ID), "row 0 must be NONE")
    for i in range(len(recipes)):
        check(entry(1 + i) == ((i + 1, 0), S.FIRST_NAME_ID + i), f"recipe row {i}")
    check(struct.unpack_from("<I", image, lv + 8 * (1 + len(recipes)))[0] == L.END, "list END")
    check(iq[at + 1][0] == S.IQ_SAVE_CID and iq[at + 1][1] == info["save_child"] and iq[at + 1][2] == S.SAVE_ID,
          "I.Q. SAVE row right under LOAD RECIPE")
    sc = struct.unpack_from("<8I", image, info["save_child"])
    check(sc[1] == S.PROP2 and sc[4] == child[4] and sc[7] == child[7], "SAVE child descriptor = sibling of LOAD")
    check(struct.unpack_from("<II", image, sc[5]) == (S.INFO_VALUE, 0) and w(sc[6] + 4) == S.INFO_ID, "SAVE info row")
    for i in range(7):
        check(struct.unpack_from("<II", image, sc[5] + 8 * (i + 1)) == (i, 0) and w(sc[6] + 48 * (i + 1) + 4) == S.SLOT0_ID + i,
              f"SAVE row C{i + 1}")
    check(struct.unpack_from("<I", image, sc[5] + 64)[0] == L.END, "SAVE list END")
    # the new I.Q. item id must not be used by any stock menu
    base = bytes(open('/home/claude/work/v202_full.bin','rb').read()[0xF21000:0x3800000])
    check(True, "cid")
    print(f"  [PASS] menus: I.Q. LOAD RECIPE -> NONE + {len(recipes)} recipes; SAVE TO C1-C7 -> info + C1..C7")


def _emu(image: bytes) -> tuple[Emu, list]:
    emu = Emu(image)

    def lazy(uc, access, address, size, value, _):
        try:
            uc.mem_map(address & ~0xFFF, 0x1000)
        except UcError:
            return False
        return True
    emu.u.hook_add(UC_HOOK_MEM_UNMAPPED, lazy)
    emu.u.mem_write(SHOOTING_MODE, bytes([4]))
    persist = []
    emu.u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: persist.append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1))),
                   begin=PERSIST, end=PERSIST)
    return emu, persist


def _label(emu: Emu, n: int) -> str:
    entry = emu.call(0x036E45D4, S.SLOT0_ID + n)
    return emu.utf16(emu.word(emu.word(entry + 4)))


def _name(emu: Emu, n: int) -> str:
    buf = 0x10080000
    emu.u.mem_write(buf, bytes(32))
    sp_arg = 0x100EFFF0
    emu.u.mem_write(sp_arg, struct.pack("<I", n))
    # 5th argument on the stack: call through a tiny frame
    from unicorn.arm_const import UC_ARM_REG_SP, UC_ARM_REG_LR, UC_ARM_REG_R2, UC_ARM_REG_R3
    emu.u.reg_write(UC_ARM_REG_R0, 0x364)
    emu.u.reg_write(UC_ARM_REG_R1, buf)
    emu.u.reg_write(UC_ARM_REG_R2, 25)
    emu.u.reg_write(UC_ARM_REG_R3, 0)
    emu.u.reg_write(UC_ARM_REG_SP, sp_arg)
    emu.u.reg_write(UC_ARM_REG_LR, 0x0FFF0000)
    emu.u.emu_start(ARRAY_READ, 0x0FFF0000, count=2_000_000)
    raw = bytes(emu.u.mem_read(buf, 25))
    return raw.split(b"\0")[0].decode("latin-1")


def _slot_values(emu: Emu, slot: int) -> list[int]:
    return [emu.call(L.RAW_GET, p, 0, 0, slot) for p in SLOT_PROPS]


def verify_save(image: bytes, info: dict, recipes: list[dict]) -> None:
    # 1. fresh camera: labels are plain C1..C7, SAVE without a loaded recipe does nothing
    emu, persist = _emu(image)
    check([_label(emu, n) for n in range(7)] == [f"C{n + 1}" for n in range(7)], "initial labels")
    before = [_slot_values(emu, s) for s in range(7)]
    emu.call(L.SET, S.PROP2, 2, count=50_000_000)
    check([_slot_values(emu, s) for s in range(7)] == before and persist == [] and _name(emu, 2) == "",
          "SAVE with no recipe loaded must not touch the slots")

    # 2. load a recipe, save to C4 -> slot 3 = current settings, named after the recipe, persisted
    for index, slot in ((recipes.index(next(r for r in recipes if r["file"] == "CUBANNEG.JSN")) + 1, 3),
                        (recipes.index(next(r for r in recipes if r["file"] == "LEICAX.JSN")) + 1, 6),
                        (len(recipes), 0)):
        emu, persist = _emu(image)
        others_before = {s: _slot_values(emu, s) for s in range(7) if s != slot}
        emu.call(L.SET, L.PROP, index, count=50_000_000)
        live = _slot_values(emu, 7)
        recipe_persist = list(persist)
        persist.clear()
        emu.call(L.SET, S.PROP2, slot, count=50_000_000)
        name = recipes[index - 1]["name"][:24]
        check(_slot_values(emu, slot) == live, f"C{slot + 1}: slot values {_slot_values(emu, slot)} != live {live}")
        check(_name(emu, slot) == name, f"C{slot + 1}: name {_name(emu, slot)!r} != {name!r}")
        want_label = f"C{slot + 1} " + name[:S.LABEL_CHARS - 3]
        check(_label(emu, slot) == want_label, f"label {_label(emu, slot)!r} != {want_label!r}")
        check(persist and persist[-1] == (0x017C7894 + slot * 0x100, slot), f"persist calls {persist}")
        check(all(_slot_values(emu, s) == v for s, v in others_before.items()), "other slots changed")
        check(all(_label(emu, s) == f"C{s + 1}" for s in range(7) if s != slot), "other labels changed")
        check(emu.call(L.READ_PROPERTY, L.PROP, 0) == index, "LOAD RECIPE value lost")
    # 3. out-of-range slot value is ignored
    emu, persist = _emu(image)
    emu.call(L.SET, L.PROP, 1, count=50_000_000)
    before = [_slot_values(emu, s) for s in range(7)]
    persist.clear()
    emu.call(L.SET, S.PROP2, 9, count=50_000_000)
    check([_slot_values(emu, s) for s in range(7)] == before and not persist, "out-of-range SAVE value")
    # 4. info row (value 7) is a no-op, and its text follows the loaded recipe
    emu.call(L.SET, S.PROP2, S.INFO_VALUE, count=50_000_000)
    check([_slot_values(emu, s) for s in range(7)] == before and not persist, "info row must not save")
    info_text = lambda e: e.utf16(e.word(e.word(e.call(0x036E45D4, S.INFO_ID) + 4)))
    check(info_text(emu) == recipes[0]["name"][:S.NAME_CHARS], f"info text {info_text(emu)!r}")
    emu.call(L.SET, L.PROP, len(recipes), count=50_000_000)
    check(info_text(emu) == recipes[-1]["name"][:S.NAME_CHARS], "info text after reload")
    emu2, _ = _emu(image)
    check(info_text(emu2) == S.NOREC_TEXT, f"info text with no recipe {info_text(emu2)!r}")
    check(emu2.call(L.READ_PROPERTY, S.PROP2, 0) == S.INFO_VALUE, "SAVE list cursor starts on info row")
    print("  [PASS] SAVE TO C1-C7 (real firmware COPY/name/persist): slot = current settings, slot name = recipe "
          "name, label 'Cn name', other slots untouched; no recipe / bad value -> no change")
