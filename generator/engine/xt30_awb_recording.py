"""Verify individual X-T30 paths needed to integrate the two Auto WB modes."""

import argparse
import hashlib
import struct
from pathlib import Path

from build_xt30_awb_priority import (
    AVAILABLE, BASELINE, BASELINE_SHA, CAPTURE_FLASH_MODE, CAPTURE_HOOK, CHANNELS, CHOICE, COORDINATE, DESCRIPTORS,
    DONOR_SHA, LIVE_HOOK, LIVE_RESUME, LIVE_STATE, MOVIE_WB_PROPERTY, ROW, SET, SHOOTING_MODE, WB_PROPERTY,
    install, literal,
)
from build_xt30_fast_boot import WORK, build, read_pinned, require, write_pair
from film_icons import gvff_end
from xt30_awb_capture import (
    CALLBACK, CAPTURE, FRAME_POOL, FRAME_SNAPSHOT, FRAME_STRIDE, JOB_SLOT, RAF_JOB, RAF_JOB_CALL, RECEIVE, RESULT_SIZE,
    SEND, SEND_MESSAGE, VALID_JOB,
    install_capture_transport,
)
from xt30_awb_develop import (
    DECODE_MODE, DEVELOP, DEVELOP_CALL, NEXT_FILE_OFFSET, RAW_BUFFER, RAW_LENGTH, RAW_MENU,
    READ_FILE, RESULT_GAINS, RESULT_WB, install_develop,
)
from xt30_awb_native_curve import SHOT_RESULTS, install_native_curves, verify_native_curves
from xt30_awb_overlays import DECODE, DECODE_RETURN, LIVE, PLAYBACK, install_overlays
from xt30_awb_raf import FRAME_HEADER, GAIN_MARKER, install_codec, install_packer, verification_headers, verify_codec, verify_packer
from xt30_build_inputs import OFFICIAL_DIR, REFERENCE_DIR
from verify_xt30_film_port import pack_pair, verify_film_cross_references
from xt30_film_color import assemble
from xt30_film_icons import ROW as ICON_ROW, STOCK_FIRST
from xt30_film_memory import ARENAS, HOOK, MMU_CALL, branch_link
from xt30_film_modes import replace
from xt30_film_names import read_text
from xt30_film_overlays import PLAYBACK_STATE
from xt30_film_text_hooks import LANGUAGE
from xt30_native_film_icons import install_native_film_icons
from xt30_fx_blue_ui import GET, RAW_GET, RAW_SET, READ_PROPERTY, REFRESH, SAVE_PROPERTY, verify_fx_ui
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_CPSR, UC_ARM_REG_FP, UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7, UC_ARM_REG_SP,
)


JPEG_WB = 0x01E618B4
JPEG_WB_DEFAULT = 0x01E619A4
R10_JPEG_WB = 0x01ED7C40
CODE = 0x014B3440
WB_COPY, WB_COPY_END = 0x00FF2150, 0x00FF2178
AUTO_GATES = (
    (0x01149BFC, "r3", (0,), 0xE3530000),  # WB lock sync
    (0x01DDF03C, "r3", (0,), 0xE3530000),  # WB lock initialization
    (0x01E07418, "r3", (0,), 0xE3530000),  # reapply the RAF's recorded WB gains
    (0x01E074C8, "r3", (7, 0), 0xE3530007),  # restore the recorded RAW WB parameters
    (0x01E079B0, "r3", (0,), 0xE3530000),  # preserve the original output gains
    (0x01E67368, "r0", (7, 0), 0xE3500007),  # mark the capture as using automatic gains
)
Q_ICON = 0x0D27
FRAME_CODE = 0x014B4D80
SHIFT_CODE = 0x014B2D40
SHIFT_FIRST = 0x685
PROFILE_EXTENSION = 0x017BFCB0 + 0x7C74
PROFILE_STRIDE = 0x83D0
SHIFT_MAGIC = 0x32574246
SHIFT_READ = ((0x0102B990, 0x0102BC64), (0x0102BC7C, 0x0102BF50))
SHIFT_WRITE = ((0x0102BF58, 0x0102BF88, 0x0102C198),
               (0x0102C19C, 0x0102C1CC, 0x0102C3DC))
COPY_SET = WB_COPY_END - 4
AWB_DISPATCH, DISPLAY_ISP = 0x01FEE53C, 0x01FEB828
WB_MENU_QUERIES = (0x01CEB79C, 0x01CEB7B0, 0x01CEBED8)
WB_MENU_QUERY_TEST = 0x01CF4AB4
WB_MENU_QUERY = 0xFF
WB_MODE_ALLOWED = 0x00FF4420
WB_MODE_NORMALIZE = 0x00F244CC
WB_MODE_CODE = 0x014B4F00
MOVIE_MENUS = ((0x0137977C, 0x0137979C), (0x0134012C, 0x0134014C), (0x01353A9C,))
MOVIE_MENU_DATA = 0x014C2400
MOVIE_MENU_LIMIT = 0x014C3000
R10_WB_ICONS = 0x0089FBFC
ICON_PLACEMENT = (
    (0x014B3500, 0x014B3AC0),
    (0x014B3AC0, 0x014B4100),
    (0x014B4910, 0x014B5030),
    (0x014CFB60, 0x014D0000),
)


def install_capture_metadata(image: bytearray) -> None:
    """Use the native frame mode and preserve the recorded gains for RAW."""
    code = bytearray()

    def patch(site: int, expected: int, instructions: str) -> None:
        address = CODE + len(code)
        code.extend(assemble(instructions, address))
        replace(image, site, expected, branch_link(site, address) & ~0x01000000)

    patch(JPEG_WB_DEFAULT, 0xE3A00000, f"""
        sub r3, r3, #11
        cmp r3, #1
        addls r0, r3, #1
        movhi r0, #0
        b {JPEG_WB_DEFAULT + 4:#x}
    """)
    for site, reg, existing, expected in AUTO_GATES:
        comparisons = f"cmp {reg}, #{existing[0]}\n"
        comparisons += "\n".join(f"cmpne {reg}, #{mode}" for mode in (*existing[1:], 12, 13))
        patch(site, expected, f"{comparisons}\nb {site + 4 * len(existing):#x}")
    require(CODE + len(code) <= 0x014B4000 and not any(image[CODE:CODE + len(code)]),
            "The AWB metadata hooks overlap another patch")
    image[CODE:CODE + len(code)] = code


