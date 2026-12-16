"""Replay the X-T30 gain blend with the factory X-T4 WB priority weights."""

import struct
from pathlib import Path

from build_xt30_awb_priority import CAPTURE_HOOK, LIVE_STATE, literal
from build_xt30_fast_boot import require
from verify_film_sources import X4
from xt30_film_color import assemble
from xt30_film_memory import branch_link
from xt30_film_modes import replace
from unicorn import Uc, UC_HOOK_CODE
from unicorn.arm_const import (
    UC_ARM_REG_FP, UC_ARM_REG_IP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_R8, UC_ARM_REG_SP,
)


FINAL_BLEND = 0x01FF1C0C
LIVE_BLEND_RETURN = 0x01FF2A30
LEVEL_INTERPOLATE = 0x01FEE730
PROJECT_ILLUMINANT = 0x01FEFE80
MEASURED_ILLUMINANT = 0x1B9C
SHOT_RESULTS = 0x014D0F80
CODE, CODE_LIMIT, TABLE = 0x014B99C0, 0x014B9D60, 0x014C3C00
TRACE_STATE, TRACE_OFFSET, TRACE_MAGIC = 0x014D1140, 0x520, 0x54425741
TRACE_WRITER, TRACE_WRITER_LIMIT = 0x014BBE60, 0x014BC000
# Original X-T4 non-flash mode-dependent blend calibration. The first five
# curves are Auto (ordinary, alternate illuminant, and sensor types 5/18/21).
FACTORY_FIELDS = (0xF286, 0xF663, 0xF2C6, 0xF2E6, 0xF306, 0xFA12, 0xF9B9)
NODE_FIELDS = (0xF25E, 0xF65B, 0xF26E, 0xF276, 0xF27E, 0xFA0A, 0xF9B1)


