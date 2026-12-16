"""A three-position FX Blue control on the X-T30 still-picture menu."""

import struct

from xt30_film_color import assemble
from xt30_film_names import ENTRY, LANGUAGES, LINE, read_entries
from xt30_film_text_hooks import LANGUAGE, TEXT_ACCESSORS
from xt30_film_memory import branch_link, mov16
from xt30_film_modes import replace
from xt30_fx_blue_qmenu import Q_CID, Q_EDIT, Q_MASTER, Q_RAW, Q_VALUE, install_q_menu
from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_ARM
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP


UI_CODE = 0x014B6000
UI_DATA = 0x014B7000
DATA_END = 0x014BC000
SETTING = 0x014D1100
PROP = 0x0684
TITLE = 0x1063
CID = 0x146
STOCK_CID = 0xF3
STOCK_PROP = 0x32
MENU = 0x0135E8BC
VALUES = 0x0135E3EC
ROWS = 0x0135E49C
CHROME_ITEM = 0x013594AC
GET = 0x01CE34A4
SET = 0x01CD917C
SET_DISPATCH = 0x01CD9208
SET_REFRESH = 0x01CDB850
SET_FINISH = 0x01CDAC80
AVAILABLE = 0x01CEAC58
COPY_MODE = 0x01D15690
REFRESH = 0x01029CDC
RAW_GET = 0x00FE4300
RAW_SET = 0x00FA55EC
READ_PROPERTY = 0x00F210B8
SAVE_PROPERTY = 0x00F21098
RESTORE_CHROME = 0x01020EFC
CONVERT = 0x00FF41A8
CONVERT_CALLER = 0x00F22778


