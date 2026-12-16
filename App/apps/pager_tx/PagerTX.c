/* Olafi Pager TX. SPDX-License-Identifier: Apache-2.0 */
#include "pager_assets.h"
#include "../pager/pager.h"
#include "../pager/tx_policy.h"
#include "../olafi_fsk.h"
#include "../../ui/olafi_ime.h"

enum { NUM, ABC, CN, TONE };
enum { WRITE, ADDRESS, REVIEW, PICK };
enum { LIMIT = 40, PREAMBLE = 18, BATCH = 17 };
#define IDLE 0x7a89c197u
#define SYNC 0x7cd215d8u

// Only paired mode adds the private '~' prefix.
// Start each session with the unmarked text used by standalone Chinese pagers.
enum { ADVISOR, K5, PAIRED };
typedef struct {
    Settings cfg;
    OlafiIme ime;
    char msg[4][LIMIT + 1], ui[BANK];
    char preset[STRIDE];
    uint8_t lengths[4], state, phrase, last, tap, tail, format;
    uint32_t notice, draft, tapped, preview_freq;
} Editor;

/* ITU-R M.584-2, Annex 1. Systematic BCH(31,21) followed by even parity. */
static uint32_t encode(uint32_t data)
{
    uint32_t cw = data << 11, rem = cw >> 1;
    for (int i = 20; i >= 0; --i)
        if (rem & (1024u << i)) rem ^= 0x769u << i;
    cw |= rem << 1;
    for (uint32_t v = cw; v; v &= v - 1)
        cw ^= 1;
    return cw;
}

/* At the last possible address slot (14), even 41 septets plus an idle
 * terminator fit in two batches. The hardware FIFO holds 128 halfwords. */
_Static_assert(14 + 1 + ((LIMIT + 1) * 7 + 19) / 20 + 1 <= 32, "page too long");
_Static_assert(2 * (PREAMBLE + 2 * BATCH) <= 128, "FIFO overflow");

static unsigned page(uint32_t *out, const Editor *e)
{
    const Settings *s = &e->cfg;
    const char *text = e->msg[s->mode];
    unsigned length = e->lengths[s->mode];
    static const uint8_t function[] = {0, 3, 2, 1};
    bool chinese = s->mode == CN;
    unsigned func = chinese && e->format == K5 ? 3 : function[s->mode];
    unsigned width = s->mode == NUM ? 4 : 7;
    uint32_t data = 0;
    unsigned bits = 0;
    for (unsigned i = 0; i < PREAMBLE; ++i)
        *out++ = 0xaaaaaaaau;
    for (unsigned i = 0; i < 2 * BATCH; ++i)
        out[i] = i == 0 || i == BATCH ? SYNC : IDLE;
    unsigned at = 1 + 2 * (s->ric & 7u);
    out[at++] = encode(((s->ric >> 3) << 2) | func);
    // Seven bits per GB2312 byte. An extra septet here shifts every pair.
    for (int i = chinese && e->format == PAIRED ? -1 : 0; i < (int)length || bits; ++i) {
        unsigned ch = i < 0 ? '~' : i < (int)length ? (uint8_t)text[i] : 0;
        if (width == 4) ch = ch ? ch - '0' : 12; // numeric space padding
        for (unsigned j = 0; j < width && (i < (int)length || bits); ++j) {
            data = (data << 1) | ((ch >> j) & 1u);
            if (++bits == 20) {
                if (at == BATCH) ++at;
                out[at++] = encode((1u << 20) | data);
                bits = data = 0;
            }
        }
    }
    return PREAMBLE + (at >= BATCH ? 2 * BATCH : BATCH);
}