def install_menu_icons(image: bytearray, reference: bytes, *, summary: bool = False) -> None:
    """Keep the R10 small and Q-menu resources separate for each WB mode."""
    icon_table = ARENAS[1][0]
    for index, (destination, limit) in enumerate(ICON_PLACEMENT):
        width, height, flag, source = ICON_ROW.unpack_from(reference, R10_WB_ICONS + index * ICON_ROW.size)
        require((width, height, flag) == ((36, 36, 1) if index % 2 == 0 else (80, 48, 1)),
                "Unexpected R10 WB icon record")
        icon = reference[source:source + 0x1000]
        require(icon[:4] == b"GVFF", "Donor icon is not a vector resource")
        icon = icon[:gvff_end(icon)]
        record = icon_table + (Q_ICON + index - STOCK_FIRST) * ICON_ROW.size
        require(destination + len(icon) <= limit and not any(image[destination:destination + len(icon)])
                and not any(image[record:record + ICON_ROW.size]), "The WB icon overlaps another resource")
        image[destination:destination + len(icon)] = icon
        ICON_ROW.pack_into(image, record, width, height, flag, destination)

    for descriptor in DESCRIPTORS:
        values, rows = CHOICE.unpack_from(image, descriptor + 20)
        for index, expected in enumerate((12, 13)):
            require(CHOICE.unpack_from(image, values + (index + 1) * CHOICE.size)[0] == expected,
                    "The priority icon does not match its menu mode")
            small = 0xFF000000 | (Q_ICON + index * 2)
            large = small + 1
            at = rows + (index + 1) * ROW.size
            if descriptor == DESCRIPTORS[-1]:
                struct.pack_into("<II", image, at + 16, large, small)
            else:
                struct.pack_into("<I", image, at + 16, small)
                if summary and descriptor == DESCRIPTORS[0]:
                    banner = 0xFF000000 | (Q_ICON + 6 + index)
                    replace(image, at + 4, 0x6CD, banner)  # current value on the parent menu row
                _, auto_shift = CHOICE.unpack_from(image, values)
                replace(image, values + (index + 1) * CHOICE.size + 4, 0, auto_shift)

    main_choices, main_rows = CHOICE.unpack_from(image, DESCRIPTORS[0] + 20)
    replace(image, 0x013797DC + 20, 0x013791CC, main_choices)
    replace(image, 0x013797DC + 24, 0x01379234, main_rows)


def keep_native_menu_order(image: bytearray) -> None:
    """Keep every stock WB row at its original index in every menu."""
    for descriptor in DESCRIPTORS:
        values_at, rows_at = CHOICE.unpack_from(image, descriptor + 20)
        choices = list(CHOICE.iter_unpack(image[values_at:rows_at]))
        require([value for value, _ in choices] == [0, 12, 13, *range(1, 12), 0x7FFFFFFE],
                "The WB menu ordering changed unexpectedly")
        rows = [image[rows_at + i * ROW.size:rows_at + (i + 1) * ROW.size] for i in range(len(choices))]
        indices = sorted(range(len(choices)), key=lambda i: choices[i][0])
        image[values_at:rows_at] = b"".join(CHOICE.pack(*choices[i]) for i in indices)
        image[rows_at:rows_at + len(rows) * ROW.size] = b"".join(rows[i] for i in indices)


def install_movie_menu(image: bytearray) -> None:
    address = MOVIE_MENU_DATA
    for index, descriptors in enumerate(MOVIE_MENUS):
        photo_rows = struct.unpack_from("<I", image, DESCRIPTORS[index] + 24)[0]
        values, rows = CHOICE.unpack_from(image, descriptors[0] + 20)
        native = list(CHOICE.iter_unpack(image[values:rows]))
        require([value for value, _ in native] == [*range(12), 0x7FFFFFFE], "Unexpected stock movie WB choices")
        child = native[0][1]
        choices = (image[values:rows - CHOICE.size] + CHOICE.pack(12, child)
                   + CHOICE.pack(13, child) + image[rows - CHOICE.size:rows])
        at = rows + 12 * ROW.size
        extra = bytearray()
        for mode in (12, 13):
            stock_row = list(ROW.unpack_from(image, rows))
            selected = ROW.unpack_from(image, photo_rows + mode * ROW.size)
            stock_row[1:6] = selected[1:6]
            extra.extend(ROW.pack(*stock_row))
        payload = choices + image[rows:at] + extra + image[at:at + ROW.size]
        require(address + len(payload) <= MOVIE_MENU_LIMIT and not any(image[address:address + len(payload)]),
                "Movie WB tables overlap a resource")
        image[address:address + len(payload)] = payload
        for descriptor in descriptors:
            replace(image, descriptor + 20, values, address)
            replace(image, descriptor + 24, rows, address + len(choices))
        address += len(payload)


def install_menu_availability(image: bytearray) -> None:
    # A parent WB row asks about availability using 12 in place of a mode.
    # Now that 12 is a real choice, the old request reaches option handling,
    # which asks about its parent again. Move both sides of the request to FF.
    for site in WB_MENU_QUERIES:
        replace(image, site, 0xE3A0100C, 0xE3A01000 | WB_MENU_QUERY)
    replace(image, WB_MENU_QUERY_TEST, 0xE354000C, 0xE3540000 | WB_MENU_QUERY)


def install_wb_selection(image: bytearray) -> None:
    # The native validator tests the candidate, then keeps the original
    # selection in its caller. Use Auto's eligibility for both priorities.
    code = assemble(f"""
        movw ip, #{WB_PROPERTY:#x}
        sub ip, r1, ip
        cmp ip, #1
        bhi resume
        sub ip, r2, #12
        cmp ip, #1
        movls r2, #0
    resume:
        movw r3, #0xbc70
        b {WB_MODE_ALLOWED + 4:#x}
    """, WB_MODE_CODE)
    require(WB_MODE_CODE + len(code) <= 0x014B5030 and not any(image[WB_MODE_CODE:WB_MODE_CODE + len(code)]),
            "WB selection code overlaps another patch")
    image[WB_MODE_CODE:WB_MODE_CODE + len(code)] = code
    replace(image, WB_MODE_ALLOWED, 0xE30B3C70, branch_link(WB_MODE_ALLOWED, WB_MODE_CODE) & ~0x01000000)


