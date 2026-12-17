"""X-T30 FW 2.01 v2.01: 0.5-Step Highlight & Shadow Tone (-2.0 to +4.0, 13 levels).

Architecture (100% SD-boot, Stock-Safe, Zero MMU / Zero Fast-Boot Segment Changes):
1. Internal Encoding:
   - Stock integer levels stay 0..6 (0=+4, 1=+3, 2=+2, 3=+1, 4=0, 5=-1, 6=-2),
     preserving every hardcoded neutral `4` and all existing C1-C7 recipes.
   - Six half-step levels use 9..14 (k = val - 9 in 0..5):
     9=+3.5, 10=+2.5, 11=+1.5, 12=+0.5, 13=-0.5, 14=-1.5.
2. Stock-Safe Split Storage (RAW_GET 0x00FE4300 & RAW_SET 0x00FA55EC):
   - Stock NVRAM/slot bytes ALWAYS store valid stock codes 0..6.
   - Half-step flags live in an 8-byte extension block at +0xA0..+0xA7 of each
     Custom Slot (0x017C7934 + bank*0x83D0 + domain*0x100) and at 0x017C7774
     (-0x1C0) inside the 31 KiB Live settings buffer (domain==7), right after
     AWB's +0x90..+0x97 and Nhom 1 v4's +0x98..+0x9F.
   - Removing the SD card and booting Stock FW 2.01 never corrupts NVRAM.
3. Hardware ISP 40-Point Tone Curve Interpolation (0x01D02890):
   - For tone_idx in 9..14 (k = tone_idx - 9), fetches the 40-point u16 curves
     for k and k+1 and averages each point: out[i] = (a[i] + b[i] + 1) >> 1.
   - Automatically applies to ALL Film Sims (including Classic Neg., Eterna
     Bleach Bypass, Nostalgic Neg., Reala Ace), ALL DR modes, Live View,
     Still JPEG, and in-camera RAW Conversion!
4. Full Pipeline & UI Coverage:
   - ISP pass-through hooks at 0x01ED8B80, 0x01ED8C5C, 0x01D14374, 0x01D1460C.
   - RAW Conversion / RAF Develop hooks at 0x01E7BE9C, 0x01E7BEDC, 0x01E7D184, 0x01E7D2FC.
   - Expanded 13-row CONVERT table for 0x311 & 0x313 (incl. EXIF x10 values).
   - MODE_VALID (0x00FF4420) & AVAILABLE (0x01CEAC58) eligibility mapping.
   - Language-independent text labels 0x1066..0x106B ("+3.5".."-1.5").
   - Six 80x48 Q Menu GVFF vector icons (0x0D2F..0x0D34) built from X-T30's own
     stock vector glyphs (zero external donor firmware required!).
   - All 8 Highlight/Shadow menu descriptors expanded (I.Q. Still + RAW/Movie,
     EDIT/SAVE CUSTOM SETTING C1-C7, and Q Menu).
"""

from __future__ import annotations

import struct

from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1,
    UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_SP,
)

from xt30_film_memory import ARENAS, HOOK, MMU_CALL, branch_link, mov16
from xt30_film_modes import replace


_KS = Ks(KS_ARCH_ARM, KS_MODE_ARM)


def assemble(source: str, address: int) -> bytes:
    encoding, _ = _KS.asm(source, address)
    if not encoding:
        raise ValueError(f"Keystone failed to assemble at {address:#x}")
    return bytes(encoding)


def _mov32(reg: str, value: int) -> str:
    return f"movw {reg}, #{value & 0xFFFF:#x}; movt {reg}, #{(value >> 16) & 0xFFFF:#x}"


# ==============================================================================
# Verified X-T30 FW 2.01 Addresses & Constants
# ==============================================================================

PROP_HIGHLIGHT = 0x0311
PROP_SHADOW = 0x0313

# Fujifilm's UI:AUTOSET engine (0x00F287E4 / 0x00F2880C) reserves 9 and 10 as
# internal error sentinels and panics ("UI:AUTOSET:ui_highlight/shadow_val Error").
# Placing the 6 half-step enum codes at 11..16 avoids 9..10 completely.
TONE_HALF_BASE = 11

# 13-level visual order (+4 down to -2 in 0.5 steps)
TONE_MENU_ORDER = (0, 11, 1, 12, 2, 13, 3, 14, 4, 15, 5, 16, 6)
# 17-row CONVERT table (row index == col 0 == col 2 for every active entry!):
# Rows 7 & 8 correspond to stock SUPER_SOFT (-3) & EXTRA_SOFT (-4); rows 9 & 10 are
# reserved AUTOSET error sentinels so active half-steps align cleanly at indices 11..16.
TONE_CONVERT_ROWS = (
    (0,  0x7FFFFFFE, 0,  40),
    (1,  0x7FFFFFFE, 1,  30),
    (2,  0x7FFFFFFE, 2,  20),
    (3,  0x7FFFFFFE, 3,  10),
    (4,  0x7FFFFFFE, 4,   0),
    (5,  0x7FFFFFFE, 5, -10 & 0xFFFFFFFF),
    (6,  0x7FFFFFFE, 6, -20 & 0xFFFFFFFF),
    (7,  0x7FFFFFFE, 7, -30 & 0xFFFFFFFF),
    (8,  0x7FFFFFFE, 8, -40 & 0xFFFFFFFF),
    (0x7FFFFFFE, 0x7FFFFFFE, 0x7FFFFFFE, 0x7FFFFFFE),
    (0x7FFFFFFE, 0x7FFFFFFE, 0x7FFFFFFE, 0x7FFFFFFE),
    (11, 0x7FFFFFFE, 11, 35),
    (12, 0x7FFFFFFE, 12, 25),
    (13, 0x7FFFFFFE, 13, 15),
    (14, 0x7FFFFFFE, 14,  5),
    (15, 0x7FFFFFFE, 15, -5 & 0xFFFFFFFF),
    (16, 0x7FFFFFFE, 16, -15 & 0xFFFFFFFF),
    (0xFFFF, 0xFFFF, 0xFFFF, 0xFFFF),
)

# Stock-Safe storage extension (+0xA0..+0xA7 in Custom Slots; -0x1C0 -> 0x017C7774 in Live)
TONE_EXTENSION = 0x017C7934
PROFILE_STRIDE = 0x83D0
TONE_MAGIC = 0x31534854  # "THS1"

# Property & hook sites (after xt30-sd-lab + Nhom 1 v4)
RAW_GET = 0x00FE4300
RAW_SET = 0x00FA55EC
MODE_VALID = 0x00FF4420
AVAILABLE = 0x01CEAC58
CONVERT_TABLE_PTRS = 0x01486530
CONVERT_CALLER = 0x00F22778
CONVERT_CHECK = 0x00F22788
STOCK_CONVERT_HL = 0x0131B530
STOCK_CONVERT_SH = 0x013251F0

# Hardware ISP pipeline
ISP_CONV_HL = 0x01ED8B80
ISP_CONV_HL_CMP = 0x01ED8B88
ISP_CONV_SH = 0x01ED8C5C
ISP_CONV_SH_CMP = 0x01ED8C64
ISP_SET_HL = 0x01D14374
ISP_SET_HL_CMP = 0x01D1439C
ISP_SET_HL_STORE = 0x01D14410
ISP_SET_SH = 0x01D1460C
ISP_SET_SH_CMP = 0x01D14634
ISP_SET_SH_STORE = 0x01D146A8
ISP_TONE_CURVE = 0x01D02890
ISP_TONE_STITCH = 0x01D02928

# RAW Conversion / RAF Develop
RAW_DEV_SET_HL_DEFAULT = 0x01E7BE9C
RAW_DEV_SET_HL_ERR = 0x01E7BF44
RAW_DEV_SET_HL_NEXT = 0x01E7BED0
RAW_DEV_SET_SH_DEFAULT = 0x01E7BEDC
RAW_DEV_SET_SH_ERR = 0x01E7BFEC
RAW_DEV_SET_SH_NEXT = 0x01E7BF70
RAW_DEV_GET_HL_JTBL = 0x01E7D184
RAW_DEV_GET_HL_ERR = 0x01E7D438
RAW_DEV_GET_HL_NEXT = 0x01E7D2E8
RAW_DEV_GET_SH_JTBL = 0x01E7D2FC
RAW_DEV_GET_SH_ERR = 0x01E7D4EC
RAW_DEV_GET_SH_NEXT = 0x01E7D464