def install_native_curves(image: bytearray, source: Path, *, trace: bool = False) -> tuple[bytes, ...]:
    factory = X4(source).cfg()
    curves = tuple(bytes(2 * value for value in factory[nodes:nodes + 8]) + factory[at:at + 32]
                   for nodes, at in zip(NODE_FIELDS, FACTORY_FIELDS, strict=True))
    require(curves[0][:8] == bytes((64, 72, 88, 100, 110, 126, 142, 156))
            and all(len(curve) == 40 and all(a < b for a, b in zip(curve[:7], curve[1:8])) for curve in curves),
            "Unexpected factory WB nodes")
    tables = b"".join(curves)
    require(not any(image[CODE:CODE_LIMIT]) and not any(image[TABLE:TABLE + len(tables)])
            and not any(image[SHOT_RESULTS:SHOT_RESULTS + 16]), "Native WB curve storage is occupied")

    code = bytearray()

    def emit(assembly: str) -> int:
        address = CODE + len(code)
        code.extend(assemble(assembly, address))
        return address

    # r0 = chromatic coordinate, r1 = signed level, r2 = factory curve.
    weight = emit(f"""
        push {{r4-r8, lr}}
        mov r4, r0
        mov r5, r1
        mov r7, r2
        add r6, r2, #8
        ldrb r0, [r7]
        cmp r4, r0
        movls r0, r6
        bls edge
        ldrb r0, [r7, #7]
        cmp r4, r0
        addhs r0, r6, #28
        bhs edge
        mov r8, #0
    find:
        add r8, r8, #1
        ldrb r0, [r7, r8]
        cmp r0, r4
        blo find
        add r6, r6, r8, lsl #2
        mov r0, r6
        mov r1, r5
        bl {LEVEL_INTERPOLATE:#x}
        push {{r0, r1}}
        sub r0, r6, #4
        mov r1, r5
        bl {LEVEL_INTERPOLATE:#x}
        pop {{r1, r2}}
        ldrb r3, [r7, r8]
        sub r8, r8, #1
        ldrb r2, [r7, r8]
        sub r6, r3, r4
        sub r4, r4, r2
        mul r1, r4, r1
        mla r0, r6, r0, r1
        sub r3, r3, r2
        .word 0xE730F310
        pop {{r4-r8, pc}}
    edge:
        mov r1, r5
        bl {LEVEL_INTERPOLATE:#x}
        pop {{r4-r8, pc}}
    """)
    # r0 = mode-specific weight, r1 = output, r2 = saved native registers.
    # Same fixed-point arithmetic as X-T30 0x01FF1C14..0x01FF1C54.
    blend = emit("""
        push {r4, r5, lr}
        ldr r3, [r2, #32]
        strh r3, [r1]
        ldr r4, [fp, #-0x5c]
        ldr r3, [r2, #4]
        mul r3, r3, r4
        mul r3, r0, r3
        sbfx r3, r3, #14, #16
        ldr ip, [r2, #52]
        ldr r5, [r2, #8]
        mla r3, r3, ip, r5
        strh r3, [r1, #2]
        ldr r3, [r2, #16]
        mul r3, r3, r4
        mul r3, r0, r3
        sbfx r3, r3, #14, #16
        ldr ip, [r2, #48]
        ldr r5, [r2, #12]
        mla r3, r3, ip, r5
        strh r3, [r1, #4]
        pop {r4, r5, pc}
    """)
    trace_reset = f"""
        {literal('r1', TRACE_STATE)}
        str r0, [r1]
    """ if trace else ""
    trace_inputs = f"""
        cmp r4, #0
        beq trace_inputs_done
        {literal('r3', TRACE_STATE)}
        strh r7, [r3, #4]
        strh r6, [r3, #6]
        movw r1, #{MEASURED_ILLUMINANT:#x}
        ldr r1, [r5, r1]
        str r1, [r3, #8]
        ldr r1, [sp, #32]
        strh r1, [r3, #12]
        strh r9, [r3, #14]
        ldr r1, [sp, #12]
        strh r1, [r3, #24]
        ldr r1, [sp, #24]
        strh r1, [r3, #26]
        ldr r1, [fp, #-0x5c]
        strh r1, [r3, #28]
        ldr r1, [sp, #4]
        strh r1, [r3, #30]
    trace_inputs_done:
    """ if trace else ""
    trace_weight = "mov ip, r0" if trace else ""
    trace_alternative = f"""
        {literal('r3', TRACE_STATE)}
        add r3, r3, r10, lsl #1
        strh ip, [r3, #6]
        strh r0, [r3, #10]
    """ if trace else ""
    trace_publish = f"""
        beq done
        {literal('r1', TRACE_STATE)}
        ldr r2, [r4, #4]
        str r2, [r1, #32]
        ldr r2, [r4, #8]
        str r2, [r1, #36]
        ldr r2, [r4, #12]
        str r2, [r1, #40]
        {literal('r2', TRACE_MAGIC)}
        dmb ish
        str r2, [r1]
    """ if trace else ""

    dispatcher = emit(f"""
        push {{r0-r12, lr}}
        sub sp, sp, #8
        ldr r0, [sp, #32]
        str r0, [sp]
        ldr r0, [fp]
        {literal('r1', CAPTURE_HOOK)}
        cmp r0, r1
        bne live
        {literal('r4', SHOT_RESULTS)}
        ldr r0, [fp, #-0x20]
        cmp r0, #0
        ldrbne r1, [r0, #9]
        moveq r1, #0
        b collect
    live:
        {literal('r1', LIVE_BLEND_RETURN)}
        cmp r0, r1
        bne done
        mov r4, #0
        {literal('r0', LIVE_STATE)}
        ldrb r1, [r0, #6]
    collect:
        str r1, [sp, #4]
        cmp r4, #0
        beq live_mode
        mov r0, #0
        str r0, [r4]
        {trace_reset}
        b measure
    live_mode:
        sub r0, r1, #12
        cmp r0, #1
        bhi done
    measure:
        ldrb r0, [r7, #6]
        cmp r0, #1
        beq done
        ldrb r1, [r7, #7]
        cmp r1, #3
        beq classify
        sub r1, r0, #2
        tst r1, #0xfd
        beq done
        cmp r0, #3
        beq done
    classify:
        ldrb r0, [r7]
        cmp r0, #0x1c
        beq done
        mov r2, #0
        cmp r0, #5
        moveq r2, #2
        cmp r0, #0x12
        moveq r2, #3
        cmp r0, #0x15
        moveq r2, #4
        ldrb r0, [r7, #0x27]
        cmp r0, #2
        moveq r2, #1
        ldr r5, [fp, #-0x50]
        ldrsh r6, [r5]
        @ Reproduce the input to the stock interpolation at 0x01FF02C4.
        mov r8, r2
        mov r0, r7
        movw r3, #{MEASURED_ILLUMINANT:#x}
        add r3, r5, r3
        ldrh r2, [r3, #2]
        ldrh r3, [r3]
        sub sp, sp, #8
        str r2, [sp]
        add r1, sp, #4
        add r2, sp, #6
        bl {PROJECT_ILLUMINANT:#x}
        ldrh r7, [sp, #4]
        add sp, sp, #8
        mov r2, r8
        {literal('r8', TABLE)}
        add r2, r2, r2, lsl #2
        add r2, r8, r2, lsl #3
        mov r0, r7
        mov r1, r6
        bl {weight:#x}
        mov r9, r0
        {trace_inputs}
        mov r10, #5
    alternative:
        add r2, r10, r10, lsl #2
        add r2, r8, r2, lsl #3
        mov r0, r7
        mov r1, r6
        bl {weight:#x}
        {trace_weight}
        ldr r1, [sp, #32]
        add r0, r0, r1
        sub r0, r0, r9
        usat r0, #8, r0
        cmp r0, #128
        movhi r0, #128
        ldr r1, [sp, #4]
        rsb r1, r1, #18
        cmp r1, r10
        streq r0, [sp]
        cmp r4, #0
        beq next
        {trace_alternative}
        add r1, r4, #4
        cmp r10, #6
        addeq r1, r1, #6
        add r2, sp, #8
        bl {blend:#x}
    next:
        add r10, r10, #1
        cmp r10, #7
        blo alternative
        cmp r4, #0
        {trace_publish}
        dmb ish
        strne r5, [r4]
    done:
        ldr r0, [sp]
        str r0, [sp, #32]
        add sp, sp, #8
        pop {{r0-r12, lr}}
        ldr r0, [fp, #-0x50]
        b {FINAL_BLEND + 4:#x}
    """)
    require(CODE + len(code) <= CODE_LIMIT, "Native WB curve code exceeds its executable space")
    image[CODE:CODE + len(code)] = code
    if trace:
        install_trace_writer(image)
    image[TABLE:TABLE + len(tables)] = tables
    replace(image, FINAL_BLEND, 0xE51B0050, branch_link(FINAL_BLEND, dispatcher) & ~0x01000000)
    return curves