def install_frame_mode(image: bytearray) -> None:
    """Carry the saved mode with the frame, and give the older engine Auto inputs."""
    code = bytearray()

    def patch(site: int, old: int, source: str) -> None:
        at = FRAME_CODE + len(code)
        code.extend(assemble(source, at))
        replace(image, site, old, branch_link(site, at) & ~0x01000000)

    patch(AWB_DISPATCH, 0xE5D02014, f"""
        ldrb r2, [r0, #0x14]
        sub ip, r2, #12
        cmp ip, #1
        movls r2, #0
        b {AWB_DISPATCH + 4:#x}
    """)
    patch(DISPLAY_ISP, 0xE1A07001, f"""
        sub ip, r1, #12
        cmp ip, #1
        movls r7, #0
        movhi r7, r1
        b {DISPLAY_ISP + 4:#x}
    """)
    old_live = struct.unpack_from("<I", image, LIVE_HOOK)[0]
    old_capture = struct.unpack_from("<I", image, CAPTURE_HOOK)[0]
    require(old_live >> 24 == old_capture >> 24 == 0xEA, "Unexpected legacy WB scaling routes")
    replace(image, LIVE_HOOK, old_live, branch_link(LIVE_HOOK, LIVE_RESUME) & ~0x01000000)
    replace(image, CAPTURE_HOOK, old_capture, 0xE3A00C01)
    require(FRAME_CODE + len(code) <= 0x014B5030 and not any(image[FRAME_CODE:FRAME_CODE + len(code)]),
            "The native WB hooks overlap another patch")
    image[FRAME_CODE:FRAME_CODE + len(code)] = code
    # The original setter can already persist 12 and 13 after the WB table is extended.
    require(struct.unpack_from("<I", image, SET)[0] >> 24 == 0xEA, "Unexpected trial WB setter")
    struct.pack_into("<I", image, SET, 0xE92D4FF0)


def install_shift_storage(image: bytearray) -> None:
    """Connect independent priority trims to the settings and WB gain readers."""
    code = bytearray()

    def emit(source: str) -> int:
        at = SHIFT_CODE + len(code)
        code.extend(assemble(source, at))
        return at

    def redirect(site: int, expected: int, at: int) -> None:
        replace(image, site, expected, branch_link(site, at) & ~0x01000000)

    def address_for(bank: str) -> str:
        return f"""
            {literal("ip", PROFILE_EXTENSION)}
            movw r0, #{PROFILE_STRIDE:#x}
            mla ip, {bank}, r0, ip
            cmp r3, #7
            subeq ip, ip, #0x1c0
            addne ip, ip, r3, lsl #8
        """

    for site in (RAW_GET, RAW_SET):
        old = struct.unpack_from("<I", image, site)[0]
        require(old >> 24 == 0xEA, "Unexpected FX settings entry")
        continuation = site + 8 + (((old & 0xFFFFFF) ^ 0x800000) - 0x800000) * 4
        if site == RAW_GET:
            operation = f"""
                cmp r1, #6
                cmpls r3, #7
                bhi fallback
                cmp r2, #1
                beq fallback
                push {{r4, lr}}
                mov r4, ip
                {address_for("r1")}
                ldr r0, [ip]
                {literal("r1", SHIFT_MAGIC)}
                cmp r0, r1
                movne r0, #9
                popne {{r4, pc}}
                add ip, ip, #4
                ldrb r0, [ip, r4]
                cmp r0, #18
                movhi r0, #9
                pop {{r4, pc}}
            fallback:
                mov r0, #9
                bx lr
            """
        else:
            operation = f"""
                cmp r2, #6
                cmpls r3, #7
                bhi invalid
                push {{r4, lr}}
                mov r4, ip
                {literal("ip", 0x1AFFFFFF)}
                cmp r1, ip
                moveq r1, #9
                cmp r1, #18
                movhi r0, #0
                pophi {{r4, pc}}
                {address_for("r2")}
                ldr r0, [ip]
                {literal("r3", SHIFT_MAGIC)}
                cmp r0, r3
                strne r3, [ip]
                movwne r3, #0x0909
                movtne r3, #0x0909
                strne r3, [ip, #4]
                add ip, ip, #4
                strb r1, [ip, r4]
                mov r0, #1
                pop {{r4, pc}}
            invalid:
                mov r0, #0
                bx lr
            """
        target = emit(f"""
            movw ip, #{SHIFT_FIRST:#x}
            sub ip, r0, ip
            cmp ip, #3
            bhi {continuation:#x}
            {operation}
        """)
        redirect(site, old, target)

    for axis, (site, original) in enumerate(SHIFT_READ):
        target = emit(f"""
            sub r1, r0, #12
            cmp r1, #1
            bhi {original:#x}
            movw r0, #{SHIFT_FIRST + axis:#x}
            add r0, r0, r1, lsl #1
            mov r1, #0
            bl {READ_PROPERTY:#x}
            rsb r0, r0, #9
            pop {{fp, pc}}
        """)
        redirect(site, branch_link(site, original) & ~0x01000000, target)

    for axis, (_, site, original) in enumerate(SHIFT_WRITE):
        target = emit(f"""
            sub r2, r4, #12
            cmp r2, #1
            bhi {original:#x}
            add r0, r5, #9
            cmp r0, #18
            bhi {original:#x}
            movw r0, #{SHIFT_FIRST + axis:#x}
            add r0, r0, r2, lsl #1
            mov r1, r6
            mov r2, #0
            bl {SAVE_PROPERTY:#x}
            b {original:#x}
        """)
        redirect(site, branch_link(site, original) & ~0x01000000, target)

    copy = emit(f"""
        push {{r4-r8, lr}}
        bl {RAW_SET:#x}
        mov r7, r0
        movw r8, #{SHIFT_FIRST:#x}
    axis:
        mov r0, r8
        mov r1, #0
        mov r2, r6
        mov r3, r5
        bl {RAW_GET:#x}
        mov r1, r0
        mov r0, r8
        mov r2, #0
        mov r3, r4
        bl {RAW_SET:#x}
        add r8, r8, #1
        movw ip, #{SHIFT_FIRST + 4:#x}
        cmp r8, ip
        blo axis
        mov r0, r7
        pop {{r4-r8, pc}}
    """)
    replace(image, COPY_SET, branch_link(COPY_SET, RAW_SET), branch_link(COPY_SET, copy))

    require(SHIFT_CODE + len(code) <= 0x014B3000 and not any(image[SHIFT_CODE:SHIFT_CODE + len(code)]),
            "The WB trim storage code is occupied")
    image[SHIFT_CODE:SHIFT_CODE + len(code)] = code


def emulator(image: bytes | bytearray) -> Uc:
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    cpu.mem_map(0, len(image))
    cpu.mem_write(0, bytes(image))
    if struct.unpack_from("<I", image, MMU_CALL)[0] == branch_link(MMU_CALL, HOOK):
        for start, end, permissions in ARENAS:
            cpu.mem_protect(start, end - start, permissions)
    return cpu


def run(cpu: Uc, address: int, args: tuple[int, ...], end: int = 0x22000) -> int:
    cpu.reg_write(UC_ARM_REG_SP, 0x21800)
    cpu.reg_write(UC_ARM_REG_LR, 0x22000)
    registers = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                 UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R7)
    for reg, value in zip(registers, args, strict=False):
        cpu.reg_write(reg, value)
    cpu.emu_start(address, end, count=20000)
    require(cpu.reg_read(UC_ARM_REG_PC) == end and cpu.reg_read(UC_ARM_REG_SP) == 0x21800,
            f"Unexpected exit at {address:#x}")
    return cpu.reg_read(UC_ARM_REG_R0)


