/* Addressed Olafi pocket pager. SPDX-License-Identifier: Apache-2.0 */
#include "pager_assets.h"
#include "../pager/pager.h"
#define POCSAG_MONITOR 0
#include "../pocsagrx/receiver.h"

enum { INBOX, ADDRESS, CLEAR };
typedef struct {
    uint32_t at, time;
    uint8_t func, len, unread, lane;
    bool alt;
    char text[MSG_MAX];
} Message;

static struct {
    Settings cfg;
    uint32_t draft;
    const app_api_t *A;
    Message **mail;
    char *ui;
    uint8_t state, count, cur, offset, prev, refresh;
    bool alert, more;
    // Receiver state shared with the POCSAG monitor's sample loop.
    bool running;
    uint8_t redraw;
    uint16_t busyFor;
    uint32_t n;
    sl_t *sl;
} g;

static bool acceptPage(uint32_t ric) { return ric == g.cfg.ric; }

static void closePage(sl_t *m)
{
    if (!m->has) return;
    m->has = 0;
    unsigned n = m->len;
    if (!m->func)
        while (n && m->text[n - 1] == ' ')
            --n;
    // The three slicers see the same address within half a codeword. Combine
    // their clean bytes without suppressing a later call with identical text.
    g.redraw |= REDRAW_FRAME;
    for (unsigned j = 0; j < g.count; ++j) {
        Message *p = g.mail[j];
        if (p->func != m->func || m->at - p->at + m->dup >= 2u * m->dup) continue;
        for (unsigned i = 0; i < n; ++i)
            if (i >= p->len || p->text[i] == GAP) p->text[i] = m->text[i];
        if (p->len < n) p->len = n;
        return;
    }
    Message *p = g.mail[HISTORY - 1];
    for (unsigned i = HISTORY - 1; i; --i)
        g.mail[i] = g.mail[i - 1];
    g.mail[0] = p;
    if (g.count < HISTORY) ++g.count;
    p->at = m->at;
    p->time = g.A->ticks_ms();
    p->func = m->func;
    p->lane = m->lane;
    p->len = n;
    p->unread = 1;
    memcpy(p->text, m->text, n);
    p->alt = false;
    g.cur = g.offset = 0;
    if (g.state == CLEAR) g.state = INBOX;
    g.alert = true;
}

#include "../pocsagrx/decoder.inc"

// Unmarked function 3 is ambiguous. A conservative bitmap covers common
// Chinese messages. Key 1 swaps interpretations without changing the bytes.
static bool prefer_chinese(const Message *p)
{
    bool likely = p->len >= 4 && !(p->len & 1);
    for (unsigned i = 0; i < p->len; ++i) {
        unsigned c = p->text[i];
        if (c < 32) return true;
        if (likely && (i & 1)) {
            unsigned code = (p->text[i - 1] << 7) | c;
            uint8_t bits = 0;
            g.A->asset_read(2 * BANK + (code >> 3), &bits, 1);
            if (!(bits & (1u << (code & 7)))) likely = false;
        }
    }
    return likely;
}

static void message(const Message *p)
{
    const app_api_t *a = g.A;
    char buf[MSG_MAX + 1];
    unsigned notice = T_BEEP;
    g.more = false;
    if (!p->len) goto info;
    bool paired = p->func == 2 && p->len > 1 && p->text[0] == '~' && (p->len & 1);
    bool decode = paired || (p->func == 3 && (prefer_chinese(p) != p->alt));
    bool cn = decode;
    bool digits = !p->func && p->len <= 12;
    unsigned n = 0;
    notice = T_LOST;
    for (unsigned i = paired; i < p->len; ) {
        unsigned c = p->text[i++];
        if (c < 32) {
            cn = decode && c == 14;
            continue;
        }
        if (cn) {
            if (i == p->len || c - 33 > 86) goto info;
            unsigned d = p->text[i++];
            if (d - 33 > 93) goto info;
            if (!a->ime_available()) {
                notice = T_FONT;
                goto info;
            }
            // A double-byte glyph may start in column 19 only after
            // switching to ASCII and back. The two shifts free two
            // bytes, so one blank per such wrap always fits MSG_MAX.
            if (n == 19 || n == 39 || n == 59) buf[n++] = ' ';
            buf[n++] = c | 128;
            buf[n++] = d | 128;
        } else {
            if (c - '0' > 9) digits = false;
            buf[n++] = c == GAP ? '_' : c;
        }
    }
    buf[n] = 0;
    g.more = n > 40;
    if (digits)
        number(a, buf, n);
    else {
        unsigned start = g.offset;
        if (n > start) body(a, buf + start, n - start > 40 ? 40 : n - start, n > 20 ? 11 : 18);
    }
    return;
info:
    a->ui_text_at(g.ui + notice, 0, 127, 18, 6);
}

