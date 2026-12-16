"""Check local color sources for the X-T30 film simulation port."""

import argparse
import hashlib
import sys
from pathlib import Path


sys.path.insert(0, str(Path(__file__).parent / "xt3-cfw" / "tools"))
from xt3_build import BuildError, X4, decode_packed


X30_III_SHA256 = "8a32087606b1ded920458042528054b3b0416fbb04873e6840cfde031abd0d79"
COLOR_CHECKS = (
    ("Classic Negative matrix", 0x0A156, 0x066AEF2, 18),
    ("ETERNA Bleach Bypass matrix", 0x0A168, 0x066AF04, 18),
    ("Classic Negative chroma", 0x0A468, 0x066B324, 8),
    ("ETERNA Bleach Bypass chroma", 0x0A470, 0x066B32C, 8),
    ("Classic Negative hue table", 0x0A630, 0x066B69C, 48),
    ("ETERNA Bleach Bypass parameters", 0x0AFE0, 0x066C24C, 24),
)


def read_range(data: bytes, offset: int, size: int) -> bytes:
    block = data[offset : offset + size]
    if len(block) != size:
        raise ValueError(f"Missing {size} bytes at {offset:#x}")
    return block


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("x_t4", type=Path)
    parser.add_argument("x_t30_iii", nargs="?", type=Path)
    args = parser.parse_args()

    try:
        x4 = X4(args.x_t4)
        cfg = x4.cfg()
        x4_gamma = read_range(x4.src("x4obj5"), 0x006E9C14, 27 * 76)
        for _, offset, _, size in COLOR_CHECKS:
            read_range(cfg, offset, size)
        print("X-T4 2.12: input hash, decoded object hash and color offsets checked.")

        if args.x_t30_iii is None:
            return

        raw = args.x_t30_iii.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        if digest != X30_III_SHA256:
            raise ValueError(f"X-T30 III 1.10 SHA-256 mismatch: {digest}")
        plain = raw.translate(bytes(reversed(range(256))))
        for name, x4_offset, x30_offset, size in COLOR_CHECKS:
            if read_range(cfg, x4_offset, size) != read_range(plain, x30_offset, size):
                raise ValueError(f"Color data differs between donors: {name}")

        start = 0x09C02BC
        obj = decode_packed(raw, start, start + 0x7BD1AE)
        gamma = read_range(obj, 0x00BF6CB8, 34 * 76)
        if not gamma.startswith(x4_gamma):
            raise ValueError("The first 27 gamma entries differ between donors")
        print("X-T30 III 1.10: hash, six color comparisons and 27 gamma entries checked.")
    except (BuildError, OSError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
