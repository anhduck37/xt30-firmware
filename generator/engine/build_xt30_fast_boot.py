"""Build a checked SD-only fast loader for the film-only X-T30 2.01 image."""

import argparse
import hashlib
import struct
import sys
import zlib
from pathlib import Path


WORK = Path(__file__).resolve().parent
sys.path.insert(0, str(WORK / "xt3-cfw" / "tools"))
sys.path.insert(0, str(WORK / "xt30-analysis"))
sys.path.insert(0, str(WORK.parent / "outputs"))

from capstone import Cs, CS_ARCH_ARM, CS_MODE_ARM
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_PC, UC_ARM_REG_R5, UC_ARM_REG_R6, UC_ARM_REG_R9, UC_ARM_REG_R10, UC_ARM_REG_SP
from xt3_build import apply, load_recipe, segments
from xt30_build_inputs import REFERENCE_DIR
from xt30_film_color import assemble
from xt30_stage01 import HEADER, HEADER_OFFSET, IMAGE_LIMIT, INPUTS, write_pair


FILM_PAIR = WORK / "xt30-film-audit-standard"
FILM_BOOT_SHA = "587345447935c183f5359f2c049f5b006439d1b96872d302d48a35f7144234e9"
FILM_INIT_SHA = "a5290790731b8cab7b08748689ce90df6189579d09124557f44a156c805e962f"
X3_INIT_SHA = "c51adc5290e776a38112e2549ff6c6928883d8557a223f210bcf48e75d4a0808"
X3_FAST_SHA = "46830992226a14ba8fa16a220f3f16007df7e2673e66f1f5c552b501f5e92d5d"
TABLE = 0x3E10
CAVE_END = 0x4000
ZERO_ENTRY = 0x3BAC
ZERO_RESUME = 0x3BBC
CHECKSUM_ENTRY = 0x3DD8
ZERO_LOOP = 0x3F00
CHECKSUM_LOOP = 0x3F60
PROGRAM = 0xFFF10000
WORKSPACE = 0x03DB0000
WORD = struct.Struct("<I")
SEGMENT = struct.Struct("<II")
ENTRY_PATCHES = {0x4270: ("bl", 0x3B68), 0x42C8: ("bl", 0x3DB4), 0x42EC: ("bl", 0x3028), 0x4330: ("b", 0x3000)}


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def read_pinned(path: Path, sha: str) -> bytes:
    data = path.read_bytes()
    require(hashlib.sha256(data).hexdigest() == sha, f"Unexpected SHA-256 for {path.name}")
    return data


def checksum(data: bytes) -> int:
    total = 0
    for (word,) in WORD.iter_unpack(data):
        total = (word + ((total << 1) | (total >> 31))) & 0xFFFFFFFF
    return total


def install_memory_loops(loader: bytearray) -> None:
    # The segment table describes 4 KiB-aligned gaps and extents.
    zero = assemble(f"""
        mov r0, #0
        cmp sl, sb
        bhs {ZERO_RESUME:#x}
        push {{r1-r7, lr}}
        mov r1, r0
        mov r2, r0
        mov r3, r0
        mov r4, r0
        mov r5, r0
        mov r6, r0
        mov r7, r0
    fill:
        stmia sl!, {{r0-r7}}
        stmia sl!, {{r0-r7}}
        cmp sl, sb
        blo fill
        pop {{r1-r7, lr}}
        b {ZERO_RESUME:#x}
    """, ZERO_LOOP)
    words = "\n".join(f"add r3, {reg}, r3, ror #31" for reg in ("r4", "r5", "r6", "r7", "r8", "r9", "r10", "ip"))
    check = assemble(f"""
        push {{r4-r10, lr}}
        sub r2, pc, #{CHECKSUM_LOOP + 12 - TABLE:#x}
        mov r3, #0
    segment:
        ldr r0, [r2], #4
        ldr r1, [r2], #4
        cmp r1, #0
        beq finished
        add r1, r0, r1
    words:
        ldmia r0!, {{r4-r10, ip}}
        {words}
        cmp r0, r1
        blo words
        b segment
    finished:
        mov r0, r3
        pop {{r4-r10, pc}}
    """, CHECKSUM_LOOP)
    require(ZERO_LOOP + len(zero) <= CHECKSUM_LOOP and CHECKSUM_LOOP + len(check) <= CAVE_END,
            "Fast memory loops exceed the loader space")
    require(not any(loader[ZERO_LOOP:CAVE_END]), "Fast memory loops overlap the extent table")
    for entry, target, expected in ((ZERO_ENTRY, ZERO_LOOP, 0xE3A00000),
                                    (CHECKSUM_ENTRY, CHECKSUM_LOOP, 0xE28F2030)):
        require(WORD.unpack_from(loader, entry)[0] == expected, f"Unexpected loop entry at {entry:#x}")
        loader[entry:entry + 4] = assemble(f"b {target:#x}", entry)
    loader[ZERO_LOOP:ZERO_LOOP + len(zero)] = zero
    loader[CHECKSUM_LOOP:CHECKSUM_LOOP + len(check)] = check


