/* X-T30 SD loader add-on: read FujiMod-style recipes from the card at power-on.
 *
 * Runs inside ffinit.bin after ffboot.bin has been loaded and its checksum verified, just before
 * the jump into the firmware. Uses only the boot ROM file API the loader already uses
 * (open / read / close through the table at 0xFFF14780). It never writes to the card or flash.
 *
 * For n = 1..CAP it opens RECIPES\nn.JSN (other spellings tried until one works), parses the flat
 * FujiMod JSON (plus "overrides": {"xprocessor4": {...}}) and writes into the firmware RAM image:
 *   - the recipe name (UTF-16) into name slot k
 *   - a 16-byte record of SET row indices into record slot k
 *   - the LOAD RECIPE list END marker after the last loaded recipe
 *   - a status text into the NONE row
 * If no recipe file is found, the built-in recipes stay untouched.
 *
 * Freestanding: no libc, no division, no floating point.
 */
#include "recipe_tables.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

typedef int (*open_fn)(void *fh, const char *name, int mode);
typedef int (*read_fn)(void *fh, void *dst, u32 size, u32 *done);
typedef int (*close_fn)(void *fh);

struct rom_table {          /* 0xFFF14780 */
    u32 unused0, image_size, image_csum, workspace, mount, open, read, close;
};

#define FH_OFFSET   0x240
#define BUF_ADDR    0x03DC0000u
#define BUF_SIZE    0x2000u

struct recipe {
    char name[48];
    int have_film, film;            /* index into film table */
    int dr, wb, kelvin;
    int shift_r, shift_b;
    int hl2, sh2;                   /* tone * 2 */
    int color, sharp, nr;
    int grain, grain_large, cce, fx_blue, skin, skin_desc;
};

/* ---- tiny helpers ---------------------------------------------------------------------------- */
static int lower(int c) { return (c >= 'A' && c <= 'Z') ? c + 32 : c; }

static int ieq(const char *a, int alen, const char *b)
{
    int i = 0;
    for (; i < alen && b[i]; i++)
        if (lower((u8)a[i]) != lower((u8)b[i])) return 0;
    return i == alen && b[i] == 0;
}

static int lookup(const char *s, int len, const char *const *names, int count)
{
    for (int i = 0; i < count; i++)
        if (ieq(s, len, names[i])) return i;
    return -1;
}

static int contains_ci(const char *s, int len, const char *needle)
{
    for (int i = 0; i < len; i++) {
        int j = 0;
        while (needle[j] && i + j < len && lower((u8)s[i + j]) == needle[j]) j++;
        if (!needle[j]) return 1;
    }
    return 0;
}

/* ---- JSON scanner ------------------------------------------------------------------------------ */
struct scan { const char *p, *end; int bad; };

static void ws(struct scan *s)
{
    while (s->p < s->end && (*s->p == ' ' || *s->p == '\t' || *s->p == '\r' || *s->p == '\n' || *s->p == ','))
        s->p++;
}

/* string token: returns start/len without quotes (escapes kept raw, \" skipped) */
static int str(struct scan *s, const char **out)
{
    if (s->p >= s->end || *s->p != '"') { s->bad = 1; return 0; }
    const char *b = ++s->p;
    while (s->p < s->end && *s->p != '"') {
        if (*s->p == '\\') s->p++;
        s->p++;
    }
    if (s->p >= s->end) { s->bad = 1; return 0; }
    *out = b;
    return (int)(s->p++ - b);
}

/* number: returns value*2 (so 1.5 -> 3); fractional part other than .5 is rounded down */
static int num2(struct scan *s)
{
    int neg = 0, v = 0, half = 0;
    if (s->p < s->end && (*s->p == '-' || *s->p == '+')) neg = (*s->p++ == '-');
    if (s->p >= s->end || *s->p < '0' || *s->p > '9') { s->bad = 1; return 0; }
    while (s->p < s->end && *s->p >= '0' && *s->p <= '9') {
        if (v < 100000) v = v * 10 + (*s->p - '0');
        s->p++;
    }
    if (s->p < s->end && *s->p == '.') {
        s->p++;
        if (s->p < s->end && *s->p >= '5' && *s->p <= '9') half = 1;
        while (s->p < s->end && *s->p >= '0' && *s->p <= '9') s->p++;
    }
    v = v * 2 + half;
    return neg ? -v : v;
}

static void skip_value(struct scan *s)
{
    const char *t;
    ws(s);
    if (s->p >= s->end) { s->bad = 1; return; }
    char c = *s->p;
    if (c == '"') { str(s, &t); return; }
    if (c == '{' || c == '[') {
        int depth = 0;
        while (s->p < s->end) {
            if (*s->p == '"') { str(s, &t); continue; }
            if (*s->p == '{' || *s->p == '[') depth++;
            if (*s->p == '}' || *s->p == ']') { depth--; if (depth == 0) { s->p++; return; } }
            s->p++;
        }
        s->bad = 1;
        return;
    }
    while (s->p < s->end && *s->p != ',' && *s->p != '}' && *s->p != ']') s->p++;
}

