"""Unicorn checks for v2.03 LOAD RECIPE (run by build_v203.py)."""

from __future__ import annotations

import struct

from unicorn import Uc, UcError, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_FP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8,
    UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_R11, UC_ARM_REG_SP,
)

import xt30_load_recipe as L

STOP = 0x0FFF0000
STACK = 0x10000000
ARGS = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3)
SAVED = (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_R9,
         UC_ARM_REG_R10, UC_ARM_REG_R11)


class Emu:
    def __init__(self, image: bytes):
        self.u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        size = (len(image) + 0xFFFFF) & ~0xFFFFF
        self.u.mem_map(0, size + 0x400000)
        self.u.mem_write(0, bytes(image))
        self.u.mem_map(STOP, 0x10000)
        self.u.mem_map(STACK, 0x100000)
        self.stubs: dict[int, callable] = {}
        self.u.hook_add(UC_HOOK_CODE, self._hook)

    def _hook(self, uc, address, size, _):
        fn = self.stubs.get(address)
        if fn is not None:
            ret = fn(uc)
            if ret is not None:
                uc.reg_write(UC_ARM_REG_R0, ret & 0xFFFFFFFF)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    def call(self, address: int, *args: int, count: int = 500_000) -> int:
        for reg, value in zip(ARGS, args):
            self.u.reg_write(reg, value & 0xFFFFFFFF)
        self.u.reg_write(UC_ARM_REG_SP, STACK + 0xF0000)
        self.u.reg_write(UC_ARM_REG_FP, STACK + 0xF0000)
        self.u.reg_write(UC_ARM_REG_LR, STOP)
        self.u.emu_start(address, STOP, count=count)
        return self.u.reg_read(UC_ARM_REG_R0)

    def word(self, at: int) -> int:
        return struct.unpack("<I", self.u.mem_read(at, 4))[0]

    def utf16(self, at: int) -> str:
        out = []
        while True:
            c = struct.unpack("<H", self.u.mem_read(at, 2))[0]
            if c == 0:
                return "".join(out)
            out.append(chr(c))
            at += 2


def check(cond: bool, message: str) -> None:
    if not cond:
        raise AssertionError(message)


def verify_diff(before: bytes, after: bytes, info: dict) -> None:
    allowed = set()
    for start, end in info["written"]:
        allowed.update(range(start, end))
    for site in info["patched"]:
        allowed.update(range(site, site + 4))
    changed = [i for i in range(len(before)) if before[i] != after[i]] if len(before) < 0 else None
    # fast diff: compare in 4 KiB pages, then bytes inside differing pages
    bad = []
    for page in range(0, len(before), 4096):
        if before[page:page + 4096] != after[page:page + 4096]:
            for i in range(page, min(page + 4096, len(before))):
                if before[i] != after[i] and i not in allowed:
                    bad.append(i)
    check(not bad, f"Unexpected byte changes at {[hex(b) for b in bad[:8]]}")
    print("  [PASS] byte diff limited to new code/data and the listed hook words")


def verify_text(after: bytes, recipes: list[dict], info: dict) -> None:
    emu = Emu(after)
    expected = {L.TITLE_ID: L.TITLE, L.NONE_ID: L.NONE}
    for i, r in enumerate(recipes):
        expected[L.FIRST_NAME_ID + i] = r["name"]
    for text_id, label in expected.items():
        entry = emu.call(0x036E45D4, text_id)
        check(entry == info["entries"] + 8 * (text_id - L.TITLE_ID), f"text {text_id:#x} entry {entry:#x}")
        check(emu.utf16(emu.word(emu.word(entry + 4))) == label, f"text {text_id:#x} label")
        check(emu.call(0x036E4354, text_id) == 1, f"text {text_id:#x} line count")
        check(emu.call(0x036E4568, text_id) == 540, f"text {text_id:#x} width")
    for text_id, label in ((0x106C, info.get("skin_title", "SMOOTH SKIN EFFECT")), (0x1063, "COLOR CHROME FX BLUE"),
                           (0x105B, "CLASSIC Neg."), (0x1064, "WHITE PRIORITY")):
        entry = emu.call(0x036E45D4, text_id)
        check(emu.utf16(emu.word(emu.word(entry + 4))) == label, f"old text {text_id:#x} broken")
    print(f"  [PASS] text IDs {L.TITLE_ID:#x}..{info['last_id']:#x} resolve; v2.02 texts unchanged")


