"""Build X-T30 FW 2.01 v2.07 = v2.06 + SAVE TO C1-C7 (with automatic slot naming).

Usage:
    python build_v204.py <v2.02 folder> <built-in FUJIMOD/RECIPES folder> <output folder> [<repo>]
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = Path(sys.argv[4]) if len(sys.argv) > 4 else HERE.parent / "ngunhunju" / "xt30-firmware"
sys.path[:0] = [str(HERE), str(REPO), str(REPO / "generator" / "engine")]

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE  # noqa: E402
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP  # noqa: E402

from build_v201 import repack_fastboot, unpack_fastboot, verify_fast_loader_arm  # noqa: E402
import xt30_load_recipe as L  # noqa: E402
import xt30_load_recipe_v208 as S  # noqa: E402
import verify_v203 as V  # noqa: E402
import xt30_fast_skin as F  # noqa: E402
import verify_fast_skin as VF  # noqa: E402

V202_BOOT = "0b0b20ef48b507e41b8fa0ce2a771c2a502535ff67b329836d24c99f571e3d53"
V202_INIT = "49bf184f80318d474a06a7fd2586858d9dbc4527ded7420bf87f3ae8047585d6"
ROM_OPEN, ROM_READ, ROM_CLOSE = 0xFFF02480, 0xFFF025E4, 0xFFF027D8


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


# ---- loader emulation with a fake card ------------------------------------------------------------
def run_loader(image: bytes, init: bytes, card: dict[str, bytes]) -> tuple[bytes, list[str]]:
    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    size = 0x04000000
    u.mem_map(0, size)
    u.mem_write(0, image)
    u.mem_map(0xFFF00000, 0x00030000)
    u.mem_write(S.PROGRAM, bytes(init))
    opened: dict[int, bytes] = {}
    log: list[str] = []

    def cstr(addr: int) -> str:
        out = bytearray()
        while True:
            b = u.mem_read(addr + len(out), 1)[0]
            if not b:
                return out.decode("latin-1")
            out.append(b)

    def hook(uc, address, _size, _):
        if address == ROM_OPEN:
            fh, name = uc.reg_read(UC_ARM_REG_R0), cstr(uc.reg_read(UC_ARM_REG_R1))
            log.append(name)
            data = card.get(name)
            if data is None:
                ret = 0x1234
            else:
                opened[fh] = data
                is_dir = name.strip("\\") == "RECIPES"
                uc.mem_write(fh + 0x10, struct.pack("<II", 0 if is_dir else len(data), 0))
                ret = 0
        elif address == ROM_READ:
            fh, dst, n, done = (uc.reg_read(r) for r in (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3))
            data = opened.get(fh, b"")[:n]
            uc.mem_write(dst, data)
            uc.mem_write(done, struct.pack("<I", len(data)))
            ret = 0
        elif address == ROM_CLOSE:
            opened.pop(uc.reg_read(UC_ARM_REG_R0), None)
            ret = 0
        elif address == S.BOOT_TARGET:
            uc.emu_stop()
            return
        else:
            return
        uc.reg_write(UC_ARM_REG_R0, ret)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    u.hook_add(UC_HOOK_CODE, hook)
    # enter exactly like the loader does: through the patched `bl` at BOOT_CALL
    u.reg_write(UC_ARM_REG_SP, 0xFFF11E60)
    u.emu_start(S.BOOT_CALL, 0, count=50_000_000)
    check(u.reg_read(UC_ARM_REG_PC) == S.BOOT_TARGET, "loader did not reach the firmware jump")
    check(u.reg_read(UC_ARM_REG_SP) <= 0xFFF11E60 and u.reg_read(UC_ARM_REG_SP) > 0xFFF11A60, "stack out of range")
    return bytes(u.mem_read(0, len(image))), log


def fat_dir(names: list[str], extras: bool = True) -> bytes:
    def entry(short: str, attr: int = 0x20) -> bytes:
        base, _, ext = short.partition(".")
        return base.ljust(8).encode() + ext.ljust(3).encode() + bytes([attr]) + bytes(20)
    out = entry(".", 0x10) + entry("..", 0x10)
    if extras:
        out += b"\xe5" + entry("OLDFILE.JSN")[1:]                # deleted
        out += b"\x41" + bytes(10) + b"\x0f" + bytes(20)          # long-name fragment
        out += entry("SUBDIR", 0x10) + entry("README.TXT")
    for n in names:
        out += entry(n)
    return out + bytes(32) + entry("AFTER.JSN")                  # entries after the end marker are ignored


def utf16_at(image: bytes, addr: int) -> str:
    out = []
    while True:
        c = struct.unpack_from("<H", image, addr)[0]
        if not c:
            return "".join(out)
        out.append(chr(c))
        addr += 2


def list_len(image: bytes, vals: int) -> int:
    n = 0
    while struct.unpack_from("<I", image, vals + 8 * n)[0] != L.END:
        n += 1
    return n - S.LIST_FIRST


def verify_loader(image: bytes, init: bytes, info: dict, builtin: list[dict], recipes_dir: Path) -> None:
    files = {r["file"]: (recipes_dir / r["file"]).read_bytes() for r in builtin}
    t = S.tables(image)
    rec_at = lambda img, i: img[info["records"] + 16 * i: info["records"] + 16 * (i + 1)]
    name_at = lambda img, i: utf16_at(img, info["names"] + S.NAME_STRIDE * i)

    # 1. empty card: nothing but the status text changes
    after, log = run_loader(image, init, {})
    diff = [i for i in range(L.RO_BASE, L.RO_LIMIT) if after[i] != image[i]]
    check(all(info["none_text"] <= i < info["none_text"] + 64 for i in diff), "empty card changed recipe data")
    check(after == image[:info["none_text"]] + after[info["none_text"]:info["none_text"] + 64] + image[info["none_text"] + 64:],
          "empty card changed memory outside the status text")
    check(utf16_at(after, info["none_text"]) == f"NONE (BUILT-IN {len(builtin)})", "status text (empty)")
    check(len(log) == 2 + S.CAP * 2, f"expected {2 + S.CAP * 2} open attempts, got {len(log)}")
    print(f"  [PASS] loader, empty card: built-in {len(builtin)} kept; status 'NONE (BUILT-IN {len(builtin)})'")

    # 2. all 54 FujiMod files as RECIPES\01..54 in built-in order -> identical records/names
    card = {f"RECIPES\\{i + 1:02d}.JSN": files[r["file"]] for i, r in enumerate(builtin)}
    after, log = run_loader(image, init, card)
    for i, r in enumerate(builtin):
        check(rec_at(after, i) == r["record"], f"{r['file']}: C record {rec_at(after, i).hex()} != {r['record'].hex()}")
        check(name_at(after, i) == r["name"], f"{r['file']}: C name {name_at(after, i)!r}")
    check(list_len(after, info["vals"]) == len(builtin), "list length after full card")
    check(utf16_at(after, info["none_text"]) == f"NONE (CARD {len(builtin)})", "status text (full)")
    check(after[S.COUNT_ADDR] == len(builtin), "count byte")
    print(f"  [PASS] loader parses all {len(builtin)} FujiMod JSN files exactly like the Python reference")

    # 3. folder listing (FujiMod 8.3 names, any order) -> sorted A-Z by recipe name
    card = {f"RECIPES\\{r['file']}": files[r["file"]] for r in builtin}
    card["RECIPES"] = fat_dir([r["file"] for r in reversed(builtin)])
    card["RECIPES\\BROKEN.JSN"] = b'{"name": "Broken", "film_simulation": '
    card["RECIPES"] += b""
    after, log = run_loader(image, init, card)
    for i, r in enumerate(builtin):
        check(rec_at(after, i) == r["record"] and name_at(after, i) == r["name"], f"dir mode slot {i}")
    check(list_len(after, info["vals"]) == len(builtin), "dir mode list length")
    check(utf16_at(after, info["none_text"]) == f"NONE (DIR {len(builtin)})", "dir status")
    check(not any("AFTER" in x or "OLDFILE" in x or "README" in x for x in log), "dir parser read junk entries")
    card2 = dict(card)
    card2["RECIPES"] = fat_dir([r["file"] for r in builtin[:3]] + ["BROKEN.JSN"])
    after, _ = run_loader(image, init, card2)
    check(list_len(after, info["vals"]) == 3 and utf16_at(after, info["none_text"]) == "NONE (DIR 3 +ERR)", "dir + broken")
    card3 = {"\\RECIPES": fat_dir(["CLASSCHR.JSN"], extras=False),
             "RECIPES\\CLASSCHR.JSN": (recipes_dir / "CLASSCHR.JSN").read_bytes()}
    after, _ = run_loader(image, init, card3)
    check(list_len(after, info["vals"]) == 1 and name_at(after, 0) == "Classic Chrome", "\\RECIPES spelling")
    print("  [PASS] loader folder mode: FAT entries listed (deleted/LFN/dirs/non-JSN/after-end skipped), A-Z sort")

    # 4. numbered fallback when the folder cannot be opened: gaps, bad files
    pick = [builtin[k] for k in (5, 0, 33, 12)]
    for pattern, status in (("RECIPES\\{:02d}.JSN", "CARD"), ("R{:02d}.JSN", "ROOT")):
        card = {pattern.format(n): files[r["file"]] for n, r in zip((2, 7, 8, 40), pick)}
        card[pattern.format(3)] = b'{"name": "Broken", "film_simulation": '
        card[pattern.format(4)] = b'{"name": "Nope", "film_simulation": "Kodachrome"}'
        card[pattern.format(5)] = b"{" + b" " * 9000 + b"}"
        after, _ = run_loader(image, init, card)
        check(list_len(after, info["vals"]) == 4, f"{pattern}: list length")
        for i, r in enumerate(pick):
            check(rec_at(after, i) == r["record"] and name_at(after, i) == r["name"], f"{pattern}: slot {i}")
        check(utf16_at(after, info["none_text"]) == f"NONE ({status} 4 +ERR)", f"{pattern}: status")
    many = {f"RECIPES\\{n:02d}.JSN": files[builtin[n % len(builtin)]["file"]].replace(
        b'"name": "', b'"name": "N%02d ' % n, 1) for n in range(1, 65)}
    after, _ = run_loader(image, init, many)
    check(list_len(after, info["vals"]) == 64 and name_at(after, 63).startswith("N64 "), "64-recipe card")
    custom = json.dumps({"name": "My Recipe", "film_simulation": "Classic Negative", "dynamic_range": "dr400",
                         "white_balance": "kelvin", "wb_kelvin": 5555, "white_balance_red": 3,
                         "white_balance_blue": -12, "highlight": -1.5, "shadow": 2.5, "color": 9,
                         "sharpness": -2, "high_iso_nr": -4, "grain_roughness": "weak", "grain_size": "large",
                         "color_chrome_effect": "strong", "color_chrome_fx_blue": "weak",
                         "clarity": -3}).encode()
    after, _ = run_loader(image, init, {"RECIPES\\01.JSN": custom})
    want = S.record_from(json.loads(custom), t)
    check(rec_at(after, 0) == want[1] and name_at(after, 0) == "My Recipe", "hand-written recipe")
    print("  [PASS] loader numbered fallback: gaps, broken/unknown/oversized skipped, 64 cap, clamping")


def main() -> int:
    base, recipes_dir, out = (Path(a) for a in sys.argv[1:4])
    boot, init = (base / "ffboot.bin").read_bytes(), (base / "ffinit.bin").read_bytes()
    if sha(boot) != V202_BOOT or sha(init) != V202_INIT:
        raise SystemExit("Input is not the published v2.02 pair")
    image, segments, _ = unpack_fastboot(boot, init)
    before = bytes(image)

    # v2.10: Smooth Skin property becomes CLARITY; record byte 15 = clarity code
    import xt30_clarity as C
    import xt30_grain_size as G
    S.EXTRA_TEXTS = ["+5", "-5", "STRONG LARGE", "STRONG SMALL", "WEAK LARGE", "WEAK SMALL"]
    S.LAST_ID = S.FIRST_NAME_ID + S.CAP - 1 + len(S.EXTRA_TEXTS)
    S.CLARITY_PROP, S.CLARITY_RECORD = C.PROP, True
    base_id = S.FIRST_NAME_ID + S.CAP
    gs_texts = {n: base_id + 2 + i for i, n in enumerate(S.EXTRA_TEXTS[2:])}
    S.TABLE_HOOK = G.table_hook(gs_texts)
    S.GRAIN_SIZE_PROP, S.MENU_BOUND = G.PROP, G.PROP_C
    builtin = S.builtin_recipes(recipes_dir, before)
    info = S.install(image, builtin, HERE / "save" / "save_v208.c", out / "_save_build")
    code = C.build_code(HERE / "clarity" / "clarity.c", out / "_clarity_build")
    plus5, minus5 = S.FIRST_NAME_ID + S.CAP, S.FIRST_NAME_ID + S.CAP + 1
    cinfo = C.install(image, info, code, plus5, minus5, list_area=(0x014C3D40, 0x014C4130))
    ginfo = G.install(image, info, Path("/mnt/user-data/uploads/FWUP0024.DAT"))
    info.update(grain=ginfo, gs_texts=gs_texts, gs_children=dict(S.TABLE_HOOK.shared))
    print(f"GRAIN SIZE: code {ginfo['code']} B, X-T4 table at {ginfo['table']:#x}")
    info.update(clarity=cinfo, plus5=plus5, minus5=minus5, clarity_code=code, skin_title="CLARITY")
    print(f"CLARITY: code {[len(code[n]) for n in C.CODE_AREAS]} B, list at {cinfo['list_vals']:#x}, "
          f"RO end {cinfo['ro_end']:#x}")
    print(f"Firmware: {info['count']} built-in recipes, cap {S.CAP}, RO {info['ro_used']} B, RX {info['rx_used']} B")
    covered = [(a, a + n) for a, n in segments]
    for start, end in info["written"]:
        if not any(a <= start and end <= b for a, b in covered):
            raise SystemExit(f"{start:#x}..{end:#x} is outside the fast-boot segments")

    blob = S.build_loader(HERE / "loader_v210", out / "_loader_build", info, S.tables(before), len(builtin))
    new_init_base = S.patch_init(init, blob)
    print(f"Loader add-on: {len(blob)} B at {S.LOADER_BASE:#x} (limit {S.LOADER_LIMIT - S.LOADER_BASE} B)")

    # firmware checks (v2.03 suite, adapted to slots)
    recipes_v = [{"file": r["file"], "name": r["name"], "ops": r["ops"]} for r in builtin]
    V.verify_diff(before, image, info)
    V.verify_text(bytes(image), recipes_v, info)
    V.verify_property(before, bytes(image), dict(info, count=S.CAP))
    V.verify_dispatch(bytes(image), dict(info, count=S.CAP), recipes_v)
    import verify_v212 as V7
    V7.verify_menu(bytes(image), info, recipes_v)
    V7.verify_save(bytes(image), info, builtin)
    for i, r in enumerate(builtin):            # record -> ops equals v2.03-validated mapping
        ops203, _ = L.recipe_ops(before, dict(r["raw"], **r["raw"].get("overrides", {}).get("xprocessor4", {})))
        ops203 = [op for op in ops203 if op[0] != 0x689]
        raw = dict(r["raw"], **r["raw"].get("overrides", {}).get("xprocessor4", {}))
        cl = max(-5, min(5, int(raw.get("clarity", 0))))
        want = ops203 + [(0x689, cl if cl >= 0 else 5 - cl)]
        want = [(p, v & 0x7F) if p == L.P_GRAIN else (p, v) for p, v in want]
        g_rough = raw.get("grain_roughness") in ("weak", "strong")
        if g_rough and raw.get("grain_size") == "large":     # v2.03 mapped LARGE -> STRONG; now real size
            want = [(p, S.tables(before)["grain_rows"][S.LEVELS.index(raw["grain_roughness"])]) if p == L.P_GRAIN
                    else (p, v) for p, v in want]
        want.append((G.PROP, 1 if raw.get("grain_size") == "large" else 0))
        check(r["ops"] == want, f"{r['file']}: record ops {r['ops']} != {want}")
    print("  [PASS] all built-in records decode to the v2.03 SET lists (checked on camera), "
          "Smooth Skin replaced by CLARITY")

    verify_loader(bytes(image), bytes(new_init_base), info, builtin, recipes_dir)
    V7.verify_clarity(before, bytes(image), info, builtin)
    V7.verify_grain_size(before, bytes(image), info, builtin)

    new_boot, new_init = repack_fastboot(bytes(image), bytes(new_init_base), segments)
    verify_fast_loader_arm(new_init, bytes(image), new_boot)
    diff = [i for i in range(len(init)) if init[i] != new_init[i]]
    allowed = set(range(S.LOADER_BASE - S.PROGRAM, S.LOADER_BASE - S.PROGRAM + len(blob))) | \
        set(range(S.BOOT_CALL - S.PROGRAM, S.BOOT_CALL - S.PROGRAM + 4)) | set(range(0x4784, 0x4790))
    check(all(i in allowed for i in diff), f"unexpected ffinit changes at {[hex(i) for i in diff if i not in allowed][:5]}")
    print("  [PASS] ffinit.bin changes limited to the add-on area, the boot call and the fast-boot header")
    out.mkdir(parents=True, exist_ok=True)
    (out / "ffboot.bin").write_bytes(new_boot)
    (out / "ffinit.bin").write_bytes(new_init)
    print(f"ffboot.bin {len(new_boot)} B  sha256 {sha(new_boot)}")
    print(f"ffinit.bin {len(new_init)} B  sha256 {sha(new_init)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