def verify_settings(image: bytes) -> None:
    cpu = emulator(image)
    # Compare the saved byte with the native driver, rather than a new RAM flag.
    for bank in range(7):
        for mode in (0, 12, 13):
            require(run(cpu, RAW_SET, (WB_PROPERTY, mode, bank, 7)) == 1,
                    f"Native WB bank {bank} rejected {mode}")
            require(run(cpu, RAW_GET, (WB_PROPERTY, bank, 0, 7)) == mode,
                    f"Native WB bank {bank} did not retain {mode}")
    for old, new in ((7, 1), (1, 7), (3, 4), (4, 3)):
        for mode in (0, 12, 13):
            run(cpu, RAW_SET, (WB_PROPERTY, mode, 0, old))
            run(cpu, RAW_SET, (WB_PROPERTY, 1, 0, new))
            run(cpu, WB_COPY, (0, 0, 0, 0, new, old, 0), end=WB_COPY_END)
            require(run(cpu, RAW_GET, (WB_PROPERTY, 0, 0, new)) == mode,
                    f"Custom WB copy {old} -> {new} lost mode {mode}")


def verify_menu_commit(image: bytearray) -> None:
    cpu = emulator(image)
    storage = 0x017BFF0A
    saved = b"\x00"

    def settings_driver(emu: Uc, address: int, *_: object) -> None:
        nonlocal saved
        if address == 0x00FA2050:
            emu.mem_write(storage, saved)
        elif address == 0x00FA1FA0:
            saved = bytes(emu.mem_read(storage, 1))
        emu.reg_write(UC_ARM_REG_R0, 0)
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    for at in (REFRESH, 0x00FA2050, 0x00FA1FA0):
        cpu.hook_add(UC_HOOK_CODE, settings_driver, begin=at, end=at)
    shooting = 0x24
    cpu.mem_write(SHOOTING_MODE, bytes([shooting]))
    for display, native in ((12, 12), (13, 13), (1, 9), (2, 10), (0, 0)):
        selected = run(cpu, WB_MODE_NORMALIZE, (shooting, WB_PROPERTY, display, 0))
        require(selected == display, f"The camera resets selected WB {display} to {selected}")
        run(cpu, SET, (WB_PROPERTY, selected, 0, 0))
        require(saved == bytes([native]), f"Menu selection {display} did not reach the backup driver")
        cpu.mem_write(storage, b"\x00")
        cpu.mem_write(storage, saved)
        require(run(cpu, GET, (WB_PROPERTY, 0, 0, 0)) == display, f"Menu failed to restore {display}")


def verify_wb_selection(image: bytearray, baseline: bytes) -> None:
    original, patched = emulator(baseline), emulator(image)
    for shooting in (0x01, 0x05, 0x19, 0x24, 0x2C):
        for prop, values in ((WB_PROPERTY, range(12)), (MOVIE_WB_PROPERTY, range(12)), (0x2EF, (0, 12, 13))):
            for value in values:
                args = (shooting, prop, value, 0)
                require(run(patched, WB_MODE_NORMALIZE, args) == run(original, WB_MODE_NORMALIZE, args),
                        "An existing mode lost its original selection behavior")
        for prop in (WB_PROPERTY, MOVIE_WB_PROPERTY):
            auto = run(original, WB_MODE_ALLOWED, (shooting, prop, 0))
            for value in (12, 13):
                args = (shooting, prop, value, 0)
                require(run(patched, WB_MODE_ALLOWED, args) == auto,
                        "A priority mode was not validated like Auto")
                if auto:
                    require(run(patched, WB_MODE_NORMALIZE, args) == value,
                            "A priority mode was replaced after validation")


def verify_movie_menu(image: bytearray, baseline: bytes) -> None:
    old, new = emulator(baseline), emulator(image)
    lookup = 0x01B00F74
    for group in (0, 3, 0x14, 0x31, 0x45, 0x4D):
        for mode in range(12):
            for field in range(12):
                args = (group, MOVIE_WB_PROPERTY, mode, field)
                require(run(new, lookup, args) == run(old, lookup, args),
                        f"Stock movie WB row changed for menu {group:#x}")
        for i in range(2):
            expected = 0xFF000000 | (Q_ICON + 2 * i + int(group == 3))
            require(run(new, lookup, (group, MOVIE_WB_PROPERTY, 12 + i, 4)) == expected,
                    f"Movie menu {group:#x} does not show the priority icon")

    for bank in range(7):
        for photo, movie in ((12, 13), (13, 12), (0, 12)):
            require(run(new, RAW_SET, (WB_PROPERTY, photo, bank, 7)) == 1
                    and run(new, RAW_SET, (MOVIE_WB_PROPERTY, movie, bank, 7)) == 1,
                    "A WB setting could not be stored")
            require(run(new, RAW_GET, (WB_PROPERTY, bank, 0, 7)) == photo
                    and run(new, RAW_GET, (MOVIE_WB_PROPERTY, bank, 0, 7)) == movie,
                    "Photo and movie WB settings share a storage byte")

    def settings_driver(emu: Uc, *_: object) -> None:
        emu.reg_write(UC_ARM_REG_R0, 0)
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    for at in (REFRESH, 0x00FA2050, 0x00FA1FA0):
        new.hook_add(UC_HOOK_CODE, settings_driver, begin=at, end=at)
    for shooting, prop, other in ((0x24, WB_PROPERTY, MOVIE_WB_PROPERTY),
                                  (0x2C, MOVIE_WB_PROPERTY, WB_PROPERTY)):
        new.mem_write(SHOOTING_MODE, bytes([shooting]))
        require(run(new, RAW_SET, (other, 13, 0, 7)) == 1, "The inactive WB setting could not be seeded")
        for value in (12, 13, 0):
            run(new, SET, (prop, value, 0, 0))
            require(run(new, GET, (prop, 0, 0, 0)) == value
                    and run(new, RAW_GET, (other, 0, 0, 7)) == 13,
                    "The public photo/movie WB menu did not keep its own selection")


def verify_jpeg_tag(image: bytearray, baseline: bytes, reference: bytes) -> None:
    target, stock, r10 = (emulator(blob) for blob in (image, baseline, reference))
    report = 0x30000
    for body in (2, 3, 4, 0x21, 0x24, 0x2C):
        for mode in range(14):
            for cpu in (target, stock, r10):
                cpu.mem_write(report + 0x370, bytes([body]))
                cpu.mem_write(report + 0x37F, bytes([mode]))
            actual = run(target, JPEG_WB, (report,))
            expected = (run(stock, JPEG_WB, (report,)) if mode < 12
                        else run(r10, R10_JPEG_WB, (report,)))
            require(actual == expected, f"JPEG WB mapping differs for body {body:#x}, mode {mode}")


