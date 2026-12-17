"""Build and verify X-T30 2.01 SD-Boot v2.01 (Nhom 1 v4 + 0.5-Step Highlight/Shadow Tone -2.0..+4.0)."""

from __future__ import annotations

import hashlib
import struct
import sys
from pathlib import Path

MOD_DIR = Path(__file__).resolve().parent
ENGINE_DIR = MOD_DIR / "generator" / "engine"
if (MOD_DIR / ".dev-tools" / "site-packages").exists():
    sys.path.insert(0, str(MOD_DIR / ".dev-tools" / "site-packages"))
sys.path.insert(0, str(ENGINE_DIR))

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

from xt30_custom_recipes import (
    FX_BLUE_PROP,
    FX_BLUE_SETTING,
    RAW_GET,
    RAW_SET,
    WB_PROPERTY,
    install_custom_recipes,
    verify_custom_recipes,
)
from xt30_tone_half_step import (
    AVAILABLE,
    CONVERT_TABLE_PTRS,
    ICON_LOADERS,
    ICON_RENDER_LIMITS,
    ISP_CONV_HL_CMP,
    ISP_CONV_SH_CMP,
    ISP_SET_HL_CMP,
    ISP_SET_SH_CMP,
    ISP_TONE_CURVE,
    MENU_DESCS_HL_TEXT,
    MENU_DESCS_SH_TEXT,
    MENU_DESC_Q_HL,
    MENU_DESC_Q_SH,
    MODE_VALID,
    PROP_HIGHLIGHT,
    PROP_SHADOW,
    RAW_DEV_GET_HL_JTBL,
    RAW_DEV_GET_SH_JTBL,
    RAW_DEV_SET_HL_DEFAULT,
    RAW_DEV_SET_SH_DEFAULT,
    TEXT_ACCESSORS,
    TEXT_GATES,
    TEXT_LIMITS,
    install_tone_half_step,
    verify_tone_half_step,
)

BASELINE_DIR = MOD_DIR / "XT30-SD"
OUTPUT_DIR = MOD_DIR / "XT30-SD-v2.01"

BASELINE_BOOT_SHA = "562a73fea51e1da7045bf6f9f728cd7bebb8decb94793dfd08ad5eaee751ab9f"
BASELINE_INIT_SHA = "dfcfa28f6248f8b616a38ca786d0342c93a5b3094510f00987fdcfa346a0994b"

TABLE = 0x3E10
ZERO_LOOP = 0x3F00
HEADER_OFFSET = 0x4784
HEADER = struct.Struct("<III")
WORD = struct.Struct("<I")
SEGMENT = struct.Struct("<II")
PROGRAM = 0xFFF10000
WORKSPACE = 0x03DB0000


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fast_checksum(data: bytes) -> int:
    total = 0
    for (word,) in WORD.iter_unpack(data):
        total = (word + ((total << 1) | (total >> 31))) & 0xFFFFFFFF
    return total


def unpack_fastboot(boot: bytes, init: bytes) -> tuple[bytearray, list[tuple[int, int]], int]:
    length, expected_csum, alloc = HEADER.unpack_from(init, HEADER_OFFSET)
    if length != len(boot) or alloc != WORKSPACE:
        raise ValueError(f"Unexpected fastboot header: length={length}, alloc={alloc:#x}")
    if fast_checksum(boot) != expected_csum:
        raise ValueError("Baseline fastboot checksum mismatch")

    segments = []
    total_size = None
    for off in range(TABLE, ZERO_LOOP, SEGMENT.size):
        addr, amount = SEGMENT.unpack_from(init, off)
        if amount == 0:
            total_size = addr
            break
        segments.append((addr, amount))
    if total_size is None:
        raise ValueError("Missing segment terminator in ffinit.bin")

    image = bytearray(total_size)
    cursor = 0
    for addr, amount in segments:
        image[addr : addr + amount] = boot[cursor : cursor + amount]
        cursor += amount
    if cursor != len(boot):
        raise ValueError("Segment table length does not match ffboot.bin")
    return image, segments, total_size