static int clampi(int v, int lo, int hi) { return v < lo ? lo : v > hi ? hi : v; }

static void parse_object(struct scan *s, struct recipe *r, int depth);

enum { K_NAME, K_FILM, K_DR, K_WB, K_GRAIN, K_GSIZE, K_CCE, K_FXB, K_SKIN, K_DESC,
       K_KELVIN, K_RED, K_BLUE, K_HL, K_SH, K_COLOR, K_SHARP, K_NR, K_OVR, K_XP4, K_COUNT };
static const char *const keys[K_COUNT] = {
    "name", "film_simulation", "dynamic_range", "white_balance", "grain_roughness", "grain_size",
    "color_chrome_effect", "color_chrome_fx_blue", "smooth_skin", "description",
    "wb_kelvin", "white_balance_red", "white_balance_blue", "highlight", "shadow", "color",
    "sharpness", "high_iso_nr", "overrides", "xprocessor4",
};

static void apply_key(struct scan *s, struct recipe *r, const char *k, int klen, int depth)
{
    const char *v;
    int ki = lookup(k, klen, keys, K_COUNT);
    ws(s);
    if (*s->p == '{') {
        if ((depth == 0 && ki == K_OVR) || (depth == 1 && ki == K_XP4)) parse_object(s, r, depth + 1);
        else skip_value(s);
        return;
    }
    if (depth == 1 || ki < 0) { skip_value(s); return; }
    if (*s->p == '"') {
        int vlen = str(s, &v);
        if (s->bad || ki >= K_KELVIN) return;
        if (ki == K_NAME) {
            if (depth) return;
            int n = 0;
            for (int i = 0; i < vlen && n < 47; i++)
                if ((u8)v[i] >= 0x20 && (u8)v[i] < 0x7F && v[i] != '\\') r->name[n++] = v[i];
            if (n >= 16 && ieq(r->name + n - 16, 16, " (Fuji X Weekly)")) n -= 16;
            if (n > NAME_CHARS) n = NAME_CHARS;
            r->name[n] = 0;
            return;
        }
        if (ki == K_DESC) { r->skin_desc = contains_ci(v, vlen, "smooth skin weak"); return; }
        if (ki == K_GSIZE) { r->grain_large = ieq(v, vlen, "large"); return; }
        if (ki == K_FILM) { int i = lookup(v, vlen, film_names, FILM_COUNT); r->have_film = i >= 0; r->film = i; return; }
        const char *const *names = ki == K_DR ? dr_names : ki == K_WB ? wb_names : level_names;
        int count = ki == K_DR ? 4 : ki == K_WB ? WB_COUNT : 3;
        int i = lookup(v, vlen, names, count);
        if (i < 0) return;
        int *dst = ki == K_DR ? &r->dr : ki == K_WB ? &r->wb : ki == K_GRAIN ? &r->grain :
                   ki == K_CCE ? &r->cce : ki == K_FXB ? &r->fx_blue : &r->skin;
        *dst = i;
        return;
    }
    if ((*s->p >= '0' && *s->p <= '9') || *s->p == '-' || *s->p == '+') {
        int n2 = num2(s);
        int n = n2 < 0 ? -((-n2) >> 1) : (n2 >> 1);
        switch (ki) {
        case K_KELVIN: r->kelvin = n; break;
        case K_RED: r->shift_r = clampi(n, -9, 9); break;
        case K_BLUE: r->shift_b = clampi(n, -9, 9); break;
        case K_HL: r->hl2 = clampi(n2, -4, 8); break;
        case K_SH: r->sh2 = clampi(n2, -4, 8); break;
        case K_COLOR: r->color = clampi(n, -4, 4); break;
        case K_SHARP: r->sharp = clampi(n, -4, 4); break;
        case K_NR: r->nr = clampi(n, -4, 4); break;
        default: break;
        }
        return;
    }
    skip_value(s);
}

static void parse_object(struct scan *s, struct recipe *r, int depth)
{
    const char *k;
    ws(s);
    if (s->p >= s->end || *s->p != '{') { s->bad = 1; return; }
    s->p++;
    for (;;) {
        ws(s);
        if (s->p >= s->end) { s->bad = 1; return; }
        if (*s->p == '}') { s->p++; return; }
        int klen = str(s, &k);
        if (s->bad) return;
        ws(s);
        if (s->p >= s->end || *s->p != ':') { s->bad = 1; return; }
        s->p++;
        apply_key(s, r, k, klen, depth);
        if (s->bad) return;
    }
}