def verify_rebuild(small: bytes, loader: bytes, padded: bytes) -> list[tuple[int, int]]:
    length, expected, allocation = HEADER.unpack_from(loader, HEADER_OFFSET)
    require((length, allocation) == (len(small), WORKSPACE), "Fast header length or workspace mismatch")
    restored = bytearray(len(padded))
    cursor = end = 0
    ranges = []
    for table_at in range(TABLE, ZERO_LOOP, SEGMENT.size):
        address, amount = SEGMENT.unpack_from(loader, table_at)
        if amount == 0:
            require(address == len(padded), "Wrong fast segment terminator")
            break
        require(address % 4096 == 0 and amount % 4096 == 0 and address >= end, "Fast segments overlap or are unaligned")
        end = address + amount
        require(end <= len(padded) and cursor + amount <= len(small), "Fast segment is out of bounds")
        restored[address:end] = small[cursor:cursor + amount]
        ranges.append((address, end))
        cursor += amount
    else:
        raise ValueError("Fast loader has no segment terminator")
    require(cursor == len(small) and restored == padded, "Compact image does not restore the exact film-only image")
    require(expected == checksum(small), "Fast image checksum mismatch")
    return ranges


def verify_arm(loader: bytes, padded: bytes, ranges: list[tuple[int, int]]) -> None:
    arm = Cs(CS_ARCH_ARM, CS_MODE_ARM)
    entries = ENTRY_PATCHES | {ZERO_ENTRY: ("b", ZERO_LOOP), CHECKSUM_ENTRY: ("b", CHECKSUM_LOOP)}
    for at, (mnemonic, target) in entries.items():
        insn = next(arm.disasm(loader[at:at + 4], at))
        require((insn.mnemonic, insn.op_str) == (mnemonic, f"#{target:#x}"), f"Wrong fast loader branch at {at:#x}")
    for at, expected in ((0x3020, ("mov", "r0, r0")), (0x3CDC, ("bl", "#0x3dd8"))):
        insn = next(arm.disasm(loader[at:at + 4], at))
        # ARM disassemblers may use the nop alias for MOV r0, r0.
        require((insn.mnemonic, insn.op_str) == expected or (at == 0x3020 and insn.mnemonic == "nop"),
                f"Wrong fast loader instruction at {at:#x}")

    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    emu.mem_map(0, len(padded))
    emu.mem_write(0, padded)
    emu.mem_map(PROGRAM, (len(loader) + 0xFFF) & ~0xFFF)
    emu.mem_write(PROGRAM, loader)
    emu.mem_map(WORKSPACE + 0x8000, 0x1000)

    stack = WORKSPACE + 0x8F00
    gap = 0x2000
    for size in (0, 0x1000, 0x2000):
        emu.mem_write(gap - 1, b"\xA5" * (size + 2))
        emu.reg_write(UC_ARM_REG_R9, gap + size)
        emu.reg_write(UC_ARM_REG_R10, gap)
        emu.reg_write(UC_ARM_REG_SP, stack)
        emu.emu_start(PROGRAM + ZERO_ENTRY, PROGRAM + ZERO_RESUME, count=5000)
        require(emu.reg_read(UC_ARM_REG_PC) == PROGRAM + ZERO_RESUME
                and emu.reg_read(UC_ARM_REG_R10) == gap + size
                and emu.reg_read(UC_ARM_REG_SP) == stack
                and bytes(emu.mem_read(gap - 1, size + 2)) == b"\xA5" + bytes(size) + b"\xA5",
                "ARM loader cleared bytes outside the aligned gap")
        emu.mem_write(gap - 1, padded[gap - 1:gap + size + 1])

    def run(start: int, expected_pc: int) -> None:
        emu.reg_write(UC_ARM_REG_R5, PROGRAM + HEADER_OFFSET - 4)
        emu.reg_write(UC_ARM_REG_R6, WORKSPACE + 0x8100)
        emu.reg_write(UC_ARM_REG_SP, stack)
        emu.emu_start(PROGRAM + start, PROGRAM + expected_pc, count=40_000_000)
        require(emu.reg_read(UC_ARM_REG_PC) == PROGRAM + expected_pc and emu.reg_read(UC_ARM_REG_SP) == stack,
                "ARM loader took the wrong checksum path or did not restore the stack")

    # Verify the exact ARM comparison and its error branch, including a byte
    # the donor's original one-word-per-64-byte checksum would have skipped.
    for start, success, failure in ((0x42C8, 0x42E4, 0x4000), (0x3CDC, 0x3CF4, 0x3D14)):
        # Fast SD verifies early so the outer loader can reuse that result. The
        # ROM-read fallback verifies in the outer loader instead.
        emu.mem_write(WORKSPACE + 0x8018, WORD.pack(int(start == 0x3CDC)))
        run(start, success)
        for address in (ranges[1][0] + 7, ranges[-1][1] - 1):
            original = padded[address]
            emu.mem_write(address, bytes([original ^ 1]))
            run(start, failure)
            emu.mem_write(address, bytes([original]))


