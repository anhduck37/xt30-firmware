"""Integrate the two RAF gains with the X-T30's in-camera RAW developer."""

import struct

from build_xt30_awb_priority import CHOICE, DESCRIPTORS, literal
from build_xt30_fast_boot import require
from xt30_film_color import assemble
from xt30_film_memory import branch_link
from xt30_film_modes import END, replace
from xt30_film_text_hooks import absolute_jump


RAW_MENU = 0x013313EC
RAW_VALUES = 0x014BBDE0
READ_FILE = 0x03A73CC0
DECODE_MODE = 0x03A74504
GUI_CODE = 0x03B31FF0
RAW_BUFFER = 0x4FB8D000
NEXT_FILE_OFFSET = 0x0B8D5250
RAW_LENGTH = 0x014D1114
DEVELOP_CALL = 0x01E5EAF8
DEVELOP = 0x01E799C0
DEVELOP_CODE = 0x014B29C0
READ_CODE = 0x014B2AE0
RESULT_WB = 0x37F
RESULT_GAINS = 0x3ACC


def install_develop(image: bytearray, reader: int) -> None:
    def write(start: int, data: bytes, end: int) -> None:
        require(start + len(data) <= end and not any(image[start:start + len(data)]),
                f"RAW developer overlaps memory at {start:#x}")
        image[start:start + len(data)] = data

    old_values, old_rows = CHOICE.unpack_from(image, RAW_MENU + 20)
    require([key for key, _ in CHOICE.iter_unpack(image[old_values:old_rows])] == [*range(12), END],
            "Unexpected RAW white-balance submenu")
    require(image[old_rows:old_rows + 13 * 48] == image[0x01379234:0x01379234 + 13 * 48],
            "The RAW menu uses a different WB row layout")
    main = struct.unpack_from("<I", image, DESCRIPTORS[0] + 24)[0]
    choices = image[old_values:old_rows - 8] + CHOICE.pack(12, 0) + CHOICE.pack(13, 0)
    choices += image[old_rows - 8:old_rows]
    write(RAW_VALUES, choices, 0x014BC000)
    replace(image, RAW_MENU + 20, old_values, RAW_VALUES)
    replace(image, RAW_MENU + 24, old_rows, main)

    # The original RAW developer reads the camera's preview block first.
    # Read the following 0x800 bytes only when it is the matching TIFF block.
    # The saved length is local to the current file and cleared at each probe.
    loader = assemble(f"""
        cmp r2, #0
        bne done
        {literal("ip", RAW_LENGTH)}
        push {{r1-r3, lr}}
        mov r2, #0
        str r2, [ip]
        {literal("r2", RAW_BUFFER)}
        cmp r3, r2
        bne resume
        cmp r0, #0x1000
        blo resume
        cmp r0, #0x7800
        bhi resume
        tst r0, #3
        bne resume
        adds r3, r0, r1
        bcs resume
        adds r3, r3, #0x800
        bcs resume
        {literal("r1", NEXT_FILE_OFFSET)}
        ldr r1, [r1]
        cmp r3, r1
        bne resume
        str r0, [ip]
        mov r1, #0
        str r1, [r2, r0]
        add r0, r0, #0x800
    resume:
        pop {{r1-r3, lr}}
    done:
        str r0, [fp, #-0x18]
        {literal("ip", READ_FILE + 4)}
        bx ip
    """, READ_CODE)
    decode_at = READ_CODE + len(loader)
    # The playback parser uses 13/14 for MakerNote values 1/2. The developer
    # uses 12/13 so reflecting shooting conditions can identify the same mode.
    decode = assemble(f"""
        ldrsb r2, [r4, #0xb]
        sub ip, r2, #13
        cmp ip, #1
        addls r2, ip, #12
        movhi r2, #0
        {literal("ip", DECODE_MODE + 4)}
        bx ip
    """, decode_at)
    write(READ_CODE, loader + decode, 0x014B2C00)
    write(GUI_CODE, absolute_jump(READ_CODE) + absolute_jump(decode_at), 0x03B32000)
    require(not any(image[RAW_LENGTH:RAW_LENGTH + 4]), "RAW read state overlaps another feature")
    replace(image, READ_FILE, 0xE50B0018, branch_link(READ_FILE, GUI_CODE) & ~0x01000000)
    replace(image, DECODE_MODE, 0xE3A02000, branch_link(DECODE_MODE, GUI_CODE + 8) & ~0x01000000)

    develop = assemble(f"""
        push {{r4-r8, lr}}
        mov r4, r0
        mov r5, r2
        ldrb r8, [r4, #{RESULT_WB:#x}]
        ldrb r6, [r1, #9]
        bl {DEVELOP:#x}
        mov r7, r0
        sub ip, r6, #12
        cmp ip, #1
        bhi done
        cmp r5, #0
        beq fallback
        ldr r0, [r5]
        {literal("ip", RAW_BUFFER)}
        cmp r0, ip
        bne fallback
        {literal("ip", RAW_LENGTH)}
        ldr r1, [ip]
        cmp r1, #0
        beq fallback
        ldr r2, [r5, #4]
        cmp r2, r1
        addne r3, r1, #0x800
        cmpne r2, r3
        bne fallback
        add r0, r0, r1
        sub sp, sp, #16
        mov r1, sp
        bl {reader:#x}
        cmp r0, #1
        bne no_gains
        mov r0, sp
        cmp r6, #12
        addeq r0, r0, #6
        movw ip, #{RESULT_GAINS:#x}
        add r1, r4, ip
        ldrh r2, [r0]
        strh r2, [r1]
        ldrh r2, [r0, #2]
        strh r2, [r1, #2]
        ldrh r2, [r0, #4]
        strh r2, [r1, #4]
        strb r6, [r4, #{RESULT_WB:#x}]
        add sp, sp, #16
        b done
    no_gains:
        add sp, sp, #16
    fallback:
        cmp r8, r6
        movne r0, #0
        strbne r0, [r4, #{RESULT_WB:#x}]
    done:
        mov r0, r7
        pop {{r4-r8, pc}}
    """, DEVELOP_CODE)
    write(DEVELOP_CODE, develop, READ_CODE)
    replace(image, DEVELOP_CALL, branch_link(DEVELOP_CALL, DEVELOP), branch_link(DEVELOP_CALL, DEVELOP_CODE))
