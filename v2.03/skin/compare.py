"""Bit-exact comparison: v2.02 assembly Smooth Skin passes vs the new C passes (Unicorn)."""
import random
import struct
import sys

from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ
from unicorn.arm_const import UC_ARM_REG_LR, UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_SP

OLD_H, OLD_V = 0x014B3910, 0x014B8F70
NEW_H, NEW_V = 0x014B3910 | 1, 0x014B8F70 | 1          # Thumb entry points
SETTING = 0x014D1104
BUF = 0x10100000
STOP = 0x10E00000
REGIONS = {"horiz": 0x014B3910, "vhelp": 0x014B5D0C, "vert": 0x014B8F70}
OLD_SIZES = {"horiz": 432, "vert": 516}


def make_cpu(image: bytes, new: bool) -> Uc:
    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    u.mem_map(0, 0x04000000)
    img = bytearray(image)
    if new:
        for name, at in REGIONS.items():
            if name in OLD_SIZES:
                img[at:at + OLD_SIZES[name]] = bytes(OLD_SIZES[name])
            blob = open(f"build/{name}.bin", "rb").read()
            img[at:at + len(blob)] = blob
        import bilat_simd
        sb = bilat_simd.assemble()
        img[bilat_simd.BILAT_AT:bilat_simd.BILAT_LIMIT] = bytes(bilat_simd.BILAT_LIMIT - bilat_simd.BILAT_AT)
        img[bilat_simd.BILAT_AT:bilat_simd.BILAT_AT + len(sb)] = sb
    u.mem_write(0, bytes(img))
    u.mem_map(0x10000000, 0x01000000)
    return u


class L1:
    """32 KiB, 4-way, 64-byte lines, LRU (Cortex-A7 L1 D-cache)."""
    def __init__(self):
        self.sets = [[] for _ in range(128)]
        self.miss = 0

    def access(self, addr: int) -> None:
        line = addr >> 6
        ways = self.sets[line & 127]
        if line in ways:
            ways.remove(line)
        else:
            self.miss += 1
            if len(ways) == 4:
                ways.pop(0)
        ways.append(line)


def run(u: Uc, fn: int, buf: bytes, stride: int, pixels: int, rows: int, level: int, count_reads=False):
    u.mem_write(BUF, buf)
    u.mem_write(SETTING, bytes([level]))
    n = [0]
    cache = L1()
    hooks = [u.hook_add(UC_HOOK_CODE, lambda uc, a, s, d: n.__setitem__(0, n[0] + 1))]
    if count_reads:
        from unicorn import UC_HOOK_MEM_WRITE
        hooks.append(u.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE,
                                lambda uc, acc, a, s, v, d: cache.access(a) if BUF <= a < BUF + 0x800000 else None))
    for reg, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), (BUF, stride, pixels, rows)):
        u.reg_write(reg, v)
    u.reg_write(UC_ARM_REG_SP, 0x10F00000)
    u.reg_write(UC_ARM_REG_LR, STOP)
    u.emu_start(fn, STOP, count=2_000_000_000)
    for h in hooks:
        u.hook_del(h)
    assert u.reg_read(UC_ARM_REG_SP) == 0x10F00000, "stack not balanced"
    if count_reads:
        return bytes(u.mem_read(BUF, len(buf))), (n[0], cache.miss)
    return bytes(u.mem_read(BUF, len(buf))), n[0]


def frame(rng: random.Random, width: int, rows: int, stride: int, kind: str) -> bytes:
    out = bytearray(rng.getrandbits(8) for _ in range(stride * rows))   # padding = random junk
    for y in range(rows):
        for x in range(0, width, 2):
            off = y * stride + x * 2
            if kind == "noise":
                yy, cb, cr = rng.randrange(256), rng.randrange(256), rng.randrange(256)
                y0, y1 = yy, rng.randrange(256)
            else:
                face = (x - width * 0.45) ** 2 / (width * 0.3) ** 2 + (y - rows * 0.5) ** 2 / (rows * 0.4) ** 2 < 1
                if kind == "skin" or (kind == "portrait" and face):
                    base = 150 + int(30 * ((x * 3 + y * 5) % 17 > 12)) - (40 if (x // 7 + y // 5) % 11 == 0 else 0)
                    cb, cr = 105 + rng.randrange(-24, 25), 152 + rng.randrange(-22, 23)
                else:
                    base = (x * 255 // width + y) % 256
                    cb, cr = rng.choice([(128, 128), (90, 120), (140, 100), (110, 140), (100, 170)])
                y0 = max(0, min(255, base + rng.randrange(-12, 13)))
                y1 = max(0, min(255, base + rng.randrange(-12, 13)))
            out[off:off + 4] = bytes([y0, y1, cb, cr])
    return bytes(out)


def main() -> None:
    image = open(sys.argv[1], "rb").read()
    old, new = make_cpu(image, False), make_cpu(image, True)
    rng = random.Random(30)
    cases = []
    for kind in ("portrait", "skin", "noise", "scene"):
        for width, rows, pad in ((256, 48, 0), (190, 37, 24), (512, 96, 64), (64, 16, 0), (66, 13, 8), (128, 9, 0)):
            cases.append((kind, width, rows, width * 2 + pad))
    total = {"old": 0, "new": 0}
    for kind, width, rows, stride in cases:
        buf = frame(rng, width, rows, stride, kind)
        for level in (1, 2):
            a, na = run(old, OLD_H, buf, stride, width, rows, level)
            b, nb = run(new, NEW_H, buf, stride, width, rows, level)
            assert a == b, f"horizontal differs: {kind} {width}x{rows} stride {stride} level {level}"
            a2, na2 = run(old, OLD_V, a, stride, width, rows, level)
            b2, nb2 = run(new, NEW_V, b, stride, width, rows, level)
            assert a2 == b2, f"vertical differs: {kind} {width}x{rows} stride {stride} level {level}"
            changed = sum(1 for i in range(len(buf)) if buf[i] != a2[i])
            total["old"] += na + na2
            total["new"] += nb + nb2
        print(f"  ok {kind:8s} {width:3d}x{rows:<3d} stride {stride:4d}  (pixels changed by filter: {changed})")
    print(f"[PASS] {len(cases) * 2} frames bit-exact; instructions old {total['old']:,} new {total['new']:,} "
          f"({total['old'] / total['new']:.2f}x fewer)")
    # speed on realistic content: full-width band (6240 px = X-T30 width), 32 rows, STRONG
    for kind in ("scene", "portrait"):
        width, rows = 6240, 32
        stride = width * 2
        buf = frame(random.Random(7), width, rows, stride, kind)
        res = {}
        for name, cpu, h, v in (("old", old, OLD_H, OLD_V), ("new", new, NEW_H, NEW_V)):
            a, (n1, m1) = run(cpu, h, buf, stride, width, rows, 2, count_reads=True)
            b, (n2, m2) = run(cpu, v, a, stride, width, rows, 2, count_reads=True)
            res[name] = ((n1 + n2) / (width * rows), m1, m2, b)
        assert res["old"][3] == res["new"][3], f"{kind}: full-width band differs"
        o, nw = res["old"], res["new"]
        print(f"  {kind:8s} 6240x32: instr/pixel {o[0]:.1f} -> {nw[0]:.1f};  L1 misses horiz {o[1]:,} -> {nw[1]:,}, "
              f"vert {o[2]:,} -> {nw[2]:,}  (bit-exact)")


if __name__ == "__main__":
    main()
