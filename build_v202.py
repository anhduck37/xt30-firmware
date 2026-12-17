"""Build and verify X-T30 FW 2.01 v2.02 (v1.0 Recipes + v2.01 0.5-Step Tone + v2.02 Smooth Skin).

Chains:
  1. Pinned xt30-sd-lab baseline (`XT30-SD\\ffboot.bin` + `XT30-SD\\ffinit.bin`)
  2. v1.0 (`install_custom_recipes`: C1-C7 FX Blue + WB Shift + EditCustom 2D WB Shift + Dirty Check)
  3. v2.01 (`install_tone_half_step`: 0.5-Step Highlight & Shadow -2.0..+4.0 + Q Menu GVFF icons)
  4. v2.02 (`install_smooth_skin`: Smooth Skin Effect OFF/WEAK/STRONG via ARMv7 NEON YUV422 filter)
  5. Strict byte-level diff check between v2.01 and v2.02
  6. Full Unicorn ARM/NEON verification:
     - v2.02 Smooth Skin (storage, recipes, menus, text, real NEON YUV422 filter)
     - v2.01 0.5-Step Tone (all 12 Unicorn subsystems incl. unstubbed UI:AUTOSET)
     - v1.0 Custom Recipes + FX Blue + AWB regressions (with v2.02 0x0689 menu cache ceiling)
     - Fast-loader ARM checksum verification
  7. Outputs `XT30-SD-v2.02\\ffboot.bin` and `XT30-SD-v2.02\\ffinit.bin`.
"""

from __future__ import annotations

import hashlib
import struct
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DEV_SITE = ROOT / ".dev-tools" / "site-packages"
ENGINE_DIR = ROOT / "xt30-sd-lab-main" / "generator" / "engine"
for p in (ROOT, DEV_SITE, ENGINE_DIR):
    if p.is_dir() and str(p) not in sys.path:
        sys.path.insert(0, str(p))

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

from build_v201 import (
    BASELINE_BOOT_SHA,
    BASELINE_DIR,
    BASELINE_INIT_SHA,
    repack_fastboot,
    sha256,
    unpack_fastboot,
    verify_fast_loader_arm,
    verify_regressions as verify_fx_awb_regressions,
)
from xt30_custom_recipes import (
    CUSTOM_COPY_FUNC,
    DIRTY_CHECK_FUNC,
    EDIT_CUSTOM_KELVIN_DESC,
    EDIT_CUSTOM_WB_DESC,
    FX_BLUE_PROP,
    FX_BLUE_SETTING,
    MAIN_SETTINGS_BASE,
    MAIN_SETTINGS_SIZE,
    MENU_CACHE_READ,
    REFRESH_PREVIEW,
    SHIFT_READ_B,
    SHIFT_READ_R,
    SHIFT_WRITE_B,
    SHIFT_WRITE_R,
    SHOOTING_MODE,
    CUSTOM_SLOTS_OFFSET,
    CUSTOM_SLOT_SIZE,
    CONVERT_CALLER,
    RAW_GET,
    RAW_SET,
    WB_PROPERTY,
    install_custom_recipes,
)
from xt30_film_memory import ARENAS, HOOK, MMU_CALL, branch_link
from xt30_smooth_skin import SMOOTH_SKIN_PROP, install_smooth_skin, verify_smooth_skin
from xt30_tone_half_step import install_tone_half_step, verify_tone_half_step


OUTPUT_DIR = ROOT / "XT30-SD-v2.02"


def verify_v202_diff(before: bytes, after: bytes, info: dict[str, object]) -> None:
    allowed_ranges = info["written_ranges"]
    allowed_words = info["patched_sites"]

    diffs: list[tuple[int, int]] = []
    i = 0
    n = len(before)
    while i < n:
        if before[i] != after[i]:
            j = i + 1
            while j < n and before[j] != after[j]:
                j += 1
            diffs.append((i, j))
            i = j
        else:
            i += 1

    for a, b in diffs:
        in_word = any(w <= a and b <= w + 4 for w in allowed_words)
        in_range = any(s <= a and b <= e for s, e in allowed_ranges)
        if not (in_word or in_range):
            raise ValueError(f"Unexpected v2.02 diff outside allowed ranges: {a:#x}..{b:#x}")

    sizes = ", ".join(f"{s:#x}:{e - s}B" for s, e in allowed_ranges)
    print(f"  [PASS] Strict v2.02 diff verified: {len(allowed_words)} patch sites | {sizes}")