def install_fx_ui(image: bytearray, xt3: bytes, xt3_stock: bytes) -> None:
    if any(image[UI_CODE:DATA_END]) or any(image[SETTING:SETTING + 4]):
        raise ValueError("FX Blue menu or setting collides with the current firmware")
    code = bytearray()
    data = bytearray(LANGUAGES * ENTRY.size)

    def place(blob: bytes) -> int:
        data.extend(bytes((-len(data)) % 4))
        at = UI_DATA + len(data)
        data.extend(blob)
        return at

    for language in range(LANGUAGES):
        template = struct.unpack_from("<I", xt3, 0x03DA0130 + language * 12)[0] + 6 * ENTRY.size
        [(width, lines)] = read_entries(xt3, (template,), False)
        records = [LINE.pack(place(text), x, y, 0) for text, x, y in lines]
        ENTRY.pack_into(data, language * ENTRY.size, width, len(lines), 0, place(b"".join(records)))

    values = list(struct.iter_unpack("<II", image[VALUES:ROWS]))
    if len(values) != 22 or values[6] != (STOCK_CID, CHROME_ITEM) or values[-1] != (0x7FFFFFFE, 0):
        raise ValueError("Unexpected first-generation shooting quality menu")
    child = list(struct.unpack_from("<8I", image, CHROME_ITEM))
    if child[1] != STOCK_PROP or child[4] != MENU or child[5:7] != [0x013593CC, 0x013593EC]:
        raise ValueError("Stock Color Chrome descriptor changed")
    if struct.unpack_from("<8I", image, child[5]) != (2, 0, 1, 0, 0, 0, 0x7FFFFFFE, 0):
        raise ValueError("Unexpected stock Color Chrome strength options")
    choices = bytearray(image[child[6]:child[6] + 4 * 48])
    if choices[-48:] != b"\xff" * 48:
        raise ValueError("Unexpected Color Chrome row termination")
    child[1] = PROP
    child_at = place(struct.pack("<8I", *child))
    rows = [image[ROWS + n * 48:ROWS + (n + 1) * 48] for n in range(len(values))]
    row = bytearray(rows[6])
    replace(row, 4, 0xB27, TITLE)
    values.insert(7, (CID, child_at))
    rows.insert(7, row)
    new_values = place(b"".join(struct.pack("<II", *pair) for pair in values))
    new_rows = place(b"".join(rows))
    replace(image, MENU + 20, VALUES, new_values)
    replace(image, MENU + 24, ROWS, new_rows)
    install_q_menu(image, place, xt3_stock, PROP, TITLE)

    def emit(source: str) -> int:
        address = UI_CODE + len(code)
        code.extend(assemble(source, address))
        return address

    def redirect(site: int, old: int, new: int) -> None:
        replace(image, site, old, branch_link(site, new) & ~0x01000000)

    def wrap_prop(site: int, expected: int, stock_push: str, handler: int, both: bool = False) -> None:
        dest = emit(f"""
            movw ip, #{PROP:#x}
            cmp r0, ip
            {"cmpne r0, #0x32" if both else ""}
            beq {handler:#x}
            {stock_push}
            b {site + 4:#x}
        """)
        redirect(site, expected, dest)

    # As in the X-T3 patch, the existing settings byte stores chrome + 3 * blue.
    # Decode at the property boundary so original callers still see values 0–2.
    decode = emit("""
        cmp r0, #8
        movhi r0, #0
        mov ip, #0
    next:
        cmp r0, #3
        subhs r0, r0, #3
        addhs ip, ip, #1
        bhs next
        bx lr
    """)
    raw_get_stock = emit(f"""
        push {{fp, lr}}
        b {RAW_GET + 4:#x}
    """)
    raw_set_stock = emit(f"""
        push {{r4,r5,r6,r7,r8,sb,fp,lr}}
        b {RAW_SET + 4:#x}
    """)
    raw_get = emit(f"""
        push {{r4, lr}}
        mov r4, r0
        mov r0, #{STOCK_PROP:#x}
        bl {raw_get_stock:#x}
        bl {decode:#x}
        cmp r4, #{STOCK_PROP:#x}
        movne r0, ip
        pop {{r4, pc}}
    """)
    raw_set = emit(f"""
        push {{r4, r5, r6, r7, r8, lr}}
        mov r4, r0
        mov r5, r1
        mov r6, r2
        mov r7, r3
        movw ip, #0xffff
        movt ip, #0x1aff
        cmp r5, ip
        bne value
        cmp r4, #{STOCK_PROP:#x}
        movne r5, #0
        bne value
        mov r0, #{STOCK_PROP:#x}
        mov r1, #0
        mov r2, #1
        mov r3, r7
        bl {raw_get_stock:#x}
        mov r5, r0
    value:
        mov r0, #{STOCK_PROP:#x}
        mov r1, r6
        mov r2, #0
        mov r3, r7
        bl {raw_get_stock:#x}
        bl {decode:#x}
        cmp r5, #2
        movhi r5, #0
        cmp r4, #{STOCK_PROP:#x}
        moveq r0, r5
        movne ip, r5
        add r1, r0, ip
        add r1, r1, ip, lsl #1
        mov r0, #{STOCK_PROP:#x}
        mov r2, r6
        mov r3, r7
        pop {{r4, r5, r6, r7, r8, lr}}
        b {raw_set_stock:#x}
    """)
    getter = emit(f"""
        mov r1, #0
        b {READ_PROPERTY:#x}
    """)
    wrap_prop(GET, 0xE92D4FF0, "push {r4,r5,r6,r7,r8,sb,sl,fp,lr}", getter)
    wrap_prop(RAW_GET, 0xE92D4800, "push {fp,lr}", raw_get, both=True)
    wrap_prop(RAW_SET, 0xE92D4BF0, "push {r4,r5,r6,r7,r8,sb,fp,lr}", raw_set, both=True)

    # Join the native property setter after its normal prologue and conversion.
    # Continue through the same preview update and UI completion as Color Chrome.
    confirm = emit(f"""
        movw ip, #{PROP:#x}
        cmp r4, ip
        bne stock
        cmp r7, #2
        bhi {SET_FINISH:#x}
        movw ip, #{SETTING & 0xffff:#x}
        movt ip, #{SETTING >> 16:#x}
        strb r7, [ip]
        mov r0, r4
        mov r1, r6
        mov r2, #0
        bl {SAVE_PROPERTY:#x}
        b {SET_REFRESH:#x}
    stock:
        cmp r3, r1
        b {SET_DISPATCH + 4:#x}
    """)
    redirect(SET_DISPATCH, 0xE1530001, confirm)

    restore = emit(f"""
        push {{r4, lr}}
        movw r0, #{PROP:#x}
        mov r1, #0
        bl {READ_PROPERTY:#x}
        movw ip, #{SETTING & 0xffff:#x}
        movt ip, #{SETTING >> 16:#x}
        strb r0, [ip]
        mov r0, #{STOCK_PROP:#x}
        mov r1, #0
        pop {{r4, lr}}
        b {READ_PROPERTY:#x}
    """)
    replace(image, RESTORE_CHROME, branch_link(RESTORE_CHROME, READ_PROPERTY),
            branch_link(RESTORE_CHROME, restore))
    converter = emit(f"""
        movw ip, #{PROP:#x}
        cmp r0, ip
        moveq r0, #{STOCK_PROP:#x}
        push {{r4,r5,r6,r7,fp,lr}}
        b {CONVERT + 4:#x}
    """)
    redirect(CONVERT, 0xE92D48F0, converter)
    avail = emit(f"""
        movw ip, #{PROP:#x}
        cmp r0, ip
        moveq r0, #{STOCK_PROP:#x}
        cmp r0, #9
        bne stock
        movw ip, #{CID:#x}
        cmp r1, ip
        movwne ip, #{Q_CID:#x}
        cmpne r1, ip
        moveq r1, #{STOCK_CID:#x}
    stock:
        push {{r4,r5,r6,r7,r8,sb,sl,fp,lr}}
        b {AVAILABLE + 4:#x}
    """)
    redirect(AVAILABLE, 0xE92D4FF0, avail)

    combined = emit(f"""
        cmp r1, #2
        movhi r1, #0
        movw r3, #{SETTING & 0xffff:#x}
        movt r3, #{SETTING >> 16:#x}
        ldrb r3, [r3]
        cmp r3, #2
        addls r1, r1, r3
        addls r1, r1, r3, lsl #1
        strb r1, [r0, #0x55]
        bx lr
    """)
    redirect(COPY_MODE, 0xE52DB004, combined)

    for site, result in TEXT_ACCESSORS:
        jump, existing = struct.unpack_from("<II", image, site)
        if jump != 0xE51FF004 or not 0x014B2800 <= existing < 0x014B2C00:
            raise ValueError(f"Existing film text hook changed at {site:#x}")
        target = emit(f"""
            movw ip, #{TITLE:#x}
            cmp r0, ip
            bne {existing:#x}
            movw r3, #{LANGUAGE & 0xffff:#x}
            movt r3, #{LANGUAGE >> 16:#x}
            ldrh r3, [r3]
            subs r3, r3, #12
            movmi r3, #12
            cmp r3, #408
            movhi r3, #12
            lsr ip, r3, #2
            movw r3, #{UI_DATA & 0xffff:#x}
            movt r3, #{UI_DATA >> 16:#x}
        language_index:
            subs ip, ip, #3
            addhs r3, r3, #8
            bhs language_index
            {result}
            bx lr
        """)
        replace(image, site + 4, existing, target)

    for site in (0x036E4604, 0x036E46FC):
        jump, gate = struct.unpack_from("<II", image, site)
        if jump != 0xE51FF004 or not 0x014B2800 <= gate < 0x014B2C00:
            raise ValueError(f"Unexpected film text range gate at {site:#x}")
        replace(image, gate + 12, mov16(12, 0x1062), mov16(12, TITLE))

    if UI_CODE + len(code) > UI_DATA or UI_DATA + len(data) > DATA_END:
        raise ValueError("The X-T30 FX menu is larger than its mapped space")
    image[UI_CODE:UI_CODE + len(code)] = code
    image[UI_DATA:UI_DATA + len(data)] = data