static void draw(void)
{
    const app_api_t *a = g.A;
    const char *ui = g.ui;
    char buf[24], *end = a->append_u32(buf, g.cfg.ric);
    *end = 0;
    header(a, ui + T_TITLE, a->rx_freq());
    if (g.state == ADDRESS)
        id_screen(a, ui, g.draft);
    else if (g.state == CLEAR) {
        a->ui_text_at(ui + T_CLEAR, 0, 127, 14, 6);
        a->print_normal(ui + T_YES, 0, 127, 5);
    } else {
        a->print_normal(ui + (g.cfg.quiet ? T_SILENT : T_SOUND), 99, 0, 0);
        if (!g.count) {
            a->print_bold(ui + T_WAIT, 2, 0, 0);
            a->display_freq(buf, (128 - 13 * (end - buf)) / 2, 2, false);
            a->print_tiny(ui + T_IDLE, 14, 37, false, true);
            a->ui_text_at(ui + T_SETUP, 0, 127, 44, 6);
        } else {
            Message *p = g.mail[g.cur];
            a->print_bold(ui + (p->unread ? T_NEW : T_READ), 2, 0, 0);
            a->print_tiny(buf, 41, 1, false, true);
            a->draw_line(a->fb, 1, 9, 126, 9, true);
            message(p);
            end = a->append_u32(buf, g.cur + 1);
            *end++ = '/';
            end = a->append_u32(end, g.count);
            *end = 0;
            a->print_tiny(buf, 2, 37, false, true);
            a->print_tiny(ui + (p->lane ? T_SLOW : T_FAST), 34, 37, false, true);
            if (g.more) a->print_tiny(ui + (g.offset ? T_SECOND : T_FIRST), 60, 37, false, true);
            end = a->append_u32(buf, (uint32_t)a->uidivmod(a->ticks_ms() - p->time, 1000));
            *end = 's';
            end[1] = 0;
            a->print_tiny(buf, 86, 37, false, true);
            a->ui_text_at(ui + T_NAV, 0, 127, 44, 6);
        }
    }
    blit(a);
}

static void clear(void)
{
    g.count = g.cur = g.offset = g.alert = 0;
    for (unsigned i = 0; i < NSL * NLANE; ++i)
        g.sl[i].has = 0;
}

static void handle(unsigned key)
{
    if (g.state == ADDRESS) {
        uint32_t old = g.cfg.ric;
        if (!edit_id(g.A, key, &g.draft, &g.cfg)) g.state = INBOX;
        if (old != g.cfg.ric) clear();
    } else if (g.state == CLEAR) {
        if (key == APP_KEY_MENU) clear();
        g.state = INBOX;
    } else if (key == APP_KEY_EXIT)
        g.running = false;
    else if (key == APP_KEY_STAR) {
        g.cfg.quiet ^= 1;
        save(g.A, &g.cfg);
    } else if (key == APP_KEY_F && g.count)
        g.state = CLEAR;
    else if (key == APP_KEY_0 || (key == APP_KEY_MENU && !g.count)) {
        g.draft = 0;
        g.state = ADDRESS;
    } else if (g.count) {
        Message *p = g.mail[g.cur];
        if (key == APP_KEY_1 && p->func == 3) {
            p->alt ^= 1;
            g.offset = 0;
        }
        if (key == APP_KEY_MENU) p->unread = 0;
        if (key == APP_KEY_DOWN) {
            if (!g.offset && g.more)
                g.offset = 40;
            else if (g.cur + 1 < g.count) {
                ++g.cur;
                g.offset = 0;
            }
        }
        if (key == APP_KEY_UP) {
            if (g.offset)
                g.offset = 0;
            else if (g.cur) --g.cur;
        }
    }
}

static void house(void)
{
    const app_api_t *a = g.A;
    unsigned key = a->get_key();
    if (key < APP_KEY_INVALID && key != g.prev) {
        handle(key);
        g.redraw |= REDRAW_ON;
    }
    g.prev = key;
    if (!g.running) return;
    if (g.redraw & REDRAW_FRAME) a->backlight_on();
    a->backlight_update();
    if (g.redraw || ++g.refresh >= REFRESH_SLOTS) {
        g.refresh = g.redraw = 0;
        a->battery_sample();
        draw();
    }
    // A tone temporarily takes over the AF path. Wait until all slicers have
    // left the burst, including subsequent batches, before sounding the alert.
    if (!g.alert) return;
    for (unsigned i = 0; i < NSL * NLANE; ++i)
        if (g.sl[i].word != HUNT) return;
    g.alert = false;
    if (!g.cfg.quiet) {
        a->play_tone(1800, 65);
        a->delay_ms(50);
        a->play_tone(2200, 85);
        a->tones_off_rx();
        a->set_af(APP_AF_FM);
    }
}

#include "../pocsagrx/sampling.inc"

__attribute__((section(".text.entry"))) void app_main(const app_api_t *a)
{
    Message messages[HISTORY], *slots[HISTORY];
    char ui[BANK];
    if (a->api_size < APP_API_SIZE_OLAFI_IME || !a->ime_available) return;
    for (unsigned i = 0; i < HISTORY; ++i)
        slots[i] = &messages[i];
    g.A = a;
    g.mail = slots;
    g.ui = ui;
    g.prev = APP_KEY_INVALID;
    load(a, &g.cfg, ui);
    a->audio_path(false);
    a->af_capture_open();
    a->backlight_on();
    uint16_t filter = a->bk_read(REG_2B), afc = a->bk_read(REG_73);
    a->bk_write(REG_2B, (filter | 0x0700u) & ~7u);
    a->bk_write(REG_73, afc | 0x10u);
    a->set_af(APP_AF_FM);
    a->delay_ms(50);
    g.running = true;
    listen();
    a->af_capture_close();
    a->set_af(APP_AF_MUTE);
    a->bk_write(REG_2B, filter);
    a->bk_write(REG_73, afc);
}