def verify_auto_gates(image: bytearray) -> None:
    cpu = emulator(image)
    for site, register, existing, _ in AUTO_GATES:
        for mode in range(14):
            args = (mode, 0, 0, 0) if register == "r0" else (0, 0, 0, mode)
            run(cpu, site, args, end=site + 4 * len(existing))
            selected = bool(cpu.reg_read(UC_ARM_REG_CPSR) & (1 << 30))
            require(selected == (mode in (*existing, 12, 13)), f"Wrong Auto branch at {site:#x}")


def verify_menu_icons(image: bytearray) -> None:
    cpu = emulator(image)
    for i, (address, _) in enumerate(ICON_PLACEMENT):
        identifier = (Q_ICON + i) | 0xFF000000
        width, height = (36, 36) if i % 2 == 0 else (80, 48)
        for query, expected in ((0x036DF99C, address), (0x036E4790, width), (0x036E47E8, height)):
            require(run(cpu, query, (identifier, 0)) == expected,
                    f"The native icon renderer rejected {identifier:#x}")


def verify_native_menu_lookup(image: bytearray, baseline: bytes, *, include_raw: bool = True) -> None:
    old, new = emulator(baseline), emulator(image)
    lookup = 0x01B00F74
    descriptors = (*DESCRIPTORS, 0x013797DC, RAW_MENU) if include_raw else (*DESCRIPTORS, 0x013797DC)
    for descriptor in descriptors:
        require(run(old, 0x01B0536C, (0x43, descriptor, 0)) == 12
                and run(new, 0x01B0536C, (0x43, descriptor, 0)) == 14,
                "The native menu list did not count the two added WB options")
    # The normal menu and Q menu use different resource columns.
    for group in (0, 3, 0x13, 0x45, 0x49, 0x80):
        for mode in range(12):
            for field in range(12):
                args = (group, WB_PROPERTY, mode, field)
                require(run(new, lookup, args) == run(old, lookup, args),
                        f"An original WB menu row changed in group {group:#x}")
        for index in range(2):
            args = (group, WB_PROPERTY, 12 + index, 4)
            expected = (0xFF000000 | (Q_ICON + 2 * index + int(group == 3))
                        if group != 0x80 or include_raw else run(old, lookup, args))
            require(run(new, lookup, args) == expected,
                    "The native menu used a different priority badge")
            if include_raw and group in (0, 0x45, 0x49, 0x80):
                current_value = run(new, lookup, (group, WB_PROPERTY, 12 + index, 1))
                require(current_value == (0xFF000000 | (Q_ICON + 6 + index)),
                        "The main menu still shows Auto for the current priority WB setting")
                require((run(new, 0x036E4790, (current_value,)), run(new, 0x036E47E8, (current_value,)))
                        == (150, 42), "The main menu needs a native 150x42 WB banner")

    for language, names in ((24, ("WHITE PRIORITY", "AMBIENCE PRIORITY")), (72, ("白色优先", "氛围优先"))):
        new.mem_write(LANGUAGE, struct.pack("<H", language))
        for mode, name in enumerate(names, 12):
            title = run(new, lookup, (0, WB_PROPERTY, mode, 2))
            ptr = run(new, 0x036E4604, (title, 0))
            require(read_text(image, ptr) == (name + "\0").encode("utf-16le")
                    and run(new, 0x036E4354, (title,)) == 1
                    and run(new, 0x036E4568, (title,)) == 260,
                    "The original menu text reader rejected a priority WB label")


def verify_menu_availability(image: bytearray, baseline: bytes) -> None:
    old, new = emulator(baseline), emulator(image)
    calls: list[tuple[int, int]] = []
    stack_at: dict[tuple[int, int], int] = {}
    # Stand in for the hardware and mode capability replies. The native
    # dispatcher, its nested WB calls and all returns run as on the camera.
    replies = {0x00F2447C: 1, 0x00F2449C: 2, 0x0101BB04: 0,
               0x01021748: 0, 0x00F22778: 0}

    def stub(cpu: Uc, at: int, *_: object) -> None:
        cpu.reg_write(UC_ARM_REG_R0, replies[at])
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    def track(cpu: Uc, *_: object) -> None:
        args = (cpu.reg_read(UC_ARM_REG_R0), cpu.reg_read(UC_ARM_REG_R1))
        stack = cpu.reg_read(UC_ARM_REG_SP)
        require(stack >= stack_at.setdefault(args, stack), f"WB menu availability re-entered {args}")
        calls.append(args)

    def query(cpu: Uc, args: tuple[int, int, int, int]) -> int:
        calls.clear()
        stack_at.clear()
        return run(cpu, AVAILABLE, args)

    for cpu in (old, new):
        for at in replies:
            cpu.hook_add(UC_HOOK_CODE, stub, begin=at, end=at)
        cpu.hook_add(UC_HOOK_CODE, track, begin=AVAILABLE, end=AVAILABLE)

    for mode in (2, 0x2C):
        for cpu in (old, new):
            cpu.mem_write(SHOOTING_MODE, bytes([mode]))
        for cid, prop in ((0x2F, WB_PROPERTY), (0x30, WB_PROPERTY + 1), (0x142, WB_PROPERTY + 1)):
            args = (9, cid, 0, 0)
            expected = query(old, args)
            require((prop, 12) in calls, "The test missed the original parent WB query")
            require(query(new, args) == expected and (prop, WB_MENU_QUERY) in calls,
                    f"WB menu row {cid:#x} did not preserve native availability in mode {mode:#x}")
        expected = query(old, (WB_PROPERTY, 0, 0, 0))
        for priority in (12, 13):
            require(query(new, (WB_PROPERTY, priority, 0, 0)) == expected,
                    f"Priority WB {priority} should have the same availability as Auto")


