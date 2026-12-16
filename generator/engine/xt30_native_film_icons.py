"""Use Fujifilm glyph outlines for the four added film simulations."""

import struct
from pathlib import Path

from build_xt30_fast_boot import read_pinned, require
from film_icons import gvff_end, paths
from gvff import NPTS, area, bbox, emit, path_object, split
from verify_film_sources import X30_III_SHA256
from xt3_build import decode_packed
from xt30_film_icons import FILM_LABELS, ICON_STYLES, ROW, STOCK_FIRST, verify_icon_lookup
from xt30_film_memory import ARENAS
from xt30_film_menus import ASSETS
from xt30_fx_blue_qmenu import ICON_FIRST as FX_BLUE_ICON


# Each original Classic Chrome icon has its own canister, paint, and C slots.
CLASSIC_CHROME = {
    "hud": (0x002EFD2C, 4, 0), "pill": (0x002EF754, 4, 0),
    "banner": (0x005DEC50, 2, 0), "q": (0x004DEE5C, 5, 0),
    "main": (0x00347810, 2, 0),
}
BLEACH_BYPASS = {
    "hud": 0x0019FC30, "pill": 0x0019F738, "banner": 0x007433C0,
    "q": 0x00565C48, "main": 0x00306E20,
}
NOSTALGIC_LIST = 0x001A1A40
NOSTALGIC_HUD = 0x001A1E38
WHITE_BALANCE_ICONS = (0x00347C50, 0x00347850)  # WB W, WB A
WHITE_BALANCE_SUMMARY = ((0x007761E8, 0x014C3000), (0x00775DE8, 0x014C3500))
CHROME_LEVEL_ICONS = (0x004FB2D0, 0x004FAD78, 0x004FA62C)  # off, weak, strong
PATH_MARKER = struct.pack("<f", 10.0)


def read_icon(image: bytes | bytearray, at: int) -> bytes:
    data = image[at:at + 0x4000]
    require(data[:4] == b"GVFF", f"Missing vector icon at {at:#x}")
    return bytes(data[:gvff_end(data)])


def shape(icon: bytes, *indices: int) -> list:
    parts = split(*path_object(icon)[1:])
    return [parts[i] for i in indices]


def place_glyph(source: list, destination: list, *, match_width: bool = False) -> tuple[list[int], list[tuple[float, float]]]:
    sx, sy, ex, ey = bbox([point for _, points in source for point in points])
    x0, y0, x1, y1 = bbox(destination[1])
    scale_x = (x1 - x0) / (ex - sx)
    scale_y = (y1 - y0) / (ey - sy)
    if not match_width:
        scale_x = scale_y = min(scale_x, scale_y)
    dx = (x0 + x1 - scale_x * (sx + ex)) / 2
    dy = y0 - scale_y * sy
    contours = []
    for segments, points in source:
        contour = []
        cursor = 0
        for segment in segments:
            op = segment & ~1
            if op == 0:
                continue
            count = NPTS[op]
            moved = [(scale_x * x + dx, scale_y * y + dy) for x, y in points[cursor:cursor + count]]
            contour.append(({2: "M", 4: "L", 12: "C"}[op], moved))
            cursor += count
        require(cursor == len(points), "Native glyph has unexpected coordinates")
        contours.append(contour)
    return emit(contours, 1 if area(destination[1]) > 0 else -1)


def redraw(template: bytes, replacements: dict[int, list]) -> bytes:
    at, segments, points = path_object(template)
    subs = split(segments, points)
    segments, points = [], []
    for index, subpath in enumerate(subs):
        segs, pts = place_glyph(replacements[index], subpath) if index in replacements else subpath
        segments.extend(segs)
        points.extend(pts)
    data = (template[:at] + struct.pack("<II", len(segments), 8 * len(points))
            + bytes(segments) + bytes(4 - len(segments) % 4)
            + b"".join(struct.pack("<ff", *point) for point in points))
    require(gvff_end(data) == len(data), "Rebuilt film icon has an invalid vector layout")
    return data


def path_starts(data: bytes) -> list[int]:
    starts = []
    cursor = 0x38
    for commands, coords in paths(data):
        at = data.find(PATH_MARKER, cursor)
        require(at != -1 and at % 4 == 0, "Invalid original vector path position")
        starts.append(at)
        cursor = at + 12 + ((len(commands) + 4) & ~3) + 4 * len(coords)
    return starts


def update_icon(image: bytearray, identifier: int, data: bytes) -> None:
    record = ARENAS[1][0] + (identifier - STOCK_FIRST) * ROW.size
    _, _, flag, pointer = ROW.unpack_from(image, record)
    old = read_icon(image, pointer)
    require(flag == 1 and len(data) <= len(old) and gvff_end(data) == len(data),
            f"Native control icon {identifier:#x} does not fit its original slot")
    image[pointer:pointer + len(old)] = data.ljust(len(old), b"\0")


