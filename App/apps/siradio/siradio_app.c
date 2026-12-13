/*
 * SW Radio - overlay app for the UV-K10 Pro's Si4732 (AM / shortwave / SSB). Needs the K10 port's API extension (si_io / si_patch / si_refclk,
 * app_api.h). Power-up, tuning and RSQ follow stock 8.02.16 (0x8019cac,
 * 0x801a060, 0x8019e5c, 0x8019bdc); the SSB patch is stock's, in external
 * flash at 0xA0000.
 *
 * The receiver screen uses losehu app/si.c controls. 0 changes mode, # swaps
 * sidebands, 5 enters kHz. MENU confirms entry and EXIT backs out or closes.
 * SSB below 1 kHz is the BFO (property 0x0100), the display shows the sum.
 */

#include "../../ui/language.h"
#include <stdint.h>
#include <stdbool.h>
#include <stddef.h>
#include "../app_api.h"

#include "station_assets.h"
#include "receiver.h"

typedef struct {
    uint8_t  mode, step[3], bw[2];   /* step: reserved, AM, SSB · bw: AM, SSB */
    uint32_t hz[M_N];
} cfg_t;

typedef struct __attribute__((packed)) {   /* saved: within the 16-byte local config */
    uint16_t fm10k, amk;
    uint32_t lsb, usb;
    uint8_t  mode, st, bwv;
} saved_t;

struct globals {
    struct app_si_receiver rx;
    uint8_t inLen, lastError;
    bool     running, entry;
    bool meter, candidate;
    int8_t scan;
    char     in[6];
    cfg_t    c;
    struct { uint16_t low, high; char name[28]; } band;
    const app_api_t *A;
};
static struct globals g;
#define A (g.A)

uint64_t __aeabi_uidivmod(uint32_t n, uint32_t d){ return A->uidivmod(n, d); }
uint64_t __aeabi_uidiv(uint32_t n, uint32_t d) __attribute__((alias("__aeabi_uidivmod")));
uint64_t __aeabi_idivmod(int32_t n, int32_t d){ return A->idivmod(n, d); }
uint64_t __aeabi_idiv(int32_t n, int32_t d) __attribute__((alias("__aeabi_idivmod")));

static const char kMode[M_N][4] = { "", "AM", "LSB", "USB" };
#define MIN_HZ 150000u
#define MAX_HZ 30000000u
/* AM_CHANNEL_FILTER codes 0..6 = 6/4/3/2/1/1.8/2.5 kHz; SSB AUDIOBW 0..5 = 1.2/2.2/3/4/0.5/1 kHz */
static const char kBwAm[7][4]  = { "6k", "4k", "3k", "2k", "1k", "1.8", "2.5" };
static const char kBwSsb[6][4] = { "1.2", "2.2", "3k", "4k", ".5k", "1k" };
static void clearLine(uint8_t l) { for (uint8_t x = 0; x < 128; x++) A->fb[l][x] = 0; }

/* ---------------------------------------------------------------- Si4732 */
static bool isSsb(void) { return g.c.mode>=M_LSB; }
static unsigned si(void) { return isSsb()?2:g.c.mode; }
static void readStep(void)
{
    A->asset_read(STEP_OFFSET + 4u*(8u*(si()-1u)+g.c.step[si()]),&g.rx.spacing,4);
    if (!g.rx.spacing) g.rx.spacing=1000;
}
static void control(unsigned op)
{
    g.rx.mode=g.c.mode; g.rx.hz=g.c.hz[g.c.mode]; g.rx.bandwidth=g.c.bw[isSsb()];
    A->si_control(op,&g.rx);
}
static void tune(void) { control(SI_RX_TUNE); }
static void powerUp(void)
{
    readStep();
    A->audio_path(false);
    A->display_clear();
    A->print_normal(isSsb() ? "SSB PATCH..." : "Si4732 AM...", 0, 127, 2);
    A->blit_full();
    control(SI_RX_OPEN);
    if (g.rx.ok) A->audio_path(true);
}

/* ------------------------------------------------------------------- UI */
static char *put(char *o, const char *s) { while (*s) *o++ = *s++; return o; }
__attribute__((noinline)) static char *putu(char *o, uint32_t v) { return A->append_u32(o, v); }

static void stepText(char *o, uint32_t s)
{
    if (s >= 1000u) { o = putu(o, s / 1000u); *o++ = 'k'; }
    else o = putu(o, s);
    *o = 0;
}

/* losehu app/si.c, SI4732_Display. The K10 LCD API numbers its seven
 * content pages separately from the top status page. */