def install_trace_writer(image: bytearray) -> None:
    """Copy a completed, matching exposure into verified TIFF padding."""
    code = assemble(f"""
        push {{r4, r5, lr}}
        add r4, r0, #{TRACE_OFFSET:#x}
        {literal('r3', TRACE_STATE)}
        ldr r5, [r3]
        {literal('r2', TRACE_MAGIC)}
        cmp r5, r2
        bne done
        add r2, r3, #32
        mov ip, #3
    match:
        ldr r0, [r1], #4
        ldr r5, [r2], #4
        cmp r0, r5
        bne done
        subs ip, ip, #1
        bne match
        mov r1, r4
        add r2, r4, #32
    empty:
        ldr r0, [r1], #4
        cmp r0, #0
        bne done
        cmp r1, r2
        blo empty
    copy:
        ldr r0, [r3], #4
        str r0, [r4], #4
        cmp r4, r2
        blo copy
    done:
        pop {{r4, r5, pc}}
    """, TRACE_WRITER)
    require(TRACE_WRITER + len(code) <= TRACE_WRITER_LIMIT and not any(image[TRACE_STATE:TRACE_STATE + 44])
            and not any(image[TRACE_WRITER:TRACE_WRITER + len(code)]),
            "AWB trace exceeds its reserved storage")
    image[TRACE_WRITER:TRACE_WRITER + len(code)] = code


