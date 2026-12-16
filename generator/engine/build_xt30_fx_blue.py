"""Build a separate, checked FX Blue test pair from the confirmed X-T30 SD build."""

import argparse
import hashlib
from pathlib import Path

from build_xt30_fast_boot import FILM_BOOT_SHA, FILM_PAIR, build, read_pinned, write_pair
from verify_film_sources import X30_III_SHA256
from verify_xt30_film_port import ASPECT_RANGES, NAMES, pack_pair, verify_film_cross_references, verify_text_lookup
from xt30_film_color import film_parameter_rows, verify_color_lookup
from xt30_film_exif import verify_exif
from xt30_film_gamma import CURVES, CURVE_SIZE, verify_gamma
from xt30_film_icons import X3_BOOT_SHA, verify_icon_lookup
from xt30_film_memory import ARENAS
from xt30_film_overlays import verify_overlays
from xt30_fx_blue_core import X3_SHA, install_fx_core, verify_fx_core
from xt30_fx_blue_ui import AVAILABLE, GET, SET, UI_CODE, install_fx_ui, verify_fx_ui
from xt30_build_inputs import OFFICIAL_DIR, REFERENCE_DIR
from xt3_build import X4


WORK = Path(__file__).resolve().parent


def sha(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--film-pair", type=Path, default=FILM_PAIR)
    parser.add_argument("--output-parent", type=Path, default=WORK)
    args = parser.parse_args()
    if not args.output_parent.is_dir():
        parser.error("--output-parent must be an existing directory")
    baseline = read_pinned(args.film_pair / "ffboot.bin", FILM_BOOT_SHA)
    image = bytearray(baseline)
    donor = X4(OFFICIAL_DIR / "FWUP0024.DAT")
    xt3 = read_pinned(REFERENCE_DIR / "xt3-fx-reference.bin", X3_SHA)
    install_fx_core(image, xt3, donor)
    xt3_stock = read_pinned(REFERENCE_DIR / "film-xt3-reference" / "ffboot.bin", X3_BOOT_SHA)
    install_fx_ui(image, xt3, xt3_stock)
    verify_fx_core(image, xt3)
    verify_fx_ui(image)
    print("FX Blue: reference buffers, native OK, settings save/restore, Q assignment and 35 titles checked.")

    xt30_iii = read_pinned(OFFICIAL_DIR / "FWUP0037.DAT", X30_III_SHA256)
    colors = film_parameter_rows(donor.cfg(), xt30_iii.translate(bytes(reversed(range(256)))))
    verify_color_lookup(image, colors)
    verify_gamma(image, baseline[CURVES:CURVES + 34 * CURVE_SIZE])
    verify_text_lookup(image, baseline[NAMES:ARENAS[1][1]], ((UI_CODE, 0x1000),))
    verify_icon_lookup(image)
    verify_exif(image)
    verify_overlays(image)
    verify_film_cross_references(image)
    for address, size in ASPECT_RANGES:
        # The shared property and availability entries have new dispatchers.
        # Their original paths are checked separately by the FX UI test.
        start = address + 4 if address in (GET, SET, AVAILABLE) else address
        if image[start:address + size] != baseline[start:address + size]:
            raise ValueError(f"Aspect-ratio code changed unexpectedly at {address:#x}")
    print("Film regression: four modes, 20 icons, all language entries, tone curves, EXIF and overlays passed in ARM.")

    stock = (REFERENCE_DIR / "xt30-stage01" / "ffboot.bin").read_bytes()
    standard = pack_pair(stock, image)
    standard_dir = args.output_parent / "xt30-fx-blue-save-standard"
    fast_dir = args.output_parent / "xt30-fx-blue-save-fast"
    write_pair(standard_dir, standard)
    fast, _, count = build(standard_dir, sha(standard["ffboot.bin"]), sha(standard["ffinit.bin"]))
    write_pair(fast_dir, fast)
    for name, blob in fast.items():
        if (fast_dir / name).read_bytes() != blob:
            raise ValueError(f"Saved FX test image changed: {name}")
        print(f"{name} {len(blob):,} bytes SHA-256 {sha(blob)}")
    print(f"Fast SD pair: {count} segments and exact restoration verified. Camera test still pending.")


if __name__ == "__main__":
    main()
