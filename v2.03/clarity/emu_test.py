import numpy as np, subprocess, sys, struct
from unicorn import Uc, UC_ARCH_ARM, UC_MODE_THUMB, UC_MODE_ARM, UC_HOOK_CODE
from unicorn.arm_const import *
from model import clarity as model
sys.path.insert(0,'.')
subprocess.run("llvm-objcopy -O binary -j .clarity build/c.elf build/c.bin", shell=True, check=True)
code = open('build/c.bin','rb').read()
sym = {l.split()[-1]: int(l.split()[0],16) for l in subprocess.run(['llvm-nm','build/c.elf'],capture_output=True,text=True).stdout.splitlines()}
ENTRY = sym['clarity_pass']

def run(frame, stride, width, rows, code_val, count_insn=False):
    u = Uc(UC_ARCH_ARM, UC_MODE_ARM)
    u.mem_map(0x00100000, 0x10000); u.mem_write(0x00100000, code)
    u.mem_map(0x014D0000, 0x2000); u.mem_write(0x014D1104, bytes([code_val]))
    BUF = 0x10000000; size = (len(frame) + 0xFFFF) & ~0xFFFF
    u.mem_map(BUF, size); u.mem_write(BUF, frame)
    u.mem_map(0x20000000, 0x10000)
    sp = 0x20000000 + 0x10000 - 0x40
    u.mem_write(0x20000000, b'\xAA' * 0x10000)
    for r, v in ((UC_ARM_REG_R0, BUF), (UC_ARM_REG_R1, stride), (UC_ARM_REG_R2, width), (UC_ARM_REG_R3, rows),
                 (UC_ARM_REG_SP, sp), (UC_ARM_REG_LR, 0x00180000)):
        u.reg_write(r, v)
    u.mem_map(0x00180000, 0x1000)
    n = [0]
    if count_insn:
        u.hook_add(UC_HOOK_CODE, lambda *a: n.__setitem__(0, n[0] + 1))
    u.emu_start(ENTRY | 1, 0x00180000)
    stack = u.mem_read(0x20000000, 0x10000)
    used = 0x10000 - next(i for i in range(0x10000) if stack[i] != 0xAA)
    return bytes(u.mem_read(BUF, len(frame))), n[0], used - 0x40

def make(rng, width, rows, stride, kind):
    Y = np.zeros((rows, width), np.uint8)
    yy, xx = np.mgrid[0:rows, 0:width]
    if kind == 'noise': Y[:] = rng.integers(0, 256, (rows, width))
    elif kind == 'scene':
        base = 128 + 90*np.sin(xx/37.0)*np.cos(yy/53.0) + rng.normal(0, 12, (rows, width))
        base[(xx//97 + yy//61) % 3 == 0] += 60
        Y[:] = np.clip(base, 0, 255)
    elif kind == 'flat': Y[:] = rng.integers(0, 256)
    frame = bytearray(rng.integers(0, 256, rows*stride, dtype=np.uint8).tobytes())
    for y in range(rows):
        for x in range(0, width, 2):
            o = y*stride + 2*x
            frame[o] = Y[y, x]; frame[o+1] = Y[y, x+1]
    return bytes(frame), Y

def luma(frame, stride, width, rows):
    a = np.frombuffer(frame, np.uint8)
    Y = np.zeros((rows, width), np.uint8)
    for y in range(rows):
        r = a[y*stride:y*stride + 2*width].reshape(-1, 4)
        Y[y, 0::2] = r[:, 0]; Y[y, 1::2] = r[:, 1]
    return Y

if __name__ == '__main__':
    rng = np.random.default_rng(7)
    cases = [(64,64,128,'noise',5),(96,70,200,'scene',10),(130,99,264,'scene',3),(1536,80,3072,'scene',7),
             (1600,130,3204,'noise',1),(3072,72,6144,'scene',5),(3200,97,6400,'scene',8),(6240,140,12480,'scene',5),
             (6144,65,12300,'scene',10),(300,64,600,'flat',5),(64,64,128,'scene',0),(62,64,124,'scene',5)]
    for width, rows, stride, kind, c in cases:
        frame, Y = make(rng, width, rows, stride, kind)
        out, _, used = run(frame, stride, width, rows, c)
        got = luma(out, stride, width, rows)
        want = model(Y, c) if (c and width >= 64 and rows >= 64) else Y
        # chroma and padding unchanged
        a, b = np.frombuffer(frame, np.uint8).reshape(rows, stride), np.frombuffer(out, np.uint8).reshape(rows, stride)
        chroma_ok = np.array_equal(a[:, :2*width].reshape(rows, -1, 4)[:, :, 2:], b[:, :2*width].reshape(rows, -1, 4)[:, :, 2:]) and np.array_equal(a[:, 2*width:], b[:, 2*width:])
        ok = np.array_equal(got, want) and chroma_ok
        print(f"{width}x{rows} stride {stride} {kind:5s} code {c:2d}: {'OK' if ok else 'MISMATCH'} changed={int((got != Y).sum())} stack={used}")
        if not ok: sys.exit(1)
