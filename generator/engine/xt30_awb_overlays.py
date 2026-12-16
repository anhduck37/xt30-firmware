"""Draw priority WB badges from live settings and each photo's own metadata."""

import struct

from build_xt30_awb_priority import LIVE_STATE, literal
from build_xt30_fast_boot import require
from film_icons import gvff_end
from xt30_film_color import assemble
from xt30_film_icons import ROW, STOCK_FIRST
from xt30_film_memory import ARENAS, branch_link
from xt30_film_modes import replace
from xt30_film_overlays import DRAW, PLAYBACK_STATE, WIDGET_SIZE
from xt30_film_text_hooks import absolute_jump


NEAR = 0x03B31C60
PLAYBACK_CODE = 0x014B6700
WIDGETS = 0x014D1200
DECODE = 0x03A4C3AC
DECODE_RETURN = 0x03A4C3B0
DECODE_FALLBACK = 0x03A4C3E0
# Each site replaces the native conditional before drawing the Kelvin badge.
LIVE = (
    (0x0345E014, 0x0345E034, "r6", "r7", False),
    (0x034BC8EC, 0x034BC90C, "r2", "r3", False),
    (0x036D9590, 0x036D95B8, "r0", "r1", True),
    (0x036DA47C, 0x036DA4A4, "r0", "r1", True),
    (0x036DB0C0, 0x036DB0E0, "r0", "r1", False),
    (0x036DBCF8, 0x036DBD18, "r0", "r1", False),
)
PLAYBACK = (
    (0x03482B00, 0x03482B24), (0x0348839C, 0x034883C0),
    (0x0348DC60, 0x0348DC84), (0x034935F0, 0x03493614),
    (0x0349A9B4, 0x0349A9D4), (0x034A22E0, 0x034A2300),
)


def install_overlays(image: bytearray, reference: bytes, first_icon: int) -> None:
    near, playback, widgets = bytearray(), bytearray(), bytearray()

    def patch(site: int, expected: int, at: int) -> None:
        replace(image, site, expected, branch_link(site, at) & ~0x01000000)

    def put(address: int, data: bytes, limit: int) -> None:
        require(address + len(data) <= limit and not any(image[address:address + len(data)]),
                f"WB display resource overlaps memory at {address:#x}")
        image[address:address + len(data)] = data

    def original_target(site: int) -> int:
        word = struct.unpack_from("<I", image, site)[0]
        require(word >> 24 == 0x1A, f"Expected a WB conditional at {site:#x}")
        return site + 8 + (((word & 0xFFFFFF) ^ 0x800000) - 0x800000) * 4

    def widget_pair(draw: int, first: int, stride: int) -> int:
        instruction = struct.unpack_from("<I", image, draw - 4)[0]
        require(instruction & ~0x00800FFF == 0xE51F0000, "Unexpected native WB widget loader")
        direction = 1 if instruction & 0x00800000 else -1
        address = struct.unpack_from("<I", image, draw + 4 + direction * (instruction & 0xFFF))[0]
        require(0x03600000 <= address <= len(image) - WIDGET_SIZE, "WB widget points outside the GUI")
        result = WIDGETS + len(widgets)
        for mode in range(2):
            widget = bytearray(image[address:address + WIDGET_SIZE])
            struct.pack_into("<I", widget, 4, 0xFF000000 | (first + stride * mode))
            widgets.extend(widget)
        return result

    def select_widget(base: int) -> str:
        return f"""
            {literal("r0", base)}
            add r0, r0, ip, lsl #6
            add r0, r0, ip, lsl #4
            add r0, r0, ip, lsl #2
        """

    # RAF and JPEG replay use the MakerNote tag, never the current shooting mode.
    require(original_target(DECODE) == DECODE_FALLBACK, "Unexpected WB tag decoder")
    decoder = NEAR + len(near)
    near.extend(assemble(f"""
        beq {DECODE_RETURN:#x}
        sub ip, r1, #1
        cmp ip, #1
        bhi {DECODE_FALLBACK:#x}
        add ip, ip, #13
        strb ip, [r0]
        b {DECODE_RETURN:#x}
    """, decoder))
    patch(DECODE, struct.unpack_from("<I", image, DECODE)[0], decoder)

    for site, draw, mode, high, gated in LIVE:
        at = NEAR + len(near)
        base = widget_pair(draw, first_icon, 2)
        fallback = "movne r4, #0" if gated else f"b {original_target(site):#x}"
        gate = "cmp r4, #0; beq fallback" if gated else ""
        near.extend(assemble(f"""
            beq {site + 4:#x}
            cmp {high}, #0
            bne fallback
            {gate}
            cmp {mode}, #12
            cmpne {mode}, #13
            bne fallback
            push {{ip, lr}}
            {literal("ip", LIVE_STATE)}
            ldrb ip, [ip, #6]
            cmp ip, {mode}
            pop {{ip, lr}}
            bne fallback
            sub ip, {mode}, #12
            {select_widget(base)}
            b setup
        fallback:
            cmp {high}, #0
            cmpeq {mode}, #0xb
            {fallback}
            b {site + 4:#x}
        setup:
            nop
        """, at))
        near[-4:] = image[site + (12 if gated else 4):draw - 4]
        jump = NEAR + len(near)
        near.extend(assemble(f"b {draw:#x}", jump))
        require(struct.unpack_from("<I", image, draw)[0] == branch_link(draw, DRAW), "Wrong view drawing function")
        patch(site, 0x13A04000 if gated else struct.unpack_from("<I", image, site)[0], at)

    # The detailed pages use the wide badge; the other pages use the 36px badge.
    for index, (target, limit) in enumerate(((0x014B6A00, 0x014B7000), (0x014BA400, 0x014BA8C8))):
        width, height, kind, source = ROW.unpack_from(reference, 0x0089FC2C + index * ROW.size)
        require((width, height, kind) == (60, 30, 1), "Unexpected R10 replay icon")
        data = reference[source:source + 0x1000]
        require(data[:4] == b"GVFF", "The wide WB icon is invalid")
        put(target, data[:gvff_end(data)], limit)
        record = ARENAS[1][0] + (first_icon + 4 + index - STOCK_FIRST) * ROW.size
        put(record, ROW.pack(width, height, kind, target), record + ROW.size)

    for index, (site, draw) in enumerate(PLAYBACK):
        at = PLAYBACK_CODE + len(playback)
        trampoline = NEAR + len(near)
        near.extend(absolute_jump(at))
        base = widget_pair(draw, first_icon + (4 if index >= 4 else 0), 1 if index >= 4 else 2)
        fallback = original_target(site)
        old = struct.unpack_from("<I", image, site)[0]
        playback.extend(assemble(f"""
            bne check_photo
            {literal("ip", site + 4)}
            bx ip
        check_photo:
            push {{r0, lr}}
            {literal("r0", PLAYBACK_STATE)}
            ldr r0, [r0]
            cmp r0, #0
            addne r0, r0, #0x400
            ldrsbne r0, [r0, #0x32]
            sub ip, r0, #13
            cmp ip, #1
            pop {{r0, lr}}
            bls select
            {literal("ip", fallback)}
            bx ip
        select:
            {select_widget(base)}
        """, at))
        playback.extend(image[site + 4:draw - 4])
        playback.extend(absolute_jump(draw))
        require(struct.unpack_from("<I", image, draw)[0] == branch_link(draw, DRAW), "Wrong playback drawing function")
        patch(site, old, trampoline)
    put(NEAR, near, 0x03B32000)
    put(PLAYBACK_CODE, playback, 0x014B6A00)
    put(WIDGETS, widgets, 0x014D2000)
