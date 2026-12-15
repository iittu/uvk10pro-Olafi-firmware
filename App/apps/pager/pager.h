/* Olafi UV-K10 Pro pagers. SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include "../app_api.h"
#include <string.h>

typedef struct {
    uint32_t ric;
    uint8_t mode, slow, invert, quiet;
    uint32_t recent[2];
} Settings;
_Static_assert(sizeof(Settings) == 16, "slot configuration size");

static inline bool valid_id(unsigned ric)
{
    // 0..7 in function 0 encode to an all-zero word. Avoid idle and sync aliases.
    return ric >= 8 && ric <= 2097151 && (ric >> 3) != (0x7a89c197u >> 13) &&
           (ric >> 3) != (0x7cd215d8u >> 13);
}

static inline void load(const app_api_t *a, Settings *s, char *ui)
{
    a->cfg_load((uint8_t *)s, sizeof(*s));
    if (!valid_id(s->ric) || s->mode > 3 || s->slow > 1 || s->invert > 1 || s->quiet > 1)
        *s = (Settings){.ric = 1234567, .invert = 1};
    a->asset_read(*a->ui_english ? BANK : 0, ui, BANK);
}

static inline void save(const app_api_t *a, const Settings *s)
{
    a->cfg_save((const uint8_t *)s, sizeof(*s));
}

static inline void header(const app_api_t *a, const char *title, uint32_t freq)
{
    char number[14];
    char *end = a->append_u32(number, freq);
    if (end - number > 5) {
        for (int i = 0; i < 5; i++)
            end[-i] = end[-i - 1];
        end[-5] = '.';
        ++end;
    }
    *end = 0;
    a->display_clear();
    a->status_clear();
    a->print_inverse(title, 2, 0, true, true, 32);
    a->print_tiny(number, 37, 1, true, true);
    a->draw_battery();
}

static inline void blit(const app_api_t *a)
{
    a->blit_status();
    a->blit_full();
}

// Type a replacement number. Keep the old ID active until explicit confirmation.
static inline bool edit_id(const app_api_t *a, unsigned key, uint32_t *draft, Settings *s)
{
    if (key == APP_KEY_EXIT) return false;
    if (key == APP_KEY_MENU && valid_id(*draft)) {
        if (s->ric != *draft) {
            if (s->recent[0] != *draft) s->recent[1] = s->recent[0];
            s->recent[0] = s->ric;
        }
        s->ric = *draft;
        save(a, s);
        return false;
    }
    if (key == APP_KEY_UP || key == APP_KEY_DOWN) {
        unsigned id = s->recent[key == APP_KEY_DOWN];
        if (valid_id(id)) *draft = id;
    }
    if (key < 10 && *draft < 1000000) *draft = *draft * 10 + key;
    if (key == APP_KEY_F) *draft = (uint32_t)a->uidivmod(*draft, 10);
    return true;
}

static inline void id_screen(const app_api_t *a, const char *ui, uint32_t draft)
{
    char buf[12];
    char *end = a->append_u32(buf, draft);
    *end = 0;
    a->print_normal(ui + (draft && !valid_id(draft) ? T_INVALID : T_SET_RIC), 1, 126, 0);
    a->display_freq(draft ? buf : "-------", (128 - 13 * (draft ? end - buf : 7)) / 2, 2, false);
    a->print_tiny(ui + T_RECALL, 12, 36, false, true);
    a->ui_text_at(ui + T_EDIT_RIC, 0, 127, 44, 6);
}

// Each GB2312 glyph uses two bytes and the width of two ASCII glyphs.
static inline void body(const app_api_t *a, const char *text, unsigned length, unsigned y)
{
    char line[21];
    do {
        unsigned n = length < 20 ? length : 20;
        memcpy(line, text, n);
        line[n] = 0;
        a->ui_text_at(line, 2, 125, y, 6);
        text += n;
        length -= n;
        y += 12;
    } while (length);
}

// Keep the wide LCD digits for local numbers. For 10-12 digits, resample
// individual glyphs into a 10-column cell, never drawing beyond the LCD.
static inline void number(const app_api_t *a, const char *s, unsigned n)
{
    if (n <= 9) {
        a->display_freq(s, (128 - 13 * n) / 2, 2, false);
        return;
    }
    uint8_t row[2][120];
    for (unsigned i = 0; i < n; ++i) {
        char digit[2] = {s[i], 0};
        a->display_freq(digit, 0, 2, false);
        for (unsigned j = 0; j < 2; ++j)
            for (unsigned x = 0; x < 10; ++x)
                row[j][10 * i + x] = a->fb[2 + j][(x * 21 + 8) >> 4];
    }
    for (unsigned j = 0; j < 2; ++j) {
        memset(a->fb[2 + j], 0, 128);
        memcpy(a->fb[2 + j] + 64 - n * 5, row[j], n * 10);
    }
}