def verify_custom_recipes_v202(image: bytearray) -> None:
    """Re-run v1.0 C1-C7 FX Blue + WB Shift + Dirty Check regressions with v2.02 0x0689 ceiling."""
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    emu.mem_map(0, len(image))
    emu.mem_write(0, bytes(image))
    if struct.unpack_from("<I", image, MMU_CALL)[0] == branch_link(MMU_CALL, HOOK):
        for start, end, permissions in ARENAS:
            emu.mem_protect(start, end - start, permissions)

    main_data_base = MAIN_SETTINGS_BASE + 0x10
    flash_main = bytearray(emu.mem_read(main_data_base, MAIN_SETTINGS_SIZE))
    flash_custom = bytearray(emu.mem_read(MAIN_SETTINGS_BASE + CUSTOM_SLOTS_OFFSET, 7 * CUSTOM_SLOT_SIZE))

    def emu_flash(uc: Uc, addr: int, _sz: int, _ud: object) -> None:
        if addr == 0x00FA2050:
            uc.mem_write(uc.reg_read(UC_ARM_REG_R0), bytes(flash_main))
        elif addr == 0x00FA1FA0:
            flash_main[:] = uc.mem_read(uc.reg_read(UC_ARM_REG_R0), MAIN_SETTINGS_SIZE)
        elif addr == 0x00FA1F04:
            slot = uc.reg_read(UC_ARM_REG_R1)
            flash_custom[slot * 256 : (slot + 1) * 256] = uc.mem_read(uc.reg_read(UC_ARM_REG_R0), 256)
        elif addr == 0x00FA209C:
            slot = uc.reg_read(UC_ARM_REG_R1)
            uc.mem_write(uc.reg_read(UC_ARM_REG_R0), bytes(flash_custom[slot * 256 : (slot + 1) * 256]))
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    for a in (0x00FA2050, 0x00FA1FA0, 0x00FA1F04, 0x00FA209C, REFRESH_PREVIEW):
        emu.hook_add(UC_HOOK_CODE, emu_flash, begin=a, end=a)

    def run(addr: int, args: tuple[int, ...] = (), end: int = 0x22000) -> int:
        emu.reg_write(UC_ARM_REG_SP, 0x21800)
        emu.reg_write(UC_ARM_REG_LR, end)
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            emu.reg_write(r, v)
        emu.emu_start(addr, end, count=120000)
        assert emu.reg_read(UC_ARM_REG_PC) == end and emu.reg_read(UC_ARM_REG_SP) == 0x21800
        return emu.reg_read(UC_ARM_REG_R0)

    def s16_32(x: int) -> int:
        return x - 0x100000000 if x >= 0x80000000 else x

    emu.mem_write(SHOOTING_MODE, bytes([0x24]))
    ui_for_slot = {run(CONVERT_CALLER, (0x2E, u, 0, 1)): u for u in range(16)}

    # Save & recall FX Blue + WB mode + R/B + Smooth Skin simultaneously across C1-C7
    recipes = [
        (0, 2, 2,  0, +4, -5),
        (1, 0, 1, 11, -2, +3),
        (2, 1, 0, 12, +3, -1),
        (3, 2, 2, 13, -3, +4),
    ]
    for slot, chrome, blue, wb_mode, sr, sb in recipes:
        assert run(RAW_SET, (0x32, chrome, 0, 7)) == 1
        assert run(RAW_SET, (FX_BLUE_PROP, blue, 0, 7)) == 1
        assert run(RAW_SET, (SMOOTH_SKIN_PROP, slot % 3, 0, 7)) == 1
        native = run(CONVERT_CALLER, (WB_PROPERTY, wb_mode, 3, 1))
        assert run(RAW_SET, (WB_PROPERTY, native, 0, 7)) == 1
        run(0x00FA1FEC)
        run(SHIFT_WRITE_R, (sr & 0xFFFFFFFF, wb_mode))
        run(SHIFT_WRITE_B, (sb & 0xFFFFFFFF, wb_mode))
        run(CUSTOM_COPY_FUNC, (8, ui_for_slot[slot], 0))

    for slot, chrome, blue, wb_mode, sr, sb in reversed(recipes):
        run(CUSTOM_COPY_FUNC, (ui_for_slot[slot], 8, 0))
        assert run(RAW_GET, (0x32, 0, 0, 7)) == chrome
        assert run(RAW_GET, (FX_BLUE_PROP, 0, 0, 7)) == blue
        assert emu.mem_read(FX_BLUE_SETTING, 1)[0] == blue
        assert run(RAW_GET, (SMOOTH_SKIN_PROP, 0, 0, 7)) == slot % 3
        got_wb = run(CONVERT_CALLER, (WB_PROPERTY, run(RAW_GET, (WB_PROPERTY, 0, 0, 7)), 1, 3))
        assert got_wb == wb_mode
        assert (s16_32(run(SHIFT_READ_R, (wb_mode,))), s16_32(run(SHIFT_READ_B, (wb_mode,)))) == (sr, sb)

    # Dirty check detects FX Blue-only & WB Shift-only changes through chained ss_dirty_hook
    run(CUSTOM_COPY_FUNC, (ui_for_slot[0], 8, 0))
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 0
    assert run(RAW_SET, (FX_BLUE_PROP, 1, 0, 7)) == 1
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 1
    assert run(RAW_SET, (FX_BLUE_PROP, 2, 0, 7)) == 1
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 0
    run(SHIFT_WRITE_R, (5, 0))
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 1
    run(SHIFT_WRITE_R, (4, 0))
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 0

    # Menu cache accepts 0x684 & 0x689, rejects 0x68A
    out_buf = 0x20800
    for prop, exp in ((FX_BLUE_PROP, 1), (SMOOTH_SKIN_PROP, 1), (0x068A, 0)):
        idx = run(0x00F21390, (0x49,))
        slot_addr = 0x018C2A28 + idx * 0x2C
        entry = bytearray(0x2C)
        struct.pack_into("<BBH", entry, 0, 0, 0, 0x49)
        struct.pack_into("<H", entry, 0x0C, prop)
        emu.mem_write(slot_addr, bytes(entry))
        assert run(MENU_CACHE_READ, (0x49, 0, out_buf)) == exp