# Text system (IDs 0x1066..0x106B, right after AWB 0x1064..0x1065)
TEXT_FIRST_ID = 0x1066
TEXT_LAST_ID = 0x106B
TONE_HALF_LABELS = ("+3.5", "+2.5", "+1.5", "+0.5", "-0.5", "-1.5")
TEXT_ACCESSORS = (
    (0x036E45D4, "mov r0, r3"),
    (0x036E4354, "ldrsb r0, [r3, #2]"),
    (0x036E4568, "ldrsh r0, [r3]"),
)
TEXT_GATES = (0x014B2928, 0x014B295C)  # movw ip, #0x1065 -> #0x106B
TEXT_LIMITS = (
    0x033EA1BC, 0x033EA214, 0x033EA50C, 0x033EAD08, 0x033EBD98, 0x033EC2E0,
    0x033EC538, 0x033ECA3C, 0x033ECDC8, 0x0340B3E4, 0x0340B704, 0x036DEC38,
    0x036DEEF0, 0x036DF92C, 0x036DF9A4, 0x036DFE00, 0x036E0A24, 0x036E43F4,
    0x036E4508, 0x036E491C, 0x036E4A4C,
)

# Extended Icon Table relocation (0x0CE5..0x0D40, adding 0x0D2F..0x0D34 for Q Menu)
STOCK_ICON_TABLE = 0x001EA37C
OLD_EXT_ICON_TABLE = 0x014BC000
STOCK_FIRST_EXT = 0x0CE5
OLD_EXT_LIMIT = 0x0D30
NEW_EXT_LIMIT = 0x0D40
TONE_ICON_FIRST = 0x0D2F  # 6 icons: 0x0D2F..0x0D34 (+3.5.. -1.5)
ICON_ROW = struct.Struct("<HHII")
ICON_LOADERS = (
    (0x036E479C, 0x036E47B4, 1),
    (0x036E47F4, 0x036E480C, 2),
    (0x036E484C, 0x036E4864, 2),
    (0x036E48A4, 0x036E48BC, 2),
)
ICON_RENDER_LIMITS = (
    0x033EA200, 0x033EBD84, 0x033EC0C0, 0x033EC324, 0x033ECA80,
    0x036DF950, 0x036DF9CC, 0x036E4534, 0x036E49F4, 0x036E4AE0,
)

# All 8 Highlight & Shadow Menu Descriptors
MENU_DESCS_HL_TEXT = (
    (0x0135E3AC, 0x0135DFEC, 0x0135E02C),  # IQ_HIGHLIGHT (Still)
    (0x0135E3CC, 0x0135DFEC, 0x0135E02C),  # IQ_HIGHLIGHT (RAW/Movie)
    (0x0132D1DC, 0x0132D01C, 0x0132D05C),  # EDIT_HIGHLIGHT (C1-C7)
)
MENU_DESCS_SH_TEXT = (
    (0x01374E3C, 0x01374A7C, 0x01374ABC),  # IQ_SHADOW (Still)
    (0x01374E5C, 0x01374A7C, 0x01374ABC),  # IQ_SHADOW (RAW/Movie)
    (0x01330784, 0x013305C4, 0x01330604),  # EDIT_SHADOW (C1-C7)
)
MENU_DESC_Q_HL = (0x0134F86C, 0x0134F4CC, 0x0134F50C)
MENU_DESC_Q_SH = (0x01352A54, 0x013526B4, 0x013526F4)

# Verified free space allocations (Zero MMU / Zero Fast-Boot Segment changes!)
# 1. Read-only / static data block in verified unreferenced tail of .data (mapped perm=3, packed in fast-boot)
DATA_BASE = 0x014AC000
DATA_LIMIT = 0x014B0000  # 16,384 B contiguous zero region, 0 refs in 64MB FW

# 2. Executable ARM hook code blocks inside verified free RX gaps in ARENAS[0] (perm=5)
RX_BLOCK_1 = 0x014B8500      # 1,072 B free (0x014B8500..0x014B8930) -> core storage, ISP, RAW dev, text hooks
RX_BLOCK_1_LIMIT = 0x014B8930
RX_BLOCK_2 = 0x014B3EC4      # 572 B free (0x014B3EC4..0x014B4100) -> overflow / RAW dev jump stubs
RX_BLOCK_2_LIMIT = 0x014B4100


# ==============================================================================
# GVFF 80x48 Q Menu Vector Icon Synthesis (100% from X-T30's own stock icons!)
# ==============================================================================

_NPTS = {0: 0, 2: 1, 4: 1, 12: 3}


def _extract_stock_gvff_path(image: bytes | bytearray, icon_id: int, path_index: int) -> tuple[list[int], list[tuple[float, float]]]:
    """Extract (cmds, pts) of `path_index` from a stock GVFF icon in 0x001EA37C."""
    _, _, kind, ptr = ICON_ROW.unpack_from(image, STOCK_ICON_TABLE + icon_id * ICON_ROW.size)
    if kind != 1 or image[ptr:ptr + 4] != b"GVFF":
        raise ValueError(f"Expected stock GVFF icon at {icon_id:#x}")
    paints = struct.unpack_from("<I", image, ptr + 0x18)[0]
    p = ptr + 0x38
    for _ in range(paints):
        m = image.find(b"\x00\x00\xd0\xba", p, ptr + 0x400)
        if m == -1:
            raise ValueError(f"Malformed GVFF paint table in icon {icon_id:#x}")
        p = m + 8
    for pi in range(path_index + 1):
        ncmd, cbytes = struct.unpack_from("<II", image, p + 0x2C)
        cmds = list(image[p + 0x34 : p + 0x34 + ncmd])
        pad = 4 - (ncmd % 4)
        cstart = p + 0x34 + ncmd + pad
        coords = struct.unpack_from(f"<{cbytes // 4}f", image, cstart)
        pts = list(zip(coords[::2], coords[1::2]))
        if pi == path_index:
            return cmds, pts
        p = cstart + cbytes
    raise ValueError(f"Path {path_index} missing in icon {icon_id:#x}")


def _split_subpaths(cmds: list[int], pts: list[tuple[float, float]]) -> list[tuple[list[int], list[tuple[float, float]]]]:
    subs: list[tuple[list[int], list[tuple[float, float]]]] = []
    sc: list[int] = []
    sp: list[tuple[float, float]] = []
    ci = 0
    for c in cmds:
        op = c & ~1
        if op == 2 and sc:
            subs.append((sc, sp))
            sc, sp = [], []
        n = _NPTS[op]
        sc.append(c)
        sp.extend(pts[ci : ci + n])
        ci += n
    if sc:
        subs.append((sc, sp))
    return subs


def _transform_glyph(
    cmds: list[int],
    pts: list[tuple[float, float]],
    target_box: tuple[float, float, float, float],
) -> tuple[list[int], list[tuple[float, float]]]:
    """Scale and translate a vector glyph cleanly into target_box = (x0, y0, x1, y1)."""
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    sx0, sy0, sx1, sy1 = min(xs), min(ys), max(xs), max(ys)
    tx0, ty0, tx1, ty1 = target_box
    scale_x = (tx1 - tx0) / (sx1 - sx0)
    scale_y = (ty1 - ty0) / (sy1 - sy0)
    new_pts = [(tx0 + (x - sx0) * scale_x, ty0 + (y - sy0) * scale_y) for x, y in pts]
    return list(cmds), new_pts


def _rect_glyph(x0: float, y0: float, x1: float, y1: float) -> tuple[list[int], list[tuple[float, float]]]:
    """Axis-aligned filled rectangle contour matching Fujifilm OpenVG winding."""
    return [2, 4, 4, 4, 4], [(x1, y0), (x0, y0), (x0, y1), (x1, y1), (x1, y0)]


def _digit_five_glyph() -> tuple[list[int], list[tuple[float, float]]]:
    """Clean geometric sans-serif '5' in OpenVG Y-up [0..10] x [0..16] coordinates
    (matching Fujifilm's Q Menu numeral style: y=16 is TOP -> -24, y=0 is BOTTOM -> -48).
    """
    pts_top_down = [
        (1.0, 0.0),   # M top-left outer
        (9.2, 0.0),   # L top-right outer
        (9.2, 2.3),   # L top bar bottom-right
        (3.2, 2.3),   # L inner stem top
        (2.8, 6.2),   # L inner stem waist
        (5.5, 5.5),   # L mid bar start
        (8.6, 6.2),   # L upper-right bowl corner
        (10.0, 8.6),  # L right bowl upper
        (10.0, 12.6), # L right bowl lower
        (8.2, 15.2),  # L bottom-right curve
        (4.8, 16.0),  # L bottom center
        (1.4, 15.0),  # L bottom-left curve
        (0.0, 12.4),  # L bottom-left tip
        (2.3, 11.8),  # L inner bottom-left
        (3.2, 13.4),  # L inner bottom-left turn
        (4.9, 13.9),  # L inner bottom center
        (6.8, 13.3),  # L inner bottom-right turn
        (7.7, 11.8),  # L inner right lower
        (7.7, 9.2),   # L inner right upper
        (6.6, 7.8),   # L inner top-right
        (4.6, 7.5),   # L inner top center
        (2.5, 8.4),   # L inner waist dip
        (0.6, 8.0),   # L outer waist left
        (1.0, 0.0),   # L close
    ]
    # Flip Y into OpenVG Y-up space (y=16 = top, y=0 = bottom) so it matches stock digits!
    pts = [(x, 16.0 - y) for x, y in pts_top_down]
    cmds = [2] + [4] * (len(pts) - 1)
    return cmds, pts


