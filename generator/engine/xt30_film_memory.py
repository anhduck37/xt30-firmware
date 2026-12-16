"""Prepare the film simulation memory map in memory for static validation."""

import argparse
import hashlib
import struct
from pathlib import Path


BASE_SHA = "f9a3aa3d669182afa2366397e316cc7ea58340706509ebf706611c0c7ccadfb7"
ARENAS = (
    (0x014B2000, 0x014BC000, 5),
    (0x014BC000, 0x014D0000, 1),
    (0x014D0000, 0x014D2000, 3),
)
MMU_CALL = 0x01134E94
MMU_SET = 0x01134884
HOOK = 0x0126CF4C
HOOK_CAPACITY = 0x70


def mov16(reg: int, immediate: int, *, top: bool = False) -> int:
    opcode = 0xE3400000 if top else 0xE3000000
    return opcode | ((immediate & 0xF000) << 4) | (reg << 12) | (immediate & 0x0FFF)


def branch_link(address: int, target: int) -> int:
    delta = target - address - 8
    if delta % 4 or not -(1 << 25) <= delta < (1 << 25):
        raise ValueError(f"Cannot branch from {address:#x} to {target:#x}")
    return 0xEB000000 | ((delta // 4) & 0xFFFFFF)


def prepare_film_memory(stock: bytes) -> tuple[bytearray, int]:
    if hashlib.sha256(stock).hexdigest() != BASE_SHA:
        raise ValueError("X-T30 stock boot image SHA-256 does not match")
    if any(stock[ARENAS[0][0] : ARENAS[-1][1]]):
        raise ValueError("The film simulation memory area is occupied")
    if any(stock[HOOK : HOOK + HOOK_CAPACITY]):
        raise ValueError("The requested MMU hook area is occupied")

    words = [
        0xE92D4010,  # push {r4, lr}, keeping 8-byte stack alignment at each call
        branch_link(HOOK + 4, MMU_SET),
    ]
    for start, end, permission in ARENAS:
        words.extend((
            0xE3A02000 | permission,
            mov16(0, start & 0xFFFF),
            mov16(0, start >> 16, top=True),
            mov16(1, end & 0xFFFF),
            mov16(1, end >> 16, top=True),
        ))
        words.append(branch_link(HOOK + 4 * len(words), MMU_SET))
    words.append(0xE8BD8010)  # pop {r4, pc}
    hook_code = struct.pack(f"<{len(words)}I", *words)
    if len(hook_code) > HOOK_CAPACITY:
        raise ValueError("The MMU hook does not fit")

    substitutions = [
        (0x00D20120, 0x00591000, 0x005B1000),
        (0x00D20124, 0x014B2000, 0x014D2000),
        (0x00D20128, 0x0063F000, 0x0061F000),
        (0x00F21008, 0x00591000, 0x005B1000),
        (MMU_CALL, branch_link(MMU_CALL, MMU_SET), branch_link(MMU_CALL, HOOK)),
    ]
    for address, reg, before, after in (
        (0x0106FAE8, 3, 0x014B, 0x014D),
        (0x011347D0, 2, 0x0063, 0x0061),
        (0x011347E0, 0, 0x014B, 0x014D),
        (0x01134EC0, 0, 0x014B, 0x014D),
        (0x01134ED8, 0, 0x014B, 0x014D),
    ):
        substitutions.append((address, mov16(reg, before, top=True), mov16(reg, after, top=True)))

    image = bytearray(stock)
    for address, before, after in substitutions:
        actual = struct.unpack_from("<I", stock, address)[0]
        if actual != before:
            raise ValueError(f"Unexpected word at {address:#x}: {actual:#x}")
        struct.pack_into("<I", image, address, after)
    image[HOOK : HOOK + len(hook_code)] = hook_code
    return image, len(hook_code)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock", type=Path)
    args = parser.parse_args()
    try:
        image, hook_size = prepare_film_memory(args.stock.read_bytes())
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")
    print(f"In-memory film map verified. Boot image size {len(image)}, hook size {hook_size}.")


if __name__ == "__main__":
    main()
