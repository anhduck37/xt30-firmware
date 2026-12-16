"""Full C1-C7 Custom Recipe support on X-T30 2.01 (v4):
1. Color Chrome FX Blue (0x0684):
   - Saved/recalled/copied/reset cleanly across C1-C7 in 0x00FF20DC (with live cache 0x014D1100 sync).
   - Added as a native menu row right below Color Chrome Effect inside EDIT/SAVE CUSTOM SETTING -> C1-C7.
   - Fixes the pre-existing xt30-sd-lab UI/LEFT-arrow focus glitch in BOTH I.Q. and EDIT/SAVE CUSTOM SETTING
     by raising the 0x065D property ceiling in menu cache reader 0x00F21940 (0x00F219AC/A14/A7C) to 0x0684.
2. Per-Custom-Slot WB Shift (R, B) across all 14 WB modes (0..13):
   - Stored in +0x98..+0x9F of each 256B Custom Slot (persisted by stock 0x00FA1F04).
   - Recalled strictly AFTER 0x00FA1FEC commits all 28 properties (zero 31KB RAM clobbering).
   - Native 2D WB Shift (R/B) grid enabled directly inside EDIT/SAVE CUSTOM SETTING -> C1-C7 -> WHITE BALANCE
     (for all 13 WB modes AND all 31 Kelvin temperatures), with full RIGHT/OK descend and OK/BACK return to
     EditCustom state (8) without interfering with Shooting Menu WB Shift (state 0).
3. Edit/Save Custom Setting Dirty Check (0x01CCF4A4):
   - Extended so changing ONLY Color Chrome FX Blue or ONLY WB Shift (R/B) — whether edited inside
     EDIT/SAVE CUSTOM SETTING or loaded via SAVE CURRENT SETTINGS — triggers the "SAVE CHANGES?" prompt!
"""

from __future__ import annotations

import struct

from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

from xt30_film_memory import ARENAS, HOOK, MMU_CALL, branch_link
from xt30_film_modes import END, replace


_KS = Ks(KS_ARCH_ARM, KS_MODE_ARM)


def assemble(source: str, address: int) -> bytes:
    encoding, _ = _KS.asm(source, address)
    if not encoding:
        raise ValueError(f"Keystone failed to assemble at {address:#x}")
    return bytes(encoding)


# Verified X-T30 FW 2.01 code addresses
CUSTOM_COPY_FUNC = 0x00FF20DC
CUSTOM_COPY_CHROME_SET = 0x00FF23A4   # bl RAW_SET for prop 0x32 inside 0x00FF20DC
CUSTOM_COPY_COMMIT_LIVE = 0x00FF25FC  # bl 0x00FA1FEC at end of 0x00FF20DC when r4 == 7
RESTORE_BACKUP_COMMIT = 0x00FA2278    # bl 0x00FA1FEC at end of 0x00FA2260 (restore Live backup)
DIRTY_CHECK_FUNC = 0x01CCF4A4         # compares slot_a (r0) vs slot_b (r2)
DIRTY_CHECK_EXIT_BRANCH = 0x01CCFAE0  # b 0x01CCF500 at end of 0x01CCF4A4
DIRTY_CHECK_EPILOGUE = 0x01CCF500     # sub sp, fp, #0x14; pop {r4-r7, fp, pc}
COMMIT_MAIN_SETTINGS = 0x00FA1FEC
RAW_GET = 0x00FE4300
RAW_SET = 0x00FA55EC
CONVERT_CALLER = 0x00F22778
SHIFT_READ_R = 0x0102B980
SHIFT_READ_B = 0x0102BC6C
SHIFT_WRITE_R = 0x0102BF58
SHIFT_WRITE_B = 0x0102C19C
AVAILABLE = 0x01CEAC58
SHOOTING_MODE = 0x017E430C
REFRESH_PREVIEW = 0x01029CDC

# Verified X-T30 FW 2.01 UI state & menu handler addresses (v4)
MENU_CACHE_READ = 0x00F21940
MENU_CACHE_BOUNDS = (0x00F219AC, 0x00F21A14, 0x00F21A7C)  # movw r3, #0x65d (0xE300365D)
MENU_CUR_DESC_PTR = 0x01788C04
UI_STATE_BASE = 0x025B44F0            # [UI_STATE_BASE + 0x8E] = u16 UI state (0=ShootMenu, 8=EditCustom, 0xD=2D WB Shift)
UI_STATE_EDIT_CUSTOM = 8
UI_STATE_WB_SHIFT = 0x0D
MENU_GET_PROP = 0x00F22454
MENU_GET_VAL = 0x00F22484
MENU_SEND_CMD = 0x01CBCCD0
MENU_EXEC_PENDING = 0x01B249E8
UI_BUSY_CHECK = 0x01025704

# EditCustom RIGHT (0x01BC9AA4), EditCustom OK (0x01BCD324), State 0x0D OK (0x01BCDAD0) & BACK (0x01BD0250)
EDIT_RIGHT_WB_SITE = 0x01BC9CDC       # bl 0x00F22484 inside prop==0x284/0x285 branch
EDIT_RIGHT_KELVIN_SITE = 0x01BC9AF8   # bl 0x00F22454 right after 0x285 check
EDIT_RIGHT_DESCEND = 0x01BC9B08       # normal DESCEND (used for Kelvin mode==4)
EDIT_RIGHT_EPILOGUE = 0x01BC9AC4      # mov r0, r4; sub sp, fp, #8; pop {r4, fp, pc}
EDIT_OK_WB_SITE = 0x01BCD6A4          # bl 0x00F22484 inside prop==0x284/0x285 branch
EDIT_OK_DESCEND = 0x01BCD6B0          # normal DESCEND (used for Kelvin mode==4)
EDIT_OK_KELVIN_BRANCH = 0x01BCD484    # beq 0x01BCD7E0 inside prop==0x286 check
EDIT_OK_EPILOGUE = 0x01BCD344         # mov r0, r4; sub sp, fp, #8; pop {r4, fp, pc}
WB_SHIFT_OK_ENTRY = 0x01BCDAD0        # push {fp, lr}
WB_SHIFT_BACK_ENTRY = 0x01BD0250      # push {r4, r5, fp, lr}

# Verified X-T30 FW 2.01 menu descriptors (Edit/Save Custom Setting)
EDIT_CUSTOM_MENU = 0x013318FC         # CUSTOM_SAVE_PARAM (prop 0x2F)
EDIT_CUSTOM_VALS = 0x01331544         # 17 entries (16 + END)
EDIT_CUSTOM_ROWS = 0x013315CC         # 17 x 48B rows
EDIT_CUSTOM_CHROME_DESC = 0x0132C67C  # Color Chrome child in EditCustom
EDIT_CUSTOM_WB_DESC = 0x013313EC      # WB child in EditCustom (vals patched at 0x014BBDE0 by xt30-sd-lab)
EDIT_CUSTOM_KELVIN_DESC = 0x013313CC  # Kelvin child of EditCustom WB (31 temps + END at 0x01330CCC)
EDIT_CUSTOM_KELVIN_VALS = 0x01330CCC
SHOOT_WB_SHIFT_DESC = 0x01354F84      # Native 2D WB Shift (R/B) dialog descriptor (flags 0x70054, prop 0x315)
SHOOT_WB_SHIFT_R_DESC = 0x01354F64    # Native WB Shift R axis descriptor (prop 0x317)
SHOOT_WB_SHIFT_B_DESC = 0x013544F4    # Native WB Shift B axis descriptor (prop 0x331)

# Main RAM settings buffer & Custom Slot storage layout
MAIN_SETTINGS_BASE = 0x017BFCB0
MAIN_SETTINGS_SIZE = 0x7AD4
CUSTOM_SLOTS_OFFSET = 0x7BE4
CUSTOM_SLOT_SIZE = 0x100

# Verified xt30-sd-lab addresses
FX_BLUE_PROP = 0x0684
FX_BLUE_TITLE = 0x1063
FX_BLUE_SETTING = 0x014D1100
WB_PROPERTY = 0x0284
EDIT_CUSTOM_FX_BLUE_CID = 0x10        # Unused CID in CUSTOM_SAVE_PARAM (stock uses 0x00..0x0F)