def verify_property(before: bytes, after: bytes, info: dict) -> None:
    emu = Emu(after)
    count = info["count"]
    for value in (0, 1, count // 2, count):
        check(emu.call(L.RAW_SET, L.PROP, value, 0, 7) == 1, "RAW_SET failed")
        check(emu.call(L.RAW_GET, L.PROP, 0, 0, 7) == value, "RAW_GET mismatch")
        check(emu.call(L.READ_PROPERTY, L.PROP, 0) == value, "READ_PROPERTY mismatch")
    emu.call(L.RAW_SET, L.PROP, count + 5, 0, 7)
    check(emu.call(L.RAW_GET, L.PROP, 0, 0, 7) == 0, "out-of-range value not cleared")
    for frm, to in ((0, 1), (0, 3), (1, 0), (0, 2)):
        for value in (0, 7, count):
            check(emu.call(L.CONVERT, L.PROP, value, frm, to) == value, "convert not identity")
            check(emu.u.mem_read(L.CONVERT_ERROR, 1)[0] == 0, "convert error flag set")
    emu.call(L.CONVERT, L.PROP, count + 1, 0, 1)
    check(emu.u.mem_read(L.CONVERT_ERROR, 1)[0] == 1, "convert accepted out-of-range value")

    old = Emu(before)
    for prop, value, frm, to in ((0x30D, 2, 0, 4), (0x2EF, 21, 0, 4), (0x311, 11, 0, 4), (0x284, 4, 0, 4),
                                 (0x689, 2, 0, 3), (0x684, 1, 0, 3), (0x286, 9, 0, 4)):
        check(Emu(after).call(L.CONVERT, prop, value, frm, to) == old.call(L.CONVERT, prop, value, frm, to),
              f"convert changed for {prop:#x}")
    for prop in (0x689, 0x684, 0x30D):
        a, b = Emu(after), Emu(before)
        check(a.call(L.RAW_SET, prop, 1, 0, 7) == b.call(L.RAW_SET, prop, 1, 0, 7), f"RAW_SET {prop:#x} changed")
        check(a.call(L.RAW_GET, prop, 0, 0, 7) == b.call(L.RAW_GET, prop, 0, 0, 7), f"RAW_GET {prop:#x} changed")
    print("  [PASS] property 0x68A storage/convert; other properties behave as in v2.02")


def run_dispatch(image: bytes, prop: int, value: int) -> tuple[list[tuple[int, int]], list, str]:
    emu = Emu(image)
    calls, saves = [], []

    def stub_set(uc):
        calls.append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))
        for reg in (UC_ARM_REG_R2, UC_ARM_REG_R3):           # clobber caller-saved regs like real code
            uc.reg_write(reg, 0xDEADBEEF)
        return 0

    def stub_save(uc):
        saves.append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1), uc.reg_read(UC_ARM_REG_R2)))
        return 1

    emu.stubs = {L.SET: stub_set, L.SAVE_PROPERTY: stub_save}
    marks = {L.SET_REFRESH: "refresh", L.SET_FINISH: "finish", 0x01CD920C: "stock-switch"}
    for reg, v in zip(SAVED, (prop, value, value, value, 0x88, 0x99, 0xAA, 0xBB)):
        emu.u.reg_write(reg, v)
    emu.u.reg_write(UC_ARM_REG_R3, prop - 0xA)
    emu.u.reg_write(UC_ARM_REG_R1, 0x652)
    sp = STACK + 0xF0000
    emu.u.reg_write(UC_ARM_REG_SP, sp)
    end = {"where": None}

    def stop_at(uc, address, size, _):
        if address in marks:
            end["where"] = marks[address]
            end["regs"] = [uc.reg_read(r) for r in SAVED] + [uc.reg_read(UC_ARM_REG_SP)]
            uc.emu_stop()
    emu.u.hook_add(UC_HOOK_CODE, stop_at)
    emu.u.emu_start(L.SET_DISPATCH, STOP, count=200_000)
    check(end["where"] is not None, "dispatch did not reach a known exit")
    if end["where"] != "stock-switch":
        check(end["regs"][:8] == [prop, value, value, value, 0x88, 0x99, 0xAA, 0xBB], "callee-saved regs corrupted")
        check(end["regs"][8] == sp, "stack pointer not restored")
    return calls, saves, end["where"]