/* ---- conversion to SET rows ---------------------------------------------------------------- */
static int kelvin_row_for(int k)
{
    int best = 0, bestd = 0x7FFFFFFF;
    for (int i = 0; i < 31; i++) {
        int d = k - kelvin_values[i];
        if (d < 0) d = -d;
        if (d < bestd) { bestd = d; best = i; }
    }
    return kelvin_rows[best];
}

static int build_record(const struct recipe *r, u8 *rec)
{
    if (!r->have_film || !r->name[0]) return 0;
    int grain = r->grain;
    if (grain && r->grain_large) grain = 2;
    int skin = r->skin;
    if (!skin && r->skin_desc) skin = 1;
    rec[0] = film_sel[r->film];
    rec[1] = film_row[r->film];
    rec[2] = dr_rows[r->dr];
    rec[3] = wb_rows[r->wb];
    rec[4] = (r->wb == WB_KELVIN) ? (u8)kelvin_row_for(r->kelvin ? r->kelvin : 5500) : 0xFF;
    rec[5] = shift_r_rows[r->shift_r + 9];
    rec[6] = shift_b_rows[r->shift_b + 9];
    rec[7] = hl_rows[r->hl2 + 4];
    rec[8] = sh_rows[r->sh2 + 4];
    rec[9] = color_rows[r->color + 4];
    rec[10] = sharp_rows[r->sharp + 4];
    rec[11] = nr_rows[r->nr + 4];
    rec[12] = grain_rows[grain];
    rec[13] = cce_rows[r->cce];
    rec[14] = (u8)r->fx_blue;
    rec[15] = (u8)skin;
    return 1;
}

/* ---- firmware RAM writers ---------------------------------------------------------------------- */
static void put_utf16(u32 addr, const char *s, int max)
{
    u16 *d = (u16 *)addr;
    int i = 0;
    for (; s[i] && i < max; i++) d[i] = (u8)s[i];
    d[i] = 0;
}

static char *put_dec(char *p, int v)
{
    if (v >= 10) *p++ = (char)('0' + (v >= 60 ? 6 : v >= 50 ? 5 : v >= 40 ? 4 : v >= 30 ? 3 : v >= 20 ? 2 : 1));
    int t = v;
    while (t >= 10) t -= 10;
    *p++ = (char)('0' + t);
    return p;
}

static void set_status(const char *word, int count, int err)
{
    char buf[40];
    char *p = buf;
    const char *q = "NONE (";
    while (*q) *p++ = *q++;
    while (*word) *p++ = *word++;
    p = put_dec(p, count);
    q = err ? " +ERR)" : ")";
    while (*q) *p++ = *q++;
    *p = 0;
    put_utf16(NONE_TEXT, buf, STATUS_CHARS);
}

static void name_into(char *dst, const char *pattern, int n)
{
    int i = 0;
    for (; pattern[i]; i++) {
        char c = pattern[i];
        if (c == '#') { int t = n, tens = 0; while (t >= 10) { t -= 10; tens++; } c = (char)('0' + tens); dst[i] = c; continue; }
        if (c == '@') { int t = n; while (t >= 10) t -= 10; c = (char)('0' + t); }
        dst[i] = c;
    }
    dst[i] = 0;
}

static const char *const patterns[] = { "RECIPES\\#@.JSN", "R#@.JSN" };
static const char *const dir_paths[] = { "RECIPES", "\\RECIPES" };
#define DIR_BUF   0x03DC2000u
#define NAME_LIST 0x03DC4000u

struct ctx { open_fn op; read_fn rd; close_fn cl; u8 *fh; int count, bad; };

static u32 le32(const u8 *p) { return p[0] | p[1] << 8 | p[2] << 16 | (u32)p[3] << 24; }

/* open + read + parse + store one recipe; returns 0 = not found, 1 = handled */
static int load_one(struct ctx *c, const char *path)
{
    if (c->op(c->fh, path, 1) != 0) return 0;
    u32 size = le32(c->fh + 0x10), high = le32(c->fh + 0x14);
    u32 *done = (u32 *)(c->fh + 0x50);
    int ok = 0;
    if (size > 2 && size <= BUF_SIZE - 512 && high == 0) {
        *done = 0;
        if (c->rd(c->fh, (void *)BUF_ADDR, size, done) == 0 && *done == size) ok = 1;
    }
    c->cl(c->fh);
    struct recipe r;
    u8 *zr = (u8 *)&r;
    for (u32 i = 0; i < sizeof r; i++) zr[i] = 0;
    r.dr = DR_DEFAULT;
    struct scan s = { (const char *)BUF_ADDR, (const char *)BUF_ADDR + size, 0 };
    if (ok) parse_object(&s, &r, 0);
    u8 rec[16];
    if (!ok || s.bad || !build_record(&r, rec)) { c->bad++; return 1; }
    u8 *dst = (u8 *)(RECORDS + c->count * 16);
    for (int i = 0; i < 16; i++) dst[i] = rec[i];
    put_utf16(NAMES + c->count * NAME_STRIDE, r.name, NAME_CHARS);
    c->count++;
    return 1;
}