def install_control_icons(image: bytearray, donor: bytes, first_wb_icon: int) -> None:
    # The stock Chrome Q artwork has three paths: the background, the level
    # label, and CCR. Keep the complete level label and change only R to B.
    letter_b = shape(read_icon(donor, BLEACH_BYPASS["q"]), 2, 0, 1)
    for level, offset in enumerate(CHROME_LEVEL_ICONS):
        stock = bytes(image[offset:offset + 0x4000])
        commands, flat = paths(stock)[-1]
        first_c, _, letter_r, second_c = split(commands, list(zip(flat[::2], flat[1::2], strict=True)))
        new_commands, new_points = place_glyph(letter_b, letter_r, match_width=True)
        segments = bytes(first_c[0] + new_commands + second_c[0])
        points = first_c[1] + new_points + second_c[1]
        at = path_starts(stock)[-1]
        icon = (stock[:at + 4] + struct.pack("<II", len(segments), 8 * len(points))
                + segments + bytes(4 - len(segments) % 4)
                + b"".join(struct.pack("<ff", *point) for point in points))
        require(paths(icon)[1] == paths(stock)[1], "FX Blue lost the original strength lettering")
        update_icon(image, FX_BLUE_ICON + level, icon)

    # The official A/W outlines share one design across all three surfaces.
    # Resize the canvas and center the original foreground without stretching it.
    for mode, offset in enumerate(WHITE_BALANCE_ICONS):
        original = read_icon(donor, offset)
        for identifier, width, height in ((first_wb_icon + mode * 2, 36, 36),
                                          (first_wb_icon + mode * 2 + 1, 80, 48),
                                          (first_wb_icon + 4 + mode, 60, 30)):
            icon = bytearray(original)
            struct.pack_into("<ff", icon, 0x30, width, -height)
            for index, (start, (commands, coords)) in enumerate(zip(path_starts(original), paths(original), strict=True)):
                x_scale = (width / 60) if index == 0 else (height / 30)
                x_center = 0 if index == 0 else (width - 60 * x_scale) / 2
                values = []
                for x, y in zip(coords[::2], coords[1::2], strict=True):
                    values.extend((x * x_scale + x_center, y * height / 30))
                coord_start = start + 12 + ((len(commands) + 4) & ~3)
                struct.pack_into(f"<{len(coords)}f", icon, coord_start, *values)
            update_icon(image, identifier, icon)

    # The parent menu's value renderer expects a full-width banner, unlike
    # the Q tile. These two assets already have that geometry on the X-T30 III.
    for mode, (source, target) in enumerate(WHITE_BALANCE_SUMMARY):
        icon = read_icon(donor, source)
        record = ARENAS[1][0] + (first_wb_icon + 6 + mode - STOCK_FIRST) * ROW.size
        require(struct.unpack_from("<ff", icon, 0x30) == (150, -42)
                and len(icon) <= 0x500 and not any(image[target:target + len(icon)])
                and not any(image[record:record + ROW.size]), "White balance summary icon does not fit its slot")
        image[target:target + len(icon)] = icon
        ROW.pack_into(image, record, 150, 42, 1, target)


def install_native_film_icons(image: bytearray, donor_path: Path, first_wb_icon: int) -> None:
    raw = read_pinned(donor_path, X30_III_SHA256)
    donor = decode_packed(raw, 0x02B602BC, 0x02B602BC + 0x4A2980)
    big_n = shape(read_icon(donor, NOSTALGIC_LIST), 3)
    small_n = shape(read_icon(donor, NOSTALGIC_LIST), 5)
    letter_r = shape(read_icon(donor, 0x00197978), 7, 6)
    letter_a = shape(read_icon(donor, 0x00196520), 5, 7)
    by_id, old_blobs = {}, {}
    for mode, letters in FILM_LABELS.items():
        for surface, _ in ICON_STYLES:
            record = ARENAS[1][0] + ((ASSETS[mode][surface] & 0xFFFFFF) - STOCK_FIRST) * ROW.size
            width, height, flag, pointer = ROW.unpack_from(image, record)
            require(flag == 1, "Original film slot is not a vector icon")
            old_blobs[pointer] = read_icon(image, pointer)
            cc, big, small = CLASSIC_CHROME[surface]
            template = read_icon(image, cc)
            if letters == "NC":
                icon = redraw(template, {big: big_n})
                native_c = split(*path_object(template)[1:])[small]
                commands, flat = paths(icon)[-1]
                parts = split(commands, list(zip(flat[::2], flat[1::2], strict=True)))
                require(native_c in parts, "NC must retain the original Classic Chrome C outline")
            elif letters == "EB":
                icon = read_icon(donor, BLEACH_BYPASS[surface])
            elif letters == "NN" and surface in ("hud", "pill"):
                icon = read_icon(donor, NOSTALGIC_HUD if surface == "hud" else NOSTALGIC_LIST)
            else:
                glyphs = (big_n, small_n) if letters == "NN" else (letter_r, letter_a)
                icon = redraw(template, {big: glyphs[0], small: glyphs[1]})
            require(struct.unpack_from("<ff", icon, 0x30) == (width, -height),
                    f"Native {letters} icon has the wrong dimensions for {surface}")
            by_id[record] = icon

    first = end = min(old_blobs)
    for pointer, data in sorted(old_blobs.items()):
        require(pointer == ((end + 3) & ~3) and not any(image[end:pointer]),
                "The old film icons are not in their own contiguous region")
        end = pointer + len(data)
    packed = bytearray()
    pointers = {}
    for record, data in by_id.items():
        if data not in pointers:
            packed += bytes(-len(packed) % 4)
            pointers[data] = first + len(packed)
            packed += data
        struct.pack_into("<I", image, record + 8, pointers[data])
    require(len(packed) <= end - first, "Native film icons exceed the original allocation")
    image[first:end] = packed.ljust(end - first, b"\0")
    install_control_icons(image, donor, first_wb_icon)
    verify_icon_lookup(image)