def verify_native_curves(cpu: Uc, curves: tuple[bytes, ...], *, trace: bool = False) -> None:
    def factor(row: bytes, level: int) -> int:
        low, high, left, right = row
        low, high = 10 * low, 10 * high
        if level <= low:
            return left
        if level >= high:
            return right
        difference = abs(right - left) * (level - low) // (high - low)
        return left + difference if right >= left else left - difference

    def interpolate(coordinate: int, level: int, profile: bytes) -> int:
        nodes = profile[:8]
        rows = [factor(profile[i:i + 4], level) for i in range(8, len(profile), 4)]
        if coordinate <= nodes[0]:
            return rows[0]
        if coordinate >= nodes[-1]:
            return rows[-1]
        index = next(i for i, node in enumerate(nodes) if coordinate <= node)
        low, high = nodes[index - 1:index + 1]
        return (rows[index - 1] * (high - coordinate) + rows[index] * (coordinate - low)) // (high - low)

    fp, request, workspace, shutter_request = 0x33000, 0x36000, 0x37000, 0x3A000
    original = 79
    cpu.mem_write(fp - 0x50, struct.pack("<I", workspace))
    cpu.mem_write(fp - 0x5C, struct.pack("<I", 115))
    cpu.mem_write(fp - 0x20, struct.pack("<I", shutter_request))
    cpu.mem_write(request, bytes(0x100))

    # Exercise the original projection instructions with a known decreasing locus.
    projection_table, select_locus = 0x3B000, 0x01FE8FE0
    cpu.mem_write(projection_table, bytes(reversed(range(256))))

    def locus_config(emu: Uc, *_: object) -> None:
        emu.mem_write(emu.reg_read(UC_ARM_REG_R1), struct.pack("<I", projection_table))
        emu.mem_write(emu.reg_read(UC_ARM_REG_R3), b"\x00\x00")
        upper, = struct.unpack("<I", emu.mem_read(emu.reg_read(UC_ARM_REG_SP), 4))
        emu.mem_write(upper, b"\xff\x00")
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, locus_config, begin=select_locus, end=select_locus)

    def triplet(weight: int) -> tuple[int, int, int]:
        return (302, 560 - (115 * 80 * weight >> 14), 580 + (115 * 104 * weight >> 14))

    def sample(return_at: int, coordinate: int, level: int, mode: int) -> tuple[int, int, int]:
        for reg, value in ((UC_ARM_REG_FP, fp), (UC_ARM_REG_SP, 0x21800), (UC_ARM_REG_LR, 0xFFFFFFFF),
                           (UC_ARM_REG_IP, 1), (UC_ARM_REG_R1, 80), (UC_ARM_REG_R2, 560),
                           (UC_ARM_REG_R3, 580), (UC_ARM_REG_R4, 104), (UC_ARM_REG_R6, original),
                           (UC_ARM_REG_R7, request), (UC_ARM_REG_R8, 302)):
            cpu.reg_write(reg, value)
        cpu.mem_write(fp, struct.pack("<I", return_at))
        cpu.mem_write(shutter_request + 9, bytes([mode]))
        cpu.mem_write(LIVE_STATE + 6, bytes([mode]))
        cpu.mem_write(workspace, struct.pack("<h", level))
        shift = 4 if 4 <= coordinate <= 251 else 0
        legacy_value = 142 if coordinate == 64 else 64
        cpu.mem_write(workspace + MEASURED_ILLUMINANT,
                      struct.pack("<3H", coordinate + shift, 255 - coordinate + shift, legacy_value))
        cpu.emu_start(FINAL_BLEND, 0x01FF1C70, count=4000)
        require(cpu.reg_read(UC_ARM_REG_PC) == 0x01FF1C70 and cpu.reg_read(UC_ARM_REG_SP) == 0x21800,
                "Native WB replay disturbed the original calculation")
        output = cpu.mem_read(workspace + 0x1BE6, 6)
        require(output == cpu.mem_read(workspace + 0x1C20, 6), "The two native output buffers disagree")
        return struct.unpack("<3H", output)

    for profile, shape, calibration in ((0, 0, 0), (1, 0, 2), (4, 0x15, 0)):
        cpu.mem_write(request, bytes([shape]))
        cpu.mem_write(request + 0x27, bytes([calibration]))
        for coordinate in (0, 64, 100, 112, 119, 120, 126, 136, 142, 156, 175, 255):
            for level in (-100, 1000, 1039, 1100, 1150, 1200, 1400, 1600):
                ordinary = interpolate(coordinate, level, curves[profile])
                factory = [interpolate(coordinate, level, variant) for variant in curves[5:]]
                applied = [min(128, max(0, original + weight - ordinary)) for weight in factory]
                a, w = map(triplet, applied)
                for return_at in (CAPTURE_HOOK, LIVE_BLEND_RETURN):
                    for mode, expected in ((0, triplet(original)), (12, w), (13, a)):
                        output = sample(return_at, coordinate, level, mode)
                        require(output == expected, f"Factory WB blend differs at coordinate {coordinate}, level {level}")
                        if return_at == CAPTURE_HOOK:
                            require(cpu.mem_read(SHOT_RESULTS, 16) == struct.pack("<I6H", workspace, *a, *w),
                                    "The RAF alternatives differ from the native gain calculation")
                            if trace:
                                shift = 4 if 4 <= coordinate <= 251 else 0
                                expected_trace = struct.pack("<IHh12H6H", TRACE_MAGIC, coordinate, level,
                                                             coordinate + shift, 255 - coordinate + shift,
                                                             original, ordinary, *factory, *applied,
                                                             80, 104, 115, mode, *a, *w)
                                require(cpu.mem_read(TRACE_STATE, 44) == expected_trace,
                                        "The AWB trace differs from the gain calculation")
    cpu.mem_write(request, bytes(0x100))
    ordinary = interpolate(112, 1200, curves[0])
    white = triplet(original + interpolate(112, 1200, curves[6]) - ordinary)
    for flash in range(4):
        for subtype in range(4):
            cpu.mem_write(request + 6, bytes([flash, subtype]))
            allowed = flash == 0 or (flash in (2, 3) and subtype == 3)
            require(sample(CAPTURE_HOOK, 112, 1200, 12) == (white if allowed else triplet(original)),
                    f"Priority WB disagrees with the factory flash dispatch for {flash}/{subtype}")
            require((cpu.mem_read(SHOT_RESULTS, 4) != bytes(4)) == allowed, "Flash used the wrong RAF gain data")
    print("Native WB blend passed both measured illuminants, both Auto curves, and the factory flash branches.")