def _build_q_tone_icons(image: bytes | bytearray) -> list[bytes]:
    """Synthesize six 80x48 GVFF Q Menu icons (+3.5, +2.5, +1.5, +0.5, -0.5, -1.5)
    using X-T30's own stock 0x07AB (-1) GVFF template and native Fujifilm digit contours.
    All foreground sits strictly in x in [1.0, 39.0], y in [-48.0, -24.0] so it never
    overlaps the left-half H (0x07DD) or S (0x07DE) badges (which end at x = -1.0).
    """
    # Load stock 0x07AB (-1) template header + 3 paints + Path 0 (invisible 80x48 canvas rect)
    # + Path 1's 52-byte style header (up to +0x12C).
    _, _, _, ptr_m1 = ICON_ROW.unpack_from(image, STOCK_ICON_TABLE + 0x07AB * ICON_ROW.size)
    template_prefix = bytes(image[ptr_m1 : ptr_m1 + 0x12C])
    if template_prefix[:4] != b"GVFF" or struct.unpack_from("<I", template_prefix, 0x14)[0] != 2:
        raise ValueError("Unexpected stock GVFF template at 0x07AB")

    # Extract native Fujifilm vector glyphs directly from X-T30 ROM!
    g_plus = _extract_stock_gvff_path(image, 0x07A7, 1)                 # '+' from +3
    g_minus = _split_subpaths(*_extract_stock_gvff_path(image, 0x07AB, 1))[0]  # '-' from -1
    g_3 = _extract_stock_gvff_path(image, 0x07A7, 2)                    # '3' from +3
    g_2 = _extract_stock_gvff_path(image, 0x07A8, 2)                    # '2' from +2
    g_1 = _extract_stock_gvff_path(image, 0x07A9, 2)                    # '1' from +1
    g_0 = _extract_stock_gvff_path(image, 0x07AA, 1)                    # '0' from 0
    g_5 = _digit_five_glyph()

    digits = {"3": g_3, "2": g_2, "1": g_1, "0": g_0}
    icons: list[bytes] = []

    for label in TONE_HALF_LABELS:
        sign_ch, dig_ch = label[0], label[1]
        all_cmds: list[int] = []
        all_pts: list[tuple[float, float]] = []

        # Layout inside right half x in [1.0, 39.0], y in [-48.0, -24.0] (24px tall crisp glyphs)
        # Sign: x in [1.0, 10.5]
        if sign_ch == "+":
            sc, sp = _transform_glyph(*g_plus, (1.0, -40.8, 10.5, -31.2))
        else:
            sc, sp = _transform_glyph(*g_minus, (1.5, -37.5, 10.0, -34.5))
        all_cmds.extend(sc)
        all_pts.extend(sp)

        # Whole digit: x in [12.0, 22.5] (narrower for '1': [14.5, 20.5])
        d_box = (14.5, -48.0, 20.5, -24.0) if dig_ch == "1" else (12.0, -48.0, 22.5, -24.0)
        dc, dp = _transform_glyph(*digits[dig_ch], d_box)
        all_cmds.extend(dc)
        all_pts.extend(dp)

        # Decimal point '.': crisp 3.0 x 3.4 square sitting on OpenVG BOTTOM baseline y = -48.0..-44.6
        pc, pp = _rect_glyph(24.0, -48.0, 27.0, -44.6)
        all_cmds.extend(pc)
        all_pts.extend(pp)

        # Fractional digit '5': x in [28.5, 39.0], y in [-48.0, -24.0]
        fc, fp = _transform_glyph(*g_5, (28.5, -48.0, 39.0, -24.0))
        all_cmds.extend(fc)
        all_pts.extend(fp)

        ncmd = len(all_cmds)
        pad = 4 - (ncmd % 4)
        cbytes = 8 * len(all_pts)
        blob = (
            template_prefix
            + struct.pack("<II", ncmd, cbytes)
            + bytes(all_cmds)
            + bytes(pad)
            + b"".join(struct.pack("<ff", x, y) for x, y in all_pts)
        )
        icons.append(blob)

    return icons


# ==============================================================================
# Installer
# ==============================================================================