static const char errors[][9] = {"Si4732", "POWER", "PATCH", "GET REV", "TUNE", "SETUP"};

static void drawStatus(void)
{
    A->status_clear();
    A->draw_battery();
    A->print_tiny(g.scan > 0 ? "SCAN >" : g.scan < 0 ? "SCAN <" : "Si4732",2,1,true,true);
    if (g.scan) A->print_tiny("* STOP",36,1,true,true);
    else if (g.lastError) A->print_tiny(errors[g.lastError],36,1,true,true);
    else if (g.rx.ok && !g.entry) A->print_tiny("* SCAN",36,1,true,true);
    A->blit_status();
}

static void centered(const char *s, uint8_t y)
{
    unsigned n=0; while (s[n] && n<31) ++n;
    A->print_tiny(s,(128-n*4)/2,y,false,true);
}

static void drawFreq(void)
{
    clearLine(2); clearLine(3);
    const unsigned hz=g.c.hz[g.c.mode], khz=hz/1000u;
    char b[10], *o=putu(b,khz/1000);
    *o++='.'; *o++='0'+khz/100%10; *o++='0'+khz/10%10; *o++='0'+khz%10;
    if (isSsb()) {
        // A 10 Hz scan step must move a visible digit on every tune.
        *o++='0'+hz/100%10;
        *o++='0'+hz/10%10;
    }
    *o=0;
    A->display_freq(b,(isSsb()?50:64)-((o-b-1)*13+3)/2,2,false);
    A->print_tiny(kMode[g.c.mode],115,18,false,true);
    if (isSsb()) {
        *A->append_i32(b,g.rx.bfo)=0;
        A->print_tiny(b,100,26,false,true);
    }
    // The enclosing draw() flushes the finished frame once.
}

static void drawRsq(bool blit)
{
    char b[32];
    clearLine(0); clearLine(1);
    if (g.meter) {
        for (unsigned i=0;i<128 && i<2u*g.rx.rssi;++i) A->fb[0][i]=0x3c;
        *putu(put(b,"SNR "),g.rx.snr)=0;
        A->print_tiny(b,0,8,false,true);
    }
    if (blit) { A->blit_page(1); A->blit_page(2); }
}

static void draw(void)
{
    char b[40], *o;
    A->display_clear(); drawStatus();
    if (!g.rx.ok || g.entry) {
        if (!g.rx.ok) {
            A->print_normal(errors[g.rx.error <= SI_SETUP ? g.rx.error : 0],0,127,1);
            A->print_normal(LCD_STR("MENU: Retry","MENU 重试"),0,127,4);
        }
        else {
            o=put(b,"> ");
            for (unsigned i=0;i<g.inLen;++i) *o++=g.in[i];
            *put(o," kHz")=0; A->print_normal(b,2,0,1);
        }
        A->blit_full(); return;
    }
    drawFreq();
    o=put(b,"STP "); stepText(o,g.rx.spacing);
    while (*o) ++o;
    o=putu(put(o," ATT "),g.rx.att);
    o=put(put(o," BW "),isSsb()?kBwSsb[g.c.bw[1]]:kBwAm[g.c.bw[0]]);
    *o=0; centered(b,36);
    const unsigned khz = g.c.hz[g.c.mode] / 1000u;
    unsigned lo = 0, hi = STEP_OFFSET / sizeof(g.band);
    while (khz < g.band.low || khz > g.band.high) {
        if (lo == hi) break;
        unsigned mid = (lo + hi) / 2;
        if (A->asset_read(mid * sizeof(g.band), &g.band, sizeof(g.band)) != sizeof(g.band))
            break;
        if (khz < g.band.low) hi = mid;
        else lo = mid + 1;
    }
    if (khz >= g.band.low && khz <= g.band.high) {
        g.band.name[27] = 0;
        centered(g.band.name, 50);
    }
    drawRsq(false); A->blit_full();
}
/* ------------------------------------------------------------------ keys */
static void clampHz(void)
{
    uint32_t *h = &g.c.hz[g.c.mode];
    if (*h < MIN_HZ) *h = MAX_HZ;
    else if (*h > MAX_HZ) *h = MIN_HZ;
}

static void stepTune(int8_t d)
{
    const uint32_t s = g.rx.spacing;
    uint32_t *h = &g.c.hz[g.c.mode];
    if (d > 0) *h = (*h / s + 1u) * s;                 /* snap to the step grid */
    else if (d < 0) *h = ((*h - 1u) / s) * s;
    clampHz();
    tune();
}