def repack_fastboot(image: bytes, base_init: bytes, segments: list[tuple[int, int]]) -> tuple[bytes, bytes]:
    small = bytearray()
    for addr, amount in segments:
        small.extend(image[addr : addr + amount])
    csum = fast_checksum(small)
    new_init = bytearray(base_init)
    HEADER.pack_into(new_init, HEADER_OFFSET, len(small), csum, WORKSPACE)

    restored, _, _ = unpack_fastboot(bytes(small), bytes(new_init))
    if restored != image:
        raise ValueError("Repacked fastboot image does not restore identically to patched full image!")
    return bytes(small), bytes(new_init)


def verify_fast_loader_arm(loader: bytes, padded: bytes, small: bytes) -> None:
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    emu.mem_map(0, len(padded))
    emu.mem_write(0, padded)
    emu.mem_map(PROGRAM, (len(loader) + 0xFFF) & ~0xFFF)
    emu.mem_write(PROGRAM, loader)
    emu.mem_map(WORKSPACE + 0x8000, 0x1000)

    emu.reg_write(UC_ARM_REG_SP, WORKSPACE + 0x8F00)
    stop = PROGRAM + 0x4000
    emu.reg_write(UC_ARM_REG_LR, stop)
    emu.emu_start(PROGRAM + 0x3DD8, stop, count=20_000_000)
    assert emu.reg_read(UC_ARM_REG_PC) == stop
    arm_csum = emu.reg_read(UC_ARM_REG_R0)
    _, hdr_csum, _ = HEADER.unpack_from(loader, HEADER_OFFSET)
    if arm_csum != hdr_csum or arm_csum != fast_checksum(small):
        raise ValueError(f"Fast-loader ARM checksum mismatch: arm={arm_csum:#x}, hdr={hdr_csum:#x}")
    print(f"  [PASS] Fast-loader ARM checksum verified in Unicorn: {arm_csum:#010x}")


def verify_v201_diff(before: bytes, after: bytes, info: dict[str, object]) -> None:
    allowed_ranges = [
        info["ro_range"],
        info["rx1_range"],
        info["rx2_range"],
    ]
    allowed_words = [
        RAW_GET, RAW_SET, MODE_VALID, AVAILABLE,
        CONVERT_TABLE_PTRS + PROP_HIGHLIGHT * 4,
        CONVERT_TABLE_PTRS + PROP_SHADOW * 4,
        ISP_CONV_HL_CMP, ISP_CONV_SH_CMP,
        ISP_SET_HL_CMP, ISP_SET_SH_CMP, ISP_TONE_CURVE,
        RAW_DEV_SET_HL_DEFAULT, RAW_DEV_SET_SH_DEFAULT,
        *TEXT_GATES, *TEXT_LIMITS,
        *(site + 4 for site, _ in TEXT_ACCESSORS),
        *ICON_RENDER_LIMITS,
    ]
    for check, ptr_at, _ in ICON_LOADERS:
        allowed_words.extend((check, ptr_at, ptr_at + 4))
    for jtbl in (RAW_DEV_GET_HL_JTBL, RAW_DEV_GET_SH_JTBL):
        for k in range(6):
            idx = (35 - 10 * k) + 20
            allowed_words.append(jtbl + idx * 4)
    for desc, _, _ in (*MENU_DESCS_HL_TEXT, *MENU_DESCS_SH_TEXT, MENU_DESC_Q_HL, MENU_DESC_Q_SH):
        allowed_words.extend((desc + 20, desc + 24))

    diffs = []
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
            raise ValueError(f"Unexpected v2.01 diff outside allowed ranges: {a:#x}..{b:#x}")
    ro_sz = info["ro_range"][1] - info["ro_range"][0]
    rx1_sz = info["rx1_range"][1] - info["rx1_range"][0]
    rx2_sz = info["rx2_range"][1] - info["rx2_range"][0]
    print(f"  [PASS] Strict v2.01 diff verified: {len(allowed_words)} patch sites, RO={ro_sz}B, RX1={rx1_sz}B, RX2={rx2_sz}B")


