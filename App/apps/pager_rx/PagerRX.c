/* Addressed Olafi pocket pager. SPDX-License-Identifier: Apache-2.0 */
#include "pager_assets.h"
#include "../pager/pager.h"
#define POCSAG_MONITOR 0
#include "../pocsagrx/receiver.h"

enum { INBOX, ADDRESS, CLEAR };
typedef struct {
    uint32_t at, time;
    uint8_t func, len, unread, lane;
    char text[MSG_MAX];
} Message;

static struct {
    Settings cfg;
    uint32_t draft;
    const app_api_t *A;
    Message **mail;
    char *ui;
    uint8_t state, count, cur, half, prev, refresh;
    bool alert;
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
    g.cur = g.half = 0;
    if (g.state == CLEAR) g.state = INBOX;
    g.alert = true;
}

#include "../pocsagrx/decoder.inc"

static bool chinese(const Message *p)
{
    return p->func == 2 && p->len > 1 && p->text[0] == '~' && (p->len & 1u);
}

static bool more(const Message *p) { return p->len > 40 + chinese(p); }

static void message(const Message *p)
{
    const app_api_t *a = g.A;
    char buf[MSG_MAX + 1];
    unsigned n = p->len;
    if (!n) {
        a->ui_text_at(g.ui + T_BEEP, 0, 127, 18, 6);
        return;
    }
    unsigned start = chinese(p);
    bool cn = start;
    // Only reinterpret the eight exact legacy preset byte sequences as Chinese.
    if (p->func == 3 && n <= 6) {
        char preset[8 * STRIDE];
        a->asset_read(2 * BANK, preset, sizeof(preset));
        for (unsigned j = 0; j < sizeof(preset); j += STRIDE) {
            unsigned i = 0;
            while (i < n && (preset[j + i] & 127) == p->text[i])
                ++i;
            if (i == n && !preset[j + n]) {
                cn = true;
                break;
            }
        }
    }
    if (cn && !a->ime_available()) {
        a->ui_text_at(g.ui + T_FONT, 0, 127, 18, 6);
        return;
    }
    n -= start;
    bool digits = !p->func && n <= 12;
    for (unsigned i = 0; i < n; ++i) {
        unsigned ch = p->text[i + start];
        if (ch < '0' || ch > '9') digits = false;
        if (cn && (ch < 33 || ch > 126 || (!(i & 1) && (ch < 48 || ch > 119)))) {
            a->ui_text_at(g.ui + T_LOST, 0, 127, 18, 6);
            return;
        }
        buf[i] = cn ? ch | 128 : ch == GAP ? '?' : ch;
    }
    buf[n] = 0;
    if (digits)
        number(a, buf, n);
    else {
        start = g.half ? 40 : 0;
        if (n > start) body(a, buf + start, n - start > 40 ? 40 : n - start, n > 20 ? 11 : 18);
    }
}

static void draw(void)
{
    const app_api_t *a = g.A;
    const char *ui = g.ui;
    char buf[24], *end = a->append_u32(buf, g.cfg.ric);
    *end = 0;
    header(a, "BB  RX", a->rx_freq());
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
            a->print_tiny(p->lane ? "512" : "1200", 34, 37, false, true);
            if (more(p)) a->print_tiny(g.half ? "2/2" : "1/2", 60, 37, false, true);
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
    g.count = g.cur = g.half = g.alert = 0;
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
        if (key == APP_KEY_MENU) p->unread = 0;
        if (key == APP_KEY_DOWN) {
            if (!g.half && more(p))
                g.half = 1;
            else if (g.cur + 1 < g.count) {
                ++g.cur;
                g.half = 0;
            }
        }
        if (key == APP_KEY_UP) {
            if (g.half)
                g.half = 0;
            else if (g.cur)
                --g.cur;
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
