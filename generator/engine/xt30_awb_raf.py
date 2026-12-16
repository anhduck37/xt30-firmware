"""Encode and read the two WB gain triplets in the X-T30 RAF TIFF block."""

import os
import struct

from build_xt30_awb_priority import BASELINE, BASELINE_SHA, literal
from build_xt30_fast_boot import WORK, read_pinned, require
from xt30_film_color import assemble
from xt30_film_memory import branch_link
from xt30_film_modes import replace
from xt30_film_text_hooks import absolute_jump
from xt30_awb_native_curve import TRACE_MAGIC, TRACE_OFFSET, TRACE_STATE, TRACE_WRITER
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_SP,
)


CODE = 0x014B20C0
LIMIT = 0x014B2400
HEADER_LENGTH = 0x800
TIFF_PACKER = 0x03949278
TIFF_CALLS = (0x03948014, 0x03948108, 0x03948134)
PACK_HOOK = 0x03B31FC0
PACK_CODE = 0x014B2320
FRAME_HEADER = 0x0272886C + 0xAD98
GAIN_MARKER = 0xA635
SAMPLES = {
    "xt30-stock-compressed.RAF": "929d4ab996145d06787a684154585d00b01c68240e3aead0a3193232259c1849",
    "xt30-stock-uncompressed.RAF": "f0353544bc62a6816385de0850e1d37e2f3383892a7eb3928c73e4517fe47ff5",
}


def verification_headers():
    if os.environ.get("XT30_SYNTHETIC_RAF") == "1":
        for compression in (0, 1):
            header = bytearray(HEADER_LENGTH)
            struct.pack_into("<2sHI", header, 0, b"II", 42, 8)
            struct.pack_into("<H", header, 8, 1)
            struct.pack_into("<HHII", header, 0xA, 0xF000, 13, 1, 0x1A)
            struct.pack_into("<H", header, 0x1A, 18)
            for i in range(18):
                value = 0x800 if i == 6 else compression if i == 8 else i + 1
                struct.pack_into("<HHII", header, 0x1C + 12 * i, 0xF001 + i, 4, 1, value)
            yield f"Synthetic RAF header {compression + 1}", bytes(header)
        return

    for name, digest in SAMPLES.items():
        original = read_pinned(WORK / name, digest)
        offset = struct.unpack_from(">I", original, 0x64)[0]
        yield name, original[offset:offset + HEADER_LENGTH]


