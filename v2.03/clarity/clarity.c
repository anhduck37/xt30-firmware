/* CLARITY for X-T30 (Thumb-2, integer only, no VFP/NEON, no division in the pixel loop).
 *
 * Runs on the still YUV422 frame just before JPEG compression (same hook as v2.02 Smooth Skin),
 * words are [Y0 Y1 Cb Cr]. Only luma changes.
 *   blur  = cubic B-spline through the block means of a grid of cells (cell = 2^s, ~width/96),
 *           evaluated every 32 pixels (16 for small images) and linearly in between;
 *           block means use every 2nd row
 *   d     = clamp(Y - blur, -64, 63)
 *   m     = blur * (255 - blur) >> 6           (midtones, max 254)
 *   Y'    = clamp(Y + (2 * km2 * d >> 16))     km2 = (k * m(blur at the group)) >> 1, k = gain (Q8)
 *           (two pixels of a word at once with the ARMv6 16-bit SIMD instructions)
 * The image is processed top to bottom in place; a grid row is computed (from rows that are
 * still unmodified) the first time it is needed and kept in a ring of 4 rows on the stack.
 */
typedef unsigned int u32;
typedef int s32;
typedef unsigned short u16;
typedef unsigned char u8;

#include "wtab.h"
#include <arm_acle.h>

#define SETTING   (*(volatile u8 *)0x014D1104u)
#define GMAX      200          /* grid columns (6240 px / 64 = 98, 4416 px / 32 = 138) */

static const short KQ[11] = {0, 30, 60, 90, 120, 150, -24, -48, -72, -96, -120};

__attribute__((section(".text.cdiv"), noinline))
static u32 udiv(u32 n, u32 d)
{
    u32 q = 0, r = 0;
    for (int i = 31; i >= 0; i--) {
        r = (r << 1) | ((n >> i) & 1u);
        if (r >= d) { r -= d; q |= 1u << i; }
    }
    return q;
}

__attribute__((section(".text.cgrid"), noinline))
static void grid_row(const u8 *buf, u32 stride, u32 width, u32 rows, u32 s, u32 g, u32 G, u8 *out)
{
    u32 cell = 1u << s, y0 = g << s, y1 = y0 + cell;
    if (y1 > rows) y1 = rows;
    for (u32 c = 0; c < G; c++) {
        u32 x0 = c << s, x1 = x0 + cell, sum = 0;
        if (x1 > width) x1 = width;
        for (u32 y = y0; y < y1; y += 2) {                 /* every 2nd row is enough for a mean */
            const u32 *p = (const u32 *)(buf + y * stride + (x0 << 1));
            u32 nw = (x1 - x0) >> 1, i = 0;
            for (; i + 4 <= nw; i += 4) {
                sum = __builtin_arm_usada8(p[i] & 0xFFFFu, 0, sum);
                sum = __builtin_arm_usada8(p[i + 1] & 0xFFFFu, 0, sum);
                sum = __builtin_arm_usada8(p[i + 2] & 0xFFFFu, 0, sum);
                sum = __builtin_arm_usada8(p[i + 3] & 0xFFFFu, 0, sum);
            }
            for (; i < nw; i++) sum = __builtin_arm_usada8(p[i] & 0xFFFFu, 0, sum);
        }
        u32 n = (x1 - x0) * ((y1 - y0 + 1) >> 1);
        out[c] = (u8)((n == (cell << (s - 1))) ? (sum + (n >> 1)) >> ((s << 1) - 1) : udiv(sum + (n >> 1), n));
    }
}

static inline s32 clampi(s32 v, s32 lo, s32 hi) { return v < lo ? lo : v > hi ? hi : v; }

/* horizontal B-spline of the V row at pixel x, Q8; V is padded with 2 copies at each end */
static inline u32 sample(const u16 *Vp, const u8 *wt, u32 s, u32 half, u32 mask, u32 x)
{
    s32 q = (s32)x - (s32)half;
    const u16 *v = Vp + ((q >> (s32)s) + 1);          /* = V[c0] with c0 = floor(q/cell) - 1 */
    const u8 *wh = wt + 3 * ((u32)q & mask);
    u32 h0 = wh[0], h2 = wh[1], h3 = wh[2], h1 = 256 - h0 - h2 - h3;
    return (h0 * v[0] + h1 * v[1] + h2 * v[2] + h3 * v[3] + 128u) >> 8;
}

