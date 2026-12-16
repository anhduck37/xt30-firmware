"""Build an SD-only X-T30 still-photo trial of the two Auto WB priorities."""

import hashlib
import struct

from build_xt30_fast_boot import WORK, build, read_pinned, require, write_pair
from verify_xt30_film_port import pack_pair, verify_film_cross_references
from xt30_film_color import assemble
from xt30_film_memory import branch_link, mov16
from xt30_film_modes import CONVERSION, END, replace
from xt30_film_names import ENTRY, LINE
from xt30_film_text_hooks import LANGUAGE, TEXT_ACCESSORS
from xt30_fx_blue_ui import AVAILABLE, CONVERT_CALLER, GET, REFRESH, SET, verify_fx_ui
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import (
    UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2,
    UC_ARM_REG_R3, UC_ARM_REG_R4, UC_ARM_REG_R7, UC_ARM_REG_SP,
)


BASELINE = WORK / "xt30-fx-blue-save-standard" / "ffboot.bin"
BASELINE_SHA = "2d341886d171b257e7265929ababfd3832e1b4a4766ce01a86489e87b7c362c1"
DONOR_SHA = "403fc297bf40321fe2381e080382c03a63941ecaa5714d0f048e15e5441db4d2"
CODE = 0x014B6400
PARAMETERS = 0x014BA000
MENUS = 0x014BB400
PRIORITY = 0x014D1110
WB_PROPERTY = 0x284
MOVIE_WB_PROPERTY = 0x285
WB_TABLE = 0x013274D0
SHOOTING_MODE = 0x017E430C
TITLE = 0x1064
DESCRIPTORS = (0x013797BC, 0x0134016C, 0x01353ABC)

LIVE_HOOK, LIVE_RESUME = 0x01FF23EC, 0x01FF2348
LIVE_STATE = 0x02602908
CAPTURE_HOOK = 0x01FEC3C4
CAPTURE_FLASH_MODE = 0x2E  # X-T30 flash byte. The X-T3 uses 0x30.
COORDINATE = 0x1BA0
CHANNELS = 0x1BE6

DONOR_SCALE = 0x0150DFBC
DONOR_RATIOS = 0x0150C400
RATIO_COUNT = 57
INDEX_COUNT = 110
RATIO_BYTES = INDEX_COUNT + RATIO_COUNT * 8
WORD = struct.Struct("<I")
CHOICE = struct.Struct("<II")
ROW = struct.Struct("<12I")
CONVERSION_ROW = struct.Struct("<4I")


def pin_unused(image: bytearray, at: int, data: bytes, end: int) -> None:
    require(at + len(data) <= end and not any(image[at:at + len(data)]),
            f"AWB trial overlaps another patch at {at:#x}")
    image[at:at + len(data)] = data


def literal(register: str, value: int) -> str:
    return f"movw {register}, #{value & 0xFFFF:#x}; movt {register}, #{value >> 16:#x}"