static int transmit(const app_api_t *a, const Editor *e)
{
    const Settings *s = &e->cfg;
    uint32_t words[PREAMBLE + 2 * BATCH];
    unsigned n = page(words, e);
    // Same direct FSK mode, baud divisors and polarity choices as POCSAG TX 3.7.
    // Preserve all changed audio, modulation and tone settings across a page.
    static const uint8_t regs[] = {0x51, 0x71, 0x31, 0x7e, 0x2b, 0x4b, 0x43, 0x40, 0x72};
    uint16_t old[sizeof(regs)];
    for (unsigned i = 0; i < sizeof(regs); ++i)
        old[i] = a->bk_read(regs[i]);
    olafi_fsk_stop(a);
    a->tx_prepare(); // PA stays off until the microphone is disabled and the FIFO is ready
    void (*wr)(uint8_t, uint16_t) = a->bk_write;
    wr(0x51, 0);
    wr(0x71, 0);
    wr(0x31, 0);
    wr(0x7e, a->bk_read(0x7e) & ~63u);
    wr(0x2b, a->bk_read(0x2b) | 0x707);
    wr(0x4b, 16);
    wr(0x43, 0x47a8);
    wr(0x40, (a->bk_read(0x40) & 0xe000) | 0x1760);
    wr(0x70, 0);
    wr(0x72, s->slow ? 0x14a6 : 0x3065);
    wr(0x58, 0x03c1);
    wr(0x5a, 0x5555);
    wr(0x5b, 0x55aa);
    wr(0x5c, 0xaa30);
    wr(0x5d, (n * 4u - 1u) << 8);
    wr(0x59, 0x8068);
    wr(0x59, 0x0068);
    for (unsigned i = 0; i < n; ++i) {
        uint32_t v = __builtin_bswap32(s->invert ? ~words[i] : words[i]);
        wr(0x5f, v);
        wr(0x5f, v >> 16);
    }
    wr(0x02, 0);
    wr(0x3f, FSK_TX_DONE);
    a->delay_ms(20);
    a->tx_carrier(true);
    a->delay_ms(10);
    wr(0x59, 0x0868);
    int result = T_TIMEOUT;
    // 52 words at 512 bps take 3250 ms plus the modem lead-in.
    for (unsigned wait = s->slow ? 780 : 360; wait; --wait) {
        a->delay_ms(5);
        if (olafi_irq(a) & FSK_TX_DONE) {
            result = T_SENT;
            break;
        }
    }
    a->tx_carrier(false);
    olafi_fsk_stop(a);
    for (unsigned i = 0; i < sizeof(regs); ++i)
        wr(regs[i], old[i]);
    a->tx_end();
    return result;
}

static void draw(const app_api_t *a, Editor *e)
{
    Settings *s = &e->cfg;
    unsigned m = s->mode, n = e->lengths[m];
    const char *text = e->msg[m], *ui = e->ui;
    char buf[12];
    header(a, "PAGE TX", a->tx_freq());
    if (e->state == ADDRESS)
        id_screen(a, ui, e->draft);
    else if (e->state == PICK) {
        a->asset_read(2 * BANK + STRIDE * e->phrase, e->preset, STRIDE);
        *a->append_u32(buf, e->phrase + 1) = 0;
        a->print_normal(buf, 0, 127, 0);
        a->ui_text_at(e->preset, 0, 127, 16, 6);
        a->print_tiny("0 NEXT <> SELECT EXIT", 12, 37, false, true);
        a->ui_text_at(ui + T_INSERT, 0, 127, 44, 6);
    } else if (e->ime.digits[0]) {
        unsigned pos = n - e->tail;
        a->ui_text_at(text + (pos > 20 ? pos - 20 : 0), 2, 0, 1, 6);
        a->ime_draw(&e->ime, 16);
    } else {
        *a->append_u32(buf, s->ric) = 0;
        a->print_bold(buf, 1, 0, 0);
        static const uint16_t label[] = {T_M0, T_M1, T_M2, T_M3, T_K5, T_PAIR};
        unsigned index = m == CN && e->format ? (unsigned)TONE + e->format : m;
        a->print_normal(ui + label[index], 53, 0, 0);
        a->print_tiny(s->slow ? "512" : "1200", 81, 1, false, true);
        a->print_inverse(s->invert ? "INV" : "NOR", 106, 0, false, true, 124);
        a->draw_line(a->fb, 1, 9, 126, 9, true);
        const bool check = e->state == REVIEW;
        if (m == NUM && n && n <= 12 && (!e->tail || check))
            number(a, text, n);
        else if (n)
            body(a, text, n, n > 20 ? 11 : 17);
        else
            a->ui_text_at(ui + (m == TONE ? T_BEEP : T_EMPTY), 0, 127, 17, 6);
        if (e->tail && !check) {
            unsigned at = n - e->tail;
            unsigned row = at >= 20 ? 20 : 0;
            unsigned len = n - row > 20 ? 20 : n - row;
            unsigned x = 64 - 3 * len + 6 * (at - row);
            unsigned y = n <= 20 ? 17 : row ? 23 : 11;
            // Invert the glyph immediately to the right of the insertion point.
            unsigned width = m == CN ? 12 : 6;
            for (unsigned i = 0; i < width; ++i) {
                for (unsigned mask = 0xfffu << (y & 7), line = y >> 3; mask; mask >>= 8, ++line)
                    a->fb[line][x + i] ^= mask;
            }
        }
        const char *hint = check     ? "< RATE > POL EXIT"
                           : m == CN ? "1FMT 0TEXT 2-9PY"
                           : n       ? "*MODE <>MOVE #DEL"
                                     : "*MODE <RATE >POL";
        a->print_tiny(hint, 30, 37, false, true);
        a->ui_text_at(ui + (e->notice ? e->notice : T_HELP), 0, 127, 44, 6);
    }
    blit(a);
}

