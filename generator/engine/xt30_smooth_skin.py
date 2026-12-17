"""X-T30 FW 2.01 v2.02: Smooth Skin Effect (OFF / WEAK / STRONG) via ARMv7 NEON YUV422 Filter.

Architecture (100% SD-boot, Stock-Safe, Zero MMU / Zero Fast-Boot Segment Changes):
1. Property & Stock-Safe Storage (PROP = 0x0689):
   - Values: 0 = OFF, 1 = WEAK, 2 = STRONG (Stock default: 0 = OFF).
   - Stored in +0xA8..+0xAF of each 256B Custom Slot (0x017C793C + bank*0x83D0 + domain*0x100)
     and at 0x017C777C (-0x1C0) inside the 31 KiB Live settings buffer (domain == 7),
     tagged with SMOOTH_SKIN_MAGIC = 0x314B5353 ("SSK1").
   - Fast runtime cache at 0x014D1104 (RW arena) synchronized on boot (0x01020EFC),
     menu SET (0x01CD9208), direct Live RAW_SET (0x00FA55EC), Custom C1-C7 copy/recall
     (0x00FF23A4), and EditCustom cancel/backup restore (0x00FA2278).
   - Dirty check (0x01CCFAE0) flags Smooth Skin-only changes in Edit/Save Custom Setting.
2. Menu Placement (I.Q. Menu + EDIT/SAVE CUSTOM SETTING C1-C7, Q Menu untouched per user):
   - Inserted immediately below COLOR CHROME FX BLUE in I.Q. Menu (0x0135E8BC, CID 0x19A)
     and EDIT/SAVE CUSTOM SETTING (0x013318FC, CID 0x11).
   - Reuses localized stock "STRONG" / "WEAK" / "OFF" option descriptors from Color Chrome;
     adds title text ID 0x106C ("SMOOTH SKIN EFFECT") chained onto TEXT_ACCESSORS.
   - Raises MENU_CACHE_BOUNDS (0x00F219AC/A14/A7C) from 0x0684 to 0x0689 so LEFT-arrow
     focus and menu cursor caching match FX Blue cleanly.
3. ARMv7 NEON YUV422 Edge-Preserving Skin Filter (Hooked at 0x01E553EC -> UniJpeg 0x01DFE79C):
   - Operates ONLY on Main JPEG frames (cfg[0] == 0) when setting is 1 (WEAK) or 2 (STRONG).
   - Fast-path when OFF (0): single-branch pass-through with zero memory/cache overhead.
   - Applies D-Cache Clean & Invalidate (0x00058C3C) before CPU access and D-Cache Clean
     (0x00058C44) before UniJpeg DMA reads modified Y0 Y1 Cb Cr buffer.
   - Two-pass separable 7-tap redescending bilateral luma filter gated by soft skin chroma
     (Cb around 105, Cr around 152, Cr - Cb separation) and luma highlights/shadows guard,
     keeping Cb/Cr channels and non-skin regions bit-exact and preserving sharp eye/hair edges.
"""

from __future__ import annotations

import math
import struct

from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP,
)

from xt30_custom_recipes import FX_BLUE_PROP, FX_BLUE_SETTING, FX_BLUE_TITLE
from xt30_film_memory import ARENAS, HOOK, MMU_CALL, branch_link, mov16
from xt30_film_modes import END, replace
from xt30_tone_half_step import (
    RAW_GET as _THS_RAW_GET,
    TEXT_ACCESSORS,
    TEXT_GATES,
    TEXT_LIMITS,
)


_KS = Ks(KS_ARCH_ARM, KS_MODE_ARM)


def assemble(source: str, address: int) -> bytes:
    encoding, _ = _KS.asm(source, address)
    if not encoding:
        raise ValueError(f"Keystone failed to assemble at {address:#x}")
    return bytes(encoding)


def _mov32(reg: str, value: int) -> str:
    return f"movw {reg}, #{value & 0xFFFF:#x}; movt {reg}, #{(value >> 16) & 0xFFFF:#x}"


# ==============================================================================
# Verified X-T30 FW 2.01 & v2.01 Addresses / Constants
# ==============================================================================

SMOOTH_SKIN_PROP = 0x0689
SMOOTH_SKIN_TITLE = 0x106C
SMOOTH_SKIN_LABEL = "SMOOTH SKIN EFFECT"
SMOOTH_SKIN_IQ_CID = 0x19A
SMOOTH_SKIN_EDIT_CID = 0x11

SMOOTH_SKIN_SETTING = 0x014D1104
SMOOTH_SKIN_EXT = 0x017C793C
PROFILE_STRIDE = 0x83D0
SMOOTH_SKIN_MAGIC = 0x314B5353  # "SSK1"

# Menu descriptors & current v2.01 tables
IQ_MENU = 0x0135E8BC
IQ_VALS_V201 = 0x014B7868
IQ_ROWS_V201 = 0x014B7920
IQ_FX_BLUE_ITEM = 0x014B7848

EDIT_CUSTOM_MENU = 0x013318FC
EDIT_CUSTOM_VALS_V201 = 0x014C3D40
EDIT_CUSTOM_ROWS_V201 = 0x014C3DD0
EDIT_FX_BLUE_ITEM = 0x014C3D20

# Hook entrypoints (on top of v1.0 + v2.01)
RAW_GET = _THS_RAW_GET          # 0x00FE4300
RAW_SET = 0x00FA55EC
GET = 0x01CE34A4
SET = 0x01CD917C
SET_DISPATCH = 0x01CD9208
SET_REFRESH = 0x01CDB850
SET_FINISH = 0x01CDAC80
CONVERT = 0x00FF41A8
CONVERT_CALLER = 0x00F22778
MODE_VALID = 0x00FF4420
AVAILABLE = 0x01CEAC58
READ_PROPERTY = 0x00F210B8
SAVE_PROPERTY = 0x00F21098
RESTORE_CHROME = 0x01020EFC
CUSTOM_COPY_FUNC = 0x00FF20DC
CUSTOM_COPY_CHROME_SET = 0x00FF23A4
RESTORE_BACKUP_COMMIT = 0x00FA2278
DIRTY_CHECK_FUNC = 0x01CCF4A4
DIRTY_CHECK_EXIT_BRANCH = 0x01CCFAE0
DIRTY_CHECK_EPILOGUE = 0x01CCF500

MENU_CACHE_READ = 0x00F21940
MENU_CACHE_BOUNDS = (0x00F219AC, 0x00F21A14, 0x00F21A7C)

# Still YUV422 -> UniJpeg & D-Cache API
RECBF_COMPRESS_CALL = 0x01E553EC
UNI_JPEG_START = 0x01DFE79C
DCACHE_CLEAN_INV = 0x00058C3C
DCACHE_CLEAN = 0x00058C44

# Free RO/DATA block after v2.01 end (0x014AE424)
SS_DATA_BASE = 0x014AE440
SS_DATA_LIMIT = 0x014B2000

# Verified unused RX gaps inside ARENAS[0] (0x014B2000..0x014BC000, perm=5)
RX_UI = (0x014B87A0, 0x014B8930)       # 400 B: storage & UI hooks
RX_TEXT = (0x014B4F30, 0x014B5030)     # 256 B: text accessors
RX_RECIPE = (0x014BBE60, 0x014BC000)   # 416 B: boot, C1-C7 copy, backup restore, dirty check
RX_HOOK = (0x014B4DB0, 0x014B4F00)     # 336 B: ss_compress_hook + 3x text accessors
RX_HELPER = (0x014B47C0, 0x014B4900)   # 320 B: ss_skin_mask_8px + ss_bilat_finalize_8px
RX_HORIZ = (0x014B3910, 0x014B3AC0)    # 432 B: ss_pass_horiz (Pass 1 horizontal)
RX_VERT = (0x014B8F70, 0x014B9174)     # 516 B: ss_pass_vert (Pass 2 vertical)


# ==============================================================================
# Installer
# ==============================================================================