def install(image: bytearray, reference: bytes, *, include_movie: bool = False) -> int:
    require(not any(image[PRIORITY:PRIORITY + 4]), "The AWB runtime byte is already in use")
    ratios = reference[DONOR_RATIOS:DONOR_RATIOS + RATIO_BYTES]
    require(len(ratios) == 566 and max(ratios[:INDEX_COUNT]) < RATIO_COUNT, "Invalid donor priority index")
    require(all(struct.unpack_from("<4H", ratios, INDEX_COUNT + 8 * i)[j]
                for i in range(RATIO_COUNT) for j in (1, 3)), "Zero donor WB denominator")
    parameters = bytearray(ratios)
    menu_data = bytearray()
    code = bytearray()

    def data_at(content: bytes, buffer: bytearray = parameters, base: int = PARAMETERS) -> int:
        buffer.extend(bytes(-len(buffer) % 4))
        at = base + len(buffer)
        buffer.extend(content)
        return at

    def emit(source: str) -> int:
        at = CODE + len(code)
        code.extend(assemble(source, at))
        return at

    def jump(site: int, old: int, target: int) -> None:
        replace(image, site, old, branch_link(site, target) & ~0x01000000)

    stock_wb = image[WB_TABLE:WB_TABLE + 13 * CONVERSION_ROW.size]
    require(CONVERSION_ROW.unpack_from(stock_wb, 12 * CONVERSION_ROW.size) == (0xFFFF,) * 4,
            "Unexpected original white-balance conversion table")
    # Only the still-photo property uses the added UI values.
    extra = b"".join(CONVERSION_ROW.pack(mode, mode, mode, 0x8020 + mode - 12) for mode in (12, 13))
    converted = data_at(stock_wb[:-16] + extra + stock_wb[-16:])
    replace(image, CONVERSION + 4 * WB_PROPERTY, WB_TABLE, converted)
    if include_movie:
        replace(image, CONVERSION + 4 * MOVIE_WB_PROPERTY, WB_TABLE, converted)

    for site in DESCRIPTORS:
        values_at, rows_at = CHOICE.unpack_from(image, site + 20)
        values = list(CHOICE.iter_unpack(image[values_at:rows_at]))
        require([key for key, _ in values] == list(range(12)) + [END], f"Unexpected WB menu at {site:#x}")
        old_rows = image[rows_at:rows_at + len(values) * ROW.size]
        auto = list(ROW.unpack_from(old_rows))
        new_rows = []
        for i in range(2):
            row = auto.copy()
            if site != DESCRIPTORS[-1]:
                row[2] = TITLE + i
            new_rows.append(ROW.pack(*row))
        # A leaf option selects the mode without opening the old per-preset WB shift editor.
        inserted = CHOICE.pack(12, 0) + CHOICE.pack(13, 0)
        new_values = image[values_at:values_at + CHOICE.size] + inserted + image[values_at + CHOICE.size:rows_at]
        replace(image, site + 20, values_at, data_at(new_values, menu_data, MENUS))
        replace(image, site + 24, rows_at, data_at(old_rows[:ROW.size] + b"".join(new_rows) + old_rows[ROW.size:],
                                                   menu_data, MENUS))

    def titles(names: tuple[str, str]) -> int:
        rows = []
        for name in names:
            string = data_at((name + "\0").encode("utf-16le"))
            line = data_at(LINE.pack(string, 0, 0, 0))
            rows.append(ENTRY.pack(260, 1, 0, line))
        return data_at(b"".join(rows))

    english = titles(("WHITE PRIORITY", "AMBIENCE PRIORITY"))
    chinese = titles(("白色优先", "氛围优先"))
    for site, result in TEXT_ACCESSORS:
        jump_word, old = CHOICE.unpack_from(image, site)
        require(jump_word == 0xE51FF004 and 0x014B6000 <= old < CODE, "Unexpected FX title hook")
        names = emit(f"""
            movw ip, #{TITLE:#x}
            sub ip, r0, ip
            cmp ip, #1
            bhi {old:#x}
            {literal("r3", LANGUAGE)}
            ldrh r3, [r3]
            cmp r3, #{12 + 5 * 12}
            {literal("r3", english)}
            movweq r3, #{chinese & 0xFFFF:#x}
            movteq r3, #{chinese >> 16:#x}
            add r3, r3, ip, lsl #3
            {result}
            bx lr
        """)
        replace(image, site + 4, old, names)
    for site in (0x036E4604, 0x036E46FC):
        _, gate = CHOICE.unpack_from(image, site)
        replace(image, gate + 12, mov16(12, TITLE - 1), mov16(12, TITLE + 1))

    def previous_branch(site: int) -> tuple[int, int]:
        word = WORD.unpack_from(image, site)[0]
        require(word >> 24 == 0xEA, f"Expected existing FX branch at {site:#x}")
        target = site + 8 + (((word & 0xFFFFFF) ^ 0x800000) - 0x800000) * 4
        return word, target

    stock_availability, old_availability = previous_branch(AVAILABLE)
    property_gate = "sub ip, r0, ip; cmp ip, #1; bhi native" if include_movie else "cmp r0, ip; bne native"
    availability = emit(f"""
        movw ip, #{WB_PROPERTY:#x}
        {property_gate}
        sub ip, r1, #12
        cmp ip, #1
        movls r1, #0
    native:
        b {old_availability:#x}
    """)
    jump(AVAILABLE, stock_availability, availability)

    stock_get, old_get = previous_branch(GET)
    getter = emit(f"""
        movw ip, #{WB_PROPERTY:#x}
        cmp r0, ip
        bne {old_get:#x}
        {literal("ip", PRIORITY)}
        ldrb ip, [ip]
        sub ip, ip, #1
        cmp ip, #1
        bhi {old_get:#x}
        push {{r4, lr}}
        add r4, ip, #12
        bl {old_get:#x}
        cmp r0, #0
        moveq r0, r4
        pop {{r4, pc}}
    """)
    jump(GET, stock_get, getter)
    setter = emit(f"""
        movw ip, #{WB_PROPERTY:#x}
        cmp r0, ip
        bne native
        cmp r1, #13
        bhi native
        {literal("ip", PRIORITY)}
        cmp r1, #12
        subhs r2, r1, #11
        movlo r2, #0
        strb r2, [ip]
        movhs r1, #0
    native:
        push {{r4,r5,r6,r7,r8,sb,sl,fp,lr}}
        b {SET + 4:#x}
    """)
    jump(SET, 0xE92D4FF0, setter)

    # Same rational R/B scaling as R10. Keystone's baseline ARM mode needs
    # the already verified opcode for hardware UDIV r0, r0, r3.
    scale = emit(f"""
        sub r1, r1, #1
        cmp r1, #1
        bxhi lr
        cmp r0, #120
        bxlo lr
        cmp r0, #174
        movhi r0, #174
        sub r0, r0, #120
        cmp r1, #0
        addne r0, r0, #55
        {literal("ip", PARAMETERS)}
        ldrb r0, [ip, r0]
        add ip, ip, #110
        add ip, ip, r0, lsl #3
        ldrh r0, [r2, #2]
        ldrh r1, [ip]
        ldrh r3, [ip, #2]
        mul r0, r0, r1
        .word 0xE730F310
        usat r0, #16, r0
        strh r0, [r2, #2]
        ldrh r0, [r2, #4]
        ldrh r1, [ip, #4]
        ldrh r3, [ip, #6]
        mul r0, r0, r1
        .word 0xE730F310
        usat r0, #16, r0
        strh r0, [r2, #4]
        bx lr
    """)
    live = emit(f"""
        push {{r0-r4, lr}}
        {literal("ip", SHOOTING_MODE)}
        ldrb r0, [ip]
        cmp r0, #0x2c
        beq done
        {literal("r3", LIVE_STATE)}
        ldrb r0, [r3, #6]
        cmp r0, #0
        bne done
        {literal("ip", PRIORITY)}
        ldrb r1, [ip]
        movw r0, #{0x220 + COORDINATE:#x}
        ldrh r0, [r3, r0]
        add r2, r2, #2
        bl {scale:#x}
    done:
        pop {{r0-r4, lr}}
        b {LIVE_RESUME:#x}
    """)
    jump(LIVE_HOOK, branch_link(LIVE_HOOK, LIVE_RESUME) & ~0x01000000, live)
    capture = emit(f"""
        push {{r1-r4,ip,lr}}
        {literal("ip", SHOOTING_MODE)}
        ldrb r0, [ip]
        cmp r0, #0x2c
        beq done
        ldrb r0, [r4, #9]
        cmp r0, #0
        ldrbeq r0, [r4, #{CAPTURE_FLASH_MODE:#x}]
        cmpeq r0, #0
        bne done
        {literal("ip", PRIORITY)}
        ldrb r1, [ip]
        movw r0, #{COORDINATE:#x}
        ldrh r0, [r7, r0]
        movw r2, #{CHANNELS:#x}
        add r2, r7, r2
        bl {scale:#x}
    done:
        pop {{r1-r4,ip,lr}}
        mov r0, #0x100
        b {CAPTURE_HOOK + 4:#x}
    """)
    jump(CAPTURE_HOOK, 0xE3A00C01, capture)
    pin_unused(image, CODE, code, 0x014B7000)
    pin_unused(image, PARAMETERS, parameters, 0x014BA8C8)
    pin_unused(image, MENUS, menu_data, 0x014BC000)
    return scale