def main() -> int:
    print("1/7  Verify pinned xt30-sd-lab baseline...")
    base_boot = (BASELINE_DIR / "ffboot.bin").read_bytes()
    base_init = (BASELINE_DIR / "ffinit.bin").read_bytes()
    assert sha256(base_boot) == BASELINE_BOOT_SHA, "Baseline ffboot.bin SHA-256 mismatch"
    assert sha256(base_init) == BASELINE_INIT_SHA, "Baseline ffinit.bin SHA-256 mismatch"
    baseline_full, segments, _ = unpack_fastboot(base_boot, base_init)
    print(f"  [PASS] Unpacked {len(baseline_full):,} bytes across {len(segments)} segments.")

    print("2/7  Install v1.0 (Custom Recipes) & v2.01 (0.5-Step Highlight/Shadow)...")
    v10_full = bytearray(baseline_full)
    install_custom_recipes(v10_full)
    v201_full = bytearray(v10_full)
    v201_info = install_tone_half_step(v201_full)
    print("  [PASS] Installed v1.0 + v2.01 cleanly.")

    print("3/7  Install v2.02 (Smooth Skin Effect OFF/WEAK/STRONG via ARMv7 NEON YUV422)...")
    v202_full = bytearray(v201_full)
    v202_info = install_smooth_skin(v202_full)
    verify_v202_diff(bytes(v201_full), bytes(v202_full), v202_info)

    print("4/7  Run v2.02 Unicorn verification suite (Storage, Recipes, Menus, Real NEON YUV422)...")
    verify_smooth_skin(v202_full, v202_info)

    print("5/7  Run v2.01 Unicorn regression suite (all 12 subsystems incl. unstubbed UI:AUTOSET)...")
    verify_tone_half_step(v202_full, bytes(baseline_full), v201_info)

    print("6/7  Run v1.0 Custom Recipes + FX Blue + AWB Priority regressions in Unicorn...")
    verify_custom_recipes_v202(v202_full)
    verify_fx_awb_regressions(v202_full)
    print("  [PASS] v1.0 Custom Recipes, FX Blue, WB Shift & AWB Priority regressions passed!")

    print("7/7  Repack fast-boot pair & verify ARM fast-loader in Unicorn...")
    new_boot, new_init = repack_fastboot(bytes(v202_full), base_init, segments)
    verify_fast_loader_arm(new_init, bytes(v202_full), new_boot)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "ffboot.bin").write_bytes(new_boot)
    (OUTPUT_DIR / "ffinit.bin").write_bytes(new_init)
    print(f"\nDONE! v2.02 output written to: {OUTPUT_DIR}")
    print(f"  ffboot.bin: {len(new_boot):,} bytes | SHA-256: {sha256(new_boot)}")
    print(f"  ffinit.bin: {len(new_init):,} bytes | SHA-256: {sha256(new_init)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
