"""Connect the new film names to the X-T30 text lookups in the PC test image."""

import struct
from pathlib import Path

from xt30_film_color import assemble
from xt30_film_memory import ARENAS, branch_link, mov16, prepare_film_memory
from xt30_film_modes import replace


FIRST_ID = 0x105B
LAST_ID = 0x1062
LANGUAGE = 0x014D0000
TEXT_CODE = 0x014B2800
LANG_CALL = 0x0110E980
LOAD_LANGUAGE = 0x0110D394
TEXT_ACCESSORS = (
    (0x036E45D4, "mov r0, r3"),
    (0x036E4354, "ldrsb r0, [r3, #2]"),
    (0x036E4568, "ldrsh r0, [r3]"),
)
TEXT_LIMITS = (
    0x033EA1BC, 0x033EA214, 0x033EA50C, 0x033EAD08, 0x033EBD98, 0x033EC2E0,
    0x033EC538, 0x033ECA3C, 0x033ECDC8, 0x0340B3E4, 0x0340B704, 0x036DEC38,
    0x036DEEF0, 0x036DF92C, 0x036DF9A4, 0x036DFE00, 0x036E0A24, 0x036E43F4,
    0x036E4508, 0x036E491C, 0x036E4A4C,
)


def absolute_jump(target: int) -> bytes:
    return struct.pack("<II", 0xE51FF004, target)


def prepare_text_hooks(image: bytearray, table: int) -> None:
    code = bytearray()

    def place(assembly: str, continuation: int | None = None) -> int:
        address = TEXT_CODE + len(code)
        code.extend(assemble(assembly, address))
        if continuation is not None:
            code.extend(absolute_jump(continuation))
        return address

    def redirect(at: int, expected: tuple[int, int], target: int) -> None:
        for i, word in enumerate(struct.unpack("<2I", absolute_jump(target))):
            replace(image, at + 4 * i, expected[i], word)

    lang_wrap = place(f"""
        push {{r4, lr}}
        bl {LOAD_LANGUAGE:#x}
        cmp r0, #0
        addeq r2, r4, #12
        movweq ip, #{LANGUAGE & 0xffff:#x}
        movteq ip, #{LANGUAGE >> 16:#x}
        strheq r2, [ip]
        pop {{r4, pc}}
    """)
    replace(image, LANG_CALL, branch_link(LANG_CALL, LOAD_LANGUAGE), branch_link(LANG_CALL, lang_wrap))

    for at, result in TEXT_ACCESSORS:
        target = place(f"""
            movw ip, #{FIRST_ID:#x}
            sub ip, r0, ip
            cmp ip, #{LAST_ID - FIRST_ID}
            bhi fallback
            movw r3, #{LANGUAGE & 0xffff:#x}
            movt r3, #{LANGUAGE >> 16:#x}
            ldrh r3, [r3]
            subs r3, r3, #12
            movmi r3, #12
            cmp r3, #{34 * 12}
            movhi r3, #12
            movw r2, #{table & 0xffff:#x}
            movt r2, #{table >> 16:#x}
            ldr r3, [r2, r3]
            add r3, r3, ip, lsl #3
            {result}
            bx lr
        fallback:
            str fp, [sp, #-4]!
            add fp, sp, #0
        """, at + 8)
        redirect(at, (0xE52DB004, 0xE28DB000), target)

    for at, valid, expected, original in (
        (0x036E4604, 0x036E4620, (0xE2402001, mov16(3, 0x1059)), "sub r2, r0, #1; movw r3, #0x1059"),
        (0x036E46FC, 0x036E4714, (mov16(12, 0x1059), 0xE150000C), "movw ip, #0x1059; cmp r0, ip"),
    ):
        target = place(f"""
            movw ip, #{FIRST_ID:#x}
            cmp r0, ip
            blo fallback
            movw ip, #{LAST_ID:#x}
            cmp r0, ip
            bhi fallback
            movw ip, #{valid & 0xffff:#x}
            movt ip, #{valid >> 16:#x}
            bx ip
        fallback:
            {original}
        """, at + 8)
        redirect(at, expected, target)

    for at in TEXT_LIMITS:
        original = struct.unpack_from("<I", image, at)[0]
        condition = original & 0xF0000000
        reg = (original >> 12) & 0xF
        replace(image, at, (mov16(reg, 0x1059) & 0x0FFFFFFF) | condition,
                (mov16(reg, 0x1068) & 0x0FFFFFFF) | condition)

    end = TEXT_CODE + len(code)
    if end > ARENAS[0][1] or any(image[TEXT_CODE:end]):
        raise ValueError("The film text hook region is occupied")
    image[TEXT_CODE:end] = code


if __name__ == "__main__":
    image, _ = prepare_film_memory(Path("work/xt30-stage01/ffboot.bin").read_bytes())
    prepare_text_hooks(image, 0x014C6220)
    print("Text hooks and all text ID limits verified against stock bytes in memory.")