def verify(image: bytearray, reference: bytes, scale: int) -> None:
    stop = 0x22000

    def cpu(blob: bytes | bytearray) -> Uc:
        emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
        emu.mem_map(0, len(blob))
        emu.mem_write(0, bytes(blob))
        return emu

    target, donor = cpu(image), cpu(reference)

    def run(emu: Uc, at: int, args: tuple[int, ...], end: int = stop) -> int:
        emu.reg_write(UC_ARM_REG_SP, 0x21800)
        emu.reg_write(UC_ARM_REG_LR, stop)
        registers = (UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3,
                     UC_ARM_REG_R4, UC_ARM_REG_R7)
        for reg, value in zip(registers, args):
            emu.reg_write(reg, value)
        emu.emu_start(at, end, count=25000)
        require(emu.reg_read(UC_ARM_REG_PC) == end and emu.reg_read(UC_ARM_REG_SP) == 0x21800,
                f"Unexpected exit from {at:#x}, pc={emu.reg_read(UC_ARM_REG_PC):#x}")
        return emu.reg_read(UC_ARM_REG_R0)

    gains = struct.pack("<3H", 1000, 1834, 2613)
    for mode in (1, 2):
        for coordinate in range(119, 178):
            target.mem_write(0x20000, gains)
            donor.mem_write(0x20000, gains)
            run(target, scale, (coordinate, mode, 0x20000))
            run(donor, DONOR_SCALE, (coordinate, mode + 11, 0, 0x20000))
            require(target.mem_read(0x20000, 6) == donor.mem_read(0x20000, 6), "R10 WB gain mismatch")

    for mode in (0, 1, 2):
        for native, flash, shooting_mode in ((0, 0, 0), (0, 1, 0), (1, 0, 0), (0, 0, 0x2C)):
            target.mem_write(SHOOTING_MODE, bytes([shooting_mode]))
            target.mem_write(PRIORITY, bytes([mode]))
            target.mem_write(LIVE_STATE + 6, bytes([native]))
            target.mem_write(LIVE_STATE + 0x220 + COORDINATE, struct.pack("<H", 144))
            target.mem_write(0x20000 + 2, gains)
            target.mem_write(0x30000 + 9, bytes([native]))
            target.mem_write(0x30000 + 0x30, bytes([flash]))
            target.mem_write(0x31000 + COORDINATE, struct.pack("<H", 144))
            target.mem_write(0x31000 + CHANNELS, gains)
            donor.mem_write(0x20000, gains)
            run(donor, DONOR_SCALE, (144, mode + 11, 0, 0x20000))
            expected = donor.mem_read(0x20000, 6)
            run(target, LIVE_HOOK, (0, 0, 0x20000), LIVE_RESUME)
            run(target, CAPTURE_HOOK, (0, 0, 0, 0, 0x30000, 0x31000), CAPTURE_HOOK + 4)
            require(target.mem_read(0x20002, 6) == (expected if native == shooting_mode == 0 else gains),
                    "Incorrect live-view mode isolation")
            require(target.mem_read(0x31000 + CHANNELS, 6) ==
                    (expected if native == flash == shooting_mode == 0 else gains),
                    "Incorrect still capture or flash mode isolation")

    for selector in DESCRIPTORS:
        values, rows = CHOICE.unpack_from(image, selector + 20)
        require([x for x, _ in CHOICE.iter_unpack(image[values:rows])] == [0, 12, 13, *range(1, 12), END],
                "WB menu missing an existing or added mode")
    verify_film_cross_references(image)
    verify_fx_ui(image)

    target = cpu(image)

    def skip_hardware(emu: Uc, *_: object) -> None:
        emu.reg_write(UC_ARM_REG_R0, 0)
        emu.reg_write(UC_ARM_REG_PC, emu.reg_read(UC_ARM_REG_LR))

    for address in (REFRESH, 0x00FA2050, 0x00FA1FA0):
        target.hook_add(UC_HOOK_CODE, skip_hardware, begin=address, end=address)
    for mode in (0, 12, 13, 1, 2, 0):
        run(target, SET, (WB_PROPERTY, mode))
        require(run(target, GET, (WB_PROPERTY,)) == mode, f"Native WB property did not round-trip {mode}")
        require(target.mem_read(PRIORITY, 1)[0] == max(0, mode - 11), "Incorrect AWB priority selection")
    auto_availability = run(target, AVAILABLE, (WB_PROPERTY, 0, 0, 0))
    for mode in (12, 13):
        require(run(target, CONVERT_CALLER, (WB_PROPERTY, mode, 0, 3)) == mode
                and run(target, AVAILABLE, (WB_PROPERTY, mode, 0, 0)) == auto_availability,
                f"The white-balance menu rejected mode {mode}")
    for language, names in ((1, ("WHITE PRIORITY", "AMBIENCE PRIORITY")), (5, ("白色优先", "氛围优先"))):
        target.mem_write(LANGUAGE, struct.pack("<H", 12 + language * 12))
        for i, name in enumerate(names):
            text = (name + "\0").encode("utf-16le")
            address = run(target, 0x036E4604, (TITLE + i, 0))
            require(target.mem_read(address, len(text)) == text, "WB mode label does not render")


def main() -> None:
    baseline = read_pinned(BASELINE, BASELINE_SHA)
    stock = (WORK / "xt30-stage01" / "ffboot.bin").read_bytes()
    reference = read_pinned(WORK / "xt3-r10-reference.bin", DONOR_SHA)
    image = bytearray(baseline)
    scale = install(image, reference)
    verify(image, reference, scale)
    standard = pack_pair(stock, image)
    standard_dir = WORK / "xt30-awb-priority-standard"
    if not standard_dir.exists():
        write_pair(standard_dir, standard)
    digests = {name: hashlib.sha256(data).hexdigest() for name, data in standard.items()}
    files, _, _ = build(standard_dir, digests["ffboot.bin"], digests["ffinit.bin"])
    directory = WORK / "xt30-awb-priority-fast"
    if not directory.exists():
        write_pair(directory, files)
    for name, data in files.items():
        digest = hashlib.sha256(data).hexdigest()
        read_pinned(directory / name, digest)
        print(f"{name} {len(data):,} bytes SHA-256 {digest}")
    print("R10 gain matching, still + live mode gates, menu, and film / FX regression verified in ARM.")


if __name__ == "__main__":
    main()