# Unused RX code gaps inside ARENAS[0] (0x014B2000..0x014BC000, RX perm=5)
HOOK_CODE = 0x014B6E10     # 496B gap -> Hook 1 + Hook 3
HOOK_LIMIT = 0x014B7000
HOOK2_CODE = 0x014B62E0    # 288B gap -> Hook 2 (post-commit Recall WB Shift)
HOOK2_LIMIT = 0x014B6400
HOOK4_CODE = 0x014B50C0    # 320B gap -> Hook 4 (Edit Custom Dirty Check)
HOOK4_LIMIT = 0x014B5200
HOOK5_CODE = 0x014B8340    # 1520B gap (0x014B8340..0x014B8930) -> Hook 5 (EditCustom WB Shift UI handlers)
HOOK5_LIMIT = 0x014B8700

# Unused RO data gaps inside ARENAS[1] (0x014BC000..0x014D0000, RO perm=1)
RO_MENU_FX_BASE = 0x014C3D20   # 1416B gap -> EditCustom expanded menu (1040B)
RO_MENU_FX_LIMIT = 0x014C42A8
RO_MENU_WB_BASE = 0x014C3900   # 768B gap -> EditCustom WB Shift descriptors & vals (616B)
RO_MENU_WB_LIMIT = 0x014C3C00

# Unused 8-byte slot extension at +0x98..+0x9F inside each 256-byte Custom Slot buffer
SLOT_SHIFT_BASE = MAIN_SETTINGS_BASE + 0x7C7C  # 0x017C792C
SLOT_SHIFT_MAGIC = 0x31524257                  # "WBR1"


def _mov32(reg: str, value: int) -> str:
    return f"movw {reg}, #{value & 0xFFFF:#x}; movt {reg}, #{(value >> 16) & 0xFFFF:#x}"


def _install_edit_custom_menus(image: bytearray) -> tuple[list[tuple[int, int]], int, int]:
    """Add Color Chrome FX Blue row & 2D WB Shift (R/B) submenus to EDIT/SAVE CUSTOM SETTING."""
    written_ranges: list[tuple[int, int]] = []

    # --- A. Insert COLOR CHROME FX BLUE into EDIT/SAVE CUSTOM SETTING (0x013318FC) ---
    fx_buf = bytearray()

    def place_fx(data: bytes) -> int:
        fx_buf.extend(bytes((-len(fx_buf)) % 4))
        at = RO_MENU_FX_BASE + len(fx_buf)
        fx_buf.extend(data)
        return at

    vals = list(struct.iter_unpack("<II", image[EDIT_CUSTOM_VALS:EDIT_CUSTOM_ROWS]))
    if len(vals) != 17 or vals[7] != (0x07, EDIT_CUSTOM_CHROME_DESC) or vals[-1] != (END, 0):
        raise ValueError("Unexpected stock EDIT/SAVE CUSTOM SETTING menu table")
    rows = [bytearray(image[EDIT_CUSTOM_ROWS + i * 48:EDIT_CUSTOM_ROWS + (i + 1) * 48]) for i in range(len(vals))]

    # Clone Color Chrome child descriptor (0x0132C67C) with prop = 0x0684 (FX Blue)
    chrome_desc = list(struct.unpack_from("<8I", image, EDIT_CUSTOM_CHROME_DESC))
    if chrome_desc[1] != 0x32 or chrome_desc[4] != EDIT_CUSTOM_MENU:
        raise ValueError("Unexpected stock EditCustom Color Chrome descriptor")
    chrome_desc[1] = FX_BLUE_PROP
    fx_child_addr = place_fx(struct.pack("<8I", *chrome_desc))

    # Clone row[7] (Color Chrome Effect) and change title ID 0xB6D -> 0x1063 ("COLOR CHROME FX BLUE")
    fx_row = bytearray(rows[7])
    replace(fx_row, 8, 0x0B6D, FX_BLUE_TITLE)

    vals.insert(8, (EDIT_CUSTOM_FX_BLUE_CID, fx_child_addr))
    rows.insert(8, fx_row)

    new_vals_addr = place_fx(b"".join(struct.pack("<II", k, ch) for k, ch in vals))
    new_rows_addr = place_fx(b"".join(rows))

    if RO_MENU_FX_BASE + len(fx_buf) > RO_MENU_FX_LIMIT:
        raise ValueError(f"EditCustom FX menu data ({len(fx_buf)}B) exceeds RO gap")
    if any(image[RO_MENU_FX_BASE:RO_MENU_FX_BASE + len(fx_buf)]):
        raise ValueError("RO_MENU_FX_BASE region is occupied")
    image[RO_MENU_FX_BASE:RO_MENU_FX_BASE + len(fx_buf)] = fx_buf
    written_ranges.append((RO_MENU_FX_BASE, len(fx_buf)))

    replace(image, EDIT_CUSTOM_MENU + 20, EDIT_CUSTOM_VALS, new_vals_addr)
    replace(image, EDIT_CUSTOM_MENU + 24, EDIT_CUSTOM_ROWS, new_rows_addr)
    written_ranges.append((EDIT_CUSTOM_MENU + 20, 8))

    # --- B. Enable native 2D WB Shift (R/B) inside EDIT/SAVE CUSTOM SETTING -> WHITE BALANCE ---
    wb_buf = bytearray()

    def place_wb(data: bytes) -> int:
        wb_buf.extend(bytes((-len(wb_buf)) % 4))
        at = RO_MENU_WB_BASE + len(wb_buf)
        wb_buf.extend(data)
        return at

    def clone_wb_shift_dialog(parent_desc: int) -> int:
        # Clone 0x01354F84 (WB Shift dialog) + its R (0x01354F64) and B (0x013544F4) children
        shift_desc = list(struct.unpack_from("<8I", image, SHOOT_WB_SHIFT_DESC))
        r_desc = list(struct.unpack_from("<8I", image, SHOOT_WB_SHIFT_R_DESC))
        b_desc = list(struct.unpack_from("<8I", image, SHOOT_WB_SHIFT_B_DESC))
        if shift_desc[1] != 0x315 or r_desc[1] != 0x317 or b_desc[1] != 0x331:
            raise ValueError("Unexpected stock WB Shift dialog descriptors")

        # Reserve 32 bytes for shift_desc first so we know its exact address for R/B parent pointers
        wb_buf.extend(bytes((-len(wb_buf)) % 4))
        dialog_addr = RO_MENU_WB_BASE + len(wb_buf)
        wb_buf.extend(bytes(32))

        r_desc[4] = dialog_addr
        b_desc[4] = dialog_addr
        r_addr = place_wb(struct.pack("<8I", *r_desc))
        b_addr = place_wb(struct.pack("<8I", *b_desc))
        dialog_vals = place_wb(struct.pack("<6I", 0, r_addr, 1, b_addr, END, 0))

        shift_desc[4] = parent_desc
        shift_desc[5] = dialog_vals
        struct.pack_into("<8I", wb_buf, dialog_addr - RO_MENU_WB_BASE, *shift_desc)
        return dialog_addr

    wb_shift_custom_addr = clone_wb_shift_dialog(EDIT_CUSTOM_WB_DESC)
    wb_shift_kelvin_addr = clone_wb_shift_dialog(EDIT_CUSTOM_KELVIN_DESC)

    # Clone EditCustom WB values (currently at 0x014BBDE0, 15 entries: 0..13 + END)
    old_wb_vals_ptr = struct.unpack_from("<I", image, EDIT_CUSTOM_WB_DESC + 20)[0]
    wb_vals = list(struct.iter_unpack("<II", image[old_wb_vals_ptr:old_wb_vals_ptr + 15 * 8]))
    if len(wb_vals) != 15 or wb_vals[4] != (4, EDIT_CUSTOM_KELVIN_DESC) or wb_vals[-1] != (END, 0):
        raise ValueError("Unexpected EditCustom WB values table")
    new_wb_vals = [
        (k, EDIT_CUSTOM_KELVIN_DESC if k == 4 else (0 if k == END else wb_shift_custom_addr))
        for k, _ in wb_vals
    ]
    new_wb_vals_addr = place_wb(b"".join(struct.pack("<II", k, ch) for k, ch in new_wb_vals))

    # Clone EditCustom Kelvin values (31 temps + END at 0x01330CCC) so every Kelvin temp opens WB Shift too
    kelvin_vals = list(struct.iter_unpack("<II", image[EDIT_CUSTOM_KELVIN_VALS:EDIT_CUSTOM_KELVIN_VALS + 32 * 8]))
    if len(kelvin_vals) != 32 or kelvin_vals[-1] != (END, 0):
        raise ValueError("Unexpected EditCustom Kelvin values table")
    new_kelvin_vals = [
        (k, 0 if k == END else wb_shift_kelvin_addr)
        for k, _ in kelvin_vals
    ]
    new_kelvin_vals_addr = place_wb(b"".join(struct.pack("<II", k, ch) for k, ch in new_kelvin_vals))

    if RO_MENU_WB_BASE + len(wb_buf) > RO_MENU_WB_LIMIT:
        raise ValueError(f"EditCustom WB Shift data ({len(wb_buf)}B) exceeds RO gap")
    if any(image[RO_MENU_WB_BASE:RO_MENU_WB_BASE + len(wb_buf)]):
        raise ValueError("RO_MENU_WB_BASE region is occupied")
    image[RO_MENU_WB_BASE:RO_MENU_WB_BASE + len(wb_buf)] = wb_buf
    written_ranges.append((RO_MENU_WB_BASE, len(wb_buf)))

    replace(image, EDIT_CUSTOM_WB_DESC + 20, old_wb_vals_ptr, new_wb_vals_addr)
    replace(image, EDIT_CUSTOM_KELVIN_DESC + 20, EDIT_CUSTOM_KELVIN_VALS, new_kelvin_vals_addr)
    written_ranges.append((EDIT_CUSTOM_WB_DESC + 20, 4))
    written_ranges.append((EDIT_CUSTOM_KELVIN_DESC + 20, 4))

    return written_ranges, wb_shift_custom_addr, wb_shift_kelvin_addr