// Track the number of bytes to the right of the insertion point. Chinese
// edits always insert or remove complete pairs, including at the line break.
static void insert(Editor *e, const char *src, unsigned bytes, unsigned remove)
{
    unsigned m = e->cfg.mode;
    char *text = e->msg[m];
    unsigned n = e->lengths[m], at = n - e->tail;
    if (at < remove) return;
    if (n + bytes - remove > LIMIT) {
        e->notice = T_FULL;
        return;
    }
    if (remove) {
        for (unsigned j = 0; j < e->tail; ++j)
            text[at + j - remove] = text[at + j];
    } else {
        for (unsigned j = n; j > at; --j)
            text[j + bytes - 1] = text[j - 1];
        memcpy(text + at, src, bytes);
    }
    e->lengths[m] = n + bytes - remove;
    text[e->lengths[m]] = 0;
}

static bool handle(const app_api_t *a, Editor *e, unsigned key)
{
    static const char letters[10][7] = {" 0",   ".,?!-1", "ABC2",  "DEF3", "GHI4",
                                        "JKL5", "MNO6",   "PQRS7", "TUV8", "WXYZ9"};
    Settings *s = &e->cfg;
    unsigned m = s->mode;
    char *text = e->msg[m];
    uint8_t *len = &e->lengths[m];
    uint8_t last = e->last;
    e->last = APP_KEY_INVALID;
    if (e->state != REVIEW) e->notice = 0;
    unsigned step = m == CN ? 2 : 1;
    if (e->state == PICK) {
        if (key == APP_KEY_MENU || key == APP_KEY_EXIT) {
            unsigned n = 0;
            while (n < STRIDE && e->preset[n])
                ++n;
            if (key == APP_KEY_MENU) insert(e, e->preset, n, 0);
            e->state = WRITE;
        } else if (key == APP_KEY_UP) {
            e->phrase = e->phrase ? e->phrase - 1 : PHRASES - 1;
        } else if (!key || key == APP_KEY_DOWN) {
            if (++e->phrase == PHRASES) e->phrase = 0;
        }
    } else if (e->state == ADDRESS) {
        if (!edit_id(a, key, &e->draft, s)) e->state = WRITE;
    } else if (e->state == REVIEW) {
        if (key == APP_KEY_MENU && e->notice == T_PERMIT) {
            e->notice = T_ONCE;
        } else if (key == APP_KEY_UP || key == APP_KEY_DOWN) {
            if (key == APP_KEY_UP)
                s->slow ^= 1;
            else
                s->invert ^= 1;
            save(a, s);
        } else if (key == APP_KEY_EXIT) {
            e->state = WRITE;
            e->notice = 0;
        } else if (key == APP_KEY_PTT && e->notice != T_PERMIT && a->ticks_ms() - e->tapped >= 150) {
            // Consume this review on every attempt, including a failed safety check.
            unsigned expected = e->notice == T_ONCE ? PAGER_CONFIRM : PAGER_NORMAL;
            e->notice = T_SENDING;
            draw(a, e);
            e->state = WRITE;
            a->battery_sample();
            e->notice = e->preview_freq == a->tx_freq() && a->pager_status() == expected
                          ? transmit(a, e) : T_DENIED;
        }
    } else if (m == CN && (e->ime.digits[0] || (key >= 2 && key <= 9))) {
        int ch = a->ime_key(&e->ime, key);
        if (ch > 0) {
            char pair[2] = {ch >> 8, ch};
            insert(e, pair, 2, 0);
        }
    } else if (m == CN && key == 1) {
        // IME candidate keys are handled above. Keep the draft and its cursor.
        if (++e->format > PAIRED) e->format = ADVISOR;
    } else if (key == APP_KEY_EXIT)
        return false;
    else if (key == APP_KEY_MENU) {
        e->state = ADDRESS;
        e->draft = 0;
    } else if (key == APP_KEY_PTT) {
        e->tapped = a->ticks_ms();
        if (!*len && m != TONE) e->notice = T_EMPTY;
        else if (a->api_size < APP_API_SIZE_OLAFI_PAGER || !a->pager_status) e->notice = T_UPDATE;
        else {
            e->preview_freq = a->tx_freq();
            a->battery_sample();
            unsigned status = a->pager_status();
            if (status <= PAGER_CONFIRM) {
                e->notice = status == PAGER_CONFIRM ? T_PERMIT : T_CHECK;
                e->state = REVIEW;
            } else {
                e->notice = status == PAGER_PROTECTED ? T_GUARD : T_DENIED;
            }
        }
    } else if (*len && (key == APP_KEY_UP || key == APP_KEY_DOWN)) {
        if (key == APP_KEY_UP && e->tail < *len) e->tail += step;
        if (key == APP_KEY_DOWN && e->tail) e->tail -= step;
    } else if (key == APP_KEY_STAR || key == APP_KEY_UP || key == APP_KEY_DOWN) {
        if (key == APP_KEY_STAR) {
            e->tail = 0;
            s->mode = (m + 1) & 3;
            if (s->mode == CN && !a->ime_available()) s->mode = TONE;
        } else if (key == APP_KEY_UP)
            s->slow ^= 1;
        else
            s->invert ^= 1;
        save(a, s);
    } else if (key == APP_KEY_F && *len) {
        insert(e, NULL, 0, step);
    } else if (m == CN && !key) {
        e->state = PICK;
    } else if (m <= ABC && key < 10) {
        unsigned now = a->ticks_ms();
        bool again = m == ABC && key == last && now - e->tapped < 700;
        if (!again && *len == LIMIT) {
            e->notice = T_FULL;
            return true;
        }
        if (!again || !letters[key][++e->tap]) e->tap = 0;
        char c = m == NUM ? '0' + key : letters[key][e->tap];
        if (again)
            text[*len - e->tail - 1] = c;
        else
            insert(e, &c, 1, 0);
        e->last = key;
        e->tapped = now;
    }
    return true;
}

__attribute__((section(".text.entry"))) void app_main(const app_api_t *a)
{
    if (!olafi_available(a) || a->api_size < APP_API_SIZE_OLAFI_IME || !a->ime_available) return;
    Editor e = {.last = APP_KEY_INVALID};
    load(a, &e.cfg, e.ui);
    if (e.cfg.mode == CN && !a->ime_available()) e.cfg.mode = NUM;
    unsigned prev = APP_KEY_INVALID, refresh = 0;
    for (;;) {
        unsigned key = a->get_key();
        if (e.state == REVIEW && a->ticks_ms() - e.tapped > 10000) {
            e.state = WRITE;
            e.notice = 0;
            refresh = 0;
        }
        if (key < APP_KEY_INVALID && prev == APP_KEY_INVALID) {
            if (!handle(a, &e, key)) return;
            refresh = 0;
        }
        prev = key;
        if (!refresh) {
            a->battery_sample();
            draw(a, &e);
            refresh = 500;
        }
        a->backlight_update();
        a->delay_ms(10);
        --refresh;
    }
}
