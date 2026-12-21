"""Integer reference model of the CLARITY pass (matches the C code bit for bit)."""
import numpy as np

def bspline_q8(cell_shift):
    cell = 1 << cell_shift
    out = []
    for o in range(cell):
        t = (o + 0.5) / cell
        w = [(1 - t) ** 3 / 6, (3 * t**3 - 6 * t**2 + 4) / 6, (-3 * t**3 + 3 * t**2 + 3 * t + 1) / 6, t**3 / 6]
        q = [int(round(x * 256)) for x in w]
        q[1] += 256 - sum(q)
        out.append(q)
    return out

def pick_shift(width):
    s = 3
    while (1 << (s + 1)) * 96 <= width and s < 6:
        s += 1
    return s

KQ = (0, 30, 60, 90, 120, 150, -24, -48, -72, -96, -120)   # Q8 gain per stored code (0, +1..+5, -1..-5)

def clarity(Y, code):
    """Y: (rows, width) uint8 luma; returns new luma."""
    H, W = Y.shape
    s = pick_shift(W); cell = 1 << s
    G, GR = (W + cell - 1) >> s, (H + cell - 1) >> s
    # block means (integer, rounded)
    grid = np.zeros((GR, G), np.int64)
    for gy in range(GR):
        for gx in range(G):
            blk = Y[gy*cell:(gy+1)*cell:2, gx*cell:(gx+1)*cell].astype(np.int64)   # every 2nd row
            n = blk.size
            grid[gy, gx] = (blk.sum() + n // 2) // n
    wt = bspline_q8(s)
    k = KQ[code]
    out = Y.astype(np.int64).copy()
    gsh = 5 if s >= 5 else 4                           # blur sampled every 32 px (cell >= 32) or 16 px
    P = 1 << (gsh - 1)                                 # pixel pairs per group
    xs = np.arange(0, W + (1 << gsh), 1 << gsh)
    q = xs - (cell >> 1)
    c0 = (q >> s) - 1
    wh = np.array(wt)[q & (cell - 1)]
    for y in range(H):
        p = y - (cell >> 1)
        g0 = (p >> s) - 1
        wv = wt[p & (cell - 1)]
        rows = [grid[min(max(g0 + i, 0), GR - 1)] for i in range(4)]
        V = sum(wv[i] * rows[i] for i in range(4))        # Q8
        S = np.zeros(len(xs), np.int64)
        for i in range(4):
            S += wh[:, i] * V[np.clip(c0 + i, 0, G - 1)]
        S = (S + 128) >> 8                                 # Q8 blur at the sample points
        for x in range(0, W, 2):
            j, i = x >> gsh, (x >> 1) & (P - 1)
            Bg = (S[j] + S[j + 1] + 256) >> 9                # one gain per group
            km2 = (k * ((Bg * (255 - Bg)) >> 6)) >> 1
            B = ((S[j] * (P - i) + S[j + 1] * i) >> (gsh - 1)) + 128 >> 8
            for t in (0, 1):
                Yv = int(out[y, x + t])
                d = min(max(Yv - B, -64), 63)
                out[y, x + t] = min(max(Yv + ((km2 * 2 * d) >> 16), 0), 255)
    return out.astype(np.uint8)