/* list *.JSN from the raw FAT directory, if the ROM lets us open the folder as a file */
static int list_dir(struct ctx *c, int *found)
{
    for (int d = 0; d < 2; d++) {
        if (c->op(c->fh, dir_paths[d], 1) != 0) continue;
        u32 *done = (u32 *)(c->fh + 0x50);
        u32 size = le32(c->fh + 0x10);
        if (size == 0 || size > BUF_SIZE) size = BUF_SIZE;
        *done = 0;
        int r = c->rd(c->fh, (void *)DIR_BUF, size, done);
        c->cl(c->fh);
        u32 n = *done;
        if (n > BUF_SIZE) n = BUF_SIZE;
        if (r != 0 && n == 0) continue;
        char *list = (char *)NAME_LIST;
        int names = 0;
        for (u32 off = 0; off + 32 <= n && names < CAP; off += 32) {
            const u8 *e = (const u8 *)DIR_BUF + off;
            if (e[0] == 0) break;
            if (e[0] == 0xE5 || e[0] == '.' || e[11] == 0x0F || (e[11] & 0x18)) continue;
            if (e[8] != 'J' || e[9] != 'S' || e[10] != 'N') continue;
            char *p = list + names * 24;
            const char *pre = "RECIPES\\";
            while (*pre) *p++ = *pre++;
            for (int i = 0; i < 8 && e[i] != ' '; i++) *p++ = (char)e[i];
            *p++ = '.'; *p++ = 'J'; *p++ = 'S'; *p++ = 'N'; *p = 0;
            names++;
        }
        if (names == 0) continue;
        for (int i = 0; i < names && c->count < CAP; i++)
            *found += load_one(c, list + i * 24);
        return 1;
    }
    return 0;
}

static int name_less(int a, int b)
{
    const u16 *x = (const u16 *)(NAMES + a * NAME_STRIDE), *y = (const u16 *)(NAMES + b * NAME_STRIDE);
    for (;; x++, y++) {
        int cx = lower(*x), cy = lower(*y);
        if (cx != cy) return cx < cy;
        if (!cx) return 0;
    }
}

static void swap_slots(int a, int b)
{
    u8 *ra = (u8 *)(RECORDS + a * 16), *rb = (u8 *)(RECORDS + b * 16);
    for (int i = 0; i < 16; i++) { u8 t = ra[i]; ra[i] = rb[i]; rb[i] = t; }
    u8 *na = (u8 *)(NAMES + a * NAME_STRIDE), *nb = (u8 *)(NAMES + b * NAME_STRIDE);
    for (int i = 0; i < NAME_STRIDE; i++) { u8 t = na[i]; na[i] = nb[i]; nb[i] = t; }
}

void recipe_loader(const struct rom_table *t)
{
    struct ctx c = { (open_fn)t->open, (read_fn)t->read, (close_fn)t->close,
                     (u8 *)(t->workspace + FH_OFFSET), 0, 0 };
    char path[24];
    int found = 0, mode = 0, locked = -1;

    if (list_dir(&c, &found)) {
        mode = 2;
        for (int i = 1; i < c.count; i++)              /* A-Z by recipe name */
            for (int j = i; j > 0 && name_less(j, j - 1); j--) swap_slots(j, j - 1);
    } else {
        for (int n = 1; n <= CAP && c.count < CAP; n++) {
            for (int pi = 0; pi < 2; pi++) {
                if (locked >= 0 && pi != locked) continue;
                name_into(path, patterns[pi], n);
                if (load_one(&c, path)) { found++; locked = pi; break; }
            }
        }
        mode = locked == 1 ? 1 : 0;
    }

    if (c.count == 0) {
        set_status(found ? "CARD ERR " : "BUILT-IN ", found ? c.bad : BUILTIN_COUNT, 0);
        return;
    }
    u32 *vals = (u32 *)VALS;
    for (int k = 1; k <= c.count; k++) {           /* rows: NONE, SAVE TO C1-C7, recipes... */
        vals[2 * (k + LIST_FIRST - 1)] = (u32)k;
        vals[2 * (k + LIST_FIRST - 1) + 1] = 0;
    }
    vals[2 * (c.count + LIST_FIRST)] = END_MARK;
    vals[2 * (c.count + LIST_FIRST) + 1] = 0;
    *(u8 *)COUNT_ADDR = (u8)c.count;
    set_status(mode == 2 ? "DIR " : mode == 1 ? "ROOT " : "CARD ", c.count, c.bad);
}
