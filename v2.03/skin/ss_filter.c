/* Smooth Skin Effect, faster loops (bit-exact with the v2.02 filter).
 *
 * Same arguments as the v2.02 passes: (base, stride, pixels_per_row, rows), frame words
 * [Y0 | Y1<<8 | Cb<<16 | Cr<<24]. The per-pixel maths is still done by the two v2.02 assembly
 * helpers (skin mask at 0x014B47C0, 5-tap bilateral at 0x014B4864); only the loops change:
 *  - a word whose chroma can never be skin (an exact subset of the mask's zero cases) is
 *    skipped inline, without a helper call and without the delayed-write bookkeeping;
 *  - the vertical pass walks 16 adjacent columns (one 64-byte cache line) per row instead of
 *    one 4-byte column over the whole frame, so each row is fetched once per strip.
 * Integer only: no VFP/NEON (the JPEG task runs with FPEXC.EN = 0).
 */
typedef unsigned int u32;
typedef unsigned char u8;

#define SETTING ((volatile const u8 *)0x014D1104u)
typedef u32 (*mask_fn)(u32 word);
typedef u32 (*bilat_fn)(u32 y, u32 neighbours, u32 weight, u32 t_blend);
#define MASK  ((mask_fn)0x014B47C0u)     /* ARM code: called through a register (BLX) */
#define BILAT ((bilat_fn)0x014B4864u)

static inline int chroma_candidate(u32 w)
{
    u32 cb = (w >> 16) & 0xFF, cr = w >> 24;
    return (cb - 80u) <= 50u && (cr - 129u) <= 46u;
}

__attribute__((section(".text.horiz")))
void ss_pass_horiz_fast(u8 *base, u32 stride, u32 pixels, u32 rows)
{
    int span = (int)(pixels << 1) - 12;
    if (span < 8) return;
    int strong = SETTING[0] == 2;
    u32 tb = strong ? 0x0720 : 0x0514;
    int k = strong ? 8 : 4;
    mask_fn mask = MASK;
    bilat_fn bilat = BILAT;
    for (u32 r = 0; r < rows; r++, base += stride) {
        u8 *p = base + 8, *end = base + span;
        u32 q0 = 0, q1 = 0;
        while (p <= end) {
            u32 w = *(u32 *)p, out = 0;
            if (chroma_candidate(w)) {
                u32 m = mask(w);
                if (m) {
                    u32 o0 = bilat(w & 0xFF, p[-3] | (w & 0xFF00) | (u32)p[-k] << 16 | (u32)p[k] << 24, m & 0xFF, tb);
                    u32 o1 = bilat((w >> 8) & 0xFF, (w & 0xFF) | (u32)p[4] << 8 | (u32)p[1 - k] << 16 | (u32)p[1 + k] << 24,
                                   m >> 8, tb);
                    out = (w & 0xFFFF0000u) | o0 | (o1 << 8);
                }
            } else if ((q0 | q1) == 0) {
                p += 4;
                continue;
            }
            if (q0) *(u32 *)(p - 8) = q0;
            q0 = q1;
            q1 = out;
            p += 4;
        }
        if (q0) *(u32 *)(p - 8) = q0;
        if (q1) *(u32 *)(p - 4) = q1;
    }
}

#define STRIP 16

__attribute__((noinline, section(".text.vhelp")))
u32 vert_word(const u8 *p, u32 w, u32 m, u32 far, u32 stride, u32 tb)
{
    bilat_fn bilat = BILAT;
    u32 a = *(const u32 *)(p - far), b = *(const u32 *)(p - stride);
    u32 c = *(const u32 *)(p + stride), d = *(const u32 *)(p + far);
    u32 lo = (a & 0xFF) | (b & 0xFF) << 8 | (c & 0xFF) << 16 | d << 24;
    u32 hi = (a >> 8 & 0xFF) | (b & 0xFF00) | (c >> 8 & 0xFF) << 16 | (d >> 8) << 24;
    u32 o0 = bilat(w & 0xFF, lo, m & 0xFF, tb);
    u32 o1 = bilat((w >> 8) & 0xFF, hi, m >> 8, tb);
    return (w & 0xFFFF0000u) | o0 | (o1 << 8);
}

__attribute__((section(".text.vert")))
void ss_pass_vert_fast(u8 *base, u32 stride, u32 pixels, u32 rows)
{
    int span = (int)(pixels << 1) - 12;
    if (span < 8) return;
    int nrows = (int)rows - 8;
    if (nrows < 4) return;
    int strong = SETTING[0] == 2;
    u32 tb = strong ? 0x0720 : 0x0514;
    u32 far = strong ? stride * 4 : stride * 2;
    mask_fn mask = MASK;
    u32 ring[4][STRIP];

    for (int c0 = 8; c0 <= span; c0 += 4 * STRIP) {
        int cols = ((span - c0) >> 2) + 1;
        if (cols > STRIP) cols = STRIP;
        for (int s = 0; s < 4; s++)
            for (int j = 0; j < STRIP; j++) ring[s][j] = 0;
        int pending = 0;
        u8 *row = base + c0 + stride * 4;
        for (int i = 0; i < nrows; i++, row += stride) {
            u32 *slot = ring[i & 3];
            u32 any = 0;
            for (int j = 0; j < cols; j++) {
                u8 *p = row + 4 * j;
                u32 w = *(u32 *)p, out = 0;
                if (chroma_candidate(w)) {
                    u32 m = mask(w);
                    if (m) out = vert_word(p, w, m, far, stride, tb);
                }
                if (pending && slot[j]) *(u32 *)(p - stride * 4) = slot[j];
                slot[j] = out;
                any |= out;
            }
            if (any) pending = 4;
            else if (pending) pending--;
        }
        for (int t = 4, i = nrows; t > 0; t--, i++) {
            u32 *slot = ring[i & 3];
            for (int j = 0; j < cols; j++)
                if (slot[j]) *(u32 *)(row + 4 * j - stride * t) = slot[j];
        }
    }
}
