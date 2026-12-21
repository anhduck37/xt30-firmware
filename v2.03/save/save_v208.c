/* v2.08: LOAD RECIPE inside EDIT/SAVE CUSTOM SETTING -> Cn, then stock SAVE CURRENT SETTINGS
 * (Thumb-2, integer only).
 *
 * copy_and_name(src, dst, bank) replaces the stock COPY call of event 0x5E, "SAVE CURRENT SETTINGS"
 * (0x01CCF360; RESET, event 0x5D, is not touched). It runs the stock COPY unchanged, then, if a recipe was
 * loaded while this Cn page was open (FLAG set by LOAD RECIPE, cleared when the page opens/closes),
 * sets the slot's custom name (UI_SETP_CUSTOM_SAVE_NAME 0x364, 25-byte C string) to the recipe name
 * and persists the slot exactly like the tail of COPY does.
 */
#include "save_layout.h"

typedef unsigned int u32;
typedef unsigned short u16;
typedef unsigned char u8;

typedef void (*copy_fn)(u32 src, u32 dst, u32 bank);
typedef u32 (*convert_fn)(u32 prop, u32 value, u32 from, u32 to);
typedef u32 (*array_set_fn)(u32 prop, const char *buf, u32 zero, u32 slot);
typedef void (*persist_fn)(u32 addr, u32 slot);

#define COPY        ((copy_fn)0x00F211E8u)
#define CONVERT     ((convert_fn)0x00F22778u)
#define ARRAY_SET   ((array_set_fn)0x00FA22C8u)
#define PERSIST     ((persist_fn)0x00FA1F04u)
#define SLOTS_BASE  0x017C7894u               /* 0x017BFCB0 + 0x7BE4 */
#define PROP_NAME   0x364u
#define NAME_BYTES  25u

__attribute__((section(".text.save")))
void copy_and_name(u32 src, u32 dst, u32 bank)
{
    COPY(src, dst, bank);
    u32 flag = *(volatile u8 *)FLAG;
    *(volatile u8 *)FLAG = 0;
    u32 cur = *(volatile u8 *)SETTING;
    if (!flag || dst > 6 || cur == 0 || cur > CAP) return;
    const u16 *s = (const u16 *)(NAMES + (cur - 1) * NAME_STRIDE);
    if (!s[0]) return;
    u32 slot = CONVERT(0x2E, dst, 0, 1) & 0xFF;
    if (slot > 6) return;
    char name[NAME_BYTES + 3];
    u32 i = 0;
    for (; i < NAME_BYTES - 1 && s[i]; i++)
        name[i] = (s[i] >= 0x20 && s[i] < 0x7F) ? (char)s[i] : '?';
    for (u32 j = i; j < NAME_BYTES + 3; j++) name[j] = 0;
    ARRAY_SET(PROP_NAME, name, 0, slot);
    PERSIST(SLOTS_BASE + slot * 0x100, slot);
}