static void mode(uint8_t next)
{
    uint8_t old=g.c.mode; g.c.mode=next; g.rx.bfo=0;
    if (old>=M_LSB && next>=M_LSB && g.rx.ok) {
        g.c.hz[next]=g.c.hz[old]; tune();
    } else powerUp();
    // Do not strand the listener on a failed sideband switch. Keep the
    // failing stage in the status bar until the next key.
    if (!g.rx.ok && next >= M_LSB) {
        if (g.rx.error <= SI_SETUP) g.lastError = g.rx.error;
        g.c.mode = M_AM;
        powerUp();
    }
}

static void onKey(uint8_t k)
{
    g.lastError = 0;
    if (!g.rx.ok) {
        if (k == APP_KEY_MENU) powerUp();
        if (k == APP_KEY_0) mode(isSsb() ? M_AM : M_LSB);
        if (k == APP_KEY_EXIT) g.running = false;
        return;
    }
    if (g.entry) {
        if (k<=APP_KEY_9 && g.inLen<sizeof(g.in)) g.in[g.inLen++]='0'+k;
        else if (k==APP_KEY_EXIT) { if (g.inLen) --g.inLen; else g.entry=false; }
        else if (k==APP_KEY_MENU) {
            unsigned khz=0;
            for (unsigned i=0;i<g.inLen;++i) khz=khz*10+g.in[i]-'0';
            if (khz>=MIN_HZ/1000 && khz<=MAX_HZ/1000) {
                g.c.hz[g.c.mode]=khz*1000; g.rx.bfo=0; tune(); g.entry=false;
            }
        }
        return;
    }
    if (g.scan) {
        if (k == APP_KEY_UP || k == APP_KEY_DOWN) {
            g.scan = A->nav_dir(k);
            g.candidate = false;
            stepTune(g.scan);
            return;
        }
        if (k == APP_KEY_3 || k == APP_KEY_9) return;
        g.scan = 0;
        if (k == APP_KEY_STAR || k == APP_KEY_EXIT) return;
    }
    unsigned group=si();
    switch(k) {
    case APP_KEY_UP: case APP_KEY_DOWN:
        g.rx.bfo=0; stepTune(A->nav_dir(k)); break;
    case APP_KEY_1: case APP_KEY_7:
        if (k==APP_KEY_1 && g.c.step[group]<7u) ++g.c.step[group];
        if (k==APP_KEY_7 && g.c.step[group]) --g.c.step[group];
        readStep();
        break;
    case APP_KEY_2: case APP_KEY_8: {
        if (k==APP_KEY_2 && g.rx.att<37) ++g.rx.att;
        if (k==APP_KEY_8 && g.rx.att) --g.rx.att;
        control(SI_RX_ATT); break;
    }
    case APP_KEY_STAR:
        g.scan = 1;
        g.candidate = false;
        g.rx.bfo = 0;
        stepTune(g.scan);
        break;
    case APP_KEY_4: g.meter=!g.meter; break;
    case APP_KEY_5: g.entry=true; g.inLen=0; break;
    case APP_KEY_6:
        { unsigned ssb=isSsb(); g.c.bw[ssb]=(g.c.bw[ssb]+1)%(ssb?6:7); control(SI_RX_BW); }
        break;
    case APP_KEY_SIDE1: case APP_KEY_SIDE2:
        if (isSsb()) {
            int b=g.rx.bfo+(k==APP_KEY_SIDE1?10:-10);
            if (b>=-32000 && b<=32000) { g.rx.bfo=b; tune(); }
        } break;
    case APP_KEY_0: mode(g.c.mode == M_USB ? M_AM : g.c.mode + 1u); break;
    case APP_KEY_F: if (isSsb()) mode(g.c.mode==M_LSB?M_USB:M_LSB); break;
    case APP_KEY_EXIT: g.running=false; break;
    }
}
static void defaults(void)
{
    g.c.mode = M_AM;
    g.c.hz[M_AM] = 9650000u;
    g.c.hz[M_LSB] = 7100000u; g.c.hz[M_USB] = 14200000u;
    g.c.step[0] = 2; g.c.step[1] = 1; g.c.step[2] = 2;
    g.c.bw[0] = 0; g.c.bw[1] = 2;
}