def verify_view_icons(image: bytearray) -> None:
    cpu = emulator(image)
    cpu.mem_write(PLAYBACK_STATE, struct.pack("<I", 0x30000))
    for index in range(2):
        cpu.mem_write(LIVE_STATE + 6, bytes([12 + index]))
        cpu.reg_write(UC_ARM_REG_CPSR, cpu.reg_read(UC_ARM_REG_CPSR) & ~(1 << 30))
        run(cpu, DECODE, (0x30432, 1 + index), end=DECODE_RETURN)
        require(cpu.mem_read(0x30432, 1) == bytes([13 + index]), "Recorded WB tag was lost in playback")
        for page, (site, draw) in enumerate(PLAYBACK):
            cpu.reg_write(UC_ARM_REG_CPSR, cpu.reg_read(UC_ARM_REG_CPSR) & ~(1 << 30))
            widget = run(cpu, site, (0, 0, 0, 0), end=draw)
            expected = Q_ICON + (4 + index if page >= 4 else 2 * index)
            require(struct.unpack("<I", cpu.mem_read(widget + 4, 4))[0] == (0xFF000000 | expected),
                    "Playback used the wrong WB badge")
        for site, draw, low, high, _ in LIVE:
            args = [0] * 8
            args[4] = 1
            args[int(low[1:])] = 12 + index
            args[int(high[1:])] = 0
            cpu.reg_write(UC_ARM_REG_CPSR, cpu.reg_read(UC_ARM_REG_CPSR) & ~(1 << 30))
            widget = run(cpu, site, tuple(args), end=draw)
            require(struct.unpack("<I", cpu.mem_read(widget + 4, 4))[0] ==
                    (0xFF000000 | (Q_ICON + index * 2)), "Live view used the wrong WB badge")

    # A menu transition may pass a number identical to a priority mode to
    # the shared drawing code. With ordinary Auto it must take the stock route.
    cpu.mem_write(LIVE_STATE + 6, b"\x00")
    for site, _, low, high, gated in LIVE:
        cpu.reg_write(UC_ARM_REG_CPSR, cpu.reg_read(UC_ARM_REG_CPSR) & ~(1 << 30))
        args = [0] * 8
        args[4] = 1
        args[int(low[1:])] = 12
        args[int(high[1:])] = 0
        if gated:
            run(cpu, site, tuple(args), end=site + 4)
            require(cpu.reg_read(UC_ARM_REG_R4) == 0, "A standby menu drew a priority widget")
        else:
            fallback = {
                0x0345E014: 0x0345E40C, 0x034BC8EC: 0x034BB8B4,
                0x036DB0C0: 0x036DA898, 0x036DBCF8: 0x036DB4D0,
            }[site]
            run(cpu, site, tuple(args), end=fallback)


def verify_frame_mode(image: bytearray) -> None:
    cpu = emulator(image)
    for mode in range(14):
        cpu.mem_write(0x35014, bytes([mode]))
        run(cpu, AWB_DISPATCH, (0x35000, 0, 0, 0), end=AWB_DISPATCH + 4)
        mapped = 0 if mode in (12, 13) else mode
        require(cpu.reg_read(UC_ARM_REG_R2) == mapped, "The WB engine saw a different preset")
        run(cpu, DISPLAY_ISP, (0, mode, 0, 0), end=DISPLAY_ISP + 4)
        require(cpu.reg_read(UC_ARM_REG_R7) == mapped, "The preview engine saw a different preset")


def verify_shift_storage(image: bytearray) -> None:
    cpu = emulator(image)
    for bank in range(7):
        for domain in range(8):
            displacement = -0x1C0 if domain == 7 else domain * 0x100
            record = PROFILE_EXTENSION + bank * PROFILE_STRIDE + displacement
            before = bytes(cpu.mem_read(record - 4, 4))
            after = bytes(cpu.mem_read(record + 8, 4))
            values = ((1 + bank, 7 + bank, 2 + domain, 8 + domain))
            for i, value in enumerate(values):
                prop = SHIFT_FIRST + i
                require(run(cpu, RAW_GET, (prop, bank, 0, domain)) == 9, "Uninitialized WB shift is nonneutral")
                require(run(cpu, RAW_SET, (prop, value, bank, domain)) == 1, "WB shift failed to store")
            require(tuple(run(cpu, RAW_GET, (SHIFT_FIRST + i, bank, 0, domain)) for i in range(4)) == values,
                    "The priority settings overwrote another axis")
            require(cpu.mem_read(record - 4, 4) == before and cpu.mem_read(record + 8, 4) == after,
                    "The WB shift touched adjacent native settings")
    for mode in (12, 13):
        for axis, (site, _) in enumerate(SHIFT_READ):
            value = (mode - 12) * 2 + axis
            prop = SHIFT_FIRST + value
            run(cpu, RAW_SET, (prop, 2 + value, 0, 7))
            require(run(cpu, site - 16, (mode, 0, 0, 0)) == 7 - value, "The gain reader used the wrong shift")
            run(cpu, RAW_SET, (prop, 0x1AFFFFFF, 0, 7))
            require(run(cpu, site - 16, (mode, 0, 0, 0)) == 0, "Reset left a nonneutral WB shift")

    def skip_storage_hardware(emu: Uc, *_: object) -> None:
        emu.reg_write(UC_ARM_REG_R0, 0)
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    for address in (0x00FA2050, 0x00FA1FA0):
        cpu.hook_add(UC_HOOK_CODE, skip_storage_hardware, begin=address, end=address)
    for mode in (12, 13):
        for axis, ((getter, _), (setter, _, _)) in enumerate(zip(SHIFT_READ, SHIFT_WRITE, strict=True)):
            for value in (-9, -3, 0, 4, 9):
                run(cpu, setter, (value & 0xFFFFFFFF, mode, 0, 0))
                got = run(cpu, getter - 16, (mode, 0, 0, 0))
                require(got == value & 0xFFFFFFFF, "Priority trim editor did not round-trip")
            run(cpu, setter, (axis + mode - 11, mode, 0, 0))
    expected = [run(cpu, RAW_GET, (SHIFT_FIRST + i, 0, 0, 7)) for i in range(4)]
    for origin, destination, reset in ((7, 3, 0), (3, 2, 0), (7, 3, 1)):
        run(cpu, WB_COPY, (0, 0, 0, 0, destination, origin, reset), end=WB_COPY_END)
        actual = [run(cpu, RAW_GET, (SHIFT_FIRST + i, 0, 0, destination)) for i in range(4)]
        require(actual == ([9] * 4 if reset else expected), "Preset copy/reset lost the independent WB axes")