def install_codec(image: bytearray) -> tuple[int, int]:
    # The TIFF directory is 2-byte aligned. Avoid word accesses to entries
    # that are not 4-byte aligned after the directory is moved to 0x400.
    writer = assemble("""
        push {r4-r8, lr}
        mov r4, r0
        mov r5, r1
        ldr r2, [r4]
        movw r3, #0x4949
        movt r3, #0x2a
        cmp r2, r3
        ldreq r2, [r4, #4]
        cmpeq r2, #8
        ldreq r2, [r4, #8]
        movw r3, #1
        movt r3, #0xf000
        cmpeq r2, r3
        ldrheq r2, [r4, #0x12]
        cmpeq r2, #0x1a
        ldrheq r2, [r4, #0x14]
        cmpeq r2, #0
        ldrheq r2, [r4, #0x1a]
        cmpeq r2, #18
        ldreq r2, [r4, #0x6c]
        cmpeq r2, #0x800
        bne rejected

        mov r6, r5
        add r7, r5, #12
    check_gains:
        ldrh r2, [r6], #2
        cmp r2, #0
        beq rejected
        cmp r6, r7
        blo check_gains
        add r6, r4, #0x400
        add r7, r6, #0x110
    check_space:
        ldr r2, [r6], #4
        cmp r2, #0
        bne rejected
        cmp r6, r7
        blo check_space

        add r6, r4, #0x400
        mov r2, #20
        strh r2, [r6], #2
        add r7, r4, #0x1c
        mov r8, #0x6c
    copy_directory:
        ldrh r2, [r7], #2
        strh r2, [r6], #2
        subs r8, r8, #1
        bne copy_directory
        movw r2, #0xf013
        movw r3, #0x4f8
        bl write_tag
        movw r2, #0xf014
        movw r3, #0x504
        bl write_tag
        mov r2, #0x400
        strh r2, [r4, #0x12]
        mov r0, #1
        pop {r4-r8, pc}
    rejected:
        mov r0, #0
        pop {r4-r8, pc}
    write_tag:
        strh r2, [r6], #2
        mov r2, #4
        strh r2, [r6], #2
        mov r2, #3
        strh r2, [r6], #4
        strh r3, [r6], #4
        add r3, r4, r3
    write_gain:
        ldrh r0, [r5], #2
        str r0, [r3], #4
        subs r2, r2, #1
        bne write_gain
        bx lr
    """, CODE)

    reader_at = CODE + len(writer)
    reader = assemble("""
        push {r4-r9, lr}
        mov r4, r0
        mov r5, r1
        ldr r2, [r4]
        movw r3, #0x4949
        movt r3, #0x2a
        cmp r2, r3
        ldreq r2, [r4, #4]
        cmpeq r2, #8
        ldreq r2, [r4, #8]
        movw r3, #1
        movt r3, #0xf000
        cmpeq r2, r3
        bne rejected
        ldrh r2, [r4, #0x14]
        cmp r2, #0
        bne rejected
        ldrh r2, [r4, #0x12]
        tst r2, #1
        bne rejected
        cmp r2, #0x1a
        blo rejected
        cmp r2, #0x700
        bhi rejected
        add r6, r4, r2
        ldrh r7, [r6], #2
        cmp r7, #20
        bhi rejected
        mov r8, #0
        mov r9, #0
    entry:
        cmp r7, #0
        beq read_values
        ldrh r2, [r6]
        movw r3, #0xf013
        sub r2, r2, r3
        cmp r2, #1
        bhi next
        ldrh r0, [r6, #2]
        cmp r0, #4
        ldrheq r0, [r6, #4]
        cmpeq r0, #3
        ldrheq r0, [r6, #6]
        cmpeq r0, #0
        ldrheq r0, [r6, #10]
        cmpeq r0, #0
        bne rejected
        ldrh r0, [r6, #8]
        tst r0, #3
        bne rejected
        movw r3, #0x7f4
        cmp r0, r3
        bhi rejected
        add r0, r4, r0
        cmp r2, #0
        moveq r8, r0
        movne r9, r0
    next:
        add r6, r6, #12
        sub r7, r7, #1
        b entry
    read_values:
        cmp r8, #0
        cmpne r9, #0
        beq rejected
        mov r6, r8
        add r7, r8, #12
        bl read_triplet
        mov r6, r9
        add r7, r9, #12
        bl read_triplet
        mov r0, #1
        pop {r4-r9, pc}
    read_triplet:
        ldr r0, [r6], #4
        cmp r0, #0
        beq rejected
        cmp r0, #0x10000
        bhs rejected
        strh r0, [r5], #2
        cmp r6, r7
        blo read_triplet
        bx lr
    rejected:
        mov r0, #0
        pop {r4-r9, pc}
    """, reader_at)
    data = writer + reader
    require(CODE + len(data) <= LIMIT and not any(image[CODE:CODE + len(data)]), "RAF codec overlaps another patch")
    image[CODE:CODE + len(data)] = data
    return CODE, reader_at


def install_packer(image: bytearray, writer: int, *, trace: bool = False) -> None:
    """Insert the gain tags while the frame's native TIFF header is assembled."""
    write_trace = f"""
        cmp r0, #1
        moveq r0, r5
        moveq r1, sp
        bleq {TRACE_WRITER:#x}
    """ if trace else ""
    code = assemble(f"""
        push {{r4-r6, lr}}
        mov r4, r0
        mov r5, r1
        {literal("ip", TIFF_PACKER)}
        blx ip
        mov r6, r0
        {literal("ip", FRAME_HEADER)}
        cmp r4, ip
        ldrheq r2, [r4, #0xa]
        movw ip, #{GAIN_MARKER:#x}
        cmpeq r2, ip
        bne done
        sub sp, sp, #16
        add ip, r4, #0x23
        mov r2, sp
        add r3, sp, #12
    unpack:
        ldrb r0, [ip], #12
        strb r0, [r2], #1
        cmp r2, r3
        blo unpack
        mov r0, r5
        mov r1, sp
        {literal("ip", writer)}
        blx ip
        {write_trace}
        add sp, sp, #16
    done:
        mov r0, r6
        pop {{r4-r6, pc}}
    """, PACK_CODE)
    trampoline = absolute_jump(PACK_CODE)
    require(PACK_CODE + len(code) <= LIMIT and not any(image[PACK_CODE:PACK_CODE + len(code)])
            and not any(image[PACK_HOOK:PACK_HOOK + len(trampoline)]),
            "The RAF metadata packer overlaps another GUI hook")
    image[PACK_CODE:PACK_CODE + len(code)] = code
    image[PACK_HOOK:PACK_HOOK + len(trampoline)] = trampoline
    for site in TIFF_CALLS:
        replace(image, site, branch_link(site, TIFF_PACKER), branch_link(site, PACK_HOOK))


