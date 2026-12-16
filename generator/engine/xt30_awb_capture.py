"""Carry per-exposure WB gains through the X-T30 capture and RAF jobs."""

import struct

from build_xt30_awb_priority import CAPTURE_HOOK, SHOOTING_MODE, literal
from build_xt30_fast_boot import require
from xt30_awb_raf import FRAME_HEADER, GAIN_MARKER
from xt30_awb_native_curve import SHOT_RESULTS
from xt30_film_color import assemble
from xt30_film_memory import branch_link
from xt30_film_modes import replace


CODE = 0x014B2480
LIMIT = 0x014B2800
RING = 0x014D19F0
RING_SIZE = 0x410
FRAME_TICKETS = 0x014D1E00
FRAME_POOL = 0x030FFAD0
FRAME_STRIDE = 0x51B0
FRAME_COUNT = 128
FRAME_SNAPSHOT = 0x01E6A0A4
CAPTURE = 0x01FEC314
CALLBACK = 0x01F71CD4
CAPTURE_CALLS = (0x01F71D44, 0x01F71E5C)
CALLBACK_SEND = 0x01F71D54
SEND = 0x01F425D4
SEND_MESSAGE = 0x01EE6DE8
RESULT_SIZE = 0x5C
RECEIVE = 0x01F434F8
VALID_JOB = 0x011ABC94
JOB_SLOT = 0x011B10D0
SLOT_BASE = 0x016A34D0
SLOT_STRIDE = 0x18A0
# The native 32-byte capture report starts at +0x4e8. Its final word
# carries the ticket to frame preparation, where the report is still available.
SLOT_TICKET = 0x504
RAF_JOB_CALL = 0x01E02860
RAF_JOB = 0x01DFB018