def verify_capture_transport(image: bytearray) -> None:
    cpu = emulator(image)
    queue, handle, report = 0x39000, 0x3A000, 0x3B000
    request, calculated, other_callback = 0x3D000, 0x40000, 0x43000
    context = 0x02BC87A8
    original = struct.pack("<3H", 1000, 1800, 2300)
    result: list[int] = []

    def native(emu: Uc, address: int, *_: object) -> None:
        if address == 0x118DBD8:  # native memset on entry to the shutter callback
            destination = emu.reg_read(UC_ARM_REG_R0)
            value = emu.reg_read(UC_ARM_REG_R1)
            size = emu.reg_read(UC_ARM_REG_R2)
            emu.mem_write(destination, bytes([value]) * size)
        elif address == CAPTURE + 0x14:
            # Retain the native prologue and epilogue. Supply the gains that
            # the sensor calls between them would have calculated.
            emu.mem_write(calculated + CHANNELS, original)
            emu.reg_write(UC_ARM_REG_R7, calculated)
            emu.reg_write(UC_ARM_REG_PC, CAPTURE_HOOK)
            return
        elif address == CAPTURE_HOOK + 4:
            emu.reg_write(UC_ARM_REG_PC, 0x01FEC920)
            return
        elif address == SEND_MESSAGE:
            kind = emu.reg_read(UC_ARM_REG_R0)
            source = emu.reg_read(UC_ARM_REG_R1)
            size = emu.reg_read(UC_ARM_REG_R2)
            require(kind == 0xD0 and size in (0x50, RESULT_SIZE), "Unexpected shutter message format")
            result.append(size)
            emu.mem_write(queue + 8, struct.pack("<I", size))
            emu.mem_write(queue + 0x10, bytes(emu.mem_read(source, size)))
        elif address == other_callback:
            result.append(other_callback)
        elif address == JOB_SLOT:
            emu.reg_write(UC_ARM_REG_R0, 0)
        elif address in (0x0110CD28, RAF_JOB):
            emu.reg_write(UC_ARM_REG_R0, 0)
        else:
            emu.reg_write(UC_ARM_REG_R0, 1)
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    for at in (0x118DBD8, 0x0110CD28, CAPTURE + 0x14, CAPTURE_HOOK + 4,
               SEND_MESSAGE, other_callback, JOB_SLOT, VALID_JOB, 0x011ABCE4, RAF_JOB):
        cpu.hook_add(UC_HOOK_CODE, native, begin=at, end=at)

    def fire(callback: int, wb: int, shooting_mode: int, expected: list[int], *,
             two_pass: bool = False, flash: int = 0) -> None:
        saved = (0x12121212, 0x34343434, 0x56565656, 0x78787878)
        cpu.reg_write(UC_ARM_REG_FP, saved[3])
        cpu.mem_write(request, bytes(0x108))
        cpu.mem_write(request + 9, bytes([wb]))
        cpu.mem_write(request + 0xE4, bytes([two_pass]))
        cpu.mem_write(0x02605368, bytes(0x108))
        cpu.mem_write(0x02605368 + 9, bytes([wb]))
        for frame in (request, 0x02605368):
            cpu.mem_write(frame + CAPTURE_FLASH_MODE, bytes([flash]))
            cpu.mem_write(frame + 0x30, struct.pack("<h", -330))
        cpu.mem_write(SHOOTING_MODE, bytes([shooting_mode]))
        cpu.mem_write(context + 0x18, struct.pack("<II", callback, request))
        result.clear()
        run(cpu, CALLBACK, (0, 0, 0, 0, *saved[:3]))
        require(tuple(cpu.reg_read(reg) for reg in (UC_ARM_REG_R4, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_FP))
                == saved, "The native shutter callback corrupted its caller's saved registers")
        require(result == expected, f"Shutter callback {callback:#x} in WB {wb} sent {result}, expected {expected}")

    def capture(pair: bytes, slot_report: int, *, two_pass: bool = False) -> bytes:
        cpu.mem_write(SHOT_RESULTS, struct.pack("<I", calculated) + pair)
        fire(SEND, 12, 0, [RESULT_SIZE], two_pass=two_pass)
        require(cpu.mem_read(queue + 0x60, 12) == pair, "The shutter callback recorded incorrect gain choices")
        cpu.mem_write(handle, struct.pack("<I", 1))
        run(cpu, RECEIVE, (0, 0, 0, 0, handle, queue), end=RECEIVE + 4)
        run(cpu, 0x011A0E3C, (slot_report, 1))
        return pair

    first = capture(struct.pack("<6H", 1000, 1880, 2250, 1000, 1780, 2310), report)
    second = capture(struct.pack("<6H", 1000, 2000, 2200, 1000, 1600, 2500), report + 32, two_pass=True)
    require(first != second, "Test exposures must use distinguishable gains")

    pool, snapshot_fp, raw_descriptor = 0x02610000, 0x3C000, 0x3B200
    cpu.mem_write(FRAME_POOL, struct.pack("<I", pool))
    cpu.mem_write(raw_descriptor, bytes(32))
    frame0, frame1 = pool, pool + 127 * FRAME_STRIDE
    require(run(cpu, 0x01E3EB6C, (127,)) == frame1, "The frame pool does not match the X-T30's allocator")

    def snapshot(frame: int, report_address: int) -> None:
        cpu.reg_write(UC_ARM_REG_FP, snapshot_fp)
        cpu.mem_write(snapshot_fp + 0x14, struct.pack("<I", report_address))
        run(cpu, FRAME_SNAPSHOT, (frame,), end=FRAME_SNAPSHOT + 4)

    def check_job(frame: int, expected: bytes | None) -> None:
        run(cpu, RAF_JOB_CALL, (frame, raw_descriptor, 0, FRAME_HEADER - 0xAD98), end=RAF_JOB_CALL + 4)
        marker = struct.unpack("<H", cpu.mem_read(FRAME_HEADER + 0xA, 2))[0]
        if expected is None:
            require(marker == 0, "Reused frame data was written into a different RAF")
        else:
            require(marker == GAIN_MARKER, "The RAF lost its native frame ticket")
            actual = bytes(cpu.mem_read(FRAME_HEADER + 0x23 + 12 * i, 1)[0] for i in range(12))
            require(actual == expected, "The RAF received another exposure's gain triplets")

    snapshot(frame0, report)
    snapshot(frame1, report + 32)
    cpu.mem_write(report, bytes(64))  # the capture reports can be reused before RAF writing
    check_job(frame1, second)
    check_job(frame0, first)
    check_job(frame0 + 4, None)
    snapshot(frame0, 0)
    check_job(frame0, None)
    fire(SEND, 1, 0, [0x50])
    run(cpu, RECEIVE, (0, 0, 0, 0, handle, queue), end=RECEIVE + 4)
    run(cpu, 0x011A0E3C, (report + 64, 1))
    snapshot(frame0, report + 64)
    check_job(frame0, None)  # the short packet left the old gain bytes in the queue
    fire(SEND, 12, 0x2C, [0x50])
    cpu.mem_write(SHOT_RESULTS, bytes(4))  # the native blend invalidates the flash-only state
    fire(SEND, 13, 0, [0x50], flash=1)
    fire(other_callback, 12, 0, [other_callback])
    fire(0, 12, 0, [])
    cpu.mem_write(queue + 8, struct.pack("<I", RESULT_SIZE))
    for _ in range(64):
        run(cpu, RECEIVE, (0, 0, 0, 0, handle, queue), end=RECEIVE + 4)
    check_job(frame1, None)