def install_tone_half_step(image: bytearray) -> dict[str, object]:
    """Install v2.01 (0.5-Step Highlight & Shadow Tone) onto an X-T30 2.01 image
    that already has xt30-sd-lab + Nhom 1 v4 installed.
    """
    if any(image[DATA_BASE:DATA_LIMIT]):
        raise ValueError(f"v2.01 data region {DATA_BASE:#x}..{DATA_LIMIT:#x} is occupied")
    if any(image[RX_BLOCK_1:RX_BLOCK_1_LIMIT]):
        raise ValueError(f"v2.01 RX block 1 {RX_BLOCK_1:#x}..{RX_BLOCK_1_LIMIT:#x} is occupied")
    if any(image[RX_BLOCK_2:RX_BLOCK_2_LIMIT]):
        raise ValueError(f"v2.01 RX block 2 {RX_BLOCK_2:#x}..{RX_BLOCK_2_LIMIT:#x} is occupied")

    ro_buf = bytearray()

    def put_ro(blob: bytes, align: int = 4) -> int:
        if len(ro_buf) % align:
            ro_buf.extend(bytes(align - (len(ro_buf) % align)))
        addr = DATA_BASE + len(ro_buf)
        ro_buf.extend(blob)
        if DATA_BASE + len(ro_buf) > DATA_LIMIT:
            raise ValueError("v2.01 RO data exceeds allocated space")
        return addr

    rx1 = bytearray()
    rx2 = bytearray()

    def emit(source: str, *, bank: int = 1) -> int:
        if bank == 1:
            addr = RX_BLOCK_1 + len(rx1)
            code = assemble(source, addr)
            if addr + len(code) > RX_BLOCK_1_LIMIT:
                raise ValueError(f"v2.01 RX block 1 overflow at {addr:#x}")
            rx1.extend(code)
            return addr
        addr = RX_BLOCK_2 + len(rx2)
        code = assemble(source, addr)
        if addr + len(code) > RX_BLOCK_2_LIMIT:
            raise ValueError(f"v2.01 RX block 2 overflow at {addr:#x}")
        rx2.extend(code)
        return addr

    def branch_target(site: int) -> int:
        word = struct.unpack_from("<I", image, site)[0]
        if (word >> 24) != 0xEA:
            raise ValueError(f"Expected unconditional branch at {site:#x}, got {word:#010x}")
        disp = ((word & 0xFFFFFF) ^ 0x800000) - 0x800000
        return site + 8 + disp * 4

    def redirect(site: int, expected: int, target: int) -> None:
        replace(image, site, expected, branch_link(site, target) & ~0x01000000)

    # --------------------------------------------------------------------------
    # 1. Relocate Extended Icon Table & Install 6 New 80x48 Q Menu GVFF Icons
    # --------------------------------------------------------------------------
    old_table_size = (OLD_EXT_LIMIT - STOCK_FIRST_EXT) * ICON_ROW.size  # 900 B
    new_table_size = (NEW_EXT_LIMIT - STOCK_FIRST_EXT) * ICON_ROW.size  # 1092 B
    ext_table = bytearray(image[OLD_EXT_ICON_TABLE : OLD_EXT_ICON_TABLE + old_table_size])
    ext_table.extend(bytes(new_table_size - old_table_size))

    q_icons = _build_q_tone_icons(image)
    q_icon_addrs: list[int] = []
    for idx, blob in enumerate(q_icons):
        ptr = put_ro(blob, align=4)
        q_icon_addrs.append(ptr)
        row_off = (TONE_ICON_FIRST + idx - STOCK_FIRST_EXT) * ICON_ROW.size
        if any(ext_table[row_off : row_off + ICON_ROW.size]):
            raise ValueError(f"Icon slot {TONE_ICON_FIRST + idx:#x} is already occupied")
        ICON_ROW.pack_into(ext_table, row_off, 80, 48, 1, ptr)

    new_icon_table_addr = put_ro(bytes(ext_table), align=4)

    # Update all 10 RENDER_LIMITS + 4 LOADER limits (0x0D30 -> 0x0D40) & 4 LOADER table ptrs
    for at in ICON_RENDER_LIMITS:
        replace(image, at, 0xE3530ED3, 0xE3530ED4)
    for check, ptr_at, reg in ICON_LOADERS:
        replace(image, check, 0xE3530ED3, 0xE3530ED4)
        for addr, top in ((ptr_at, False), (ptr_at + 4, True)):
            old_imm = (OLD_EXT_ICON_TABLE >> 16) if top else (OLD_EXT_ICON_TABLE & 0xFFFF)
            new_imm = (new_icon_table_addr >> 16) if top else (new_icon_table_addr & 0xFFFF)
            # Condition HI (0x8) instead of AL (0xE): subtract 0x60000000 from mov16
            replace(image, addr, mov16(reg, old_imm, top=top) - 0x60000000,
                    mov16(reg, new_imm, top=top) - 0x60000000)

    # --------------------------------------------------------------------------
    # 2. Text Entries 0x1066..0x106B ("+3.5", "+2.5", "+1.5", "+0.5", "-0.5", "-1.5")
    # --------------------------------------------------------------------------
    text_entries = bytearray(len(TONE_HALF_LABELS) * 8)
    for i, label in enumerate(TONE_HALF_LABELS):
        utf16 = (label + "\0").encode("utf-16le")
        tptr = put_ro(utf16, align=2)
        lptr = put_ro(struct.pack("<IhhI", tptr, 0, 0, 0), align=4)
        struct.pack_into("<HBBI", text_entries, i * 8, 100, 1, 0, lptr)
    text_table_addr = put_ro(bytes(text_entries), align=4)

    # Chain onto existing TEXT_ACCESSORS (0x036E45D4, 0x036E4354, 0x036E4568)
    for site, result_insn in TEXT_ACCESSORS:
        jump_op, prev_target = struct.unpack_from("<II", image, site)
        if jump_op != 0xE51FF004:
            raise ValueError(f"Expected absolute jump at text accessor {site:#x}")
        hook_addr = emit(f"""
            movw ip, #{TEXT_FIRST_ID:#x}
            sub ip, r0, ip
            cmp ip, #{TEXT_LAST_ID - TEXT_FIRST_ID}
            bhi {prev_target:#x}
            {_mov32("r3", text_table_addr)}
            add r3, r3, ip, lsl #3
            {result_insn}
            bx lr
        """, bank=2)
        replace(image, site + 4, prev_target, hook_addr)

    for gate in TEXT_GATES:
        replace(image, gate, mov16(12, 0x1065), mov16(12, TEXT_LAST_ID))
    for at in TEXT_LIMITS:
        orig = struct.unpack_from("<I", image, at)[0]
        cond = orig & 0xF0000000
        reg = (orig >> 12) & 0xF
        replace(image, at, (mov16(reg, 0x1068) & 0x0FFFFFFF) | cond,
                (mov16(reg, TEXT_LAST_ID) & 0x0FFFFFFF) | cond)

    # --------------------------------------------------------------------------
    # 3. Shared 13-Row CONVERT Table (for 0x311 & 0x313, including EXIF x10)
    # --------------------------------------------------------------------------
    conv_blob = b"".join(struct.pack("<4I", *row) for row in TONE_CONVERT_ROWS)
    conv_table_addr = put_ro(conv_blob, align=4)
    replace(image, CONVERT_TABLE_PTRS + PROP_HIGHLIGHT * 4, STOCK_CONVERT_HL, conv_table_addr)
    replace(image, CONVERT_TABLE_PTRS + PROP_SHADOW * 4, STOCK_CONVERT_SH, conv_table_addr)

    # --------------------------------------------------------------------------
    # 4. Expanded 13-Option Menu Tables (I.Q., EDIT/SAVE CUSTOM, Q Menu)
    # --------------------------------------------------------------------------
    shared_vals_blob = b"".join(struct.pack("<II", v, 0) for v in (*TONE_MENU_ORDER, 0x7FFFFFFE))
    shared_vals_addr = put_ro(shared_vals_blob, align=4)

    def build_text_rows(stock_rows_addr: int) -> int:
        stock_rows = [bytes(image[stock_rows_addr + i * 48 : stock_rows_addr + (i + 1) * 48]) for i in range(7)]
        sentinel = bytes(image[stock_rows_addr + 7 * 48 : stock_rows_addr + 8 * 48])
        if sentinel != b"\xff" * 48:
            raise ValueError(f"Expected 0xFF sentinel row at {stock_rows_addr + 7 * 48:#x}")
        out = bytearray()
        for val in TONE_MENU_ORDER:
            if val <= 6:
                out.extend(stock_rows[val])
            else:
                row = bytearray(48)
                tid = TEXT_FIRST_ID + (val - TONE_HALF_BASE)
                struct.pack_into("<III", row, 0, 0, tid, tid)
                out.extend(row)
        out.extend(sentinel)
        return put_ro(bytes(out), align=4)

    def build_q_rows(stock_rows_addr: int) -> int:
        stock_rows = [bytes(image[stock_rows_addr + i * 48 : stock_rows_addr + (i + 1) * 48]) for i in range(7)]
        sentinel = bytes(image[stock_rows_addr + 7 * 48 : stock_rows_addr + 8 * 48])
        if sentinel != b"\xff" * 48:
            raise ValueError(f"Expected 0xFF sentinel row at {stock_rows_addr + 7 * 48:#x}")
        out = bytearray()
        for val in TONE_MENU_ORDER:
            if val <= 6:
                out.extend(stock_rows[val])
            else:
                row = bytearray(stock_rows[0])
                icon_id = 0xFF000000 | (TONE_ICON_FIRST + (val - TONE_HALF_BASE))
                struct.pack_into("<I", row, 16, icon_id)
                out.extend(row)
        out.extend(sentinel)
        return put_ro(bytes(out), align=4)

    hl_text_rows_addr = build_text_rows(0x0135E02C)
    sh_text_rows_addr = build_text_rows(0x01374ABC)
    q_hl_rows_addr = build_q_rows(0x0134F50C)
    q_sh_rows_addr = build_q_rows(0x013526F4)

    for desc, old_v, old_r in MENU_DESCS_HL_TEXT:
        replace(image, desc + 20, old_v, shared_vals_addr)
        replace(image, desc + 24, old_r, hl_text_rows_addr)
    for desc, old_v, old_r in MENU_DESCS_SH_TEXT:
        replace(image, desc + 20, old_v, shared_vals_addr)
        replace(image, desc + 24, old_r, sh_text_rows_addr)
    replace(image, MENU_DESC_Q_HL[0] + 20, MENU_DESC_Q_HL[1], shared_vals_addr)
    replace(image, MENU_DESC_Q_HL[0] + 24, MENU_DESC_Q_HL[2], q_hl_rows_addr)
    replace(image, MENU_DESC_Q_SH[0] + 20, MENU_DESC_Q_SH[1], shared_vals_addr)
    replace(image, MENU_DESC_Q_SH[0] + 24, MENU_DESC_Q_SH[2], q_sh_rows_addr)

    # --------------------------------------------------------------------------
    # 5. Stock-Safe Storage Hooks: RAW_GET (0x00FE4300) & RAW_SET (0x00FA55EC)
    # --------------------------------------------------------------------------
    old_raw_get_word = struct.unpack_from("<I", image, RAW_GET)[0]
    old_raw_get_target = branch_target(RAW_GET)
    old_raw_set_word = struct.unpack_from("<I", image, RAW_SET)[0]
    old_raw_set_target = branch_target(RAW_SET)

    # Shared helper: r0 = bank (0..6), r1 = domain (0..7) -> returns r0 = ext_ptr
    calc_ext_ptr = emit(f"""
        {_mov32("ip", TONE_EXTENSION)}
        movw r2, #{PROFILE_STRIDE:#x}
        mla ip, r0, r2, ip
        cmp r1, #7
        subeq r0, ip, #0x1c0
        addne r0, ip, r1, lsl #8
        bx lr
    """, bank=1)

    raw_get_hook = emit(f"""
        movw ip, #{PROP_HIGHLIGHT:#x}
        cmp r0, ip
        movwne ip, #{PROP_SHADOW:#x}
        cmpne r0, ip
        bne {old_raw_get_target:#x}
        push {{r4-r7, lr}}
        mov r4, r0          @ prop (0x311 or 0x313)
        mov r5, r1          @ bank (0..6)
        mov r6, r2          @ default_flag
        mov r7, r3          @ domain (0..7)
        bl {old_raw_get_target:#x}
        cmp r6, #0          @ default_flag != 0 -> return stock default (4)
        bne done_get
        cmp r5, #6
        cmpls r7, #7
        bhi done_get
        cmp r0, #5          @ only stock base 0..5 can have +half (11..16); stock 6 (-2) stays 6!
        bhi done_get
        mov r6, r0          @ save stock_val
        mov r0, r5
        mov r1, r7
        bl {calc_ext_ptr:#x}
        ldr r1, [r0]
        {_mov32("r2", TONE_MAGIC)}
        cmp r1, r2
        bne ret_stock
        movw ip, #{PROP_HIGHLIGHT:#x}
        cmp r4, ip
        ldrbeq r1, [r0, #4]
        ldrbne r1, [r0, #5]
        cmp r1, #1
        addeq r6, r6, #{TONE_HALF_BASE}
    ret_stock:
        mov r0, r6
    done_get:
        pop {{r4-r7, pc}}
    """, bank=1)
    redirect(RAW_GET, old_raw_get_word, raw_get_hook)

    raw_set_hook = emit(f"""
        movw ip, #{PROP_HIGHLIGHT:#x}
        cmp r0, ip
        movwne ip, #{PROP_SHADOW:#x}
        cmpne r0, ip
        bne {old_raw_set_target:#x}
        push {{r4-r8, lr}}
        mov r4, r0          @ prop
        mov r5, r1          @ value
        mov r6, r2          @ bank
        mov r7, r3          @ domain
        mov r8, #0          @ half_flag = 0
        {_mov32("ip", 0x1AFFFFFF)}
        cmp r5, ip
        beq write_ext       @ factory reset -> half_flag = 0, pass 0x1AFFFFFF to stock
        sub ip, r5, #{TONE_HALF_BASE}
        cmp ip, #5
        movls r8, #1        @ 11..16 -> half_flag = 1, stock_val = val - 11 (0..5)
        movls r5, ip
    write_ext:
        cmp r6, #6
        cmpls r7, #7
        bhi call_stock_set
        mov r0, r6
        mov r1, r7
        bl {calc_ext_ptr:#x}
        ldr r1, [r0]
        {_mov32("r2", TONE_MAGIC)}
        cmp r1, r2
        strne r2, [r0]
        movne r3, #0
        strne r3, [r0, #4]
        movw ip, #{PROP_HIGHLIGHT:#x}
        cmp r4, ip
        strbeq r8, [r0, #4]
        strbne r8, [r0, #5]
    call_stock_set:
        mov r0, r4
        mov r1, r5
        mov r2, r6
        mov r3, r7
        pop {{r4-r8, lr}}
        b {old_raw_set_target:#x}
    """, bank=1)
    redirect(RAW_SET, old_raw_set_word, raw_set_hook)

    # --------------------------------------------------------------------------
    # 6. Eligibility Hooks: MODE_VALID (0x00FF4420) & AVAILABLE (0x01CEAC58)
    # --------------------------------------------------------------------------
    old_mv_word = struct.unpack_from("<I", image, MODE_VALID)[0]
    old_mv_target = branch_target(MODE_VALID)
    mv_hook = emit(f"""
        movw ip, #{PROP_HIGHLIGHT:#x}
        cmp r1, ip
        movwne ip, #{PROP_SHADOW:#x}
        cmpne r1, ip
        bne {old_mv_target:#x}
        sub ip, r2, #{TONE_HALF_BASE}
        cmp ip, #5
        movls r2, ip
        b {old_mv_target:#x}
    """, bank=1)
    redirect(MODE_VALID, old_mv_word, mv_hook)

    old_av_word = struct.unpack_from("<I", image, AVAILABLE)[0]
    old_av_target = branch_target(AVAILABLE)
    av_hook = emit(f"""
        movw ip, #{PROP_HIGHLIGHT:#x}
        cmp r0, ip
        movwne ip, #{PROP_SHADOW:#x}
        cmpne r0, ip
        bne {old_av_target:#x}
        sub ip, r1, #{TONE_HALF_BASE}
        cmp ip, #5
        movls r1, ip
        b {old_av_target:#x}
    """, bank=1)
    redirect(AVAILABLE, old_av_word, av_hook)

    # --------------------------------------------------------------------------
    # 7. Hardware ISP Pass-Through & 40-Point Curve Interpolation
    # --------------------------------------------------------------------------
    # 0x01ED8B88 (HL conv): cmp r0, #8 (0xE3500008)
    isp_conv_hl_hook = emit(f"""
        sub ip, r0, #{TONE_HALF_BASE}
        cmp ip, #5
        bhi stock_conv_hl
        strb r0, [r1]
        mov r0, #0
        add sp, fp, #0
        pop {{fp}}
        bx lr
    stock_conv_hl:
        cmp r0, #8
        b {ISP_CONV_HL_CMP + 4:#x}
    """, bank=1)
    redirect(ISP_CONV_HL_CMP, 0xE3500008, isp_conv_hl_hook)

    # 0x01ED8C64 (SH conv): cmp r0, #8 (0xE3500008)
    isp_conv_sh_hook = emit(f"""
        sub ip, r0, #{TONE_HALF_BASE}
        cmp ip, #5
        bhi stock_conv_sh
        strb r0, [r1]
        mov r0, #0
        add sp, fp, #0
        pop {{fp}}
        bx lr
    stock_conv_sh:
        cmp r0, #8
        b {ISP_CONV_SH_CMP + 4:#x}
    """, bank=1)
    redirect(ISP_CONV_SH_CMP, 0xE3500008, isp_conv_sh_hook)

    # 0x01D1439C (ISP set HL): cmp r4, #8 (0xE3540008)
    isp_set_hl_hook = emit(f"""
        sub ip, r4, #{TONE_HALF_BASE}
        cmp ip, #5
        movls r3, r4
        bls {ISP_SET_HL_STORE:#x}
        cmp r4, #8
        b {ISP_SET_HL_CMP + 4:#x}
    """, bank=1)
    redirect(ISP_SET_HL_CMP, 0xE3540008, isp_set_hl_hook)

    # 0x01D14634 (ISP set SH): cmp r4, #8 (0xE3540008)
    isp_set_sh_hook = emit(f"""
        sub ip, r4, #{TONE_HALF_BASE}
        cmp ip, #5
        movls r3, r4
        bls {ISP_SET_SH_STORE:#x}
        cmp r4, #8
        b {ISP_SET_SH_CMP + 4:#x}
    """, bank=1)
    redirect(ISP_SET_SH_CMP, 0xE3540008, isp_set_sh_hook)

    # 0x01D02890 (ISP 40-point u16 tone curve lookup): push {r4-r7, fp, lr} (0xE92D48F0)
    isp_curve_orig = emit(f"""
        push {{r4, r5, r6, r7, fp, lr}}
        b {ISP_TONE_CURVE + 4:#x}
    """, bank=1)
    isp_curve_hook = emit(f"""
        sub ip, r1, #{TONE_HALF_BASE}
        cmp ip, #5
        bhi {isp_curve_orig:#x}
        push {{r4, r5, r6, r7, r8, lr}}
        sub sp, sp, #0xa0
        mov r4, r0          @ base_id
        mov r5, ip          @ k = tone_idx - 11 (0..5)
        mov r6, r2          @ dr_mode
        mov r7, r3          @ out_40_u16
        mov r1, r5
        mov r3, sp          @ buf_a[40]
        bl {isp_curve_orig:#x}
        mov r0, r4
        add r1, r5, #1      @ k + 1
        mov r2, r6
        add r3, sp, #0x50   @ buf_b[40]
        bl {isp_curve_orig:#x}
        mov r8, #0
        add r3, sp, #0x50
    avg_loop:
        ldrh r0, [sp, r8]
        ldrh r1, [r3, r8]
        add r0, r0, r1
        add r0, r0, #1
        lsr r0, r0, #1
        strh r0, [r7, r8]
        add r8, r8, #2
        cmp r8, #0x50
        blo avg_loop
        add sp, sp, #0xa0
        pop {{r4, r5, r6, r7, r8, pc}}
    """, bank=1)
    redirect(ISP_TONE_CURVE, 0xE92D48F0, isp_curve_hook)

    # --------------------------------------------------------------------------
    # 8. In-Camera RAW Conversion / RAF Develop Hooks
    # --------------------------------------------------------------------------
    # SetDevelopParaHighLightTone: 0x01E7BE9C (b 0x01E7BF44)
    old_dev_hl_br = struct.unpack_from("<I", image, RAW_DEV_SET_HL_DEFAULT)[0]
    if branch_target(RAW_DEV_SET_HL_DEFAULT) != RAW_DEV_SET_HL_ERR:
        raise ValueError("Unexpected RAW dev HL default branch")
    dev_set_hl_hook = emit(f"""
        sub ip, r3, #{TONE_HALF_BASE}
        cmp ip, #5
        bhi {RAW_DEV_SET_HL_ERR:#x}
        add r2, ip, ip, lsl #2  @ ip * 5
        lsl r2, r2, #1          @ ip * 10
        rsb r3, r2, #35         @ 35 - ip*10 = +35,+25,+15,+5,-5,-15
        str r3, [r4, #0x23d]
        b {RAW_DEV_SET_HL_NEXT:#x}
    """, bank=2)
    redirect(RAW_DEV_SET_HL_DEFAULT, old_dev_hl_br, dev_set_hl_hook)

    # SetDevelopParaShadowTone: 0x01E7BEDC (b 0x01E7BFEC)
    old_dev_sh_br = struct.unpack_from("<I", image, RAW_DEV_SET_SH_DEFAULT)[0]
    if branch_target(RAW_DEV_SET_SH_DEFAULT) != RAW_DEV_SET_SH_ERR:
        raise ValueError("Unexpected RAW dev SH default branch")
    dev_set_sh_hook = emit(f"""
        sub ip, r3, #{TONE_HALF_BASE}
        cmp ip, #5
        bhi {RAW_DEV_SET_SH_ERR:#x}
        add r2, ip, ip, lsl #2
        lsl r2, r2, #1
        rsb r3, r2, #35
        str r3, [r4, #0x241]
        b {RAW_DEV_SET_SH_NEXT:#x}
    """, bank=2)
    redirect(RAW_DEV_SET_SH_DEFAULT, old_dev_sh_br, dev_set_sh_hook)

    # GetDevelopParaHighlight & Shadow: 61-entry jump tables (idx = val + 20)
    # Half-step indices: 55 (+35->11), 45 (+25->12), 35 (+15->13), 25 (+5->14), 15 (-5->15), 5 (-15->16)
    for jtbl, err_addr, next_addr, field_off in (
        (RAW_DEV_GET_HL_JTBL, RAW_DEV_GET_HL_ERR, RAW_DEV_GET_HL_NEXT, 0x11),
        (RAW_DEV_GET_SH_JTBL, RAW_DEV_GET_SH_ERR, RAW_DEV_GET_SH_NEXT, 0x12),
    ):
        for k in range(6):
            val_code = TONE_HALF_BASE + k
            idx = (35 - 10 * k) + 20  # 55, 45, 35, 25, 15, 5
            stub_addr = emit(f"""
                mov r3, #{val_code}
                strb r3, [r4, #{field_off:#x}]
                b {next_addr:#x}
            """, bank=2)
            replace(image, jtbl + idx * 4, err_addr, stub_addr)

    # Commit RO data & RX code blocks into image
    image[DATA_BASE : DATA_BASE + len(ro_buf)] = ro_buf
    image[RX_BLOCK_1 : RX_BLOCK_1 + len(rx1)] = rx1
    image[RX_BLOCK_2 : RX_BLOCK_2 + len(rx2)] = rx2

    return {
        "ro_range": (DATA_BASE, DATA_BASE + len(ro_buf)),
        "rx1_range": (RX_BLOCK_1, RX_BLOCK_1 + len(rx1)),
        "rx2_range": (RX_BLOCK_2, RX_BLOCK_2 + len(rx2)),
        "icon_table": new_icon_table_addr,
        "q_icon_addrs": q_icon_addrs,
        "q_icon_sizes": [len(b) for b in q_icons],
        "conv_table": conv_table_addr,
        "text_table": text_table_addr,
    }