def install_custom_recipes(image: bytearray) -> tuple[list[tuple[int, int]], tuple[int, ...]]:
    """Install v4 C1-C7 FX Blue + per-slot WB Shift + Dirty Check + Edit Custom UI + FX Blue LEFT fix.

    Returns (all_written_regions, patched_call_sites).
    """
    exp_chrome = branch_link(CUSTOM_COPY_CHROME_SET, RAW_SET)
    exp_commit = branch_link(CUSTOM_COPY_COMMIT_LIVE, COMMIT_MAIN_SETTINGS)
    exp_restore = branch_link(RESTORE_BACKUP_COMMIT, COMMIT_MAIN_SETTINGS)
    exp_dirty = branch_link(DIRTY_CHECK_EXIT_BRANCH, DIRTY_CHECK_EPILOGUE) & ~0x01000000  # B (not BL)
    exp_edit_right_wb = branch_link(EDIT_RIGHT_WB_SITE, MENU_GET_VAL)
    exp_edit_right_k = branch_link(EDIT_RIGHT_KELVIN_SITE, MENU_GET_PROP)
    exp_edit_ok_wb = branch_link(EDIT_OK_WB_SITE, MENU_GET_VAL)
    exp_edit_ok_k = struct.unpack("<I", assemble("beq 0x01BCD7E0", EDIT_OK_KELVIN_BRANCH))[0]
    exp_wb_ok = 0xE92D4800     # push {fp, lr}
    exp_wb_back = 0xE92D4830   # push {r4, r5, fp, lr}
    exp_cache_bound = 0xE300365D  # movw r3, #0x65d

    for site, exp in (
        (CUSTOM_COPY_CHROME_SET, exp_chrome),
        (CUSTOM_COPY_COMMIT_LIVE, exp_commit),
        (RESTORE_BACKUP_COMMIT, exp_restore),
        (DIRTY_CHECK_EXIT_BRANCH, exp_dirty),
        (EDIT_RIGHT_WB_SITE, exp_edit_right_wb),
        (EDIT_RIGHT_KELVIN_SITE, exp_edit_right_k),
        (EDIT_OK_WB_SITE, exp_edit_ok_wb),
        (EDIT_OK_KELVIN_BRANCH, exp_edit_ok_k),
        (WB_SHIFT_OK_ENTRY, exp_wb_ok),
        (WB_SHIFT_BACK_ENTRY, exp_wb_back),
        *((a, exp_cache_bound) for a in MENU_CACHE_BOUNDS),
    ):
        actual = struct.unpack_from("<I", image, site)[0]
        if actual != exp:
            raise ValueError(f"Unexpected instruction at {site:#x}: {actual:#010x} != {exp:#010x}")

    # Install Edit/Save Custom Setting UI tables (RO arena)
    written_regions, wb_shift_custom_addr, wb_shift_kelvin_addr = _install_edit_custom_menus(image)

    # --- Hook 1 + Hook 3 in HOOK_CODE..HOOK_LIMIT (0x014B6E10..0x014B7000) ---
    blob1 = bytearray()

    def emit1(asm: str) -> int:
        at = HOOK_CODE + len(blob1)
        blob1.extend(assemble(asm, at))
        return at

    hook1 = emit1(f"""
        push {{r4, r5, r6, r7, r8, r9, r10, lr}}

        /* 1. Original RAW_SET(0x32, chrome_val, 0, r4) */
        bl {RAW_SET:#x}

        /* 2. Copy Color Chrome FX Blue (PROP = 0x0684) in pure RAM */
        cmp r6, #0
        movne r7, #0
        bne fx_set
        movw r0, #{FX_BLUE_PROP:#x}
        mov r1, #0
        mov r2, #0
        mov r3, r5
        bl {RAW_GET:#x}
        mov r7, r0
    fx_set:
        cmp r7, #2
        movhi r7, #0
        movw r0, #{FX_BLUE_PROP:#x}
        mov r1, r7
        mov r2, #0
        mov r3, r4
        bl {RAW_SET:#x}
        cmp r4, #7
        bne wb_meta
        {_mov32("ip", FX_BLUE_SETTING)}
        strb r7, [ip]

        /* 3. Pure-RAM WB Shift metadata: Reset / Save (7->0..6) / Copy (0..6->0..6) */
    wb_meta:
        {_mov32("ip", SHOOTING_MODE)}
        ldrb ip, [ip]
        cmp ip, #0x2c
        beq h1_done

        {_mov32("r8", SLOT_SHIFT_BASE)}
        {_mov32("r9", SLOT_SHIFT_MAGIC)}

        cmp r6, #0
        beq h1_save
        cmp r4, #6
        bhi h1_done
        add r0, r8, r4, lsl #8
        mov r1, #0
        str r1, [r0]
        str r1, [r0, #4]
        b h1_done

    h1_save:
        cmp r5, #7
        bne h1_copy
        cmp r4, #6
        bhi h1_done
        movw r0, #{WB_PROPERTY:#x}
        mov r1, #0
        mov r2, #0
        mov r3, #7
        bl {RAW_GET:#x}
        mov r1, r0
        movw r0, #{WB_PROPERTY:#x}
        mov r2, #1
        mov r3, #3
        bl {CONVERT_CALLER:#x}
        mov r10, r0
        cmp r10, #13
        bhi h1_done
        mov r0, r10
        bl {SHIFT_READ_R:#x}
        add r7, r0, #9
        cmp r7, #18
        movhi r7, #9
        mov r0, r10
        bl {SHIFT_READ_B:#x}
        add r0, r0, #9
        cmp r0, #18
        movhi r0, #9
        orr r7, r7, r0, lsl #8
        orr r7, r7, r10, lsl #16
        add r1, r8, r4, lsl #8
        str r9, [r1]
        str r7, [r1, #4]
        b h1_done

    h1_copy:
        cmp r5, #6
        cmpls r4, #6
        bhi h1_done
        add r0, r8, r5, lsl #8
        add r1, r8, r4, lsl #8
        ldr r2, [r0]
        ldr r3, [r0, #4]
        str r2, [r1]
        str r3, [r1, #4]

    h1_done:
        mov r0, #1
        pop {{r4, r5, r6, r7, r8, r9, r10, pc}}
    """)

    hook3 = emit1(f"""
        push {{r4, lr}}
        bl {COMMIT_MAIN_SETTINGS:#x}
        movw r0, #{FX_BLUE_PROP:#x}
        mov r1, #0
        mov r2, #0
        mov r3, #7
        bl {RAW_GET:#x}
        cmp r0, #2
        movhi r0, #0
        {_mov32("ip", FX_BLUE_SETTING)}
        strb r0, [ip]
        mov r0, #0
        pop {{r4, pc}}
    """)

    # --- Hook 2 in HOOK2_CODE..HOOK2_LIMIT (0x014B62E0..0x014B6400) ---
    hook2 = HOOK2_CODE
    blob2 = assemble(f"""
        push {{r4, r5, r6, r7, r8, r9, r10, lr}}

        bl {COMMIT_MAIN_SETTINGS:#x}

        cmp r6, #0
        bne h2_done
        cmp r5, #6
        bhi h2_done
        {_mov32("ip", SHOOTING_MODE)}
        ldrb ip, [ip]
        cmp ip, #0x2c
        beq h2_done

        {_mov32("r8", SLOT_SHIFT_BASE)}
        {_mov32("r9", SLOT_SHIFT_MAGIC)}
        add r1, r8, r5, lsl #8
        ldr r0, [r1]
        cmp r0, r9
        bne h2_done
        ldr r7, [r1, #4]
        and r0, r7, #0xff
        cmp r0, #18
        bhi h2_done
        lsr r1, r7, #8
        and r1, r1, #0xff
        cmp r1, #18
        bhi h2_done
        mov r7, r0
        mov r9, r1

        movw r0, #{WB_PROPERTY:#x}
        mov r1, #0
        mov r2, #0
        mov r3, #7
        bl {RAW_GET:#x}
        mov r1, r0
        movw r0, #{WB_PROPERTY:#x}
        mov r2, #1
        mov r3, #3
        bl {CONVERT_CALLER:#x}
        mov r10, r0
        cmp r10, #13
        bhi h2_done

        sub r0, r7, #9
        mov r1, r10
        bl {SHIFT_WRITE_R:#x}
        sub r0, r9, #9
        mov r1, r10
        bl {SHIFT_WRITE_B:#x}

    h2_done:
        mov r0, #0
        pop {{r4, r5, r6, r7, r8, r9, r10, pc}}
    """, hook2)

    # --- Hook 4 in HOOK4_CODE..HOOK4_LIMIT (0x014B50C0..0x014B5200) ---
    # Called via `b hook4` from 0x01CCFAE0 at end of dirty-check 0x01CCF4A4.
    # Live regs from 0x01CCF4A4: r0 = result of custom_name compare, r4 = slot_a (7),
    # r5 = slot_b (0..6), r6 = bank_a (0), r7 = bank_b (0).
    # Must preserve r4..r7 (or restore before branching to 0x01CCF500 which pops {r4-r7, fp, pc})
    # AND preserve r8-r10 since 0x01CCF4A4 did NOT save r8-r10!
    hook4 = HOOK4_CODE
    blob4 = assemble(f"""
        cmp r0, #0
        bne {DIRTY_CHECK_EPILOGUE:#x}
        push {{r4, r5, r6, r7, r8, r9, r10, lr}}

        /* A. Compare Color Chrome FX Blue (0x0684) between slot_a (r4) and slot_b (r5) */
        movw r0, #{FX_BLUE_PROP:#x}
        mov r1, r6
        mov r2, #0
        mov r3, r4
        bl {RAW_GET:#x}
        mov r8, r0
        movw r0, #{FX_BLUE_PROP:#x}
        mov r1, r7
        mov r2, #0
        mov r3, r5
        bl {RAW_GET:#x}
        cmp r0, r8
        bne h4_dirty

        /* B. Compare WB Shift (R, B) when slot_a == 7, slot_b <= 6, not Movie mode */
        cmp r4, #7
        bne h4_clean
        cmp r5, #6
        bhi h4_clean
        {_mov32("ip", SHOOTING_MODE)}
        ldrb ip, [ip]
        cmp ip, #0x2c
        beq h4_clean

        /* Get current Live wb_mode (0..13) and its live (R+9, B+9) */
        movw r0, #{WB_PROPERTY:#x}
        mov r1, #0
        mov r2, #0
        mov r3, #7
        bl {RAW_GET:#x}
        mov r1, r0
        movw r0, #{WB_PROPERTY:#x}
        mov r2, #1
        mov r3, #3
        bl {CONVERT_CALLER:#x}
        mov r10, r0
        cmp r10, #13
        bhi h4_clean
        mov r0, r10
        bl {SHIFT_READ_R:#x}
        add r8, r0, #9
        mov r0, r10
        bl {SHIFT_READ_B:#x}
        add r9, r0, #9

        /* Compare against stored (R+9, B+9) in slot r5 (defaulting to (9, 9) if no magic yet) */
        {_mov32("r0", SLOT_SHIFT_BASE)}
        {_mov32("r1", SLOT_SHIFT_MAGIC)}
        add r0, r0, r5, lsl #8
        ldr r2, [r0]
        cmp r2, r1
        bne h4_no_magic
        ldr r3, [r0, #4]
        and r2, r3, #0xff
        lsr r3, r3, #8
        and r3, r3, #0xff
        cmp r8, r2
        cmpeq r9, r3
        bne h4_dirty
        b h4_clean

    h4_no_magic:
        cmp r8, #9
        cmpeq r9, #9
        bne h4_dirty

    h4_clean:
        mov r0, #0
        b h4_exit
    h4_dirty:
        mov r0, #1
    h4_exit:
        pop {{r4, r5, r6, r7, r8, r9, r10, lr}}
        b {DIRTY_CHECK_EPILOGUE:#x}
    """, hook4)

    # --- Hook 5 in HOOK5_CODE..HOOK5_LIMIT (0x014B8340..0x014B8700) ---
    # Enables native 2D WB Shift (R/B) UI inside EDIT/SAVE CUSTOM SETTING -> WHITE BALANCE (and Kelvin),
    # and ensures State 0x0D OK/BACK return cleanly to EditCustom state (8) instead of ShootMenu state (0).
    blob5 = bytearray()

    def emit5(asm: str) -> int:
        at = HOOK5_CODE + len(blob5)
        blob5.extend(assemble(asm, at))
        return at

    # Shared helper: send DESCEND (0x16, 0x25), execute, and enter 2D WB Shift state (0x0D) if r0 in (-1, 2).
    # Returns result in r0 (and preserves caller's stack/fp).
    enter_wb_shift = emit5(f"""
        push {{r4, lr}}
        mov r1, #0x25
        mov r0, #0x16
        bl {MENU_SEND_CMD:#x}
        bl {MENU_EXEC_PENDING:#x}
        mov r4, r0
        cmn r0, #1
        cmpne r0, #2
        bne ews_ret
        {_mov32("r3", UI_STATE_BASE)}
        mov r2, #{UI_STATE_WB_SHIFT:#x}
        strh r2, [r3, #0x8e]
    ews_ret:
        mov r0, r4
        pop {{r4, pc}}
    """)

    # 5A-1: EditCustom RIGHT on WB (0x284/0x285): Kelvin (4) -> normal descend; all other 13 modes -> 2D WB Shift!
    hook5_edit_right_wb = emit5(f"""
        bl {MENU_GET_VAL:#x}
        cmp r0, #4
        beq {EDIT_RIGHT_DESCEND:#x}
        bl {enter_wb_shift:#x}
        mov r4, r0
        b {EDIT_RIGHT_EPILOGUE:#x}
    """)

    # 5A-2: EditCustom RIGHT on Kelvin (0x286): descend into 2D WB Shift (wb_shift_kelvin)!
    hook5_edit_right_k = emit5(f"""
        bl {MENU_GET_PROP:#x}
        movw r3, #0x286
        cmp r0, r3
        bne {EDIT_RIGHT_KELVIN_SITE + 4:#x}
        bl {enter_wb_shift:#x}
        mov r4, r0
        b {EDIT_RIGHT_EPILOGUE:#x}
    """)

    # 5B-1: EditCustom OK on WB (0x284/0x285): Kelvin (4) -> normal descend; all other 13 modes -> 2D WB Shift!
    hook5_edit_ok_wb = emit5(f"""
        bl {MENU_GET_VAL:#x}
        cmp r0, #4
        beq {EDIT_OK_DESCEND:#x}
        bl {enter_wb_shift:#x}
        mov r4, r0
        b {EDIT_OK_EPILOGUE:#x}
    """)

    # 5B-2: EditCustom OK on Kelvin (0x286): descend into 2D WB Shift (wb_shift_kelvin)!
    hook5_edit_ok_k = emit5(f"""
        bl {enter_wb_shift:#x}
        mov r4, r0
        b {EDIT_OK_EPILOGUE:#x}
    """)

    # 5C: State 0x0D (2D WB Shift) OK (0x01BCDAD0):
    # If current descriptor is our EditCustom WB Shift (custom or kelvin), ascend 2 or 3 levels and restore state 8!
    # Otherwise execute stock 0x01BCDAD0 untouched (Shoot Menu behavior).
    hook5_wb_ok = emit5(f"""
        {_mov32("r3", MENU_CUR_DESC_PTR)}
        ldr r0, [r3]
        {_mov32("r1", wb_shift_custom_addr)}
        cmp r0, r1
        moveq r2, #0x19
        beq wb_ok_edit
        {_mov32("r1", wb_shift_kelvin_addr)}
        cmp r0, r1
        moveq r2, #0x1a
        beq wb_ok_edit
        push {{fp, lr}}
        b {WB_SHIFT_OK_ENTRY + 4:#x}
    wb_ok_edit:
        push {{r4, fp, lr}}
        mov r4, r2
        mov r0, #0x61
        bl {UI_BUSY_CHECK:#x}
        cmp r0, #0
        movne r0, #0
        bne wb_ok_done
        mov r1, #0x25
        mov r0, r4
        bl {MENU_SEND_CMD:#x}
        bl {MENU_EXEC_PENDING:#x}
        cmn r0, #1
        cmpne r0, #2
        bne wb_ok_done
        {_mov32("r3", UI_STATE_BASE)}
        mov r2, #{UI_STATE_EDIT_CUSTOM:#x}
        strh r2, [r3, #0x8e]
    wb_ok_done:
        pop {{r4, fp, pc}}
    """)

    # 5D: State 0x0D (2D WB Shift) BACK (0x01BD0250):
    # If current descriptor is our EditCustom WB Shift (custom or kelvin), ascend 1 level and restore state 8!
    # Otherwise execute stock 0x01BD0250 untouched.
    hook5_wb_back = emit5(f"""
        {_mov32("r3", MENU_CUR_DESC_PTR)}
        ldr r0, [r3]
        {_mov32("r1", wb_shift_custom_addr)}
        cmp r0, r1
        beq wb_bk_edit
        {_mov32("r1", wb_shift_kelvin_addr)}
        cmp r0, r1
        beq wb_bk_edit
        push {{r4, r5, fp, lr}}
        b {WB_SHIFT_BACK_ENTRY + 4:#x}
    wb_bk_edit:
        push {{r4, r5, fp, lr}}
        mov r0, #0x61
        bl {UI_BUSY_CHECK:#x}
        cmp r0, #0
        movne r4, #0
        bne wb_bk_done
        mov r1, #0x22
        mov r0, #0x17
        bl {MENU_SEND_CMD:#x}
        bl {MENU_EXEC_PENDING:#x}
        mov r4, r0
        cmn r0, #1
        cmpne r0, #2
        bne wb_bk_done
        {_mov32("r3", UI_STATE_BASE)}
        mov r2, #{UI_STATE_EDIT_CUSTOM:#x}
        strh r2, [r3, #0x8e]
    wb_bk_done:
        mov r0, r4
        pop {{r4, r5, fp, pc}}
    """)

    for base, limit, data, label in (
        (HOOK_CODE, HOOK_LIMIT, blob1, "Hook1+3"),
        (HOOK2_CODE, HOOK2_LIMIT, blob2, "Hook2"),
        (HOOK4_CODE, HOOK4_LIMIT, blob4, "Hook4"),
        (HOOK5_CODE, HOOK5_LIMIT, blob5, "Hook5"),
    ):
        if base + len(data) > limit:
            raise ValueError(f"{label} ({len(data)}B) exceeds {limit - base}B gap at {base:#x}")
        if any(image[base:base + len(data)]):
            raise ValueError(f"{label} region {base:#x}..{base + len(data):#x} is occupied")
        image[base:base + len(data)] = data
        written_regions.append((base, len(data)))

    replace(image, CUSTOM_COPY_CHROME_SET, exp_chrome, branch_link(CUSTOM_COPY_CHROME_SET, hook1))
    replace(image, CUSTOM_COPY_COMMIT_LIVE, exp_commit, branch_link(CUSTOM_COPY_COMMIT_LIVE, hook2))
    replace(image, RESTORE_BACKUP_COMMIT, exp_restore, branch_link(RESTORE_BACKUP_COMMIT, hook3))
    replace(image, DIRTY_CHECK_EXIT_BRANCH, exp_dirty, branch_link(DIRTY_CHECK_EXIT_BRANCH, hook4) & ~0x01000000)

    replace(image, EDIT_RIGHT_WB_SITE, exp_edit_right_wb,
            struct.unpack("<I", assemble(f"b {hook5_edit_right_wb:#x}", EDIT_RIGHT_WB_SITE))[0])
    replace(image, EDIT_RIGHT_KELVIN_SITE, exp_edit_right_k,
            struct.unpack("<I", assemble(f"b {hook5_edit_right_k:#x}", EDIT_RIGHT_KELVIN_SITE))[0])
    replace(image, EDIT_OK_WB_SITE, exp_edit_ok_wb,
            struct.unpack("<I", assemble(f"b {hook5_edit_ok_wb:#x}", EDIT_OK_WB_SITE))[0])
    replace(image, EDIT_OK_KELVIN_BRANCH, exp_edit_ok_k,
            struct.unpack("<I", assemble(f"beq {hook5_edit_ok_k:#x}", EDIT_OK_KELVIN_BRANCH))[0])
    replace(image, WB_SHIFT_OK_ENTRY, exp_wb_ok,
            struct.unpack("<I", assemble(f"b {hook5_wb_ok:#x}", WB_SHIFT_OK_ENTRY))[0])
    replace(image, WB_SHIFT_BACK_ENTRY, exp_wb_back,
            struct.unpack("<I", assemble(f"b {hook5_wb_back:#x}", WB_SHIFT_BACK_ENTRY))[0])

    # Raise 0x065D -> 0x0684 ceiling in menu cache reader 0x00F21940 (fixes FX Blue UI/LEFT-arrow focus bug!)
    new_cache_bound = 0xE3003684  # movw r3, #0x684
    for site in MENU_CACHE_BOUNDS:
        replace(image, site, exp_cache_bound, new_cache_bound)

    sites = (
        CUSTOM_COPY_CHROME_SET,
        CUSTOM_COPY_COMMIT_LIVE,
        RESTORE_BACKUP_COMMIT,
        DIRTY_CHECK_EXIT_BRANCH,
        EDIT_RIGHT_WB_SITE,
        EDIT_RIGHT_KELVIN_SITE,
        EDIT_OK_WB_SITE,
        EDIT_OK_KELVIN_BRANCH,
        WB_SHIFT_OK_ENTRY,
        WB_SHIFT_BACK_ENTRY,
        *MENU_CACHE_BOUNDS,
    )
    return written_regions, sites


