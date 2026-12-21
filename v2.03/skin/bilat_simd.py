"""SIMD (ARMv6 media, integer-only) replacement of the v2.02 5-tap bilateral helper, same ABI and output."""
from keystone import Ks, KS_ARCH_ARM, KS_MODE_ARM
BILAT_AT = 0x014B4864
BILAT_LIMIT = 0x014B4900          # end of RX_HELPER
RECIP_LUT = 0x014AE47C

SRC = f"""
    cmp r2, #0
    bxeq lr
    push {{r4, r5, r6, r7}}
    and r4, r3, #0xff
    orr r5, r0, r0, lsl #8
    orr r5, r5, r5, lsl #16
    uqsub8 r6, r1, r5
    uqsub8 r7, r5, r1
    orr r6, r6, r7
    orr r7, r4, r4, lsl #8
    orr r7, r7, r7, lsl #16
    uqsub8 r6, r7, r6
    mov r7, #0
    usad8 r7, r6, r7
    add r7, r7, r4
    uxtb16 r5, r6
    uxtb16 ip, r1
    smuad r5, r5, ip
    uxtb16 r6, r6, ror #8
    uxtb16 ip, r1, ror #8
    smlad r5, r6, ip, r5
    mla r5, r4, r0, r5
    movw ip, #{RECIP_LUT & 0xFFFF:#x}
    movt ip, #{RECIP_LUT >> 16:#x}
    lsl r7, r7, #1
    ldrh r7, [ip, r7]
    mul r5, r5, r7
    add r5, r5, #0x8000
    lsr r5, r5, #16
    lsr r3, r3, #8
    mul r2, r2, r3
    rsb r3, r2, #64
    mul r0, r0, r3
    mla r0, r2, r5, r0
    add r0, r0, #32
    lsr r0, r0, #6
    pop {{r4, r5, r6, r7}}
    bx lr
"""


def assemble() -> bytes:
    enc, _ = Ks(KS_ARCH_ARM, KS_MODE_ARM).asm(SRC, BILAT_AT)
    blob = bytes(enc)
    assert BILAT_AT + len(blob) <= BILAT_LIMIT, len(blob)
    return blob


if __name__ == "__main__":
    import itertools, random, struct
    from unicorn import Uc, UC_ARCH_ARM, UC_MODE_ARM
    from unicorn.arm_const import UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3, UC_ARM_REG_LR, UC_ARM_REG_SP
    img = open("/home/claude/work/v202_full.bin", "rb").read()
    blob = assemble()
    print("new helper", len(blob), "bytes (old 156)")
    def cpu(new):
        u = Uc(UC_ARCH_ARM, UC_MODE_ARM); u.mem_map(0, 0x04000000); u.mem_write(0, img)
        if new:
            u.mem_write(BILAT_AT, bytes(BILAT_LIMIT - BILAT_AT)); u.mem_write(BILAT_AT, blob)
        u.mem_map(0x10000000, 0x100000); return u
    old, new = cpu(False), cpu(True)
    def call(u, y, n, w, tb):
        for r, v in zip((UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3), (y, n, w, tb)): u.reg_write(r, v)
        u.reg_write(UC_ARM_REG_SP, 0x10080000); u.reg_write(UC_ARM_REG_LR, 0x10010000)
        u.emu_start(BILAT_AT, 0x10010000, count=1000)
        assert u.reg_read(UC_ARM_REG_SP) == 0x10080000
        return u.reg_read(UC_ARM_REG_R0)
    rng = random.Random(1); count = 0
    tests = []
    for tb in (0x0720, 0x0514):
        for w in range(0, 9):
            for _ in range(2500):
                y = rng.randrange(256)
                n = [max(0, min(255, y + rng.randrange(-40, 41))) if rng.random() < .8 else rng.randrange(256) for _ in range(4)]
                tests.append((y, n[0] | n[1] << 8 | n[2] << 16 | n[3] << 24, w, tb))
        for y in (0, 1, 127, 128, 254, 255):
            for n in (0, 0xFFFFFFFF, 0x80808080, 0x00FF00FF, y * 0x01010101):
                for w in (1, 8):
                    tests.append((y, n, w, tb))
    for t in tests:
        a, b = call(old, *t), call(new, *t)
        assert a == b, (t, a, b)
        count += 1
    print(f"[PASS] SIMD bilateral == v2.02 bilateral on {count:,} inputs (both strengths, all weights, edge values)")