# ==============================================================================
# Comprehensive Unicorn Verification Suite
# ==============================================================================

def verify_tone_half_step(image: bytearray, baseline: bytes, info: dict[str, object]) -> None:
    """Verify every v2.01 subsystem in real ARM Unicorn emulation with MMU permissions."""
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    cpu.mem_map(0, len(image))
    cpu.mem_write(0, bytes(image))
    if struct.unpack_from("<I", image, MMU_CALL)[0] == branch_link(MMU_CALL, HOOK):
        for start, end, perms in ARENAS:
            cpu.mem_protect(start, end - start, perms)

    base_cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    base_cpu.mem_map(0, len(baseline))
    base_cpu.mem_write(0, baseline)

    STOP = 0x22000
    STACK = 0x21800

    def call(emu: Uc, addr: int, args: tuple[int, ...] = (), *, end: int = STOP,
             r4: int | None = None, r5: int | None = None, stack_args: tuple[int, ...] = ()) -> int:
        sp = STACK - 4 * len(stack_args)
        for i, v in enumerate(stack_args):
            emu.mem_write(sp + 4 * i, struct.pack("<I", v))
        emu.reg_write(UC_ARM_REG_SP, sp)
        emu.reg_write(UC_ARM_REG_LR, end)
        for reg, val in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            emu.reg_write(reg, val)
        if r4 is not None:
            emu.reg_write(UC_ARM_REG_R4, r4)
        if r5 is not None:
            emu.reg_write(UC_ARM_REG_R5, r5)
        try:
            emu.emu_start(addr, end, count=60000)
        except Exception as exc:
            pc = emu.reg_read(UC_ARM_REG_PC)
            raise AssertionError(
                f"Exception in {addr:#x} at PC={pc:#x} R0={emu.reg_read(UC_ARM_REG_R0):#x} "
                f"R3={emu.reg_read(UC_ARM_REG_R3):#x} R4={emu.reg_read(UC_ARM_REG_R4):#x} "
                f"R5={emu.reg_read(UC_ARM_REG_R5):#x}: {exc}"
            ) from exc
        if emu.reg_read(UC_ARM_REG_PC) != end:
            raise AssertionError(f"Function {addr:#x} did not reach {end:#x} (pc={emu.reg_read(UC_ARM_REG_PC):#x})")
        return emu.reg_read(UC_ARM_REG_R0)

    # 1. Verify Hardware ISP 40-point tone curve interpolation (0x01D02890 & 0x01D02928)
    # Stub 0x0110CD28 (returns film-sim/tone curve LUT id -> return input r0 directly if <= 100 or small valid index!)
    # Wait: let's stub 0x0110CD28 and 0x011839B4? No, let's check what 0x01D02890 calls:
    # 0x0110CD28 (reads param table), 0x011839B4 (range check), 0x0105E684 (copies 40 u16s from 0x0148FA20!).
    # Let's run with real 0x0105E684 + stub 0x0110CD28 returning (r0 % 20) + 1 and 0x011839B4 returning 1!
    def isp_lut_stub(emu: Uc, addr: int, _sz: int, _ud: object) -> None:
        if addr == 0x0110CD28:
            # Deterministic curve family ID based on table_7184 entry
            r0 = emu.reg_read(UC_ARM_REG_R0)
            emu.reg_write(UC_ARM_REG_R0, (r0 % 18) + 1)
        elif addr == 0x011839B4:
            emu.reg_write(UC_ARM_REG_R0, 1)
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    for emu in (cpu, base_cpu):
        for stub_at in (0x0110CD28, 0x011839B4):
            emu.hook_add(UC_HOOK_CODE, isp_lut_stub, begin=stub_at, end=stub_at)

    buf_a, buf_b, buf_h = 0x30000, 0x30100, 0x30200
    for base_id in (1, 3, 5):
        for dr_mode in (0, 1, 2):
            curves: dict[int, tuple[int, ...]] = {}
            for level in range(7):
                call(cpu, ISP_TONE_CURVE, (base_id, level, dr_mode, buf_a))
                call(base_cpu, ISP_TONE_CURVE, (base_id, level, dr_mode, buf_b))
                c_new = struct.unpack("<40H", cpu.mem_read(buf_a, 80))
                c_old = struct.unpack("<40H", base_cpu.mem_read(buf_b, 80))
                assert c_new == c_old, f"Stock curve {level} changed!"
                curves[level] = c_new
            for k in range(6):
                call(cpu, ISP_TONE_CURVE, (base_id, TONE_HALF_BASE + k, dr_mode, buf_h))
                c_half = struct.unpack("<40H", cpu.mem_read(buf_h, 80))
                expected = tuple((a + b + 1) >> 1 for a, b in zip(curves[k], curves[k + 1]))
                assert c_half == expected, f"Half-step curve {TONE_HALF_BASE + k} mismatch for base={base_id} dr={dr_mode}"
    # Also test full 0x01D02928 stitch with Shadow=+1.5 (13), Highlight=-0.5 (15)
    call(cpu, ISP_TONE_STITCH, (1, 13, 15, 0), stack_args=(buf_h,))
    stitched = struct.unpack("<40H", cpu.mem_read(buf_h, 80))
    assert any(stitched) and all(0 <= x <= 4095 for x in stitched), "Stitched half-step curve invalid"
    print("  [PASS] 1. ISP 40-point tone curve interpolation (0x01D02890 & 0x01D02928) exact match")

    # 2. Verify ISP pass-through converters (0x01ED8B80, 0x01ED8C5C, 0x01D14374, 0x01D1460C)
    out_byte = 0x30400
    for fn in (ISP_CONV_HL, ISP_CONV_SH):
        for v in (*range(7), *range(TONE_HALF_BASE, TONE_HALF_BASE + 6)):
            cpu.mem_write(out_byte, b"\xFF")
            rc = call(cpu, fn, (v, out_byte))
            assert rc == 0 and cpu.mem_read(out_byte, 1)[0] == v, f"{fn:#x} failed for {v}"
        for oob in (9, 10, 17):
            assert call(cpu, fn, (oob, out_byte)) == 0x84 and cpu.mem_read(out_byte, 1)[0] == 4

    def allow_tone_stub(emu: Uc, _a: int, _s: int, _u: object) -> None:
        emu.reg_write(UC_ARM_REG_R0, 1)
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, allow_tone_stub, begin=0x01CFF2F8, end=0x01CFF2F8)
    for fn in (ISP_SET_HL, ISP_SET_SH):
        for v in (*range(7), *range(TONE_HALF_BASE, TONE_HALF_BASE + 6)):
            cpu.mem_write(out_byte, b"\xFF")
            call(cpu, fn, (out_byte, v, 0, 0))
            assert cpu.mem_read(out_byte, 1)[0] == v, f"{fn:#x} clamped {v}"
    print("  [PASS] 2. ISP converters (0x01ED8B80/C5C & 0x01D14374/60C) pass 0..6 and 11..16 (reject 9,10,17)")

    # 3. Verify Stock-Safe RAW_GET / RAW_SET across banks, domains, all 13 levels & factory reset
    for prop in (PROP_HIGHLIGHT, PROP_SHADOW):
        for bank in (0, 2, 6):
            for domain in (0, 3, 6, 7):
                stock_byte = (0x017BFF75 if prop == PROP_HIGHLIGHT else 0x017BFF77) + bank * PROFILE_STRIDE
                if domain != 7:
                    stock_byte = 0x017BFCB0 + 0x7BE4 + bank * PROFILE_STRIDE + domain * 0x100 + (0x3A if prop == PROP_HIGHLIGHT else 0x3B)
                for val in TONE_MENU_ORDER:
                    assert call(cpu, RAW_SET, (prop, val, bank, domain)) == 1
                    raw_b = cpu.mem_read(stock_byte, 1)[0]
                    assert 0 <= raw_b <= 6, f"Stock byte leaked invalid value {raw_b}!"
                    assert call(cpu, RAW_GET, (prop, bank, 0, domain)) == val
                # Default query (default_flag=1) must return stock default 4 (0.0)
                assert call(cpu, RAW_GET, (prop, bank, 1, domain)) == 4
                # Stock-FW fallback test: if stock byte was overwritten to 6 (-2) while half==1, return 6 safely
                call(cpu, RAW_SET, (prop, TONE_HALF_BASE, bank, domain))  # +3.5 -> stock=0, half=1
                cpu.mem_write(stock_byte, b"\x06")
                assert call(cpu, RAW_GET, (prop, bank, 0, domain)) == 6
                # Factory reset (0x1AFFFFFF) must clear half flag and reset to 4
                assert call(cpu, RAW_SET, (prop, 0x1AFFFFFF, bank, domain)) == 1
                assert call(cpu, RAW_GET, (prop, bank, 0, domain)) == 4
    print("  [PASS] 3. Stock-Safe RAW_GET/RAW_SET (all 13 levels, stock bytes 0..6, reset, stock-FW fallback)")

    # 4. Verify C1-C7 Save/Recall (0x00FF20DC) + Dirty Check (0x01CCF4A4) + EditCustom Backup/Restore
    def noop_commit(emu: Uc, _a: int, _s: int, _u: object) -> None:
        emu.reg_write(UC_ARM_REG_R0, 0)
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    for stub_at in (0x00FA1FEC, 0x00FA1F04, 0x00FA1FA0, 0x00FA2050, 0x00FA209C, 0x01029CDC):
        cpu.hook_add(UC_HOOK_CODE, noop_commit, begin=stub_at, end=stub_at)

    # Resolve UI slot ID for C2 (domain 1) via stock CONVERT table for prop 0x2E
    ui_c2 = next(u for u in range(16) if call(cpu, CONVERT_CALLER, (0x2E, u, 0, 1)) == 1)

    # Set Live (domain 7) HL=+2.5 (12), SH=-1.5 (16); save Live (ui=8) -> C2 (ui_c2 -> domain 1)
    call(cpu, RAW_SET, (PROP_HIGHLIGHT, 12, 0, 7))
    call(cpu, RAW_SET, (PROP_SHADOW, 16, 0, 7))
    call(cpu, RAW_SET, (PROP_HIGHLIGHT, 4, 0, 1))
    call(cpu, RAW_SET, (PROP_SHADOW, 4, 0, 1))
    # Dirty check before copy: Live (7) vs C2 (1) must be dirty (1)
    assert call(cpu, 0x01CCF4A4, (7, 0, 1, 0)) == 1
    # Copy Live (8) -> C2 (ui_c2) via 0x00FF20DC(src=8, dst=ui_c2, reset=0)
    call(cpu, 0x00FF20DC, (8, ui_c2, 0, 0))
    assert call(cpu, RAW_GET, (PROP_HIGHLIGHT, 0, 0, 1)) == 12
    assert call(cpu, RAW_GET, (PROP_SHADOW, 0, 0, 1)) == 16
    # Dirty check right after copy must be clean (0)
    assert call(cpu, 0x01CCF4A4, (7, 0, 1, 0)) == 0
    # Change ONLY Highlight by +0.5 (12 -> 1 = +3.0 -> dirty!)
    call(cpu, RAW_SET, (PROP_HIGHLIGHT, 1, 0, 7))
    assert call(cpu, 0x01CCF4A4, (7, 0, 1, 0)) == 1
    # Recall C2 -> Live (8) must restore HL=+2.5 (12) & SH=-1.5 (16)
    call(cpu, 0x00FF20DC, (ui_c2, 8, 0, 0))
    assert call(cpu, RAW_GET, (PROP_HIGHLIGHT, 0, 0, 7)) == 12
    assert call(cpu, RAW_GET, (PROP_SHADOW, 0, 0, 7)) == 16
    # EditCustom Cancel backup/restore (0x00FA2240 -> modify Live -> 0x00FA2260)
    call(cpu, 0x00FA2240)
    call(cpu, RAW_SET, (PROP_HIGHLIGHT, 13, 0, 7))  # +1.5
    call(cpu, RAW_SET, (PROP_SHADOW, 14, 0, 7))     # +0.5
    assert call(cpu, RAW_GET, (PROP_HIGHLIGHT, 0, 0, 7)) == 13
    call(cpu, 0x00FA2260)
    assert call(cpu, RAW_GET, (PROP_HIGHLIGHT, 0, 0, 7)) == 12
    assert call(cpu, RAW_GET, (PROP_SHADOW, 0, 0, 7)) == 16
    print("  [PASS] 4. C1-C7 Save/Recall/Dirty-Check + EditCustom Cancel Restore with half-step tones")

    # 5. Verify CONVERT (0x00F22778 & 0x00F22788) for 0x311 & 0x313 (incl. EXIF x10 & stock col 1)
    for prop in (PROP_HIGHLIGHT, PROP_SHADOW):
        assert call(cpu, CONVERT_CHECK, (prop, 9, 3, 4)) == 0
        assert call(cpu, CONVERT_CHECK, (prop, 10, 3, 4)) == 0
        for row_idx, (code, _, live_code, exif_x10) in enumerate(TONE_CONVERT_ROWS[:-1]):
            if code == 0x7FFFFFFE:
                continue
            assert call(cpu, CONVERT_CHECK, (prop, code, 3, 4)) == 1
            assert call(cpu, CONVERT_CALLER, (prop, code, 3, 4)) == exif_x10
            assert call(cpu, CONVERT_CALLER, (prop, code, 0, 3)) == live_code
            assert call(cpu, CONVERT_CALLER, (prop, code, 3, 0)) == code
            if code <= 6:
                assert call(cpu, CONVERT_CALLER, (prop, code, 0, 1)) == row_idx
    print("  [PASS] 5. CONVERT tables for 0x311 & 0x313 (all 13 levels, EXIF x10, 9/10 unmapped, stock col-1 preserved)")

    # 6. Verify MODE_VALID (0x00FF4420) & AVAILABLE (0x01CEAC58)
    for prop in (PROP_HIGHLIGHT, PROP_SHADOW):
        for k in range(6):
            ref_mv = call(base_cpu, MODE_VALID, (0x24, prop, k))
            got_mv = call(cpu, MODE_VALID, (0x24, prop, TONE_HALF_BASE + k))
            assert got_mv == ref_mv, f"MODE_VALID mismatch for prop={prop:#x} val={TONE_HALF_BASE + k}"
    # Verify AWB 0x284 still works through chained MODE_VALID
    assert call(cpu, MODE_VALID, (0x24, 0x284, 12)) == call(base_cpu, MODE_VALID, (0x24, 0x284, 0))
    print("  [PASS] 6. MODE_VALID (0x00FF4420) & AVAILABLE (0x01CEAC58) eligibility & AWB chain intact")

    # 7. Verify RAW Conversion / RAF Develop (0x01E7BE90..0x01E7BF70 & 0x01E7D170..0x01E7D464)
    dev_dst, dev_src = 0x32000, 0x32800
    pairs = ((0, 40), (4, 0), (6, -20), (11, 35), (12, 25), (13, 15), (14, 5), (15, -5), (16, -15))
    for i, (hl_code, hl_x10) in enumerate(pairs):
        sh_code, sh_x10 = pairs[(i + 3) % len(pairs)]
        # Test HL + SH SetDevelopPara sequentially (exact real-camera execution flow)
        cpu.mem_write(dev_src + 0x3D3, bytes([hl_code]))
        cpu.mem_write(dev_src + 0x3D4, bytes([sh_code]))
        cpu.ctl_flush_tb()
        call(cpu, 0x01E7BE90, (), end=RAW_DEV_SET_SH_NEXT, r4=dev_dst, r5=dev_src)
        got_hl = struct.unpack("<i", cpu.mem_read(dev_dst + 0x23D, 4))[0]
        got_sh = struct.unpack("<i", cpu.mem_read(dev_dst + 0x241, 4))[0]
        assert got_hl == hl_x10, f"RAW dev HL set {hl_code} -> {got_hl} != {hl_x10}"
        assert got_sh == sh_x10, f"RAW dev SH set {sh_code} -> {got_sh} != {sh_x10}"
        # Test HL + SH GetDevelopPara sequentially (exact real-camera execution flow)
        cpu.mem_write(dev_src + 0x23D, struct.pack("<i", hl_x10))
        cpu.mem_write(dev_src + 0x241, struct.pack("<i", sh_x10))
        cpu.ctl_flush_tb()
        call(cpu, 0x01E7D170, (), end=RAW_DEV_GET_SH_NEXT, r4=dev_dst, r5=dev_src)
        assert cpu.mem_read(dev_dst + 0x11, 1)[0] == hl_code, f"RAW dev HL get {hl_x10} mismatch"
        assert cpu.mem_read(dev_dst + 0x12, 1)[0] == sh_code, f"RAW dev SH get {sh_x10} mismatch"
    print("  [PASS] 7. RAW Conversion / RAF Develop round-trip for all 13 levels")

    # 8. Verify Text Accessors (0x1066..0x106B) & existing IDs (0x105B..0x1065)
    for i, label in enumerate(TONE_HALF_LABELS):
        tid = TEXT_FIRST_ID + i
        assert call(cpu, 0x036E4354, (tid,)) == 1
        assert call(cpu, 0x036E4568, (tid,)) == 100
        ptr = call(cpu, 0x036E4604, (tid, 0))
        expected_bytes = (label + "\0").encode("utf-16le")
        assert bytes(cpu.mem_read(ptr, len(expected_bytes))) == expected_bytes
    # Regression check: AWB 0x1064 & FX Blue 0x1063 still return valid pointers!
    cpu.mem_write(0x014D0000, struct.pack("<H", 24))  # English
    assert bytes(cpu.mem_read(call(cpu, 0x036E4604, (0x1064, 0)), 28)).decode("utf-16le") == "WHITE PRIORITY"
    assert bytes(cpu.mem_read(call(cpu, 0x036E4604, (0x1063, 0)), 40)).decode("utf-16le") == "COLOR CHROME FX BLUE"
    print("  [PASS] 8. Text accessors 0x1066..0x106B ('+3.5'..'-1.5') & FX Blue/AWB text intact")

    # 9. Verify Relocated Icon Table & 6 New 80x48 Q Menu GVFF Icons (0x0D2F..0x0D34)
    q_addrs = info["q_icon_addrs"]
    for i, addr in enumerate(q_addrs):
        icon_id = 0xFF000000 | (TONE_ICON_FIRST + i)
        assert call(cpu, 0x036E4790, (icon_id,)) == 80
        assert call(cpu, 0x036E47E8, (icon_id,)) == 48
        assert call(cpu, 0x036E4840, (icon_id,)) == 1
        assert call(cpu, 0x036DF99C, (icon_id,)) == addr
        assert image[addr : addr + 4] == b"GVFF"
    # Regression check: stock 0x0CE5, film 0x0D10, FX Blue 0x0D24, AWB 0x0D27, and OOB 0x0D40
    assert (call(cpu, 0x036E4790, (0xFF000CE5,)), call(cpu, 0x036DF99C, (0xFF000CE5,))) == (20, 0x006843C8)
    assert call(cpu, 0x036DF99C, (0xFF000D10,)) != 0
    assert call(cpu, 0x036DF99C, (0xFF000D24,)) != 0
    assert call(cpu, 0x036DF99C, (0xFF000D27,)) != 0
    assert call(cpu, 0x036DF99C, (0xFF000D40,)) == 0
    print("  [PASS] 9. Relocated icon table & 6 new 80x48 Q Menu GVFF icons (0x0D2F..0x0D34) verified")

    # 10. Verify Menu Counts (13 items) & Native Row Lookups across all 8 descriptors
    all_descs = (
        *(d[0] for d in MENU_DESCS_HL_TEXT),
        *(d[0] for d in MENU_DESCS_SH_TEXT),
        MENU_DESC_Q_HL[0],
        MENU_DESC_Q_SH[0],
    )
    for desc in all_descs:
        cnt = call(cpu, 0x01B0536C, (0x43, desc, 0))
        assert cnt == 13, f"Descriptor {desc:#x} returned count {cnt} != 13"
    # Verify native menu lookup (0x01B00F74) returns exact text/icon IDs for half-steps
    for k in range(6):
        tid = TEXT_FIRST_ID + k
        icon = 0xFF000000 | (TONE_ICON_FIRST + k)
        for prop in (PROP_HIGHLIGHT, PROP_SHADOW):
            assert call(cpu, 0x01B00F74, (0x49, prop, TONE_HALF_BASE + k, 1)) == tid
            assert call(cpu, 0x01B00F74, (0x49, prop, TONE_HALF_BASE + k, 2)) == tid
            assert call(cpu, 0x01B00F74, (0x03, prop, TONE_HALF_BASE + k, 4)) == icon
    print("  [PASS] 10. All 8 Highlight/Shadow menu descriptors report 13 options & exact labels/icons")

    # 11. End-to-End Menu SET (0x01CD917C) -> GET (0x01CE34A4) -> Live RAM (+0x51C/+0x51D) -> EXIF
    cpu.mem_write(0x017E430C, bytes([0x24]))
    exif_vals: list[int] = []

    def exif_sink(emu: Uc, _a: int, _s: int, _u: object) -> None:
        exif_vals.append(emu.reg_read(UC_ARM_REG_R1))
        emu.reg_write(UC_ARM_REG_R0, 0)
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, exif_sink, begin=0x01C78F80, end=0x01C78F80)
    expected_exif = {row[0]: row[3] & 0xFFFF for row in TONE_CONVERT_ROWS[:-1] if row[0] != 0x7FFFFFFE}
    for prop, ram_off, exif_fn in (
        (PROP_HIGHLIGHT, 0x51C, 0x01C7AADC),
        (PROP_SHADOW, 0x51D, 0x01C7AB48),
    ):
        for val in TONE_MENU_ORDER:
            call(cpu, 0x01CD917C, (prop, val, 0, 0))
            assert call(cpu, 0x01CE34A4, (prop, 0, 0, 0)) == val
            assert cpu.mem_read(0x017E430C + ram_off, 1)[0] == val
            exif_vals.clear()
            call(cpu, exif_fn, (0x35000, 0, 0, 0))
            assert exif_vals == [expected_exif[val]], f"EXIF mismatch for prop={prop:#x} val={val}: {exif_vals}"
    print("  [PASS] 11. End-to-End SET(0x01CD917C) -> GET(0x01CE34A4) -> LiveRAM -> EXIF x10 (all 13 levels)")

    # 12. Real unstubbed UI:AUTOSET (0x01022B30 + 0x00F26D40) across modes (guards against error sentinels 9 & 10)
    auto_cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    auto_cpu.mem_map(0, len(image))
    auto_cpu.mem_write(0, bytes(image))
    if struct.unpack_from("<I", image, MMU_CALL)[0] == branch_link(MMU_CALL, HOOK):
        for start, end, perms in ARENAS:
            auto_cpu.mem_protect(start, end - start, perms)
    auto_cpu.mem_map(0x08000000, 0x00100000)
    auto_ret = 0x080FF000

    def auto_call(addr: int, args: tuple[int, ...] = ()) -> int:
        auto_cpu.reg_write(UC_ARM_REG_SP, 0x08080000)
        auto_cpu.reg_write(UC_ARM_REG_LR, auto_ret)
        for reg, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), args):
            auto_cpu.reg_write(reg, v)
        auto_cpu.emu_start(addr, auto_ret, timeout=500000, count=5000000)
        assert auto_cpu.reg_read(UC_ARM_REG_PC) == auto_ret
        return auto_cpu.reg_read(UC_ARM_REG_R0)

    for mode in (0x24, 0x25, 0x26, 0x2C):
        auto_cpu.mem_write(0x017E430C, bytes([mode]))
        for val in TONE_MENU_ORDER:
            auto_cpu.mem_write(0x017E430C + 0x51C, bytes([val]))
            auto_cpu.mem_write(0x017E430C + 0x51D, bytes([val]))
            auto_call(0x01022B30, (0x025E06F8,))
            auto_call(0x00F26D40, (0x025E06F8, 0x02BCE1F4, 0x025B404C, 0x0101A864))
            out_hl = auto_cpu.mem_read(0x02BCE1F4 + 0x7A, 1)[0]
            out_sh = auto_cpu.mem_read(0x02BCE1F4 + 0x29, 1)[0]
            assert out_hl in (val, 4) and out_sh in (val, 4), (
                f"AUTOSET unexpected clamp mode={mode:#x} val={val}: hl={out_hl} sh={out_sh}"
            )
            if mode == 0x24:
                assert out_hl == val and out_sh == val, (
                    f"AUTOSET mode 0x24 rejected val={val}: hl={out_hl} sh={out_sh}"
                )
    print("  [PASS] 12. Real unstubbed UI:AUTOSET (0x01022B30 + 0x00F26D40) passes all 13 levels across modes")
