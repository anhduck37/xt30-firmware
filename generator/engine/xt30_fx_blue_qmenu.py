"""Register FX Blue as an independent Q-menu item on X-T30 2.01."""

import struct

from xt30_film_icons import ROW as ICON_ROW, STOCK_FIRST
from xt30_film_memory import ARENAS
from xt30_film_modes import replace
from film_icons import load_templates_image, make_icons


Q_CID = 0x199
Q_RAW = 0x7F
Q_VALUE = 0x29
Q_EDIT = 0x01373ED4
Q_MASTER = 0x0134C754
Q_CONVERSION = 0x01323070
Q_CID_CONVERSION = 0x0131DEE0
CONVERSION_POINTERS = 0x01486530
CHROME_CID = 0xF3
CHROME_RAW = 0x74
CHROME_Q_VALUE = 0x24
ICON_FIRST = 0x0D24
END = 0x7FFFFFFE


def install_q_menu(image, place, xt3_stock, prop, title):
    def rows_at(at, count):
        return [bytearray(image[at + n * 48:at + (n + 1) * 48]) for n in range(count)]

    def patch_menu(site, values_at, rows_at_, values, rows):
        replace(image, site + 20, values_at, place(b"".join(struct.pack("<II", *row) for row in values)))
        replace(image, site + 24, rows_at_, place(b"".join(rows)))

    icon_table = ARENAS[1][0]
    templates = load_templates_image(xt3_stock)
    for level in range(3):
        icon = make_icons("B", str(level), templates)["q"]
        record = icon_table + (ICON_FIRST + level - STOCK_FIRST) * ICON_ROW.size
        if any(image[record:record + ICON_ROW.size]):
            raise ValueError("An FX Blue Q tile would overwrite another icon")
        ICON_ROW.pack_into(image, record, 80, 48, 1, place(icon))

    values_at, row_at = 0x0134BCD4, 0x0134BE54
    values = list(struct.iter_unpack("<II", image[values_at:row_at]))
    if len(values) != 48 or values[16] != (CHROME_CID, 0x0134D884) or values[-1] != (END, 0):
        raise ValueError("Unexpected stock X-T30 Q menu")
    if any(cid == Q_CID for cid, _ in values):
        raise ValueError("The Q menu already uses the chosen FX Blue CID")
    rows = rows_at(row_at, len(values))
    stock = list(struct.unpack_from("<8I", image, values[16][1]))
    if stock[:7] != [0x10002, 0x32, 5, 0, Q_MASTER, 0x0134D7A4, 0x0134D7C4]:
        raise ValueError("Unexpected stock Color Chrome Q descriptor")
    choice_rows = rows_at(stock[6], 4)
    if choice_rows[-1] != b"\xff" * 48:
        raise ValueError("The Color Chrome Q choices have no stock terminator")
    for index, choice in enumerate(choice_rows[:3]):
        replace(choice, 0, 0xB6F, title)
        replace(choice, 16, 0xFF0007DA + index, 0xFF000000 | (ICON_FIRST + 2 - index))
    stock[1] = prop
    stock[6] = place(b"".join(choice_rows))
    values.insert(17, (Q_CID, place(struct.pack("<8I", *stock))))
    rows.insert(17, rows[16])
    patch_menu(Q_MASTER, values_at, row_at, values, rows)

    values_at, row_at = 0x0137372C, 0x01373844
    values = list(struct.iter_unpack("<II", image[values_at:row_at]))
    if len(values) != 35 or values[5] != (CHROME_Q_VALUE, 0) or values[-1] != (END, 0):
        raise ValueError("Unexpected stock Q edit list")
    rows = rows_at(row_at, len(values))
    entry = rows[5][:]
    replace(entry, 0, 0xB8A, title)
    replace(entry, 8, 0xB6E, title)
    replace(entry, 16, 0xFF0009C6, 0xFF000000 | ICON_FIRST)
    values.insert(6, (Q_VALUE, 0))
    rows.insert(6, entry)
    patch_menu(Q_EDIT, values_at, row_at, values, rows)

    table_end = Q_CONVERSION + 41 * 16
    if struct.unpack_from("<4I", image, table_end) != (0xFFFF,) * 4:
        raise ValueError("Unexpected stock Q conversion table termination")
    if struct.unpack_from("<4I", image, Q_CONVERSION + CHROME_Q_VALUE * 16) != (CHROME_RAW, END, END, END):
        raise ValueError("Stock Color Chrome does not round-trip through Q configuration")
    table = bytes(image[Q_CONVERSION:table_end]) + struct.pack("<4I", Q_RAW, END, END, END)
    target = place(table + image[table_end:table_end + 16])
    for property_id in range(0x237, 0x247):
        replace(image, CONVERSION_POINTERS + property_id * 4, Q_CONVERSION, target)
    for value, expected in ((CHROME_CID, (CHROME_RAW, END, END, END)), (Q_CID, (END,) * 4), (Q_CID + 1, (0xFFFF,) * 4)):
        if struct.unpack_from("<4I", image, Q_CID_CONVERSION + value * 16) != expected:
            raise ValueError(f"Unexpected native CID conversion row at {value:#x}")
    replace(image, Q_CID_CONVERSION + Q_CID * 16, END, Q_RAW)