def verify_develop(image: bytearray, writer: int) -> None:
    cpu = emulator(image)
    cpu.mem_map(RAW_BUFFER, 0x8000)
    cpu.mem_map(NEXT_FILE_OFFSET & ~0xFFF, 0x1000)
    control, request, result, fp = 0x35000, 0x36000, 0x37000, 0x3B000
    cpu.reg_write(UC_ARM_REG_FP, fp)
    _, header = next(verification_headers())
    length = 0x5658
    gain_a = struct.pack("<3H", 1000, 1300, 1600)
    gain_w = struct.pack("<3H", 1000, 1400, 1475)
    gain_auto = struct.pack("<3H", 1000, 1350, 1550)
    cpu.mem_write(control, struct.pack("<II", RAW_BUFFER, length))

    def load(tiff: bytes) -> None:
        cpu.mem_write(NEXT_FILE_OFFSET, struct.pack("<I", 0x10000 + length + 0x800))
        run(cpu, READ_FILE, (length, 0x10000, 0, RAW_BUFFER), end=READ_FILE + 4)
        require(cpu.mem_read(fp - 0x18, 4) == struct.pack("<I", length + 0x800)
                and cpu.mem_read(RAW_LENGTH, 4) == struct.pack("<I", length), "RAW reader did not request the gain IFD")
        cpu.mem_write(RAW_BUFFER + length, tiff)

    def native(emu: Uc, *_: object) -> None:
        emu.mem_write(result + RESULT_GAINS, gain_auto)
        emu.mem_write(result + RESULT_WB, bytes(emu.mem_read(request + 9, 1)))
        emu.reg_write(UC_ARM_REG_R0, 1)
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, native, begin=DEVELOP, end=DEVELOP)
    load(header)
    cpu.mem_write(request, gain_a + gain_w)
    require(run(cpu, writer, (RAW_BUFFER + length, request)) == 1, "RAW test gain encoding failed")
    for ui, tag, expected in ((12, 13, gain_w), (13, 14, gain_a), (0, 0, gain_auto)):
        cpu.mem_write(request + 0xB, bytes([tag]))
        run(cpu, DECODE_MODE, (0, 0, 0, 0, request), end=DECODE_MODE + 4)
        require(cpu.reg_read(UC_ARM_REG_R2) == ui, "Reflect shooting conditions lost the original WB mode")
        cpu.mem_write(request + 9, bytes([ui]))
        cpu.mem_write(result + RESULT_WB, b"\x00")
        require(run(cpu, DEVELOP_CALL, (result, request, control), end=DEVELOP_CALL + 4) == 1,
                "RAW developer changed the native completion status")
        require(cpu.mem_read(result + RESULT_GAINS, 6) == expected
                and cpu.mem_read(result + RESULT_WB, 1) == bytes([ui]), "RAW developer used the wrong gain triplet")
    load(header)
    cpu.mem_write(request + 9, b"\x0c")
    cpu.mem_write(result + RESULT_WB, b"\x00")
    run(cpu, DEVELOP_CALL, (result, request, control), end=DEVELOP_CALL + 4)
    require(cpu.mem_read(result + RESULT_GAINS, 6) == gain_auto and cpu.mem_read(result + RESULT_WB, 1) == b"\0",
            "An older RAF picked up a gain triplet from another file")


def package(image: bytearray, stem: str = "xt30-awb-photo-movie-factory", *, output_parent: Path = WORK) -> None:
    stock = (REFERENCE_DIR / "xt30-stage01" / "ffboot.bin").read_bytes()
    standard = pack_pair(stock, image)
    standard_dir = output_parent / f"{stem}-standard"
    if not standard_dir.exists():
        write_pair(standard_dir, standard)
    digests = {name: hashlib.sha256(data).hexdigest() for name, data in standard.items()}
    files, _, _ = build(standard_dir, digests["ffboot.bin"], digests["ffinit.bin"])
    directory = output_parent / f"{stem}-fast"
    if not directory.exists():
        write_pair(directory, files)
    for name, data in files.items():
        digest = hashlib.sha256(data).hexdigest()
        read_pinned(directory / name, digest)
        print(f"{name} {len(data):,} bytes SHA-256 {digest}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trace", action="store_true", help="Record the calculated WB inputs in test RAFs")
    parser.add_argument("--baseline-dir", type=Path, default=BASELINE.parent, help="Directory of the checked FX Blue standard pair")
    parser.add_argument("--output-parent", type=Path, default=WORK, help="Existing directory for the two build variants")
    args = parser.parse_args()
    if not args.output_parent.is_dir():
        parser.error("--output-parent must be an existing directory")
    trace = args.trace
    baseline = read_pinned(args.baseline_dir / BASELINE.name, BASELINE_SHA)
    reference = read_pinned(REFERENCE_DIR / "xt3-r10-reference.bin", DONOR_SHA)
    image = bytearray(baseline)
    install(image, reference, include_movie=True)
    install_capture_metadata(image)
    install_menu_icons(image, reference, summary=True)
    keep_native_menu_order(image)
    install_menu_availability(image)
    install_wb_selection(image)
    install_frame_mode(image)
    image[GET:GET + 4] = baseline[GET:GET + 4]
    install_shift_storage(image)
    install_overlays(image, reference, Q_ICON)
    codec = install_codec(image)
    install_packer(image, codec[0], trace=trace)
    install_capture_transport(image)
    install_develop(image, codec[1])
    install_native_film_icons(image, OFFICIAL_DIR / "FWUP0037.DAT", Q_ICON)
    install_movie_menu(image)
    profiles = install_native_curves(image, OFFICIAL_DIR / "FWUP0024.DAT", trace=trace)
    verify_native_curves(emulator(image), profiles, trace=trace)
    verify_settings(image)
    verify_wb_selection(image, baseline)
    verify_menu_commit(image)
    verify_jpeg_tag(image, baseline, reference)
    verify_auto_gates(image)
    verify_menu_icons(image)
    verify_movie_menu(image, baseline)
    verify_native_menu_lookup(image, baseline)
    verify_menu_availability(image, baseline)
    verify_frame_mode(image)
    verify_shift_storage(image)
    verify_view_icons(image)
    verify_codec(image, *codec)
    verify_packer(image, trace=trace)
    verify_capture_transport(image)
    verify_develop(image, codec[0])
    verify_film_cross_references(image)
    verify_fx_ui(image)
    print("Settings, shifts, JPEG, RAF, RAW developer, view icons and original film/FX passed in ARM.")
    package(image, "xt30-awb-curve-trace" if trace else "xt30-awb-projected-illuminant",
            output_parent=args.output_parent)


if __name__ == "__main__":
    main()
