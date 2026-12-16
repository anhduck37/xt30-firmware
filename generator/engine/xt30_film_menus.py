"""Stage the film simulation rows for the existing X-T30 menus, in memory."""

import struct
from pathlib import Path

from xt30_film_memory import ARENAS, prepare_film_memory
from xt30_film_modes import END, replace


MENUS = (
    (0x0132CB5C, 0x0132CBB4, (0x0132CEFC,), (0x48E, "banner", "name", "description", "pill", 0, "hud")),
    (0x0133D324, 0x0133D37C, (0x0133DB6C,), (0x48E, 0, "name", "description", "pill")),
    (0x0133D7FC, 0x0133D854, (0x0133DA64, 0x0133DA84), (0xF0B, 0, "name", "description", "pill")),
    (0x0134EC1C, 0x0134ECA4, (0x0134F3AC,), (0xB72, 0, 0, 0, "q")),
    (0x0134EFD4, 0x0134F05C, (0x0134F38C,), (0xF0C, 0, 0, 0, "q")),
    (0x0135C09C, 0x0135C124, (0x0135C454,), (0, "banner", "name")),
    (0x0135C474, 0x0135C4FC, (0x0135C82C,), (0, "banner", "name")),
    (0x0135C84C, 0x0135C8D4, (0x0135CC04,), (0, "banner", "name")),
    (0x0135CF94, 0x0135CFEC, (0x0135D714, 0x0135D734), (0x48E, "banner", "name", "description", "pill")),
    (0x0135D46C, 0x0135D4C4, (0x0135D6D4, 0x0135D6F4), (0xF0B, "banner", "name", "description", "pill")),
)
VALUE = struct.Struct("<II")
ROW = struct.Struct("<12I")


def shortcut_assets(name: int, hud: int, pill: int, banner: int, q: int, main: int) -> dict[str, int]:
    return {"name": name, "description": name + 1,
            "hud": 0xFF000000 | hud, "pill": 0xFF000000 | pill, "banner": 0xFF000000 | banner,
            "q": 0xFF000000 | q, "main": 0xFF000000 | main}


ASSETS = {
    0x15: shortcut_assets(0x105B, 0x0D10, 0x0D11, 0x0D14, 0x0D16, 0x0D18),
    0x16: shortcut_assets(0x105D, 0x0D12, 0x0D13, 0x0D15, 0x0D17, 0x0D19),
    0x19: shortcut_assets(0x105F, 0x0D1B, 0x0D1A, 0x0D1E, 0x0D20, 0x0D22),
    0x02: shortcut_assets(0x1061, 0x0D1D, 0x0D1C, 0x0D1F, 0x0D21, 0x0D23),
}


def prepare_film_menus(image: bytearray, cursor: int) -> int:
    data_base, data_end, _ = ARENAS[1]
    start = (cursor + 3) & ~3
    encoded = bytearray()
    refs = []
    for values_at, rows_at, descriptors, template in MENUS:
        values = list(VALUE.iter_unpack(image[values_at:rows_at]))
        if values[-1][0] != END:
            raise ValueError(f"Missing menu terminator at {values_at:#x}")
        rows = list(ROW.iter_unpack(image[rows_at:rows_at + len(values) * ROW.size]))
        if rows[-1] != (0xFFFFFFFF,) * 12:
            raise ValueError(f"Missing property row terminator at {rows_at:#x}")

        new_values = []
        new_rows = []
        for value, row in zip(values, rows, strict=True):
            new_values.append(value)
            new_rows.append(row)
            inserted = {0x0E: (0x15, 0x19, 0x02), 0x0F: (0x16,)}.get(value[0], ())
            for film in inserted:
                new_values.append((film, 0))
                new_rows.append(tuple(ASSETS[film][field] if isinstance(field, str) else field for field in template)
                                + (0,) * (12 - len(template)))

        ids = [row[0] for row in new_values]
        if len(ids) != len(values) + 4 or any(ids.count(film) != 1 for film in ASSETS) or 0x17 in ids or 0x18 in ids:
            raise ValueError(f"Unexpected film selection values at {values_at:#x}")
        new_values_at = start + len(encoded)
        encoded += b"".join(VALUE.pack(*pair) for pair in new_values)
        new_rows_at = start + len(encoded)
        encoded += b"".join(ROW.pack(*row) for row in new_rows)
        for descriptor in descriptors:
            refs.extend(((descriptor + 20, values_at, new_values_at), (descriptor + 24, rows_at, new_rows_at)))

    end = start + len(encoded)
    if start < data_base or end > data_end or any(image[start:end]):
        raise ValueError("Not enough space in the film data area for the menu rows")
    for at, old, new in refs:
        replace(image, at, old, new)
    image[start:end] = encoded
    return end


if __name__ == "__main__":
    stock = Path("work/xt30-stage01/ffboot.bin").read_bytes()
    image, _ = prepare_film_memory(stock)
    start = 0x014C6220 + 29132  # after the verified language table
    end = prepare_film_menus(image, start)
    for _, _, descriptors, _ in MENUS:
        for descriptor in descriptors:
            v, r = struct.unpack_from("<II", image, descriptor + 20)
            ids = [value for value, _ in VALUE.iter_unpack(image[v:r])]
            assert set(ASSETS).issubset(ids) and ids[-1] == END
    print(f"All four films are present in 10 menu tables (13 descriptors, {end - start} bytes).")
