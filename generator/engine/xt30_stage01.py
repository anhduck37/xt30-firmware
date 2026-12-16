"""Verify and repack the pinned FujiMod recovery ZIP for an X-T30 (2.01)."""

import argparse
import hashlib
import struct
import tempfile
import zipfile
import zlib
from pathlib import Path


# The FujiMod build matches both published hashes. Its ffboot.bin is 0x03CB7000
# bytes, correcting the size printed in docs/00-inputs.md.
INPUTS = {
    "ffboot.bin": (
        0x03CB7000,
        "f9a3aa3d669182afa2366397e316cc7ea58340706509ebf706611c0c7ccadfb7",
    ),
    "ffinit.bin": (
        40_808,
        "40afeb6b26e934faeb679078518ae07ce859c973ecc81c04649bfff2f0eb8522",
    ),
}
HEADER_OFFSET = 0x4784
HEADER = struct.Struct("<III")
STAGE01_ALLOCATION = 0x03CC0000
IMAGE_LIMIT = 0x03CCA000


def read_recovery(path: Path) -> dict[str, bytes]:
    files = {}
    with zipfile.ZipFile(path) as archive:
        entries = archive.infolist()
        for name, (expected_size, expected_sha) in INPUTS.items():
            matches = [entry for entry in entries if entry.filename == name]
            if len(matches) != 1:
                raise ValueError(f"ZIP must contain exactly one root entry named {name}")
            entry = matches[0]
            if entry.file_size != expected_size:
                raise ValueError(f"{name}: size {entry.file_size}, expected {expected_size}")
            data = archive.read(entry)
            digest = hashlib.sha256(data).hexdigest()
            if len(data) != expected_size or digest != expected_sha:
                raise ValueError(f"{name}: SHA-256 {digest}, expected {expected_sha}")
            files[name] = data
    return files


def repack_loader(boot: bytes, loader: bytes) -> bytes:
    if not 0 < len(boot) <= min(IMAGE_LIMIT, STAGE01_ALLOCATION):
        raise ValueError("ffboot.bin exceeds the stage 01 allocation or image limit")

    crc = zlib.crc32(boot)
    old_length, old_crc, old_allocation = HEADER.unpack_from(loader, HEADER_OFFSET)
    if (old_length, old_crc) != (len(boot), crc) or old_allocation < old_length:
        raise ValueError("The original ffinit.bin header does not match ffboot.bin")

    header = HEADER.pack(len(boot), crc, STAGE01_ALLOCATION)
    return loader[:HEADER_OFFSET] + header + loader[HEADER_OFFSET + HEADER.size :]


def write_pair(output: Path, files: dict[str, bytes]) -> None:
    if output.exists():
        raise FileExistsError(f"Choose a new output directory: {output}")
    with tempfile.TemporaryDirectory(dir=output.parent) as staging:
        pair = Path(staging) / "pair"
        pair.mkdir()
        for name, data in files.items():
            (pair / name).write_bytes(data)
        pair.rename(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recovery_zip", type=Path)
    parser.add_argument("output", type=Path, nargs="?", help="New directory for the pair. Omit to verify only.")
    args = parser.parse_args()

    try:
        files = read_recovery(args.recovery_zip)
        base_loader = files["ffinit.bin"]
        files["ffinit.bin"] = repack_loader(files["ffboot.bin"], base_loader)
        if args.output is not None:
            write_pair(args.output.resolve(), files)
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, struct.error) as error:
        parser.exit(1, f"Error: {error}\n")

    print("Both recovery input hashes match the specification.")
    print("Loader header: length=0x%08X CRC-32=0x%08X allocation=0x%08X" %
          HEADER.unpack_from(files["ffinit.bin"], HEADER_OFFSET))
    if args.output is not None:
        for name, data in files.items():
            print(f"{hashlib.sha256(data).hexdigest()}  {name}")
        print(f"Stage 01 files: {args.output.resolve()}")


if __name__ == "__main__":
    main()