/* blur sampled every 16/32 px (Q8), walked left to right; pixels between are linear */
__attribute__((section(".text.crow"), noinline))
static void apply_row(u8 *row, const u16 *Vp, const u8 *wt, u32 s, u32 half, u32 mask, u32 width, s32 k)
{
        u32 gsh = s >= 5 ? 5 : 4, G2 = 1u << gsh, P = G2 >> 1;
        u32 Sprev = sample(Vp, wt, s, half, mask, 0);
        for (u32 x0 = 0; x0 < width; x0 += G2) {
            u32 Snext = sample(Vp, wt, s, half, mask, x0 + G2);
            u32 *w = (u32 *)(row + (x0 << 1));
            u32 n = (width - x0) >> 1;
            if (n > P) n = P;
            s32 Bq = (s32)(Sprev << (gsh - 1)), step = (s32)Snext - (s32)Sprev;
            s32 rnd = 128 << (gsh - 1), sh = 7 + gsh;
            s32 Bg = (s32)((Sprev + Snext + 256) >> 9);          /* one gain per group */
            s32 km2 = (k * ((Bg * (255 - Bg)) >> 6)) >> 1;        /* |km2| <= 19050: fits 16 bits */
            for (u32 i = 0; i < n; i++, Bq += step) {
                u32 B = (u32)((Bq + rnd) >> sh);
                u32 BB = B | (B << 16);
                u32 v = w[i];
                u32 t = __uxtb16(v), u = __uxtb16(__ror(v, 8));   /* [Y0, Cb], [Y1, Cr] */
                u32 pair = (t & 0xFFFFu) | (u << 16);              /* [Y0, Y1] */
                int16x2_t d = __ssat16(__ssub16(pair, BB), 7);     /* clamp(Y - B, -64, 63) */
                d = __sadd16(d, d);
                s32 p0 = __smulbb((u32)km2, d), p1 = __smulbt((u32)km2, d);
                u32 delta = ((u32)p1 & 0xFFFF0000u) | (((u32)(p0 >> 16)) & 0xFFFFu);
                u32 r = __usat16(__sadd16(pair, delta), 8);
                r |= r >> 8;                                        /* [Y0', Y1'] -> bytes 0, 1 */
                w[i] = (v & 0xFFFF0000u) | (r & 0xFFFFu);
            }
            Sprev = Snext;
        }
}

/* vertical B-spline of 4 grid rows -> V (Q8), padded with 2 copies at each end */
__attribute__((section(".text.cv"), noinline))
static void make_v(u16 *Vp, const u8 *const gr[4], const u8 *wv, u32 G)
{
    u32 v0 = wv[0], v2 = wv[1], v3 = wv[2], v1 = 256 - v0 - v2 - v3;
    u16 *V = Vp + 2;
    for (u32 c = 0; c < G; c++)
        V[c] = (u16)(v0 * gr[0][c] + v1 * gr[1][c] + v2 * gr[2][c] + v3 * gr[3][c]);
    Vp[0] = Vp[1] = V[0];
    for (u32 c = G; c < G + 4; c++) V[c] = V[G - 1];
}

__attribute__((section(".text.clarity")))
void clarity_pass(u8 *buf, u32 stride, u32 width, u32 rows)
{
    u32 code = SETTING;
    if (code == 0 || code > 10 || width < 64 || rows < 64 || (width & 1)) return;
    s32 k = KQ[code];
    u32 s = 3;
    while (s < 6 && (96u << (s + 1)) <= width) s++;
    u32 cell = 1u << s, half = cell >> 1, mask = cell - 1;
    u32 G = (width + mask) >> s, GR = (rows + mask) >> s;
    if (G > GMAX) return;
    const u8 *wt = WTAB + WTAB_OFF(s);
    u8 ring[4][GMAX];
    s32 tag[4] = {-1, -1, -1, -1};
    u16 Vp[GMAX + 8];

    for (u32 y = 0; y < rows; y++) {
        s32 p = (s32)y - (s32)half;
        s32 g0 = (p >> (s32)s) - 1;
        const u8 *wv = wt + 3 * ((u32)p & mask);
        const u8 *gr[4];
        for (int i = 0; i < 4; i++) {
            s32 g = clampi(g0 + i, 0, (s32)GR - 1);
            int slot = g & 3;
            if (tag[slot] != g) { grid_row(buf, stride, width, rows, s, (u32)g, G, ring[slot]); tag[slot] = g; }
            gr[i] = ring[slot];
        }
        make_v(Vp, gr, wv, G);

        apply_row(buf + y * stride, Vp, wt, s, half, mask, width, k);
    }
}
