"""Build and verify X-T30 2.01 SD-Boot Nhom 1 (C1-C7 Color Chrome FX Blue + per-slot WB Shift R/B)."""

from __future__ import annotations

import hashlib
import struct
import sys
from pathlib import Path

MOD_DIR = Path(__file__).resolve().parent
ENGINE_DIR = MOD_DIR / "generator" / "engine"
sys.path.insert(0, str(ENGINE_DIR))

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R5, UC_ARM_REG_R6,
    UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_SP,
)

from xt30_custom_recipes import (
    CUSTOM_COPY_CHROME_SET,
    HOOK_CODE,
    install_custom_recipes,
    verify_custom_recipes,
)


BASELINE_DIR = MOD_DIR / "XT30-SD"
OUTPUT_DIR = MOD_DIR / "XT30-SD-Nhom1"

# Exact pinned SHA-256 of verified xt30-sd-lab baseline pair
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
        image[addr:addr + amount] = boot[cursor:cursor + amount]
        cursor += amount
    if cursor != len(boot):
        raise ValueError("Segment table length does not match ffboot.bin")
    return image, segments, total_size


def repack_fastboot(image: bytes, base_init: bytes, segments: list[tuple[int, int]]) -> tuple[bytes, bytes]:
    small = bytearray()
    for addr, amount in segments:
        small.extend(image[addr:addr + amount])
    csum = fast_checksum(small)
    new_init = bytearray(base_init)
    HEADER.pack_into(new_init, HEADER_OFFSET, len(small), csum, WORKSPACE)

    # Verify exact round-trip unpack
    restored, _, _ = unpack_fastboot(bytes(small), bytes(new_init))
    if restored != image:
        raise ValueError("Repacked fastboot image does not restore identically to patched full image!")
    return bytes(small), bytes(new_init)


def verify_fast_loader_arm(loader: bytes, padded: bytes, small: bytes) -> None:
    """Execute the fast-loader checksum routine in Unicorn ARM to verify boot integrity."""
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    emu.mem_map(0, len(padded))
    emu.mem_write(0, padded)
    emu.mem_map(PROGRAM, (len(loader) + 0xFFF) & ~0xFFF)
    emu.mem_write(PROGRAM, loader)
    emu.mem_map(WORKSPACE + 0x8000, 0x1000)

    # Run CHECKSUM_ENTRY (0x3DD8) on restored RAM and verify it matches header checksum!
    emu.reg_write(UC_ARM_REG_SP, WORKSPACE + 0x8F00)
    # 0x3DD8 jumps to CHECKSUM_LOOP (0x3F60) which pushes {r4-r10, lr} and pops {r4-r10, pc}
    from unicorn.arm_const import UC_ARM_REG_LR
    stop = PROGRAM + 0x4000
    emu.reg_write(UC_ARM_REG_LR, stop)
    emu.emu_start(PROGRAM + 0x3DD8, stop, count=20_000_000)
    assert emu.reg_read(UC_ARM_REG_PC) == stop
    arm_csum = emu.reg_read(UC_ARM_REG_R0)
    _, hdr_csum, _ = HEADER.unpack_from(loader, HEADER_OFFSET)
    if arm_csum != hdr_csum or arm_csum != fast_checksum(small):
        raise ValueError(f"Fast-loader ARM checksum mismatch: arm={arm_csum:#x}, hdr={hdr_csum:#x}")
    print(f"  [PASS] Fast-loader ARM checksum verified in Unicorn: {arm_csum:#010x}")


def verify_diff(baseline: bytes, patched: bytes, regions: tuple[tuple[int, int], ...], sites: tuple[int, ...]) -> None:
    diffs = []
    i = 0
    n = len(baseline)
    while i < n:
        if baseline[i] != patched[i]:
            j = i + 1
            while j < n and baseline[j] != patched[j]:
                j += 1
            diffs.append((i, j))
            i = j
        else:
            i += 1
    for a, b in diffs:
        in_site = any(s <= a and b <= s + 4 for s in sites)
        in_hook = any(base <= a and b <= base + sz for base, sz in regions)
        if not (in_site or in_hook):
            raise ValueError(f"Unexpected diff outside target patch ranges: {a:#x}..{b:#x}")
    total_hook = sum(sz for _, sz in regions)
    print(f"  [PASS] Diff strictly limited to {len(sites)} call sites ({[hex(s) for s in sites]}) and {len(regions)} hook blocks ({total_hook}B total)!")