def verify_dispatch(after: bytes, info: dict, recipes: list[dict]) -> None:
    for index, recipe in enumerate(recipes, start=1):
        calls, saves, where = run_dispatch(after, L.PROP, index)
        check(calls == recipe["ops"], f"{recipe['file']}: SET calls {calls} != {recipe['ops']}")
        check(saves == [(L.PROP, index, 0)] and where == "refresh", f"{recipe['file']}: bad finish")
    calls, saves, where = run_dispatch(after, L.PROP, 0)
    check(calls == [] and saves == [(L.PROP, 0, 0)] and where == "refresh", "NONE must not change settings")
    calls, saves, where = run_dispatch(after, L.PROP, info["count"] + 1)
    check(calls == [] and saves == [] and where == "finish", "out-of-range value must be ignored")
    calls, saves, where = run_dispatch(after, 0x30D, 3)
    check(calls == [] and where == "stock-switch", "other properties must reach the stock switch")
    calls, saves, where = run_dispatch(after, 0x689, 2)
    check(saves == [(0x689, 2, 0)] and where == "refresh", "Smooth Skin dispatch broken")
    print(f"  [PASS] SET dispatch: {len(recipes)} recipes issue exactly their SET(prop,row) lists; "
          "NONE/out-of-range/other props safe")


def verify_menu(after: bytes, info: dict, recipes: list[dict]) -> None:
    w = lambda a: struct.unpack_from("<I", after, a)[0]
    vals, rows = w(L.IQ_MENU + 20), w(L.IQ_MENU + 24)
    entries = []
    i = 0
    while True:
        k, child = struct.unpack_from("<II", after, vals + 8 * i)
        entries.append((k, child, w(rows + 48 * i + 4)))
        if k == L.END:
            break
        i += 1
    cids = [e[0] for e in entries]
    at = cids.index(L.IQ_CID)
    check(cids[at - 1] == 0x19A and entries[at][2] == L.TITLE_ID and entries[at][1] == info["child"],
          "LOAD RECIPE row not below SMOOTH SKIN")
    check(len(entries) == 25, f"I.Q. menu has {len(entries) - 1} rows, expected 24 (v2.02 had 23)")
    child = struct.unpack_from("<8I", after, info["child"])
    check(child[1] == L.PROP and child[4] == L.IQ_MENU, "child descriptor")
    n = 0
    while struct.unpack_from("<I", after, child[5] + 8 * n)[0] != L.END:
        value = struct.unpack_from("<I", after, child[5] + 8 * n)[0]
        text = w(child[6] + 48 * n + 4)
        check(value == n and text == (L.NONE_ID if n == 0 else L.FIRST_NAME_ID + n - 1), f"list row {n}")
        n += 1
    check(n == len(recipes) + 1, "list length")
    print(f"  [PASS] I.Q. menu: 24 rows, LOAD RECIPE list with NONE + {len(recipes)} recipes")


def verify_all(before: bytes, after: bytes, info: dict, recipes: list[dict]) -> None:
    verify_diff(before, after, info)
    verify_text(after, recipes, info)
    verify_property(before, after, info)
    verify_dispatch(after, info, recipes)
    verify_menu(after, info, recipes)


# ---- end-to-end: run the REAL firmware SET path (no SET stub) and decode what got stored ----------
SHOOTING_MODE = 0x017E430C
SHIFT_READ_R, SHIFT_READ_B = 0x0102B980, 0x0102BC6C


def _conv(image: bytes, prop: int) -> list:
    return L.conversion_rows(image, prop)