def verify_fx_ui(image: bytearray) -> None:
    emu = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    emu.mem_map(0, len(image))
    emu.mem_write(0, bytes(image))

    def run(address: int, arg0: int, arg1: int, stop: int = 0x22000, arg2: int = 0, arg3: int = 0) -> int:
        for reg, value in ((UC_ARM_REG_R0, arg0), (UC_ARM_REG_R1, arg1), (UC_ARM_REG_R2, arg2), (UC_ARM_REG_R3, arg3),
                           (UC_ARM_REG_SP, 0x23800), (UC_ARM_REG_LR, stop)):
            emu.reg_write(reg, value)
        emu.emu_start(address, stop, count=15000)
        if emu.reg_read(UC_ARM_REG_PC) != stop:
            raise ValueError(f"FX UI function failed to return: {address:#x}")
        return emu.reg_read(UC_ARM_REG_R0)

    backup_byte = 0x017BFF79
    events = []
    saved = b"\x00"

    def observe_commit(cpu: Uc, address: int, _size: int, _data: object) -> None:
        nonlocal saved
        if address == SET_FINISH:
            events.append("finish")
            return
        if address == REFRESH:
            events.append("preview")
        elif address == 0x00FA2050:  # Native settings driver read.
            cpu.mem_write(backup_byte, saved)
        elif address == 0x00FA1FA0:  # Native settings driver write.
            saved = bytes(cpu.mem_read(backup_byte, 1))
            events.append("save")
        cpu.reg_write(UC_ARM_REG_R0, 0)
        cpu.reg_write(UC_ARM_REG_PC, cpu.reg_read(UC_ARM_REG_LR))

    for address in (REFRESH, SET_FINISH, 0x00FA2050, 0x00FA1FA0):
        emu.hook_add(UC_HOOK_CODE, observe_commit, begin=address, end=address)
    assert run(GET, PROP, 0) == 0
    for chrome in range(3):
        run(SET, STOCK_PROP, chrome)
        assert run(GET, STOCK_PROP, 0) == chrome
        for blue in (0, 1, 2, 0):
            events.clear()
            run(SET, PROP, blue)
            assert events == ["save", "preview", "finish"], events
            assert saved == bytes([blue * 3 + chrome])
            assert run(GET, PROP, 0) == blue
            assert run(GET, STOCK_PROP, 0) == chrome
            emu.mem_write(SETTING, b"\x00")
            emu.mem_write(backup_byte, saved)
            assert run(RESTORE_CHROME, STOCK_PROP, 0, RESTORE_CHROME + 4) == chrome
            run(COPY_MODE, 0x20000, chrome)
            assert emu.mem_read(0x20055, 1)[0] == blue * 3 + chrome
    events.clear()
    assert run(RAW_SET, PROP, 2, arg2=1, arg3=7) == 1
    assert run(RAW_GET, PROP, 1, arg3=7) == 2
    assert run(GET, PROP, 0) == 0 and events == []
    assert run(RAW_SET, PROP, 0x1AFFFFFF, arg2=1, arg3=7) == 1
    assert run(RAW_GET, PROP, 1, arg3=7) == 0
    for level in range(3):
        assert run(CONVERT_CALLER, PROP, level, arg2=0, arg3=4) == level + 1
        for arg2 in range(5):
            for arg3 in range(5):
                ref = run(CONVERT_CALLER, STOCK_PROP, level, arg2=arg2, arg3=arg3)
                assert run(CONVERT_CALLER, PROP, level, arg2=arg2, arg3=arg3) == ref
    for pid in range(0x237, 0x247):
        assert run(CONVERT_CALLER, pid, Q_VALUE, arg2=0, arg3=1) == Q_RAW
        assert run(CONVERT_CALLER, pid, Q_RAW, arg2=1, arg3=0) == Q_VALUE
    assert run(CONVERT_CALLER, 9, Q_CID, arg2=0, arg3=1) == Q_RAW
    assert run(CONVERT_CALLER, 9, Q_RAW, arg2=1, arg3=0) == Q_CID
    run(AVAILABLE, 9, CID, AVAILABLE + 4)
    assert emu.reg_read(UC_ARM_REG_R1) == STOCK_CID
    run(AVAILABLE, 9, Q_CID, AVAILABLE + 4)
    assert emu.reg_read(UC_ARM_REG_R1) == STOCK_CID
    assert run(AVAILABLE, PROP, 2, AVAILABLE + 4) == STOCK_PROP
    run(AVAILABLE, 7, CID, AVAILABLE + 4)
    assert emu.reg_read(UC_ARM_REG_R1) == CID
    run(AVAILABLE, 9, 0x56, AVAILABLE + 4)
    assert emu.reg_read(UC_ARM_REG_R1) == 0x56
    for native in (GET, RAW_GET, RAW_SET):
        for stock_property in (0x02CB, 0x02EF):
            emu.ctl_flush_tb()
            assert run(native, stock_property, 2, native + 4) == stock_property
            assert emu.reg_read(UC_ARM_REG_R1) == 2

    choose_at, choose_rows = struct.unpack_from("<II", image, Q_EDIT + 20)
    assert (Q_VALUE, 0) in tuple(struct.iter_unpack("<II", image[choose_at:choose_rows]))
    root, row_end = struct.unpack_from("<II", image, Q_MASTER + 20)
    properties = dict(struct.iter_unpack("<II", image[root:row_end]))
    q_item = properties[Q_CID]
    assert struct.unpack_from("<I", image, q_item + 4)[0] == PROP
    options, tiles = struct.unpack_from("<II", image, q_item + 20)
    for n, (level, _) in enumerate(struct.iter_unpack("<II", image[options:options + 24])):
        icon = struct.unpack_from("<I", image, tiles + 48 * n + 16)[0]
        ptr = run(0x036DF99C, icon, 0)
        assert image[ptr:ptr + 4] == b"GVFF"
        assert run(0x036E4790, icon, 0) == 80 and run(0x036E47E8, icon, 0) == 48
        assert run(RAW_SET, PROP, level, arg3=7) == 1 and run(RAW_GET, PROP, 0, arg3=7) == level
    assert run(0x036E4354, TITLE, 0) == 1
    for language in range(35):
        emu.mem_write(LANGUAGE, struct.pack("<H", 12 + 12 * language))
        assert run(0x036E45D4, TITLE, 0) == UI_DATA + language * ENTRY.size
        ptr = run(0x036E4604, TITLE, 0)
        assert UI_DATA <= ptr < DATA_END
        if language == 1:
            assert bytes(emu.mem_read(ptr, 40)).decode("utf-16le").startswith("COLOR CHROME FX BLUE")