def verify_regressions(image: bytearray) -> None:
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    emu.mem_map(0, len(image))
    emu.mem_write(0, bytes(image))

    saved_chrome = b"\x00"
    backup_byte = 0x017BFF79

    def stub(uc: Uc, addr: int, _sz: int, _ud: object) -> None:
        nonlocal saved_chrome
        if addr == 0x00FA2050:
            uc.mem_write(backup_byte, saved_chrome)
        elif addr == 0x00FA1FA0:
            saved_chrome = bytes(uc.mem_read(backup_byte, 1))
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    for a in (0x01029CDC, 0x00FA2050, 0x00FA1FA0, 0x00FA1F04, 0x00FA1FEC):
        emu.hook_add(UC_HOOK_CODE, stub, begin=a, end=a)

    def run(addr: int, args: tuple[int, ...] = (), end: int = 0x22000) -> int:
        emu.reg_write(UC_ARM_REG_SP, 0x23800)
        emu.reg_write(UC_ARM_REG_LR, end)
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            emu.reg_write(r, v)
        emu.emu_start(addr, end, count=20000)
        assert emu.reg_read(UC_ARM_REG_PC) == end
        return emu.reg_read(UC_ARM_REG_R0)

    for chrome in range(3):
        run(0x01CD917C, (0x32, chrome))
        for blue in range(3):
            run(0x01CD917C, (FX_BLUE_PROP, blue))
            assert run(0x01CE34A4, (0x32, 0)) == chrome
            assert run(0x01CE34A4, (FX_BLUE_PROP, 0)) == blue
            assert emu.mem_read(FX_BLUE_SETTING, 1)[0] == blue
            run(0x01D15690, (0x20000, chrome))
            assert emu.mem_read(0x20055, 1)[0] == chrome + 3 * blue

    for bank in range(7):
        for mode in (0, 12, 13):
            assert run(RAW_SET, (WB_PROPERTY, mode, bank, 7)) == 1
            assert run(RAW_GET, (WB_PROPERTY, bank, 0, 7)) == mode


def main() -> int:
    print("1/6  Verify pinned xt30-sd-lab baseline...")
    base_boot = (BASELINE_DIR / "ffboot.bin").read_bytes()
    base_init = (BASELINE_DIR / "ffinit.bin").read_bytes()
    assert sha256(base_boot) == BASELINE_BOOT_SHA, "Baseline ffboot.bin SHA-256 mismatch"
    assert sha256(base_init) == BASELINE_INIT_SHA, "Baseline ffinit.bin SHA-256 mismatch"
    baseline_full, segments, _ = unpack_fastboot(base_boot, base_init)
    print(f"  [PASS] Unpacked {len(baseline_full):,} bytes across {len(segments)} segments.")

    print("2/6  Install v1.0 (Nhom 1 v4: C1-C7 FX Blue + WB Shift + EditCustom 2D WB Shift)...")
    v4_full = bytearray(baseline_full)
    install_custom_recipes(v4_full)
    print("  [PASS] Installed v1.0 cleanly.")

    print("3/6  Install v2.01 (0.5-Step Highlight & Shadow Tone -2.0..+4.0)...")
    v201_full = bytearray(v4_full)
    info = install_tone_half_step(v201_full)
    verify_v201_diff(bytes(v4_full), bytes(v201_full), info)
    print(f"  [INFO] Q Menu GVFF icon sizes: {info['q_icon_sizes']}")

    print("4/6  Run v2.01 Unicorn verification suite (10 subsystems)...")
    verify_tone_half_step(v201_full, bytes(baseline_full), info)

    print("5/6  Run v1.0 (Nhom 1 v4) + FX Blue + AWB Priority regression suites in Unicorn...")
    verify_custom_recipes(v201_full)
    verify_regressions(v201_full)
    print("  [PASS] All 8 Nhom 1 v4 tests + FX Blue + AWB Priority regressions passed!")

    print("6/6  Repack fast-boot pair & verify ARM fast-loader in Unicorn...")
    new_boot, new_init = repack_fastboot(bytes(v201_full), base_init, segments)
    verify_fast_loader_arm(new_init, bytes(v201_full), new_boot)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "ffboot.bin").write_bytes(new_boot)
    (OUTPUT_DIR / "ffinit.bin").write_bytes(new_init)
    print(f"\nDONE! v2.01 output written to: {OUTPUT_DIR}")
    print(f"  ffboot.bin: {len(new_boot):,} bytes | SHA-256: {sha256(new_boot)}")
    print(f"  ffinit.bin: {len(new_init):,} bytes | SHA-256: {sha256(new_init)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