def install_capture_transport(image: bytearray) -> None:
    require(RING + RING_SIZE == FRAME_TICKETS and not any(image[RING:FRAME_TICKETS + 4 * FRAME_COUNT]),
            "AWB capture storage overlaps existing RAM state")
    code = bytearray()

    def emit(assembly: str) -> int:
        at = CODE + len(code)
        code.extend(assemble(assembly, at))
        return at

    def redirect(site: int, expected: int, target: int) -> None:
        replace(image, site, expected, branch_link(site, target) & ~0x01000000)

    # Move the callback's frame pointer and packet 16 bytes down together.
    # Its existing fp-relative packet references stay valid, and the extra
    # gains end before the first saved register. Keep the stack 8-byte aligned.
    replace(image, CALLBACK + 4, 0xE28DB010, 0xE1A0B00D)  # mov fp, sp
    replace(image, CALLBACK + 8, 0xE24DD054, 0xE24DD064)  # sub sp, sp, #0x64
    replace(image, CALLBACK + 0x18, 0xE3A02050, 0xE3A02000 | RESULT_SIZE)
    replace(image, CALLBACK_SEND + 4, 0xE24BD010, 0xE1A0D00B)  # mov sp, fp

    capture = emit(f"""
        {literal("ip", SEND)}
        cmp r5, ip
        bne {CAPTURE:#x}
        push {{r4, lr}}
        bl {CAPTURE:#x}
    """)
    return_from_capture = emit("pop {r4, pc}")
    for site in CAPTURE_CALLS:
        replace(image, site, branch_link(site, CAPTURE), branch_link(site, capture))

    old = struct.unpack_from("<I", image, CAPTURE_HOOK)[0]
    require(old == 0xE3A00C01, "Expected the native gain-output instruction")
    collect = emit(f"""
        push {{r0-r6, lr}}
        ldr r0, [fp]
        {literal("ip", return_from_capture)}
        cmp r0, ip
        bne done
        {literal("ip", SHOOTING_MODE)}
        ldrb r0, [ip]
        cmp r0, #0x2c
        beq done
        ldrb r0, [r4, #9]
        cmp r0, #0
        cmpne r0, #12
        cmpne r0, #13
        bne done
        {literal('r3', SHOT_RESULTS)}
        ldr r0, [r3], #4
        cmp r0, r7
        bne done
        dmb ish
        add r2, r5, #0x50
        ldm r3, {{r0, r1, ip}}
        stm r2, {{r0, r1, ip}}
    done:
        pop {{r0-r6, lr}}
        mov r0, #0x100
        b {CAPTURE_HOOK + 4:#x}
    """)
    redirect(CAPTURE_HOOK, old, collect)
    sender = emit(f"""
        {literal("ip", SEND)}
        cmp r5, ip
        bxne r5
        ldr ip, [r0, #0x50]
        cmp ip, #0
        beq {SEND:#x}
        mov r1, r0
        mov r0, #0xd0
        mov r2, #{RESULT_SIZE:#x}
        b {SEND_MESSAGE:#x}
    """)
    replace(image, CALLBACK_SEND, 0xE12FFF35, branch_link(CALLBACK_SEND, sender))

    # Publish gains together with a generation number. That number is
    # carried by the native report so an old queued job cannot see a new frame.
    receiver = emit(f"""
        push {{r1-r7, lr}}
        ldr r7, [r4]
        mov r0, r7
        mov r1, #0xb
        bl {VALID_JOB:#x}
        cmp r0, #0
        beq done
        mov r0, r7
        bl {JOB_SLOT:#x}
        cmp r0, #1
        bhi done
        {literal("r4", SLOT_BASE + SLOT_TICKET)}
        movw ip, #{SLOT_STRIDE:#x}
        mla r4, r0, ip, r4
        mov r0, #0
        str r0, [r4]
        ldr r1, [r5, #8]
        cmp r1, #{RESULT_SIZE:#x}
        bne done
        add r6, r5, #0x60
        mov r1, r6
        add r2, r6, #12
    check:
        ldrh r3, [r1], #2
        cmp r3, #0
        beq done
        cmp r1, r2
        blo check
        {literal("ip", RING)}
        ldr r3, [ip]
        add r3, r3, #1
        orr r3, r3, #0x80000000
        str r3, [ip]
        and r2, r3, #0x3f
        add ip, ip, r2, lsl #4
        add ip, ip, #0x10
        mov r0, #0
        str r0, [ip]
        dmb ish
        ldm r6, {{r0-r2}}
        add r6, ip, #4
        stm r6, {{r0-r2}}
        dmb ish
        str r3, [ip]
        str r3, [r4]
    done:
        mov r0, r7
        pop {{r1-r7, lr}}
        b {RECEIVE + 4:#x}
    """)
    redirect(RECEIVE, 0xE5940000, receiver)

    # The capture report is only available when the frame context is filled.
    # The RAF builder later receives that context plus a different descriptor.
    frame_ticket = emit(f"""
        {literal('r3', FRAME_POOL)}
        ldr r3, [r3]
        cmp r3, #0
        beq missing
        subs r0, r0, r3
        blo missing
        movw r3, #{FRAME_STRIDE:#x}
        .word 0xE73CF310
        cmp ip, #{FRAME_COUNT}
        bhs missing
        mls r0, r3, ip, r0
        cmp r0, #0
        bne missing
        {literal('r0', FRAME_TICKETS)}
        add r0, r0, ip, lsl #2
        bx lr
    missing:
        mov r0, #0
        bx lr
    """)
    snapshot = emit(f"""
        push {{r0-r3, ip, lr}}
        bl {frame_ticket:#x}
        cmp r0, #0
        beq done
        ldr r1, [fp, #0x14]
        cmp r1, #0
        ldrne r1, [r1, #0x1c]
        cmp r1, #0
        movpl r1, #0
        str r1, [r0]
        dmb ish
    done:
        pop {{r0-r3, ip, lr}}
        mov sl, r0
        b {FRAME_SNAPSHOT + 4:#x}
    """)
    redirect(FRAME_SNAPSHOT, 0xE1A0A000, snapshot)

    stash = emit(f"""
        push {{r4-r8, lr}}
        mov r4, r0
        movw ip, #0xad98
        add r5, r3, ip
        bl {RAF_JOB:#x}
        mov r7, r0
        {literal("ip", FRAME_HEADER)}
        cmp r5, ip
        bne done
        mov r0, #0
        strh r0, [r5, #0xa]
        mov r0, r4
        bl {frame_ticket:#x}
        cmp r0, #0
        beq done
        dmb ish
        ldr r8, [r0]
        cmp r8, #0
        bpl done
        {literal("r4", RING + 0x10)}
        and ip, r8, #0x3f
        add r4, r4, ip, lsl #4
        ldr r0, [r4]
        cmp r0, r8
        bne done
        dmb ish
        add ip, r4, #4
        ldm ip, {{r0-r2}}
        dmb ish
        ldr r3, [r4]
        cmp r3, r8
        bne done
        sub sp, sp, #16
        stm sp, {{r0-r2}}
        mov r0, sp
        add r4, r5, #0x23
        add ip, sp, #12
    scatter:
        ldrb r2, [r0], #1
        strb r2, [r4], #12
        cmp r0, ip
        blo scatter
        movw r0, #{GAIN_MARKER:#x}
        strh r0, [r5, #0xa]
        add sp, sp, #16
    done:
        mov r0, r7
        pop {{r4-r8, pc}}
    """)
    replace(image, RAF_JOB_CALL, branch_link(RAF_JOB_CALL, RAF_JOB), branch_link(RAF_JOB_CALL, stash))
    require(CODE + len(code) <= LIMIT and not any(image[CODE:CODE + len(code)]),
            "AWB capture transport overlaps existing code")
    image[CODE:CODE + len(code)] = code