def _signed(v: int) -> int:
    return v - (1 << 32) if v & 0x80000000 else v


def verify_real_set(after: bytes, recipes: list[dict], sources: dict) -> None:
    from unicorn import UC_HOOK_MEM_UNMAPPED

    def lazy_map(uc, access, address, size, value, _):
        try:
            uc.mem_map(address & ~0xFFF, 0x1000)
        except UcError:
            return False
        return True

    film_code = {}
    for name, code in L.FILM_CODES.items():
        film_code.setdefault(code, name)
    failures = []
    for index, recipe in enumerate(recipes, start=1):
        emu = Emu(after)
        emu.u.hook_add(UC_HOOK_MEM_UNMAPPED, lazy_map)
        emu.u.mem_write(SHOOTING_MODE, bytes([4]))
        emu.call(L.SET, L.PROP, index, count=50_000_000)
        read = lambda p: _signed(emu.call(L.READ_PROPERTY, p, 0))

        def engine(prop):
            stored = read(prop)
            rows = [r for r in _conv(after, prop) if r[0] == stored]
            return rows[0][3] if rows else None

        data = sources[recipe["file"]]
        got = {
            "film": engine(L.P_FILM),
            "dr": engine(L.P_DR),
            "wb": engine(L.P_WB),
            "highlight": engine(L.P_HIGHLIGHT),
            "shadow": engine(L.P_SHADOW),
            "color": engine(L.P_COLOR),
            "sharp": engine(L.P_SHARP),
            "nr": engine(L.P_NR),
            "grain": engine(L.P_GRAIN),
            "chrome": engine(L.P_CHROME),
            "fx_blue": read(L.P_FX_BLUE),
            "skin": read(L.P_SKIN),
            "recipe": read(L.PROP),
        }
        wb_rows = [r for r in _conv(after, L.P_WB) if r[0] == read(L.P_WB)]
        wb_index = wb_rows[0][2] if wb_rows else 0
        got["shift_r"] = _signed(emu.call(SHIFT_READ_R, wb_index))
        got["shift_b"] = _signed(emu.call(SHIFT_READ_B, wb_index))
        if data.get("white_balance") == "kelvin":
            got["kelvin"] = engine(L.P_KELVIN)
        want = {
            "film": L.FILM_CODES[data["film_simulation"].strip().lower()],
            "dr": L.DR_CODES[data.get("dynamic_range", "dr100")],
            "wb": L.WB_CODES[data.get("white_balance", "auto")],
            "highlight": int(round(float(data.get("highlight", 0)) * 10)),
            "shadow": int(round(float(data.get("shadow", 0)) * 10)),
            "color": int(data.get("color", 0)) * 10,
            "sharp": int(data.get("sharpness", 0)) * 10,
            "nr": L.NR_CODES[int(data.get("high_iso_nr", 0))],
            "grain": L.LEVEL_CHROME["strong" if data.get("grain_roughness", "off") != "off" and data.get("grain_size") == "large" else data.get("grain_roughness", "off")],
            "chrome": L.LEVEL_CHROME[data.get("color_chrome_effect", "off")],
            "fx_blue": L.LEVEL_ROW[data.get("color_chrome_fx_blue", "off")],
            "skin": 1 if "Smooth Skin WEAK added" in recipe["notes"] else L.LEVEL_ROW[data.get("smooth_skin", "off")],
            "recipe": index,
            "shift_r": int(data.get("white_balance_red", 0)),
            "shift_b": int(data.get("white_balance_blue", 0)),
        }
        if data.get("white_balance") == "kelvin":
            want["kelvin"] = int(data["wb_kelvin"])
        diff = {k: (got.get(k), v) for k, v in want.items() if got.get(k) != v}
        if diff:
            failures.append((recipe["file"], diff))
    check(not failures, f"real SET mismatches: {failures[:4]}")
    print(f"  [PASS] REAL firmware SET path: all {len(recipes)} recipes store film, DR, WB(+K, shift R/B), "
          "tones, color, sharpness, NR, grain, CCE, FX Blue, Smooth Skin exactly as in the JSN files")