def _signed(val: int) -> int:
    return val - 0x100000000 if val >= 0x80000000 else val


def verify_custom_recipes(image: bytes | bytearray) -> None:
    """Comprehensive Unicorn ARM verification WITH 31KB shadow flash + Dirty Check + Edit Custom UI."""
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    emu.mem_map(0, len(image))
    emu.mem_write(0, bytes(image))
    if struct.unpack_from("<I", image, MMU_CALL)[0] == branch_link(MMU_CALL, HOOK):
        for start, end, permissions in ARENAS:
            emu.mem_protect(start, end - start, permissions)

    main_data_base = MAIN_SETTINGS_BASE + 0x10
    flash_main = bytearray(emu.mem_read(main_data_base, MAIN_SETTINGS_SIZE))
    flash_custom = bytearray(emu.mem_read(MAIN_SETTINGS_BASE + CUSTOM_SLOTS_OFFSET, 7 * CUSTOM_SLOT_SIZE))

    def emu_flash_drivers(uc: Uc, addr: int, _size: int, _ud: object) -> None:
        if addr == 0x00FA2050:
            dst = uc.reg_read(UC_ARM_REG_R0)
            assert dst == main_data_base
            uc.mem_write(dst, bytes(flash_main))
        elif addr == 0x00FA1FA0:
            src = uc.reg_read(UC_ARM_REG_R0)
            assert src == main_data_base
            flash_main[:] = uc.mem_read(src, MAIN_SETTINGS_SIZE)
        elif addr == 0x00FA1F04:
            src = uc.reg_read(UC_ARM_REG_R0)
            slot = uc.reg_read(UC_ARM_REG_R1)
            assert 0 <= slot <= 6 and src == MAIN_SETTINGS_BASE + CUSTOM_SLOTS_OFFSET + (slot << 8)
            flash_custom[slot * 256:(slot + 1) * 256] = uc.mem_read(src, 256)
        elif addr == 0x00FA209C:
            dst = uc.reg_read(UC_ARM_REG_R0)
            slot = uc.reg_read(UC_ARM_REG_R1)
            assert 0 <= slot <= 6
            uc.mem_write(dst, bytes(flash_custom[slot * 256:(slot + 1) * 256]))
        uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    for addr in (0x00FA2050, 0x00FA1FA0, 0x00FA1F04, 0x00FA209C, REFRESH_PREVIEW):
        emu.hook_add(UC_HOOK_CODE, emu_flash_drivers, begin=addr, end=addr)

    def run(addr: int, args: tuple[int, ...] = (), end: int = 0x22000, max_insns: int = 120000) -> int:
        emu.reg_write(UC_ARM_REG_SP, 0x21800)
        emu.reg_write(UC_ARM_REG_LR, end)
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            emu.reg_write(reg, val)
        emu.emu_start(addr, end, count=max_insns)
        pc = emu.reg_read(UC_ARM_REG_PC)
        sp = emu.reg_read(UC_ARM_REG_SP)
        if pc != end or sp != 0x21800:
            raise AssertionError(f"Call {addr:#x} exited abnormally: PC={pc:#x} SP={sp:#x}")
        return emu.reg_read(UC_ARM_REG_R0)

    def set_live_wb_mode(display_mode: int) -> None:
        native = run(CONVERT_CALLER, (WB_PROPERTY, display_mode, 3, 1))
        assert run(RAW_SET, (WB_PROPERTY, native, 0, 7)) == 1

    def get_live_wb_mode() -> int:
        got_raw = run(RAW_GET, (WB_PROPERTY, 0, 0, 7))
        return run(CONVERT_CALLER, (WB_PROPERTY, got_raw, 1, 3))

    def flush_live() -> None:
        run(COMMIT_MAIN_SETTINGS)

    emu.mem_write(SHOOTING_MODE, bytes([0x24]))

    ui_for_slot = {}
    for ui_id in range(16):
        slot = run(CONVERT_CALLER, (0x2E, ui_id, 0, 1))
        if slot <= 6 and slot not in ui_for_slot:
            ui_for_slot[slot] = ui_id
    assert len(ui_for_slot) == 7

    # --- TEST 1: Full multi-property C1-C7 integrity with 31KB shadow flash ---
    recipes = [
        (0, 0x13, 2, 4, 5, 2, 2, 2,  0, +4, -5),
        (1, 0x01, 4, 2, 3, 1, 1, 0,  0, -2, +3),
        (2, 0x14, 3, 3, 4, 0, 0, 1,  0,  0,  0),
        (3, 0x15, 1, 5, 6, 2, 2, 1,  1, +2, -4),
        (4, 0x02, 5, 1, 2, 1, 1, 2, 11, +1, -2),
        (5, 0x13, 2, 2, 4, 0, 0, 2, 12, +3, -1),
        (6, 0x15, 4, 4, 1, 2, 2, 0, 13, -3, +4),
    ]

    for slot, film, hl, sh, col, grain, chrome, blue, wb_mode, sr, sb in recipes:
        assert run(RAW_SET, (0x2EF, film, 0, 7)) == 1
        assert run(RAW_SET, (0x311, hl, 0, 7)) == 1
        assert run(RAW_SET, (0x313, sh, 0, 7)) == 1
        assert run(RAW_SET, (0x30D, col, 0, 7)) == 1
        assert run(RAW_SET, (0x031, grain, 0, 7)) == 1
        assert run(RAW_SET, (0x032, chrome, 0, 7)) == 1
        assert run(RAW_SET, (FX_BLUE_PROP, blue, 0, 7)) == 1
        set_live_wb_mode(wb_mode)
        flush_live()
        run(SHIFT_WRITE_R, (sr & 0xFFFFFFFF, wb_mode))
        run(SHIFT_WRITE_B, (sb & 0xFFFFFFFF, wb_mode))
        run(CUSTOM_COPY_FUNC, (8, ui_for_slot[slot], 0))

    # Simulate power cycle on custom slots
    emu.mem_write(MAIN_SETTINGS_BASE + CUSTOM_SLOTS_OFFSET, bytes(7 * 256))
    for slot in range(7):
        emu.mem_write(
            MAIN_SETTINGS_BASE + CUSTOM_SLOTS_OFFSET + (slot << 8),
            bytes(flash_custom[slot * 256:(slot + 1) * 256]),
        )

    for idx in (0, 1, 5, 0, 3, 6, 2, 4, 1, 0):
        slot, film, hl, sh, col, grain, chrome, blue, wb_mode, sr, sb = recipes[idx]
        emu.mem_write(FX_BLUE_SETTING, bytes([0xFF]))
        run(CUSTOM_COPY_FUNC, (ui_for_slot[slot], 8, 0))
        got = (
            run(RAW_GET, (0x2EF, 0, 0, 7)),
            run(RAW_GET, (0x311, 0, 0, 7)),
            run(RAW_GET, (0x313, 0, 0, 7)),
            run(RAW_GET, (0x30D, 0, 0, 7)),
            run(RAW_GET, (0x031, 0, 0, 7)),
            run(RAW_GET, (0x032, 0, 0, 7)),
            run(RAW_GET, (FX_BLUE_PROP, 0, 0, 7)),
            emu.mem_read(FX_BLUE_SETTING, 1)[0],
            get_live_wb_mode(),
            _signed(run(SHIFT_READ_R, (wb_mode,))),
            _signed(run(SHIFT_READ_B, (wb_mode,))),
        )
        exp = (film, hl, sh, col, grain, chrome, blue, blue, wb_mode, sr, sb)
        assert got == exp, f"Recall C{slot+1} mismatch: got={got}, exp={exp}"

    # --- TEST 2: Dirty Check (0x01CCF4A4) detects FX Blue-only AND WB Shift-only changes! ---
    # Live currently matches C1 (slot 0) identically -> dirty check MUST return 0!
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 0, "Identical C1 falsely flagged dirty!"

    # Change ONLY FX Blue (2 -> 1) -> dirty check MUST return 1!
    assert run(RAW_SET, (FX_BLUE_PROP, 1, 0, 7)) == 1
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 1, "FX Blue-only change NOT detected as dirty!"
    # Restore FX Blue (1 -> 2) -> dirty check MUST return 0 again!
    assert run(RAW_SET, (FX_BLUE_PROP, 2, 0, 7)) == 1
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 0

    # Change ONLY WB Shift R (+4 -> +5) without changing WB Mode -> dirty check MUST return 1!
    flush_live()
    run(SHIFT_WRITE_R, (5, 0))
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 1, "WB Shift R-only change NOT detected as dirty!"
    # Restore R (+5 -> +4), change ONLY B (-5 -> -4) -> dirty check MUST return 1!
    run(SHIFT_WRITE_R, (4, 0))
    run(SHIFT_WRITE_B, (-4 & 0xFFFFFFFF, 0))
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 1, "WB Shift B-only change NOT detected as dirty!"
    # Restore B (-4 -> -5) -> dirty check MUST return 0 again!
    run(SHIFT_WRITE_B, (-5 & 0xFFFFFFFF, 0))
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 0

    # Untouched slot (no magic): clean when Live is (0,0), dirty when Live is (+4,-5)!
    emu.mem_write(SLOT_SHIFT_BASE + (0 << 8), bytes(8))
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 1, "Untouched slot vs non-zero Live R/B must be dirty!"
    run(SHIFT_WRITE_R, (0, 0))
    run(SHIFT_WRITE_B, (0, 0))
    assert run(DIRTY_CHECK_FUNC, (7, 0, 0, 0)) == 0, "Untouched slot vs (0,0) Live must be clean!"
    # Restore C1 magic & shift
    run(SHIFT_WRITE_R, (4, 0))
    run(SHIFT_WRITE_B, (-5 & 0xFFFFFFFF, 0))
    run(CUSTOM_COPY_FUNC, (8, ui_for_slot[0], 0))

    # --- TEST 3: Edit/Save Custom Setting UI menu structure & AVAILABLE(0x2F, 0x10) ---
    assert run(AVAILABLE, (0x2F, EDIT_CUSTOM_FX_BLUE_CID, 0, 0)) == 0
    vals_ptr, rows_ptr = struct.unpack_from("<II", image, EDIT_CUSTOM_MENU + 20)
    entries = list(struct.iter_unpack("<II", image[vals_ptr:vals_ptr + 18 * 8]))
    assert entries[7] == (0x07, EDIT_CUSTOM_CHROME_DESC)
    assert entries[8][0] == EDIT_CUSTOM_FX_BLUE_CID
    assert struct.unpack_from("<I", image, entries[8][1] + 4)[0] == FX_BLUE_PROP
    assert struct.unpack_from("<I", image, rows_ptr + 8 * 48 + 8)[0] == FX_BLUE_TITLE

    # Verify EditCustom WB & Kelvin children all link to valid 2D WB Shift (prop 0x315) dialogs
    wb_vals_ptr = struct.unpack_from("<I", image, EDIT_CUSTOM_WB_DESC + 20)[0]
    wb_entries = list(struct.iter_unpack("<II", image[wb_vals_ptr:wb_vals_ptr + 15 * 8]))
    for idx, (k, ch) in enumerate(wb_entries[:-1]):
        if idx == 4:
            assert ch == EDIT_CUSTOM_KELVIN_DESC
        else:
            desc = struct.unpack_from("<8I", image, ch)
            assert desc[1] == 0x315 and desc[4] == EDIT_CUSTOM_WB_DESC
            r_b = list(struct.iter_unpack("<II", image[desc[5]:desc[5] + 24]))
            assert r_b[2] == (END, 0)
            assert struct.unpack_from("<I", image, r_b[0][1] + 4)[0] == 0x317
            assert struct.unpack_from("<I", image, r_b[1][1] + 4)[0] == 0x331
    k_vals_ptr = struct.unpack_from("<I", image, EDIT_CUSTOM_KELVIN_DESC + 20)[0]
    k_entries = list(struct.iter_unpack("<II", image[k_vals_ptr:k_vals_ptr + 32 * 8]))
    for k, ch in k_entries[:-1]:
        desc = struct.unpack_from("<8I", image, ch)
        assert desc[1] == 0x315 and desc[4] == EDIT_CUSTOM_KELVIN_DESC

    # --- TEST 4: Backup/restore flow (0x00FA2240 -> Recall C1 -> 0x00FA2260) ---
    run(CUSTOM_COPY_FUNC, (ui_for_slot[1], 8, 0))
    assert emu.mem_read(FX_BLUE_SETTING, 1)[0] == 0
    run(0x00FA2240)
    run(CUSTOM_COPY_FUNC, (ui_for_slot[0], 8, 0))
    assert emu.mem_read(FX_BLUE_SETTING, 1)[0] == 2
    run(0x00FA2260)
    assert run(RAW_GET, (0x2EF, 0, 0, 7)) == 0x01
    assert emu.mem_read(FX_BLUE_SETTING, 1)[0] == 0
    assert (_signed(run(SHIFT_READ_R, (0,))), _signed(run(SHIFT_READ_B, (0,)))) == (-2, +3)

    # --- TEST 5: All 14 WB modes (0..13) round-trip through C1 ---
    for wb_mode in range(14):
        sr = (wb_mode % 19) - 9
        sb = ((wb_mode * 3 + 2) % 19) - 9
        set_live_wb_mode(wb_mode)
        flush_live()
        run(SHIFT_WRITE_R, (sr & 0xFFFFFFFF, wb_mode))
        run(SHIFT_WRITE_B, (sb & 0xFFFFFFFF, wb_mode))
        run(CUSTOM_COPY_FUNC, (8, ui_for_slot[0], 0))
        run(SHIFT_WRITE_R, ((-sr) & 0xFFFFFFFF, wb_mode))
        run(SHIFT_WRITE_B, ((-sb) & 0xFFFFFFFF, wb_mode))
        run(CUSTOM_COPY_FUNC, (ui_for_slot[0], 8, 0))
        assert get_live_wb_mode() == wb_mode
        assert (_signed(run(SHIFT_READ_R, (wb_mode,))), _signed(run(SHIFT_READ_B, (wb_mode,)))) == (sr, sb)

    # --- TEST 6: Reset & Movie mode guard ---
    run(CUSTOM_COPY_FUNC, (ui_for_slot[1], ui_for_slot[1], 1))
    assert run(RAW_GET, (0x32, 0, 0, 1)) == 0 and run(RAW_GET, (FX_BLUE_PROP, 0, 0, 1)) == 0
    assert emu.mem_read(SLOT_SHIFT_BASE + (1 << 8), 8) == bytes(8)
    emu.mem_write(SHOOTING_MODE, bytes([0x2C]))
    run(SHIFT_WRITE_R, (7, 0))
    run(SHIFT_WRITE_B, (-7 & 0xFFFFFFFF, 0))
    run(CUSTOM_COPY_FUNC, (ui_for_slot[2], 8, 0))
    assert (_signed(run(SHIFT_READ_R, (0,))), _signed(run(SHIFT_READ_B, (0,)))) == (7, -7)

    # --- TEST 7: FX Blue UI menu cache reader (0x00F21940) accepts PROP 0x0684 in all 3 banks ---
    out_buf = 0x20800
    for bank, table_base, mid in (
        (0, 0x018C2A28, 0x49),   # Shooting Menu I.Q.
        (0, 0x018C2A28, 0x80),   # Edit/Save Custom Setting
        (1, 0x0188F08C, 0x49),   # Q Menu / Bank 1
        (2, 0x01697A04, 0x49),   # Bank 2
    ):
        idx = run(0x00F21390, (mid,)) if bank == 0 else mid
        slot_addr = table_base + idx * 0x2C
        entry = bytearray(0x2C)
        struct.pack_into("<BBH", entry, 0, bank, 0, mid)
        struct.pack_into("<H", entry, 0x0C, FX_BLUE_PROP)
        struct.pack_into("<II", entry, 0x18, 7, 2)  # cur_idx=7, page/scroll
        emu.mem_write(slot_addr, bytes(entry))
        emu.mem_write(out_buf, bytes(0x2C))
        res = run(MENU_CACHE_READ, (mid, bank, out_buf))
        assert res == 1, f"0x00F21940 rejected FX_BLUE_PROP (0x684) on bank {bank} mid {mid:#x}"
        got_prop = struct.unpack_from("<H", emu.mem_read(out_buf, 0x2C), 0x0C)[0]
        assert got_prop == FX_BLUE_PROP
        # Still rejects truly invalid props (> 0x684)
        struct.pack_into("<H", entry, 0x0C, 0x0685)
        emu.mem_write(slot_addr, bytes(entry))
        assert run(MENU_CACHE_READ, (mid, bank, out_buf)) == 0

    # --- TEST 8: EditCustom WB Shift RIGHT/OK handlers & State 0x0D OK/BACK state restoration ---
    wb_shift_custom_addr = wb_entries[0][1]
    wb_shift_kelvin_addr = k_entries[0][1]

    emu_ui = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    emu_ui.mem_map(0, len(image))
    emu_ui.mem_write(0, bytes(image))
    if struct.unpack_from("<I", image, MMU_CALL)[0] == branch_link(MMU_CALL, HOOK):
        for start, end, permissions in ARENAS:
            emu_ui.mem_protect(start, end - start, permissions)

    stub_state = {"prop": 0x284, "val": 0, "exec_ret": 2, "cmds": []}

    def ui_stubs(uc: Uc, addr: int, _sz: int, _ud: object) -> None:
        if addr == UI_BUSY_CHECK:
            uc.reg_write(UC_ARM_REG_R0, 0)
        elif addr == MENU_GET_PROP:
            uc.reg_write(UC_ARM_REG_R0, stub_state["prop"])
        elif addr == MENU_GET_VAL:
            uc.reg_write(UC_ARM_REG_R0, stub_state["val"])
        elif addr == MENU_SEND_CMD:
            stub_state["cmds"].append((uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))
            uc.reg_write(UC_ARM_REG_R0, 0)
        elif addr == MENU_EXEC_PENDING:
            uc.reg_write(UC_ARM_REG_R0, stub_state["exec_ret"] & 0xFFFFFFFF)
        elif addr == 0x01CAAC8C:
            uc.reg_write(UC_ARM_REG_R0, 0)
        uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    for a in (UI_BUSY_CHECK, MENU_GET_PROP, MENU_GET_VAL, MENU_SEND_CMD, MENU_EXEC_PENDING, 0x01CAAC8C):
        emu_ui.hook_add(UC_HOOK_CODE, ui_stubs, begin=a, end=a)

    def run_ui(addr: int, end: int = 0x22000) -> int:
        emu_ui.reg_write(UC_ARM_REG_SP, 0x21800)
        emu_ui.reg_write(UC_ARM_REG_LR, end)
        emu_ui.emu_start(addr, end, count=20000)
        assert emu_ui.reg_read(UC_ARM_REG_PC) == end
        assert emu_ui.reg_read(UC_ARM_REG_SP) == 0x21800
        return emu_ui.reg_read(UC_ARM_REG_R0)

    def get_ui_state() -> int:
        return struct.unpack("<H", emu_ui.mem_read(UI_STATE_BASE + 0x8E, 2))[0]

    def set_ui_state(st: int) -> None:
        emu_ui.mem_write(UI_STATE_BASE + 0x8E, struct.pack("<H", st))

    # 8a: EditCustom RIGHT (0x01BC9AA4) & OK (0x01BCD324) on all 14 WB modes (0..13)
    for handler_name, handler_addr in (("EditRight", 0x01BC9AA4), ("EditOK", 0x01BCD324)):
        for mode in range(14):
            set_ui_state(UI_STATE_EDIT_CUSTOM)
            stub_state.update(prop=0x284, val=mode, exec_ret=2, cmds=[])
            run_ui(handler_addr)
            assert stub_state["cmds"] == [(0x16, 0x25)], f"{handler_name} mode={mode}: {stub_state['cmds']}"
            exp_state = UI_STATE_EDIT_CUSTOM if mode == 4 else UI_STATE_WB_SHIFT
            assert get_ui_state() == exp_state, f"{handler_name} mode={mode}: state={get_ui_state()} != {exp_state}"

        # 8b: EditCustom RIGHT & OK on Kelvin (0x286) -> descend into 2D WB Shift (state 0x0D)!
        set_ui_state(UI_STATE_EDIT_CUSTOM)
        stub_state.update(prop=0x286, val=0, exec_ret=2, cmds=[])
        run_ui(handler_addr)
        assert stub_state["cmds"] == [(0x16, 0x25)], f"{handler_name} Kelvin: {stub_state['cmds']}"
        assert get_ui_state() == UI_STATE_WB_SHIFT

    # 8c: State 0x0D OK on wb_shift_custom -> cmd 0x19 (ascend 2) & state 8 (even for Custom WB 1/2/3!)
    emu_ui.mem_write(0x017E430C + 0x56, bytes([8]))  # Custom 1 WB mode
    emu_ui.mem_write(MENU_CUR_DESC_PTR, struct.pack("<I", wb_shift_custom_addr))
    set_ui_state(UI_STATE_WB_SHIFT)
    stub_state.update(exec_ret=2, cmds=[])
    run_ui(WB_SHIFT_OK_ENTRY)
    assert stub_state["cmds"] == [(0x19, 0x25)] and get_ui_state() == UI_STATE_EDIT_CUSTOM

    # 8d: State 0x0D OK on wb_shift_kelvin -> cmd 0x1A (ascend 3) & state 8
    emu_ui.mem_write(MENU_CUR_DESC_PTR, struct.pack("<I", wb_shift_kelvin_addr))
    set_ui_state(UI_STATE_WB_SHIFT)
    stub_state.update(exec_ret=2, cmds=[])
    run_ui(WB_SHIFT_OK_ENTRY)
    assert stub_state["cmds"] == [(0x1A, 0x25)] and get_ui_state() == UI_STATE_EDIT_CUSTOM

    # 8e: State 0x0D OK on stock ShootMenu WB Shift (0x01354F84) -> unchanged stock state 0!
    emu_ui.mem_write(0x017E430C + 0x56, bytes([0]))  # Auto WB
    emu_ui.mem_write(MENU_CUR_DESC_PTR, struct.pack("<I", SHOOT_WB_SHIFT_DESC))
    set_ui_state(UI_STATE_WB_SHIFT)
    stub_state.update(exec_ret=2, cmds=[])
    run_ui(WB_SHIFT_OK_ENTRY)
    assert stub_state["cmds"] == [(0x19, 0x25)] and get_ui_state() == 0

    # 8f: State 0x0D BACK on EditCustom WB Shift (custom & kelvin) -> cmd (0x17, 0x22) & state 8!
    for desc_addr in (wb_shift_custom_addr, wb_shift_kelvin_addr):
        emu_ui.mem_write(0x017E430C + 0x56, bytes([8]))  # Custom 1 WB mode
        emu_ui.mem_write(MENU_CUR_DESC_PTR, struct.pack("<I", desc_addr))
        set_ui_state(UI_STATE_WB_SHIFT)
        stub_state.update(exec_ret=2, cmds=[])
        run_ui(WB_SHIFT_BACK_ENTRY)
        assert stub_state["cmds"] == [(0x17, 0x22)] and get_ui_state() == UI_STATE_EDIT_CUSTOM

    # 8g: State 0x0D BACK on stock ShootMenu WB Shift (0x01354F84) -> unchanged stock state 0!
    emu_ui.mem_write(0x017E430C + 0x56, bytes([0]))
    emu_ui.mem_write(MENU_CUR_DESC_PTR, struct.pack("<I", SHOOT_WB_SHIFT_DESC))
    set_ui_state(UI_STATE_WB_SHIFT)
    stub_state.update(exec_ret=2, cmds=[])
    run_ui(WB_SHIFT_BACK_ENTRY)
    assert stub_state["cmds"] == [(0x17, 0x22)] and get_ui_state() == 0