def build(film_pair: Path = FILM_PAIR, film_boot_sha: str = FILM_BOOT_SHA,
          film_init_sha: str = FILM_INIT_SHA) -> tuple[dict[str, bytes], int, int]:
    stock = read_pinned(REFERENCE_DIR / "xt30-stage01" / "ffinit.bin", INPUTS["ffinit.bin"][1])
    film = read_pinned(film_pair / "ffboot.bin", film_boot_sha)
    film_init = read_pinned(film_pair / "ffinit.bin", film_init_sha)
    length, crc, allocation = HEADER.unpack_from(film_init, HEADER_OFFSET)
    require((length, crc) == (len(film), zlib.crc32(film)) and len(film) <= min(allocation, IMAGE_LIMIT),
            "The standard film SD pair is inconsistent")

    x3 = read_pinned(REFERENCE_DIR / "film-xt3-reference" / "ffinit.bin", X3_INIT_SHA)
    recipe = WORK / "xt3-cfw" / "firmware" / "recipes" / "fast-loader.json.xz"
    template = apply(load_recipe(recipe), x3)
    require(hashlib.sha256(template).hexdigest() == X3_FAST_SHA, "X-T3 fast template failed verification")
    require(not any(stock[0x3000:CAVE_END]) and stock[0x4000:0x4348] == x3[0x4000:0x4348],
            "X-T30 stock loader differs from the required framework")

    padded = film.ljust(IMAGE_LIMIT, b"\0")
    spans = segments(padded)
    require(spans[0] == (0, 0x1000) and spans[1][0] == 0x1000, "Unexpected first fast segments")
    small = b"".join(padded[start:end] for start, end in spans)
    table = b"".join(SEGMENT.pack(start, end - start) for start, end in spans)
    table += SEGMENT.pack(len(padded), 0)
    require(len(table) <= ZERO_LOOP - TABLE, "Fast segment table exceeds the loader space")

    loader = bytearray(stock)
    loader[0x3000:TABLE] = template[0x3000:TABLE]
    for at in ENTRY_PATCHES:
        loader[at:at + 4] = template[at:at + 4]
    # Omit the X-T3 internal-flash-stub setup.
    require(WORD.unpack_from(loader, 0x3020)[0] == 0xEB000138, "Unexpected donor instruction at 0x3020")
    WORD.pack_into(loader, 0x3020, 0xE1A00000)
    loader[TABLE:CAVE_END] = table.ljust(CAVE_END - TABLE, b"\0")
    install_memory_loops(loader)
    HEADER.pack_into(loader, HEADER_OFFSET, len(small), checksum(small), WORKSPACE)

    allowed = ((0x3000, CAVE_END), (HEADER_OFFSET, HEADER_OFFSET + HEADER.size),
               *((at, at + 4) for at in ENTRY_PATCHES))
    require(all(a == b or any(start <= i < end for start, end in allowed)
                for i, (a, b) in enumerate(zip(loader, stock, strict=True))), "Fast loader changed X-T30 hardware data")
    packed = bytes(loader)
    ranges = verify_rebuild(small, packed, padded)
    verify_arm(packed, padded, ranges)
    return {"ffboot.bin": small, "ffinit.bin": packed}, len(film), len(spans)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    files, original_length, count = build()
    write_pair(args.output.resolve(), files)
    for name, data in files.items():
        require((args.output / name).read_bytes() == data, f"Readback mismatch for {name}")
        print(f"{name}: {len(data):,} bytes SHA-256 {hashlib.sha256(data).hexdigest()}")
    print(f"Reduced {original_length:,} bytes to {len(files['ffboot.bin']):,} across {count} segments.")
    print("Exact reconstruction, full-word checksum, and ARM success/error branches verified.")