static void load(void)
{
    saved_t v;
    A->cfg_load((uint8_t *)&v, sizeof(v));
    defaults();
    if (v.mode >= M_N) return;
    g.c.mode = v.mode == M_FM ? M_AM : v.mode;
    g.c.hz[M_AM] = v.amk * 1000u;
    g.c.hz[M_LSB] = v.lsb; g.c.hz[M_USB] = v.usb;
    g.c.step[0] = v.st & 3u; g.c.step[1] = (v.st >> 2) & 7u; g.c.step[2] = (uint8_t)(v.st >> 5);
    if (v.bwv & 0x80u) g.c.step[0] |= (v.bwv >> 1) & 4u;
    else {
        if (g.c.step[0]==3) g.c.step[0]=4;
        if (g.c.step[1]==4) g.c.step[1]=5;
    }
    g.c.bw[0] = v.bwv & 7u; g.c.bw[1] = (v.bwv >> 4) & 7u;
    for (uint8_t m = M_AM; m < M_N; m++)
        if (g.c.hz[m] < MIN_HZ || g.c.hz[m] > MAX_HZ) { defaults(); return; }
    if (g.c.step[0] > 6 || g.c.bw[0] > 6 || g.c.bw[1] > 5) defaults();
}

static void save(void)
{
    saved_t v;
    v.fm10k = 9800; /* reserved for older readers */
    v.amk = (uint16_t)(g.c.hz[M_AM] / 1000u);
    v.lsb = g.c.hz[M_LSB]; v.usb = g.c.hz[M_USB];
    v.mode = g.c.mode;
    v.st = (uint8_t)((g.c.step[0] & 3u) | (g.c.step[1] << 2) | (g.c.step[2] << 5));
    v.bwv = (uint8_t)(0x80u | ((g.c.step[0]&4u)<<1) | g.c.bw[0] | (g.c.bw[1] << 4));
    A->cfg_save((const uint8_t *)&v, sizeof(v));
}

__attribute__((section(".text.entry"), used))
void app_main(const app_api_t *api)
{
    A = api;
    A->backlight_on();
    if (A->api_size < APP_API_SIZE_OLAFI_SI || !A->si_control) {
        A->display_clear();
        A->print_normal(LCD_STR("No Si4732 / K10 FW", "需K10短波固件"), 0, 127, 3);
        A->blit_full();
        A->delay_ms(1500);
        return;
    }
    load();
    A->set_af(APP_AF_MUTE);                 /* BK4829 quiet, Si4732 owns the speaker */
    powerUp();

    g.running = g.meter = true;
    uint8_t held = APP_KEY_INVALID, t = 0;
    uint16_t heldMs = 0;
    bool ignore = true, dirty = true;
    while (g.running) {
        const uint8_t key = A->get_key();
        if (ignore) {
            if (key == APP_KEY_INVALID) ignore = false;
        } else if (key == APP_KEY_SAVER) {
            held = APP_KEY_INVALID;
        } else if (key == APP_KEY_INVALID || key == APP_KEY_WAKE || key == APP_KEY_PTT) {
            held = APP_KEY_INVALID; heldMs = 0;
            if (key == APP_KEY_WAKE) dirty = true;
        } else if (key != held) {
            A->backlight_on();
            held = key; heldMs = 0;
            onKey(key);
            dirty = true;
        } else if (!g.entry && g.rx.ok && (key == APP_KEY_UP || key == APP_KEY_DOWN)) {
            heldMs = (uint16_t)(heldMs + 50u);
            if (heldMs >= 400u) { onKey(key); dirty=true; }   /* repeat: frequency lines only */
        }
        if (!g.rx.ok) { g.scan = 0; g.entry = false; }
        const bool saver = key == APP_KEY_SAVER;
        if (dirty && !saver) { draw(); dirty = false; t = 0; }
        else if (g.rx.ok && (g.scan || (!saver && !g.entry && g.meter)) &&
                 ++t >= (g.scan ? 4 : 10)) {
            t = 0;
            uint8_t oldRssi = g.rx.rssi, oldSnr = g.rx.snr;
            control(SI_RX_SIGNAL);
            if (g.scan) {
                // Confirm twice at one frequency, polling keys between samples.
                if (g.rx.rssi >= 20 && g.rx.snr >= 6) {
                    if (g.candidate) g.scan = 0;
                    g.candidate = true;
                } else {
                    g.candidate = false;
                    stepTune(g.scan);
                    if (!g.rx.ok) g.scan = 0;
                }
                dirty = true;
            } else if (g.rx.rssi != oldRssi || g.rx.snr != oldSnr) drawRsq(true);
        }
        if (!g.running) break;
        for (uint8_t i = 0; i < 5; i++) { A->delay_ms(10); A->backlight_update(); }
    }

    control(SI_RX_CLOSE);
    A->audio_path(false);
    while (A->get_key() != APP_KEY_INVALID) A->delay_ms(10);
    save();
}