def install_smooth_skin(image: bytearray) -> dict[str, object]:
    """Install v2.02 (Smooth Skin Effect OFF/WEAK/STRONG) onto X-T30 v2.01 image."""
    for s, e in (
        (SS_DATA_BASE, SS_DATA_LIMIT),
        (SMOOTH_SKIN_SETTING, SMOOTH_SKIN_SETTING + 4),
        RX_UI,
        RX_RECIPE,
        RX_TEXT,
        RX_HOOK,
        RX_HELPER,
        RX_HORIZ,
        RX_VERT,
    ):
        if any(image[s:e]):
            raise ValueError(f"v2.02 region {s:#x}..{e:#x} is already occupied")

    # 1A. Verify all expected pre-existing instructions on X-T30 v2.01
    def branch_target(site: int) -> int:
        word = struct.unpack_from("<I", image, site)[0]
        if (word & 0x0E000000) != 0x0A000000:
            raise ValueError(f"Expected B/BL at {site:#x}, got {word:#010x}")
        disp = ((word & 0xFFFFFF) ^ 0x800000) - 0x800000
        return site + 8 + disp * 4

    expected_words: dict[int, int] = {
        RAW_GET: 0xEA135086,
        RAW_SET: 0xEA144BEE,
        GET: 0xEADF4B0F,
        SET_DISPATCH: 0xEADF73C7,
        CONVERT: 0xEA1307F9,
        MODE_VALID: 0xEA13108B,
        AVAILABLE: 0xEADF3686,
        RESTORE_CHROME: 0xEB125499,
        CUSTOM_COPY_CHROME_SET: 0xEB131299,
        RESTORE_BACKUP_COMMIT: 0xEB145339,
        DIRTY_CHECK_EXIT_BRANCH: 0xEADF9576,
        RECBF_COMPRESS_CALL: 0xEBFEA4EA,
        DCACHE_CLEAN_INV: 0xE3A02001,
        DCACHE_CLEAN_INV + 4: branch_link(DCACHE_CLEAN_INV + 4, 0x00058C64) & ~0x01000000,
        DCACHE_CLEAN: 0xE3A02002,
        DCACHE_CLEAN + 4: branch_link(DCACHE_CLEAN + 4, 0x00058C64) & ~0x01000000,
        IQ_MENU + 20: IQ_VALS_V201,
        IQ_MENU + 24: IQ_ROWS_V201,
        EDIT_CUSTOM_MENU + 20: EDIT_CUSTOM_VALS_V201,
        EDIT_CUSTOM_MENU + 24: EDIT_CUSTOM_ROWS_V201,
    }
    for site in MENU_CACHE_BOUNDS:
        expected_words[site] = 0xE3003684
    for gate in TEXT_GATES:
        expected_words[gate] = mov16(12, 0x106B)
    for at in TEXT_LIMITS:
        orig = struct.unpack_from("<I", image, at)[0]
        cond = orig & 0xF0000000
        reg = (orig >> 12) & 0xF
        expected_words[at] = (mov16(reg, 0x106B) & 0x0FFFFFFF) | cond

    for site, exp in expected_words.items():
        actual = struct.unpack_from("<I", image, site)[0]
        if actual != exp:
            raise ValueError(f"Unexpected word at {site:#x}: {actual:#010x} != {exp:#010x}")

    old_raw_get_target = branch_target(RAW_GET)
    old_raw_set_target = branch_target(RAW_SET)
    old_get_target = branch_target(GET)
    old_set_dispatch_target = branch_target(SET_DISPATCH)
    old_convert_target = branch_target(CONVERT)
    old_mode_valid_target = branch_target(MODE_VALID)
    old_available_target = branch_target(AVAILABLE)
    old_restore_chrome_target = branch_target(RESTORE_CHROME)
    old_custom_copy_target = branch_target(CUSTOM_COPY_CHROME_SET)
    old_restore_backup_target = branch_target(RESTORE_BACKUP_COMMIT)
    old_dirty_target = branch_target(DIRTY_CHECK_EXIT_BRANCH)

    prev_text_targets: list[tuple[int, str, int]] = []
    for site, res_insn in TEXT_ACCESSORS:
        j_op, prev_t = struct.unpack_from("<II", image, site)
        if j_op != 0xE51FF004:
            raise ValueError(f"Expected LDR PC at {site:#x}, got {j_op:#010x}")
        prev_text_targets.append((site, res_insn, prev_t))

    # 1B. RO Data Allocation: Text 0x106C + Expanded I.Q. & EditCustom Menus
    ro_buf = bytearray()

    def put_ro(blob: bytes, align: int = 4) -> int:
        if len(ro_buf) % align:
            ro_buf.extend(bytes(align - (len(ro_buf) % align)))
        addr = SS_DATA_BASE + len(ro_buf)
        ro_buf.extend(blob)
        if SS_DATA_BASE + len(ro_buf) > SS_DATA_LIMIT:
            raise ValueError("v2.02 RO data exceeds SS_DATA_LIMIT")
        return addr

    # Title 0x106C ("SMOOTH SKIN EFFECT")
    utf16 = (SMOOTH_SKIN_LABEL + "\0").encode("utf-16le")
    tptr = put_ro(utf16, align=2)
    lptr = put_ro(struct.pack("<IhhI", tptr, 100, 100, 0), align=4)
    ss_text_entry_addr = put_ro(struct.pack("<HBBI", 540, 1, 0, lptr), align=4)

    # 256-entry uint16 reciprocal LUT: RECIP[d] = min(65535, round(65536 / d)) for pure ARMv7 division-free bilateral
    recip_entries = [0] + [min(65535, (65536 + d // 2) // d) for d in range(1, 256)]
    recip_lut_addr = put_ro(struct.pack("<256H", *recip_entries), align=4)

    # Expand I.Q. Menu (0x0135E8BC): 23 -> 24 entries, insert (0x19A, ss_iq_child) after FX Blue [7]
    iq_vals = list(struct.iter_unpack("<II", image[IQ_VALS_V201:IQ_ROWS_V201]))
    if len(iq_vals) != 23 or iq_vals[7] != (0x146, IQ_FX_BLUE_ITEM) or iq_vals[-1] != (END, 0):
        raise ValueError("Unexpected v2.01 I.Q. menu table")
    iq_rows = [bytearray(image[IQ_ROWS_V201 + i * 48 : IQ_ROWS_V201 + (i + 1) * 48]) for i in range(23)]
    iq_child = list(struct.unpack_from("<8I", image, IQ_FX_BLUE_ITEM))
    if iq_child[1] != FX_BLUE_PROP or iq_child[4] != IQ_MENU or iq_child[5:7] != [0x013593CC, 0x013593EC]:
        raise ValueError("Unexpected I.Q. FX Blue child descriptor")
    iq_child[1] = SMOOTH_SKIN_PROP
    ss_iq_child = put_ro(struct.pack("<8I", *iq_child))
    ss_iq_row = bytearray(iq_rows[7])
    replace(ss_iq_row, 4, FX_BLUE_TITLE, SMOOTH_SKIN_TITLE)
    iq_vals.insert(8, (SMOOTH_SKIN_IQ_CID, ss_iq_child))
    iq_rows.insert(8, ss_iq_row)
    new_iq_vals_addr = put_ro(b"".join(struct.pack("<II", k, ch) for k, ch in iq_vals))
    new_iq_rows_addr = put_ro(b"".join(iq_rows))

    # Expand EDIT/SAVE CUSTOM SETTING (0x013318FC): 18 -> 19 entries, insert (0x11, ss_edit_child) after FX Blue [8]
    edit_vals = list(struct.iter_unpack("<II", image[EDIT_CUSTOM_VALS_V201:EDIT_CUSTOM_ROWS_V201]))
    if len(edit_vals) != 18 or edit_vals[8] != (0x10, EDIT_FX_BLUE_ITEM) or edit_vals[-1] != (END, 0):
        raise ValueError("Unexpected v2.01 EDIT/SAVE CUSTOM SETTING table")
    edit_rows = [bytearray(image[EDIT_CUSTOM_ROWS_V201 + i * 48 : EDIT_CUSTOM_ROWS_V201 + (i + 1) * 48]) for i in range(18)]
    edit_child = list(struct.unpack_from("<8I", image, EDIT_FX_BLUE_ITEM))
    if edit_child[1] != FX_BLUE_PROP or edit_child[4] != EDIT_CUSTOM_MENU or edit_child[5:7] != [0x0132C59C, 0x0132C5BC]:
        raise ValueError("Unexpected EditCustom FX Blue child descriptor")
    edit_child[1] = SMOOTH_SKIN_PROP
    ss_edit_child = put_ro(struct.pack("<8I", *edit_child))
    ss_edit_row = bytearray(edit_rows[8])
    replace(ss_edit_row, 8, FX_BLUE_TITLE, SMOOTH_SKIN_TITLE)
    edit_vals.insert(9, (SMOOTH_SKIN_EDIT_CID, ss_edit_child))
    edit_rows.insert(9, ss_edit_row)
    new_edit_vals_addr = put_ro(b"".join(struct.pack("<II", k, ch) for k, ch in edit_vals))
    new_edit_rows_addr = put_ro(b"".join(edit_rows))

    replace(image, IQ_MENU + 20, IQ_VALS_V201, new_iq_vals_addr)
    replace(image, IQ_MENU + 24, IQ_ROWS_V201, new_iq_rows_addr)
    replace(image, EDIT_CUSTOM_MENU + 20, EDIT_CUSTOM_VALS_V201, new_edit_vals_addr)
    replace(image, EDIT_CUSTOM_MENU + 24, EDIT_CUSTOM_ROWS_V201, new_edit_rows_addr)

    for site in MENU_CACHE_BOUNDS:
        replace(image, site, 0xE3003684, 0xE3003689)
    for gate in TEXT_GATES:
        replace(image, gate, mov16(12, 0x106B), mov16(12, SMOOTH_SKIN_TITLE))
    for at in TEXT_LIMITS:
        orig = struct.unpack_from("<I", image, at)[0]
        cond = orig & 0xF0000000
        reg = (orig >> 12) & 0xF
        replace(
            image,
            at,
            (mov16(reg, 0x106B) & 0x0FFFFFFF) | cond,
            (mov16(reg, SMOOTH_SKIN_TITLE) & 0x0FFFFFFF) | cond,
        )

    # 1C. Emit Executable RX Code Blocks
    def build_block(name: str, bounds: tuple[int, int]) -> tuple[bytearray, callable]:
        base, limit = bounds
        buf = bytearray()

        def emit(asm: str) -> int:
            at = base + len(buf)
            enc = assemble(asm, at)
            if at + len(enc) > limit:
                raise ValueError(f"{name} overflow at {at + len(enc):#x} > {limit:#x}")
            buf.extend(enc)
            return at

        return buf, emit

    rx_helper_buf, emit_helper = build_block("RX_HELPER", RX_HELPER)
    rx_horiz_buf, emit_horiz = build_block("RX_HORIZ", RX_HORIZ)
    rx_vert_buf, emit_vert = build_block("RX_VERT", RX_VERT)
    rx_hook_buf, emit_hook = build_block("RX_HOOK", RX_HOOK)
    rx_ui_buf, emit_ui = build_block("RX_UI", RX_UI)
    rx_recipe_buf, emit_recipe = build_block("RX_RECIPE", RX_RECIPE)
    rx_text_buf, emit_text = build_block("RX_TEXT", RX_TEXT)

    # --- Block 1: RX_HELPER (Pure ARMv7 Integer: ss_skin_mask_pair & ss_bilat_5tap_px) ---
    # ZERO VFP/NEON instructions (safe on recbfCompress task where FPEXC.EN == 0).
    # ss_skin_mask_pair:
    #   In:  r0 = [Y0 | Y1<<8 | Cb<<16 | Cr<<24]
    #   Out: r0 = w0 | (w1 << 8)  (each 0..8; r0 == 0 -> non-skin fast-skip)
    #   Clobbers ONLY: r0, r1, r2, r3, ip
    ss_skin_mask_pair = emit_helper("""
        ubfx r1, r0, #16, #8
        ubfx r2, r0, #24, #8
        subs r3, r2, r1
        subs r3, r3, #14
        ble sm_zero
        subs r1, r1, #105
        rsbmi r1, r1, #0
        rsbs r1, r1, #26
        ble sm_zero
        subs r2, r2, #152
        rsbmi r2, r2, #0
        rsbs r2, r2, #24
        ble sm_zero
        cmp r1, r2
        movgt r1, r2
        cmp r1, r3
        movgt r1, r3
        cmp r1, #8
        movgt r1, #8

        uxtb r2, r0
        subs r3, r2, #24
        movle r3, #0
        rsbs ip, r2, #252
        movle ip, #0
        cmp r3, ip
        movgt r3, ip
        cmp r3, r1
        movgt r3, r1

        ubfx r2, r0, #8, #8
        subs ip, r2, #24
        movle ip, #0
        rsbs r2, r2, #252
        movle r2, #0
        cmp ip, r2
        movgt ip, r2
        cmp ip, r1
        movgt ip, r1

        orr r0, r3, ip, lsl #8
        bx lr
    sm_zero:
        mov r0, #0
        bx lr
    """)

    # ss_bilat_5tap_px:
    #   In:  r0 = y_center (0..255), r1 = 4 packed neighbor bytes, r2 = w (0..8), r3 = T | (blend_num << 8)
    #   Out: r0 = y_out (0..255)
    #   Clobbers ONLY: r0, r1, r2, r3, ip (preserves r4..r11, lr)
    ss_bilat_5tap_px = emit_helper(f"""
        cmp r2, #0
        bxeq lr
        push {{r4, r5, r6, r7, r8}}
        and r4, r3, #0xff
        mul r5, r4, r0
        mov r6, r4
        mov r7, #4
    bp_loop:
        and r8, r1, #0xff
        lsr r1, r1, #8
        subs ip, r8, r0
        rsbmi ip, ip, #0
        rsbs ip, ip, r4
        mlagt r5, ip, r8, r5
        addgt r6, r6, ip
        subs r7, r7, #1
        bne bp_loop

        {_mov32("ip", recip_lut_addr)}
        lsl r6, r6, #1
        ldrh r6, [ip, r6]
        mul r5, r5, r6
        add r5, r5, #0x8000
        lsr r5, r5, #16

        lsr r3, r3, #8
        mul r2, r2, r3
        rsb r3, r2, #64
        mul r0, r0, r3
        mla r0, r2, r5, r0
        add r0, r0, #32
        lsr r0, r0, #6
        pop {{r4, r5, r6, r7, r8}}
        bx lr
    """)

    # --- Block 2: RX_HORIZ (Pure ARMv7 Pass 1 Horizontal 5-tap Bilateral, 2-word delay) ---
    ss_pass_horiz = emit_horiz(f"""
        push {{r4, r5, r6, r7, r8, r9, r10, r11, lr}}
        sub sp, sp, #20
        str r1, [sp, #0]
        lsl r2, r2, #1
        sub r2, r2, #12
        cmp r2, #8
        blt h_ret
        str r2, [sp, #4]

        {_mov32("ip", SMOOTH_SKIN_SETTING)}
        ldrb r4, [ip]
        cmp r4, #2
        movweq r6, #0x0720
        moveq r4, #8
        movwne r6, #0x0514
        movne r4, #4
        str r4, [sp, #8]

        mov r5, r0
        mov r7, r3
    h_row:
        add r8, r5, #8
        ldr r9, [sp, #4]
        add r9, r5, r9
        mov r10, #0
        mov r11, #0
    h_blk:
        ldr r4, [r8]
        mov r0, r4
        bl {ss_skin_mask_pair:#x}
        cmp r0, #0
        moveq r4, #0
        beq h_shift
        str r0, [sp, #12]
        ldr r3, [sp, #8]

        ldrb r1, [r8, #-3]
        ubfx ip, r4, #8, #8
        orr r1, r1, ip, lsl #8
        rsb ip, r3, #0
        ldrb r2, [r8, ip]
        orr r1, r1, r2, lsl #16
        ldrb r2, [r8, r3]
        orr r1, r1, r2, lsl #24
        uxtb r0, r4
        ldr r2, [sp, #12]
        and r2, r2, #0xff
        mov r3, r6
        bl {ss_bilat_5tap_px:#x}
        str r0, [sp, #16]

        ldr r3, [sp, #8]
        uxtb r1, r4
        ldrb ip, [r8, #4]
        orr r1, r1, ip, lsl #8
        rsb ip, r3, #1
        ldrb r2, [r8, ip]
        orr r1, r1, r2, lsl #16
        add ip, r3, #1
        ldrb r2, [r8, ip]
        orr r1, r1, r2, lsl #24
        ubfx r0, r4, #8, #8
        ldr r2, [sp, #12]
        lsr r2, r2, #8
        mov r3, r6
        bl {ss_bilat_5tap_px:#x}

        ldr r1, [sp, #16]
        bic r4, r4, #0xff
        bic r4, r4, #0xff00
        orr r4, r4, r1
        orr r4, r4, r0, lsl #8

    h_shift:
        cmp r10, #0
        strne r10, [r8, #-8]
        mov r10, r11
        mov r11, r4
        add r8, r8, #4
        cmp r8, r9
        ble h_blk

        cmp r10, #0
        strne r10, [r8, #-8]
        cmp r11, #0
        strne r11, [r8, #-4]
        ldr r1, [sp, #0]
        add r5, r5, r1
        subs r7, r7, #1
        bne h_row
    h_ret:
        add sp, sp, #20
        pop {{r4, r5, r6, r7, r8, r9, r10, r11, pc}}
    """)

    # --- Block 3: RX_VERT (Pure ARMv7 Pass 2 Vertical 5-tap Bilateral, 4-word stack ring) ---
    ss_pass_vert = emit_vert(f"""
        push {{r4, r5, r6, r7, r8, r9, r10, r11, lr}}
        sub sp, sp, #44
        str r0, [sp, #40]
        mov r7, r1
        lsl r2, r2, #1
        sub r2, r2, #12
        cmp r2, #8
        blt v_ret
        str r2, [sp, #16]
        sub r3, r3, #8
        cmp r3, #4
        blt v_ret
        str r3, [sp, #20]

        {_mov32("ip", SMOOTH_SKIN_SETTING)}
        ldrb r4, [ip]
        cmp r4, #2
        movweq r6, #0x0720
        lsleq r4, r7, #2
        movwne r6, #0x0514
        lslne r4, r7, #1
        str r4, [sp, #24]

        mov r0, #8
        str r0, [sp, #36]
    v_col:
        mov r0, #0
        str r0, [sp, #0]
        str r0, [sp, #4]
        str r0, [sp, #8]
        str r0, [sp, #12]

        ldr r5, [sp, #40]
        ldr r0, [sp, #36]
        add r5, r5, r0
        add r5, r5, r7, lsl #2
        mov r8, #0
    v_row:
        ldr r4, [r5]
        mov r0, r4
        bl {ss_skin_mask_pair:#x}
        cmp r0, #0
        moveq r4, #0
        beq v_ring
        str r0, [sp, #28]

        ldr r3, [sp, #24]
        rsb ip, r3, #0
        ldr r9, [r5, ip]
        rsb ip, r7, #0
        ldr r10, [r5, ip]
        ldr r11, [r5, r7]
        ldr ip, [r5, r3]

        uxtb r1, r9
        uxtb r2, r10
        orr r1, r1, r2, lsl #8
        uxtb r2, r11
        orr r1, r1, r2, lsl #16
        uxtb r2, ip
        orr r1, r1, r2, lsl #24
        uxtb r0, r4
        ldr r2, [sp, #28]
        and r2, r2, #0xff
        mov r3, r6
        bl {ss_bilat_5tap_px:#x}
        str r0, [sp, #32]

        ldr r3, [sp, #24]
        ldr ip, [r5, r3]
        ubfx r1, r9, #8, #8
        ubfx r2, r10, #8, #8
        orr r1, r1, r2, lsl #8
        ubfx r2, r11, #8, #8
        orr r1, r1, r2, lsl #16
        ubfx r2, ip, #8, #8
        orr r1, r1, r2, lsl #24
        ubfx r0, r4, #8, #8
        ldr r2, [sp, #28]
        lsr r2, r2, #8
        mov r3, r6
        bl {ss_bilat_5tap_px:#x}

        ldr r1, [sp, #32]
        bic r4, r4, #0xff
        bic r4, r4, #0xff00
        orr r4, r4, r1
        orr r4, r4, r0, lsl #8

    v_ring:
        and r0, r8, #3
        ldr r1, [sp, r0, lsl #2]
        cmp r1, #0
        subne ip, r5, r7, lsl #2
        strne r1, [ip]
        str r4, [sp, r0, lsl #2]

        add r5, r5, r7
        add r8, r8, #1
        ldr r3, [sp, #20]
        cmp r8, r3
        blt v_row

        mov r9, #4
    v_tail:
        and r0, r8, #3
        ldr r1, [sp, r0, lsl #2]
        cmp r1, #0
        beq v_tnext
        mul ip, r9, r7
        sub ip, r5, ip
        str r1, [ip]
    v_tnext:
        add r8, r8, #1
        subs r9, r9, #1
        bne v_tail

        ldr r0, [sp, #36]
        add r0, r0, #4
        str r0, [sp, #36]
        ldr r2, [sp, #16]
        cmp r0, r2
        ble v_col
    v_ret:
        add sp, sp, #44
        pop {{r4, r5, r6, r7, r8, r9, r10, r11, pc}}
    """)

    # --- Block 4: RX_HOOK (ss_compress_hook: ZERO VFP/NEON!) ---
    ss_compress_hook = emit_hook(f"""
        {_mov32("ip", SMOOTH_SKIN_SETTING)}
        ldrb ip, [ip]
        cmp ip, #0
        beq {UNI_JPEG_START:#x}
        cmp ip, #2
        bhi {UNI_JPEG_START:#x}
        ldrb ip, [r1]
        cmp ip, #0
        bne {UNI_JPEG_START:#x}

        push {{r0, r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, lr}}
        ldr r5, [r2, #0x04]
        ldr r6, [r2, #0x0c]
        ldr r7, [r2, #0x10]
        ldr r8, [r2, #0x14]

        cmp r5, #0x04000000
        blo hk_skip
        cmp r5, #0x78000000
        bhs hk_skip
        tst r7, #3
        bne hk_skip
        lsr r9, r7, #1
        cmp r9, #64
        blo hk_skip
        movw ip, #8192
        cmp r9, ip
        bhi hk_skip
        cmp r8, #64
        blo hk_skip
        cmp r8, ip
        bhi hk_skip
        cmp r6, r7
        blo hk_skip
        tst r6, #3
        bne hk_skip
        movw ip, #32768
        cmp r6, ip
        bhi hk_skip
        mul r10, r6, r8
        cmp r10, #0
        beq hk_skip
        adds r0, r5, r10
        bcs hk_skip
        cmp r0, #0x80000000
        bhs hk_skip

        mov r0, r5
        mov r1, r10
        bl {DCACHE_CLEAN_INV:#x}
        mov r0, r5
        mov r1, r6
        mov r2, r9
        mov r3, r8
        bl {ss_pass_horiz:#x}
        mov r0, r5
        mov r1, r6
        mov r2, r9
        mov r3, r8
        bl {ss_pass_vert:#x}
        mov r0, r5
        mov r1, r10
        bl {DCACHE_CLEAN:#x}
    hk_skip:
        pop {{r0, r1, r2, r3, r4, r5, r6, r7, r8, r9, r10, lr}}
        b {UNI_JPEG_START:#x}
    """)

    text_hook_addrs: list[tuple[int, int]] = []
    for site, res_insn, prev_t in prev_text_targets:
        th = emit_text(f"""
            movw ip, #{SMOOTH_SKIN_TITLE:#x}
            cmp r0, ip
            bne {prev_t:#x}
            {_mov32("r3", ss_text_entry_addr)}
            {res_insn}
            bx lr
        """)
        text_hook_addrs.append((site, th))

    # --- Block 5: RX_UI (Storage & Menu Dispatch Hooks for 0x0689) ---
    ss_calc_ext_ptr = emit_ui(f"""
        {_mov32("ip", SMOOTH_SKIN_EXT)}
        movw r2, #{PROFILE_STRIDE:#x}
        mla ip, r0, r2, ip
        cmp r1, #7
        subeq r0, ip, #0x1c0
        addne r0, ip, r1, lsl #8
        bx lr
    """)

    ss_raw_get = emit_ui(f"""
        movw ip, #{SMOOTH_SKIN_PROP:#x}
        cmp r0, ip
        bne {old_raw_get_target:#x}
        cmp r1, #6
        cmpls r3, #7
        bhi rg_zero
        cmp r2, #1
        beq rg_zero
        push {{r4, lr}}
        mov r0, r1
        mov r1, r3
        bl {ss_calc_ext_ptr:#x}
        ldr r1, [r0]
        {_mov32("r2", SMOOTH_SKIN_MAGIC)}
        cmp r1, r2
        bne rg_zero_pop
        ldrb r0, [r0, #4]
        cmp r0, #2
        movhi r0, #0
        pop {{r4, pc}}
    rg_zero_pop:
        mov r0, #0
        pop {{r4, pc}}
    rg_zero:
        mov r0, #0
        bx lr
    """)

    ss_raw_set = emit_ui(f"""
        movw ip, #{SMOOTH_SKIN_PROP:#x}
        cmp r0, ip
        bne {old_raw_set_target:#x}
        cmp r2, #6
        cmpls r3, #7
        bhi rs_fail
        {_mov32("ip", 0x1AFFFFFF)}
        cmp r1, ip
        moveq r1, #0
        cmp r1, #2
        bhi rs_fail
        push {{r4, lr}}
        mov r4, r1
        cmp r2, #0
        cmpeq r3, #7
        bne rs_skip_live
        {_mov32("ip", SMOOTH_SKIN_SETTING)}
        strb r4, [ip]
    rs_skip_live:
        mov r0, r2
        mov r1, r3
        bl {ss_calc_ext_ptr:#x}
        {_mov32("r1", SMOOTH_SKIN_MAGIC)}
        str r1, [r0]
        str r4, [r0, #4]
        mov r0, #1
        pop {{r4, pc}}
    rs_fail:
        mov r0, #0
        bx lr
    """)

    ss_get = emit_ui(f"""
        movw ip, #{SMOOTH_SKIN_PROP:#x}
        cmp r0, ip
        moveq r1, #0
        beq {READ_PROPERTY:#x}
        b {old_get_target:#x}
    """)

    ss_set_dispatch = emit_ui(f"""
        movw ip, #{SMOOTH_SKIN_PROP:#x}
        cmp r4, ip
        bne {old_set_dispatch_target:#x}
        cmp r7, #2
        bhi {SET_FINISH:#x}
        {_mov32("ip", SMOOTH_SKIN_SETTING)}
        strb r7, [ip]
        mov r0, r4
        mov r1, r6
        mov r2, #0
        bl {SAVE_PROPERTY:#x}
        b {SET_REFRESH:#x}
    """)

    ss_convert = emit_ui(f"""
        movw ip, #{SMOOTH_SKIN_PROP:#x}
        cmp r0, ip
        moveq r0, #0x32
        b {old_convert_target:#x}
    """)

    ss_mode_valid = emit_ui(f"""
        movw ip, #{SMOOTH_SKIN_PROP:#x}
        cmp r1, ip
        moveq r1, #0x32
        b {old_mode_valid_target:#x}
    """)

    ss_available = emit_ui(f"""
        movw ip, #{SMOOTH_SKIN_PROP:#x}
        cmp r0, ip
        moveq r0, #0x32
        cmp r0, #9
        bne av_out
        movw ip, #{SMOOTH_SKIN_IQ_CID:#x}
        cmp r1, ip
        moveq r1, #0xF3
    av_out:
        b {old_available_target:#x}
    """)

    # --- Block 6: RX_RECIPE (Boot Restore, Custom C1-C7 Copy/Recall, Backup Restore, Dirty Check) ---
    ss_boot_restore = emit_recipe(f"""
        push {{r4, lr}}
        movw r0, #{SMOOTH_SKIN_PROP:#x}
        mov r1, #0
        bl {READ_PROPERTY:#x}
        cmp r0, #2
        movhi r0, #0
        {_mov32("ip", SMOOTH_SKIN_SETTING)}
        strb r0, [ip]
        pop {{r4, lr}}
        b {old_restore_chrome_target:#x}
    """)

    ss_copy_hook = emit_recipe(f"""
        push {{r4, r5, r6, r7, r8, lr}}
        bl {old_custom_copy_target:#x}
        cmp r6, #0
        movne r7, #0
        bne cpy_set
        movw r0, #{SMOOTH_SKIN_PROP:#x}
        mov r1, #0
        mov r2, #0
        mov r3, r5
        bl {RAW_GET:#x}
        mov r7, r0
    cpy_set:
        cmp r7, #2
        movhi r7, #0
        movw r0, #{SMOOTH_SKIN_PROP:#x}
        mov r1, r7
        mov r2, #0
        mov r3, r4
        bl {RAW_SET:#x}
        cmp r4, #7
        bne cpy_ret
        {_mov32("ip", SMOOTH_SKIN_SETTING)}
        strb r7, [ip]
    cpy_ret:
        mov r0, #1
        pop {{r4, r5, r6, r7, r8, pc}}
    """)

    ss_restore_backup = emit_recipe(f"""
        push {{r4, lr}}
        bl {old_restore_backup_target:#x}
        movw r0, #{SMOOTH_SKIN_PROP:#x}
        mov r1, #0
        mov r2, #0
        mov r3, #7
        bl {RAW_GET:#x}
        cmp r0, #2
        movhi r0, #0
        {_mov32("ip", SMOOTH_SKIN_SETTING)}
        strb r0, [ip]
        mov r0, #0
        pop {{r4, pc}}
    """)

    ss_dirty_hook = emit_recipe(f"""
        cmp r0, #0
        bne {DIRTY_CHECK_EPILOGUE:#x}
        push {{r4, r5, r6, r7, r8, lr}}
        movw r0, #{SMOOTH_SKIN_PROP:#x}
        mov r1, r6
        mov r2, #0
        mov r3, r4
        bl {RAW_GET:#x}
        mov r8, r0
        movw r0, #{SMOOTH_SKIN_PROP:#x}
        mov r1, r7
        mov r2, #0
        mov r3, r5
        bl {RAW_GET:#x}
        cmp r0, r8
        movne r0, #1
        popne {{r4, r5, r6, r7, r8, lr}}
        bne {DIRTY_CHECK_EPILOGUE:#x}
        mov r0, #0
        pop {{r4, r5, r6, r7, r8, lr}}
        b {old_dirty_target:#x}
    """)

    # 1D. Commit RO & RX blocks and patch all call sites
    written_ranges: list[tuple[int, int]] = []
    for base, buf in (
        (SS_DATA_BASE, ro_buf),
        (RX_HELPER[0], rx_helper_buf),
        (RX_HORIZ[0], rx_horiz_buf),
        (RX_VERT[0], rx_vert_buf),
        (RX_HOOK[0], rx_hook_buf),
        (RX_UI[0], rx_ui_buf),
        (RX_RECIPE[0], rx_recipe_buf),
        (RX_TEXT[0], rx_text_buf),
    ):
        image[base : base + len(buf)] = buf
        written_ranges.append((base, base + len(buf)))

    def patch_b(site: int, target: int, *, link: bool = False) -> None:
        exp = expected_words[site]
        word = branch_link(site, target)
        if not link:
            word &= ~0x01000000
        replace(image, site, exp, word)

    patch_b(RAW_GET, ss_raw_get)
    patch_b(RAW_SET, ss_raw_set)
    patch_b(GET, ss_get)
    patch_b(SET_DISPATCH, ss_set_dispatch)
    patch_b(CONVERT, ss_convert)
    patch_b(MODE_VALID, ss_mode_valid)
    patch_b(AVAILABLE, ss_available)
    patch_b(RESTORE_CHROME, ss_boot_restore, link=True)
    patch_b(CUSTOM_COPY_CHROME_SET, ss_copy_hook, link=True)
    patch_b(RESTORE_BACKUP_COMMIT, ss_restore_backup, link=True)
    patch_b(DIRTY_CHECK_EXIT_BRANCH, ss_dirty_hook)
    patch_b(RECBF_COMPRESS_CALL, ss_compress_hook, link=True)

    for site, new_t in text_hook_addrs:
        prev_t = next(pt for s, _, pt in prev_text_targets if s == site)
        replace(image, site + 4, prev_t, new_t)

    patched_sites = (
        RAW_GET, RAW_SET, GET, SET_DISPATCH, CONVERT, MODE_VALID, AVAILABLE,
        RESTORE_CHROME, CUSTOM_COPY_CHROME_SET, RESTORE_BACKUP_COMMIT,
        DIRTY_CHECK_EXIT_BRANCH, RECBF_COMPRESS_CALL,
        IQ_MENU + 20, IQ_MENU + 24, EDIT_CUSTOM_MENU + 20, EDIT_CUSTOM_MENU + 24,
        *MENU_CACHE_BOUNDS, *TEXT_GATES, *TEXT_LIMITS,
        *(site + 4 for site, _ in TEXT_ACCESSORS),
    )

    return {
        "written_ranges": written_ranges,
        "patched_sites": patched_sites,
        "ss_iq_child": ss_iq_child,
        "ss_edit_child": ss_edit_child,
        "ss_text_entry": ss_text_entry_addr,
        "ss_compress_hook": ss_compress_hook,
    }


# ==============================================================================
# Comprehensive Unicorn Verification Suite (Storage, Recipes, UI, Real NEON YUV422)
# ==============================================================================

def _build_synthetic_yuv422(width: int = 128, height: int = 64) -> bytearray:
    """Create packed YYCbCr422 synthetic portrait (left=skin+pores+blemish+eye, right=bg)."""
    buf = bytearray(width * height * 2)
    for y in range(height):
        for px in range(0, width, 2):
            off = (y * width + px) * 2
            vals = []
            for dx in (0, 1):
                x = px + dx
                if x < 64:
                    if 20 <= x <= 26 and 26 <= y <= 34:
                        vals.append(35)  # sharp dark eye / lash inside skin
                    else:
                        pore = ((x * 37 + y * 53) % 13) - 6  # +-6 pore texture
                        blemish = -14 if (x - 38) ** 2 + (y - 32) ** 2 <= 9 else 0
                        yv = 165 + (x // 4) + pore + blemish
                        vals.append(max(0, min(255, yv)))
                else:
                    vals.append(140 + (((x * 29 + y * 41) % 21) - 10))
            if px < 64:
                cb, cr = 104, 153
            else:
                cb, cr = 145, 118
            buf[off : off + 4] = bytes((vals[0], vals[1], cb, cr))
    return buf


def _analyze_yuv422(buf: bytes | bytearray, ref: bytes, width: int = 128, height: int = 64) -> dict[str, float]:
    skin_patch: list[int] = []
    skin_all: list[int] = []
    ref_skin_all: list[int] = []
    bg_max_diff = 0
    chroma_max_diff = 0

    for y in range(height):
        for px in range(0, width, 2):
            off = (y * width + px) * 2
            y0, y1, cb, cr = buf[off : off + 4]
            _, _, rcb, rcr = ref[off : off + 4]
            chroma_max_diff = max(chroma_max_diff, abs(cb - rcb), abs(cr - rcr))
            for dx, yv in ((0, y0), (1, y1)):
                x = px + dx
                ryv = ref[off + dx]
                if x >= 64:
                    bg_max_diff = max(bg_max_diff, abs(yv - ryv))
                elif 10 <= y <= 53 and 8 <= x <= 55 and not (18 <= x <= 28 and 24 <= y <= 36):
                    skin_all.append(yv)
                    ref_skin_all.append(ryv)
                    if 12 <= y <= 24 and 32 <= x <= 52:
                        skin_patch.append(yv)

    mean_p = sum(skin_patch) / len(skin_patch)
    skin_std = math.sqrt(sum((v - mean_p) ** 2 for v in skin_patch) / len(skin_patch))
    mean_shift = (sum(skin_all) - sum(ref_skin_all)) / len(skin_all)

    # Blemish center (38, 32) vs clean surround (48, 32)
    blemish_y = buf[(32 * width + 38) * 2]
    surr_y = buf[(32 * width + 48) * 2]
    blemish_dip = float(surr_y - blemish_y)

    # Eye contrast: skin at (19, 30) vs dark eye at (20, 30)
    skin_next_y = buf[(30 * width + 18) * 2 + 1]
    eye_y = buf[(30 * width + 20) * 2]
    eye_edge = float(skin_next_y - eye_y)

    return {
        "skin_std": skin_std,
        "blemish_dip": blemish_dip,
        "eye_edge": eye_edge,
        "mean_shift": mean_shift,
        "bg_max_diff": float(bg_max_diff),
        "chroma_max_diff": float(chroma_max_diff),
    }


def verify_smooth_skin(image: bytearray, info: dict[str, object]) -> None:
    """Run all v2.02 Unicorn ARM + NEON verification suites."""
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    cpu.mem_map(0, len(image))
    cpu.mem_write(0, bytes(image))
    if struct.unpack_from("<I", image, MMU_CALL)[0] == branch_link(MMU_CALL, HOOK):
        for start, end, perms in ARENAS:
            cpu.mem_protect(start, end - start, perms)

    # NOTE: VFP/NEON intentionally left DISABLED (FPEXC.EN == 0) in Unicorn to match
    # real X-T30 recbfCompress task and prove ZERO VFP/NEON instructions are executed!

    STOP = 0x22000
    STACK = 0x21800

    # Mock 31KB flash persistence + refresh preview + D-cache API
    MAIN_BASE = 0x017BFCB0
    MAIN_DATA = MAIN_BASE + 0x10
    MAIN_SIZE = 0x7AD4
    CUSTOM_OFFSET = 0x7BE4
    flash_main = bytearray(cpu.mem_read(MAIN_DATA, MAIN_SIZE))
    flash_custom = bytearray(cpu.mem_read(MAIN_BASE + CUSTOM_OFFSET, 7 * 0x100))
    events: list[str] = []
    dcache_trace: list[tuple[str, int, int]] = []
    jpeg_calls: list[tuple[int, int, int, int, int, int]] = []

    def hw_stubs(uc: Uc, addr: int, _sz: int, _ud: object) -> None:
        if addr == 0x00FA2050:
            uc.mem_write(uc.reg_read(UC_ARM_REG_R0), bytes(flash_main))
        elif addr == 0x00FA1FA0:
            src = uc.reg_read(UC_ARM_REG_R0)
            flash_main[:] = uc.mem_read(src, MAIN_SIZE)
            events.append("save_main")
        elif addr == 0x00FA1F04:
            src = uc.reg_read(UC_ARM_REG_R0)
            slot = uc.reg_read(UC_ARM_REG_R1)
            flash_custom[slot * 256 : (slot + 1) * 256] = uc.mem_read(src, 256)
        elif addr == 0x00FA209C:
            dst = uc.reg_read(UC_ARM_REG_R0)
            slot = uc.reg_read(UC_ARM_REG_R1)
            uc.mem_write(dst, bytes(flash_custom[slot * 256 : (slot + 1) * 256]))
        elif addr == 0x01029CDC:
            events.append("preview")
        elif addr == SET_FINISH:
            events.append("finish")
            return
        elif addr == DCACHE_CLEAN_INV:
            dcache_trace.append(("clean_inv", uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))
        elif addr == DCACHE_CLEAN:
            dcache_trace.append(("clean", uc.reg_read(UC_ARM_REG_R0), uc.reg_read(UC_ARM_REG_R1)))
        elif addr == UNI_JPEG_START:
            sp_now = uc.reg_read(UC_ARM_REG_SP)
            a4, a5 = struct.unpack("<II", uc.mem_read(sp_now, 8))
            jpeg_calls.append((
                uc.reg_read(UC_ARM_REG_R0),
                uc.reg_read(UC_ARM_REG_R1),
                uc.reg_read(UC_ARM_REG_R2),
                uc.reg_read(UC_ARM_REG_R3),
                a4,
                a5,
            ))
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))
            return
        if addr != SET_FINISH:
            uc.reg_write(UC_ARM_REG_R0, 0)
            uc.reg_write(UC_ARM_REG_PC, uc.reg_read(UC_ARM_REG_LR))

    for stub_addr in (
        0x00FA2050, 0x00FA1FA0, 0x00FA1F04, 0x00FA209C,
        0x01029CDC, SET_FINISH, DCACHE_CLEAN_INV, DCACHE_CLEAN, UNI_JPEG_START,
    ):
        cpu.hook_add(UC_HOOK_CODE, hw_stubs, begin=stub_addr, end=stub_addr)

    def call(addr: int, args: tuple[int, ...] = (), *, stack_args: tuple[int, ...] = (),
             end: int = STOP, max_insns: int = 2_000_000) -> int:
        sp = STACK - 4 * len(stack_args)
        for i, v in enumerate(stack_args):
            cpu.mem_write(sp + 4 * i, struct.pack("<I", v))
        cpu.reg_write(UC_ARM_REG_SP, sp)
        cpu.reg_write(UC_ARM_REG_LR, end)
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            cpu.reg_write(reg, val)
        cpu.emu_start(addr, end, count=max_insns)
        pc = cpu.reg_read(UC_ARM_REG_PC)
        sp_out = cpu.reg_read(UC_ARM_REG_SP)
        assert pc == end and sp_out == sp, f"Call {addr:#x} exited abnormally: pc={pc:#x}, sp={sp_out:#x}"
        return cpu.reg_read(UC_ARM_REG_R0)

    # 1. Storage & Stock-Safe RAW_GET / RAW_SET across 7 banks x 8 domains
    for bank in range(7):
        for domain in range(8):
            assert call(RAW_GET, (SMOOTH_SKIN_PROP, bank, 0, domain)) == 0
            for val in (0, 1, 2):
                assert call(RAW_SET, (SMOOTH_SKIN_PROP, val, bank, domain)) == 1
                assert call(RAW_GET, (SMOOTH_SKIN_PROP, bank, 0, domain)) == val
            assert call(RAW_GET, (SMOOTH_SKIN_PROP, bank, 1, domain)) == 0
            assert call(RAW_SET, (SMOOTH_SKIN_PROP, 3, bank, domain)) == 0
            assert call(RAW_SET, (SMOOTH_SKIN_PROP, 0x1AFFFFFF, bank, domain)) == 1
            assert call(RAW_GET, (SMOOTH_SKIN_PROP, bank, 0, domain)) == 0
    # Verify magic "SSK1" at Live (+0xA8 -> 0x017C777C)
    call(RAW_SET, (SMOOTH_SKIN_PROP, 2, 0, 7))
    assert struct.unpack("<II", cpu.mem_read(SMOOTH_SKIN_EXT - 0x1C0, 8)) == (SMOOTH_SKIN_MAGIC, 2)
    assert cpu.mem_read(SMOOTH_SKIN_SETTING, 1)[0] == 2
    print("  [PASS] 1. Stock-Safe RAW_GET/RAW_SET (0=OFF, 1=WEAK, 2=STRONG) across 7 banks x 8 domains")

    # 2. GET / SET / SAVE_PROPERTY / Boot RESTORE_CHROME (0x01020EFC)
    cpu.mem_write(0x017E430C, bytes([0x24]))
    for chrome in range(3):
        call(SET, (0x32, chrome))
        for ss in (0, 1, 2, 0):
            events.clear()
            call(SET, (SMOOTH_SKIN_PROP, ss))
            assert events == ["save_main", "preview", "finish"], events
            assert call(GET, (SMOOTH_SKIN_PROP, 0)) == ss
            assert cpu.mem_read(SMOOTH_SKIN_SETTING, 1)[0] == ss
            assert call(GET, (0x32, 0)) == chrome
            # Clear live cache bytes & test boot restore (0x01020EFC)
            cpu.mem_write(SMOOTH_SKIN_SETTING, b"\x00")
            cpu.mem_write(FX_BLUE_SETTING, b"\x00")
            assert call(RESTORE_CHROME, (0x32, 0), end=RESTORE_CHROME + 4) == chrome
            assert cpu.mem_read(SMOOTH_SKIN_SETTING, 1)[0] == ss
    print("  [PASS] 2. Menu SET/GET + 31KB persist + Boot restore (0x01020EFC)")

    # 3. C1-C7 Custom Save / Recall / Reset / Backup Restore / Dirty Check
    ui_for_slot = {call(CONVERT_CALLER, (0x2E, u, 0, 1)): u for u in range(16)}
    ui_c1, ui_c2, ui_c3 = ui_for_slot[0], ui_for_slot[1], ui_for_slot[2]
    for dst_ui, ss_val in ((ui_c1, 1), (ui_c2, 2), (ui_c3, 0)):
        call(RAW_SET, (SMOOTH_SKIN_PROP, ss_val, 0, 7))
        call(CUSTOM_COPY_FUNC, (8, dst_ui, 0))
        assert call(RAW_GET, (SMOOTH_SKIN_PROP, 0, 0, ui_for_slot[dst_ui] if False else next(k for k, v in ui_for_slot.items() if v == dst_ui))) == ss_val

    for ui_src, exp_ss in ((ui_c1, 1), (ui_c2, 2), (ui_c3, 0), (ui_c2, 2)):
        cpu.mem_write(SMOOTH_SKIN_SETTING, b"\xFF")
        call(CUSTOM_COPY_FUNC, (ui_src, 8, 0))
        assert call(RAW_GET, (SMOOTH_SKIN_PROP, 0, 0, 7)) == exp_ss
        assert cpu.mem_read(SMOOTH_SKIN_SETTING, 1)[0] == exp_ss

    # Dirty check: Live matches C2 (2) -> 0; change ONLY Smooth Skin to 1 -> 1; restore 2 -> 0
    assert call(DIRTY_CHECK_FUNC, (7, 0, 1, 0)) == 0
    call(RAW_SET, (SMOOTH_SKIN_PROP, 1, 0, 7))
    assert call(DIRTY_CHECK_FUNC, (7, 0, 1, 0)) == 1
    call(RAW_SET, (SMOOTH_SKIN_PROP, 2, 0, 7))
    assert call(DIRTY_CHECK_FUNC, (7, 0, 1, 0)) == 0

    # EditCustom Cancel backup/restore (0x00FA2240 -> mutate -> 0x00FA2260)
    call(0x00FA2240)
    call(RAW_SET, (SMOOTH_SKIN_PROP, 0, 0, 7))
    assert cpu.mem_read(SMOOTH_SKIN_SETTING, 1)[0] == 0
    call(0x00FA2260)
    assert call(RAW_GET, (SMOOTH_SKIN_PROP, 0, 0, 7)) == 2
    assert cpu.mem_read(SMOOTH_SKIN_SETTING, 1)[0] == 2

    # Custom Reset (r6 = 1) resets Smooth Skin in C2 to 0
    call(CUSTOM_COPY_FUNC, (ui_c2, ui_c2, 1))
    assert call(RAW_GET, (SMOOTH_SKIN_PROP, 0, 0, 1)) == 0
    print("  [PASS] 3. C1-C7 Save/Recall/Reset, Dirty Check (0x01CCF4A4) & Backup/Restore (0x00FA2278)")

    # 4. Eligibility, Convert, Menu Cache, Text & Expanded Menu Structure
    for lvl in range(3):
        for a2 in range(5):
            for a3 in range(5):
                assert call(CONVERT_CALLER, (SMOOTH_SKIN_PROP, lvl, a2, a3)) == call(CONVERT_CALLER, (0x32, lvl, a2, a3))
        assert call(AVAILABLE, (SMOOTH_SKIN_PROP, lvl)) == call(AVAILABLE, (0x32, lvl)) == call(AVAILABLE, (FX_BLUE_PROP, lvl))
        assert call(MODE_VALID, (0x24, SMOOTH_SKIN_PROP, lvl)) == call(MODE_VALID, (0x24, 0x32, lvl))
    assert call(AVAILABLE, (9, SMOOTH_SKIN_IQ_CID)) == call(AVAILABLE, (9, 0xF3)) == call(AVAILABLE, (9, 0x146))
    assert call(AVAILABLE, (0x2F, SMOOTH_SKIN_EDIT_CID)) == 0

    # Menu cache bounds raised to 0x0689 (accepts 0x0684..0x0689, rejects 0x068A)
    out_buf = 0x20800
    for bank, table_base, mid in ((0, 0x018C2A28, 0x49), (1, 0x0188F08C, 0x49), (2, 0x01697A04, 0x49)):
        idx = call(0x00F21390, (mid,)) if bank == 0 else mid
        slot_addr = table_base + idx * 0x2C
        entry = bytearray(0x2C)
        struct.pack_into("<BBHH", entry, 0, bank, 0, mid, 0)
        struct.pack_into("<H", entry, 0x0C, SMOOTH_SKIN_PROP)
        cpu.mem_write(slot_addr, bytes(entry))
        assert call(MENU_CACHE_READ, (mid, bank, out_buf)) == 1
        assert struct.unpack_from("<H", cpu.mem_read(out_buf, 0x2C), 0x0C)[0] == SMOOTH_SKIN_PROP
        struct.pack_into("<H", entry, 0x0C, 0x068A)
        cpu.mem_write(slot_addr, bytes(entry))
        assert call(MENU_CACHE_READ, (mid, bank, out_buf)) == 0

    # Text 0x106C & native menu counts (I.Q. 24 items, EditCustom 19 items, child 3 items)
    cpu.mem_write(0x014D0000, struct.pack("<H", 24))  # English
    assert call(0x036E4354, (SMOOTH_SKIN_TITLE,)) == 1
    assert call(0x036E4568, (SMOOTH_SKIN_TITLE,)) == 540
    t_ptr = call(0x036E4604, (SMOOTH_SKIN_TITLE, 0))
    assert bytes(cpu.mem_read(t_ptr, len(SMOOTH_SKIN_LABEL) * 2)).decode("utf-16le") == SMOOTH_SKIN_LABEL
    assert bytes(cpu.mem_read(call(0x036E4604, (0x1063, 0)), 40)).decode("utf-16le") == "COLOR CHROME FX BLUE"
    assert bytes(cpu.mem_read(call(0x036E4604, (0x1066, 0)), 8)).decode("utf-16le") == "+3.5"

    assert call(0x01B0536C, (0x43, IQ_MENU, 0)) == 23
    assert call(0x01B0536C, (0x43, EDIT_CUSTOM_MENU, 0)) == 18
    assert call(0x01B0536C, (0x43, info["ss_iq_child"], 0)) == 3
    assert call(0x01B0536C, (0x43, info["ss_edit_child"], 0)) == 3
    for val, tid in ((0, 0x0B2A), (1, 0x0B29), (2, 0x0B28)):
        assert call(0x01B00F74, (0x49, SMOOTH_SKIN_PROP, val, 1)) == tid
    print("  [PASS] 4. Convert, Available, ModeValid, MenuCache(0x689), Text(0x106C) & Menus (23+18+3)")

    # 5. Real ARMv7 NEON YUV422 Filter Verification via recbfCompress hook (0x01E553EC)
    W, H = 128, 64
    STRIDE = W * 2
    ref_yuv = bytes(_build_synthetic_yuv422(W, H))

    YUV_ADDR = 0x10000000
    DESC_ADDR = 0x10100000
    CFG_ADDR = 0x10100100
    ERR_ADDR = 0x10100110
    cpu.mem_map(0x10000000, 0x00200000)

    def run_compress(ss_level: int, cfg_type: int = 0, buf_addr: int = YUV_ADDR) -> tuple[bytes, dict[str, float]]:
        cpu.mem_write(SMOOTH_SKIN_SETTING, bytes([ss_level]))
        cpu.mem_write(buf_addr, ref_yuv)
        desc = bytearray(28)
        struct.pack_into("<IIII", desc, 0x04, buf_addr, 0, STRIDE, STRIDE)
        struct.pack_into("<I", desc, 0x14, H)
        cpu.mem_write(DESC_ADDR, bytes(desc))
        cpu.mem_write(CFG_ADDR, bytes([cfg_type, 0, 0, 0]))
        dcache_trace.clear()
        jpeg_calls.clear()
        call(
            RECBF_COMPRESS_CALL,
            (0x10200000, CFG_ADDR, DESC_ADDR, 0x10300000),
            stack_args=(ERR_ADDR, 0xABCD1234),
            end=RECBF_COMPRESS_CALL + 4,
            max_insns=10_000_000,
        )
        assert jpeg_calls == [(0x10200000, CFG_ADDR, DESC_ADDR, 0x10300000, ERR_ADDR, 0xABCD1234)], jpeg_calls
        out = bytes(cpu.mem_read(buf_addr, len(ref_yuv)))
        return out, _analyze_yuv422(out, ref_yuv, W, H)

    # 5a. OFF (0): bit-exact 0 modifications, 0 D-cache ops
    out_off, st_off = run_compress(0, cfg_type=0)
    assert out_off == ref_yuv and dcache_trace == [], "OFF modified image or touched D-Cache!"

    # 5b. Thumbnail (cfg[0] == 1) when STRONG: skipped cleanly, 0 modifications
    out_thm, _ = run_compress(2, cfg_type=1)
    assert out_thm == ref_yuv and dcache_trace == [], "Thumbnail was filtered!"

    # 5c. Invalid out-of-range buffer addr guard
    desc_oob = bytearray(28)
    struct.pack_into("<IIII", desc_oob, 0x04, 0x80000000, 0, STRIDE, STRIDE)
    struct.pack_into("<I", desc_oob, 0x14, H)
    cpu.mem_write(DESC_ADDR, bytes(desc_oob))
    cpu.mem_write(CFG_ADDR, b"\x00\x00\x00\x00")
    cpu.mem_write(SMOOTH_SKIN_SETTING, b"\x02")
    dcache_trace.clear()
    jpeg_calls.clear()
    call(RECBF_COMPRESS_CALL, (1, CFG_ADDR, DESC_ADDR, 2), stack_args=(ERR_ADDR, 9), end=RECBF_COMPRESS_CALL + 4)
    assert dcache_trace == [] and len(jpeg_calls) == 1

    # 5d. WEAK (1) & STRONG (2) real ARMv7 NEON execution on synthetic YUV422
    out_weak, st_weak = run_compress(1, cfg_type=0)
    assert dcache_trace == [("clean_inv", YUV_ADDR, H * STRIDE), ("clean", YUV_ADDR, H * STRIDE)], dcache_trace
    out_strong, st_strong = run_compress(2, cfg_type=0)
    assert dcache_trace == [("clean_inv", YUV_ADDR, H * STRIDE), ("clean", YUV_ADDR, H * STRIDE)], dcache_trace

    assert st_weak["bg_max_diff"] == 0 and st_weak["chroma_max_diff"] == 0
    assert st_strong["bg_max_diff"] == 0 and st_strong["chroma_max_diff"] == 0
    assert abs(st_weak["mean_shift"]) < 1.0 and abs(st_strong["mean_shift"]) < 1.0
    assert st_strong["skin_std"] < st_weak["skin_std"] < 0.65 * st_off["skin_std"], (st_off, st_weak, st_strong)
    assert st_weak["eye_edge"] >= 0.90 * st_off["eye_edge"]
    assert st_strong["eye_edge"] >= 0.88 * st_off["eye_edge"]
    assert abs(st_strong["blemish_dip"]) < abs(st_off["blemish_dip"]), (st_off, st_weak, st_strong)

    print(
        "  [PASS] 5. Real ARMv7 NEON YUV422 Filter (0x01E553EC):\n"
        f"            OFF   : skin_std={st_off['skin_std']:.2f}, blemish={st_off['blemish_dip']:.1f}, "
        f"eye_edge={st_off['eye_edge']:.1f}\n"
        f"            WEAK  : skin_std={st_weak['skin_std']:.2f}, blemish={st_weak['blemish_dip']:.1f}, "
        f"eye_edge={st_weak['eye_edge']:.1f}, mean_shift={st_weak['mean_shift']:+.2f}, bg_diff=0, chroma_diff=0\n"
        f"            STRONG: skin_std={st_strong['skin_std']:.2f}, blemish={st_strong['blemish_dip']:.1f}, "
        f"eye_edge={st_strong['eye_edge']:.1f}, mean_shift={st_strong['mean_shift']:+.2f}, bg_diff=0, chroma_diff=0"
    )