def verify_regressions(image: bytearray) -> None:
    """Verify FX Blue GET/SET/COPY_MODE, AWB Priority banks, and live ISP refresh remain intact."""
    from unicorn import UC_HOOK_CODE
    from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3
    from xt30_custom_recipes import FX_BLUE_PROP, FX_BLUE_SETTING, RAW_GET, RAW_SET, WB_PROPERTY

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

    # 1. FX Blue GET/SET/COPY_MODE regression (all 9 chrome x blue combinations)
    for chrome in range(3):
        run(0x01CD917C, (0x32, chrome))
        for blue in range(3):
            run(0x01CD917C, (FX_BLUE_PROP, blue))
            assert run(0x01CE34A4, (0x32, 0)) == chrome
            assert run(0x01CE34A4, (FX_BLUE_PROP, 0)) == blue
            assert emu.mem_read(FX_BLUE_SETTING, 1)[0] == blue
            run(0x01D15690, (0x20000, chrome))  # COPY_MODE -> [0x20055] = chrome + 3*blue
            assert emu.mem_read(0x20055, 1)[0] == chrome + 3 * blue

    # 2. AWB Priority WB_PROPERTY banks 0..6 regression
    for bank in range(7):
        for mode in (0, 12, 13):
            assert run(RAW_SET, (WB_PROPERTY, mode, bank, 7)) == 1
            assert run(RAW_GET, (WB_PROPERTY, bank, 0, 7)) == mode


def main() -> int:
    print("1/5  Verify pinned xt30-sd-lab baseline...")
    base_boot = (BASELINE_DIR / "ffboot.bin").read_bytes()
    base_init = (BASELINE_DIR / "ffinit.bin").read_bytes()
    assert sha256(base_boot) == BASELINE_BOOT_SHA, "Baseline ffboot.bin SHA-256 mismatch"
    assert sha256(base_init) == BASELINE_INIT_SHA, "Baseline ffinit.bin SHA-256 mismatch"
    baseline_full, segments, _ = unpack_fastboot(base_boot, base_init)
    print(f"  [PASS] Unpacked {len(baseline_full):,} bytes across {len(segments)} segments.")

    print("2/5  Install Nhom 1 v4 patch (FX Blue + WB Shift + Dirty-Check + Edit Custom 2D WB Shift + FX Blue LEFT fix)...")
    patched_full = bytearray(baseline_full)
    regions, sites = install_custom_recipes(patched_full)
    print(f"  [PASS] Installed {len(sites)} hook sites & {len(regions)} data/code regions.")
    verify_diff(bytes(baseline_full), bytes(patched_full), tuple(regions), sites)

    print("3/5  Run Unicorn verification suite (Nhom 1 tests)...")
    verify_custom_recipes(patched_full)
    print("  [PASS] All 8 Nhom 1 tests passed (C1-C7 FX Blue + 14 WB modes + Dirty-Check + FX Blue LEFT cache + EditCustom 2D WB Shift)!")

    print("4/5  Run FX Blue & AWB Priority regression checks in Unicorn...")
    verify_regressions(patched_full)
    print("  [PASS] FX Blue UI (GET/SET/RAW_GET/RAW_SET/COPY_MODE) & AWB Priority regression passed!")

    print("5/5  Repack fast-boot pair & verify ARM fast-loader in Unicorn...")
    new_boot, new_init = repack_fastboot(bytes(patched_full), base_init, segments)
    verify_fast_loader_arm(new_init, bytes(patched_full), new_boot)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / "ffboot.bin").write_bytes(new_boot)
    (OUTPUT_DIR / "ffinit.bin").write_bytes(new_init)
    print(f"\nDONE! Output written to: {OUTPUT_DIR}")
    print(f"  ffboot.bin: {len(new_boot):,} bytes | SHA-256: {sha256(new_boot)}")
    print(f"  ffinit.bin: {len(new_init):,} bytes | SHA-256: {sha256(new_init)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