def verify_codec(image: bytearray, writer: int, reader: int) -> None:
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    cpu.mem_map(CODE & ~0xFFF, 0x1000)
    cpu.mem_write(CODE, bytes(image[CODE:LIMIT]))
    cpu.mem_map(0x40000, 0x4000)
    header, samples, output = 0x40000, 0x40800, 0x40810

    def run(address: int, gains: int) -> int:
        for reg, value in ((UC_ARM_REG_SP, 0x43800), (UC_ARM_REG_LR, 0x43000),
                           (UC_ARM_REG_R0, header), (UC_ARM_REG_R1, gains)):
            cpu.reg_write(reg, value)
        cpu.emu_start(address, 0x43000, count=5000)
        require(cpu.reg_read(UC_ARM_REG_PC) == 0x43000 and cpu.reg_read(UC_ARM_REG_SP) == 0x43800,
                "The RAF gain codec did not return")
        return cpu.reg_read(UC_ARM_REG_R0)

    wb = struct.pack("<6H", 1000, 1300, 1600, 1000, 1400, 1475)
    for name, raw in verification_headers():
        cpu.mem_write(header, raw)
        require(run(reader, output) == 0, "An original RAF should not carry WA/AA gains")
        cpu.mem_write(samples, wb)
        require(run(writer, samples) == 1, "The stock RAF directory did not admit the extension")
        new = bytes(cpu.mem_read(header, HEADER_LENGTH))
        require(raw[:0x12] == new[:0x12] and raw[0x16:0x400] == new[0x16:0x400]
                and raw[0x510:] == new[0x510:] and new[0x402:0x4DA] == raw[0x1C:0xF4],
                "The RAF extension changed native tags or pixel offsets")
        require(struct.unpack_from("<HHIIHHII", new, 0x4DA) ==
                (0xF013, 4, 3, 0x4F8, 0xF014, 4, 3, 0x504), "Bad priority gain tag layout")
        require(run(reader, output) == 1 and cpu.mem_read(output, 12) == wb, "WB triplets did not round-trip")
        require(run(writer, samples) == 0 and cpu.mem_read(header, HEADER_LENGTH) == new,
                "Writer modified an already extended directory")
        cpu.mem_write(header, raw)
        cpu.mem_write(header + 0x404, b"\xA5")
        require(run(writer, samples) == 0 and cpu.mem_read(header + 0x404, 1) == b"\xA5",
                "The writer overwrote a populated RAF area")
        print(f"{name}: original and extended headers passed ARM round-trip")


def verify_packer(image: bytearray, *, trace: bool = False) -> None:
    cpu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    cpu.mem_map(0, len(image))
    cpu.mem_write(0, bytes(image))
    _, tiff = next(verification_headers())
    destination = 0x40000
    gains = struct.pack("<6H", 1000, 1300, 1600, 1000, 1400, 1475)

    def pack_tiff(emu: Uc, *_: object) -> None:
        emu.mem_write(emu.reg_read(UC_ARM_REG_R1), tiff)
        emu.reg_write(UC_ARM_REG_R0, 0x800)
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    cpu.hook_add(UC_HOOK_CODE, pack_tiff, begin=TIFF_PACKER, end=TIFF_PACKER)
    for index, byte in enumerate(gains):
        cpu.mem_write(FRAME_HEADER + 0x23 + 12 * index, bytes([byte]))
    trace_data = struct.pack("<I14H", TRACE_MAGIC, *range(14))
    if trace:
        cpu.mem_write(TRACE_STATE, trace_data + gains)
    for site in TIFF_CALLS:
        for source, magic in ((FRAME_HEADER, 0), (0x30000, GAIN_MARKER), (FRAME_HEADER, GAIN_MARKER)):
            cpu.mem_write(source + 0xA, struct.pack("<H", magic))
            for reg, value in ((UC_ARM_REG_SP, 0x43800), (UC_ARM_REG_R0, source), (UC_ARM_REG_R1, destination)):
                cpu.reg_write(reg, value)
            cpu.emu_start(site, site + 4, count=5000)
            require(cpu.reg_read(UC_ARM_REG_PC) == site + 4 and cpu.reg_read(UC_ARM_REG_SP) == 0x43800
                    and cpu.reg_read(UC_ARM_REG_R0) == 0x800, "RAF packer altered the native call result")
            expected = 0x400 if source == FRAME_HEADER and magic == GAIN_MARKER else 0x1A
            require(cpu.mem_read(destination + 0x12, 2) == struct.pack("<H", expected),
                    "The RAF packer chose the wrong directory")
            if expected == 0x400:
                require(struct.unpack("<6I", cpu.mem_read(destination + 0x4F8, 24)) ==
                        struct.unpack("<6H", gains), "The native packer used incorrect frame gains")
            expected_trace = trace_data if trace and expected == 0x400 else bytes(32)
            require(cpu.mem_read(destination + TRACE_OFFSET, 32) == expected_trace, "The RAF trace was copied incorrectly")


if __name__ == "__main__":
    image = bytearray(read_pinned(BASELINE, BASELINE_SHA))
    codec = install_codec(image)
    install_packer(image, codec[0])
    verify_codec(image, *codec)
    verify_packer(image)
