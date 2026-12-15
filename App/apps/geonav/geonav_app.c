/* Copyright 2026 — Apache-2.0
 * GeoNav: bearing and distance from GNSS or the shared APRS point to a target
 * handed off by a receiver overlay.
 */
#include <stdint.h>
#include <stdbool.h>
#include "../app_api.h"
#include "../aprs_history.h"
#include "../../app/k10_aprs_modem.h"
#include "../geonav_handoff.h"
#include "geonav_assets.h"

#define LAT_MAX_CAS  32400000L
#define LON_MAX_CAS  64800000L
#define CIRCLE_CAS  129600000L
#define BATTERY_MS       1000u
#define LOOP_MS            20u
#define CX     ((int16_t)DIAL_R)    /* dial centre, both axes */
#define COL_X              58u     /* right column, beside the dial */
#define RULE_Y             26u
#define ROW_ALT_Y          30u
#define ROW_EL_Y           38u
#define ROW_SCALE_Y        46u
#define ICON_X             53u
#define HINT_Y             50u
#define UI(off) (ui + (off) - T_TITLE)

static const app_api_t *A;
static bool roster;

uint64_t __aeabi_uidivmod(uint32_t n, uint32_t d) { return A->uidivmod(n, d); }
uint64_t __aeabi_uidiv(uint32_t n, uint32_t d) __attribute__((alias("__aeabi_uidivmod")));
uint64_t __aeabi_idivmod(int32_t n, int32_t d) { return A->idivmod(n, d); }
uint64_t __aeabi_idiv(int32_t n, int32_t d) __attribute__((alias("__aeabi_idivmod")));

static char *put(char *out, const char *s)
{
    while (*s) *out++ = *s++;
    return out;
}

static uint32_t abs32(int32_t value)
{
    return value < 0 ? (uint32_t)-value : (uint32_t)value;
}

static uint32_t isqrt32(uint32_t n)
{
    uint32_t root = 0u, bit = 1u << 30;
    while (bit > n) bit >>= 2;
    while (bit) {
        if (n >= root + bit) {
            n -= root + bit;
            root = (root >> 1) + bit;
        } else {
            root >>= 1;
        }
        bit >>= 2;
    }
    return root;
}

/* Compass bearing of the (east, north) vector, in whole degrees. */
static uint16_t bearing(int32_t east, int32_t north)
{
    const uint32_t ae = abs32(east), an = abs32(north);
    const uint32_t mn = ae < an ? ae : an, mx = ae < an ? an : ae;
    uint32_t t, angle;
    if (!mx) return 0u;
    t = (mn << 12) / mx;
    angle = (450u * t + ((156u * t * (4096u - t)) >> 12) + 2048u) >> 12;
    if (ae > an) angle = 900u - angle;
    if (north < 0) angle = 1800u - angle;
    if (east < 0) angle = 3600u - angle;
    angle = (angle + 5u) / 10u;
    return (uint16_t)(angle >= 360u ? 0u : angle);
}

static unsigned home_position(unsigned mode,int32_t *lat, int32_t *lon)
{
    char raw[19];
    unsigned source=team_home(A,mode,raw);
    return source && A->aprs_point(raw,lat,lon) ? source : 0;
}

static uint8_t slen(const char *s)
{
    const char *e = s;
    while (*e) e++;
    return (uint8_t)(e - s);
}

/* Cosine of 0..90 degrees, Q1000. */
static int32_t cosine(uint32_t deg)
{
    uint16_t c = 0u;
    A->asset_read((uint16_t)(COS_Q1000 + deg * 2u), &c, sizeof(c));
    return c;
}

static bool target_valid(const geonav_handoff_t *target, int16_t n)
{
    return n >= (int16_t)sizeof(*target) &&
           (target->flags & GEONAV_HAS_POS) != 0u &&
           target->lat_cas >= -LAT_MAX_CAS && target->lat_cas <= LAT_MAX_CAS &&
           target->lon_cas >= -LON_MAX_CAS && target->lon_cas <= LON_MAX_CAS;
}

/* Equirectangular distance is accurate over radio range (a radiosonde, an APRS
 * station heard directly or through digipeaters). Scaling keeps the squared
 * vector inside uint32_t even across a hemisphere. */
static uint32_t navigation(int32_t home_lat, int32_t home_lon,
                           int32_t target_lat, int32_t target_lon,
                           uint16_t *heading)
{
    int32_t north = target_lat - home_lat;
    int32_t east = target_lon - home_lon;
    if (east > LON_MAX_CAS) east -= CIRCLE_CAS;
    else if (east < -LON_MAX_CAS) east += CIRCLE_CAS;

    const int32_t mean_lat = home_lat / 2 + target_lat / 2;
    uint32_t lat_deg = (abs32(mean_lat) + 180000u) / 360000u;
    if (lat_deg > 90u) lat_deg = 90u;
    const int32_t cos_q1000 = cosine(lat_deg);

    uint32_t unit = 1u;
    while (abs32(north) / unit > 30000u || abs32(east) / unit > 30000u)
        unit *= 10u;
    north /= (int32_t)unit;
    east /= (int32_t)unit;
    east = east * cos_q1000 / 1000;
    *heading = bearing(east, north);

    const uint32_t an = abs32(north), ae = abs32(east);
    const uint32_t root_cas = isqrt32(an * an + ae * ae) * unit;
    /* 111200 m/degree divided by 360000 centi-arcseconds/degree = 139/450. */
    return (root_cas / 450u) * 139u + ((root_cas % 450u) * 139u + 225u) / 450u;
}

/* Keep x=83..127 free for resident voltage and battery. An AX.25 call
 * including SSID is at most nine characters. No age for sonde snapshots. */
static void status(const char *ui, const struct station *st, unsigned source, const struct aprs_session *live)
{
    A->status_clear();
    if (live) {
        char age[8];
        unsigned elapsed=(A->ticks_ms()-st->received)/1000;
        char unit='s';
        if (elapsed>9999) { elapsed/=60; unit='m'; }
        if (elapsed>9999) { elapsed/=60; unit='h'; }
        char *end=A->append_u32(age,elapsed);
        *end++=unit;
        if (!st->received) { age[0]=age[1]='-'; end=age+2; } /* RX 1.5 */
        *end=0;
        A->print_tiny(st->msg.flags&GEONAV_APPROX ? "~" : "RX", 0, 1, true, true);
        A->print_tiny(st->msg.label, 10, 1, true, true);
        A->print_tiny(age, 62, 1, true, true);
    } else {
        A->print_tiny(st->msg.label[0] ? st->msg.label : UI(T_TITLE), 0, 1, true, true);
    }
    if (live && live->source)
        A->print_inverse(live->source==2?"GPS":"MEM",48,0,true,true,60);
    else if (source) A->print_tiny(source == 2 ? "GPS" : "MEM", 48, 1, true, true);
    A->draw_battery();
    char text[12];
    unsigned v=*A->sys_battery_voltage;
    char *o=A->append_u32(text,A->sys_battery_percent(v));
    *o++='%';
    if (o-text<4) *o++=' ';
    *o++='0'+v/100%10;
    *o++='.';
    *o++='0'+v/10%10;
    *o=0;
    memset(A->status_line+83,0,28);
    A->print_tiny(text,83,1,true,true);
    A->blit_status();
}

static void message_screen(const char *ui, uint16_t first, uint16_t second,
                           uint16_t hint)
{
    A->display_clear();
    for (uint8_t page = 0u; page < ICON_PAGES; page++)
        A->asset_read((uint16_t)(ICON + page * ICON_W), A->fb[page] + ICON_X, ICON_W);
    A->print_bold(UI(first), 0u, 127u, 4u);
    A->print_normal(UI(second), 0u, 127u, 5u);
    A->print_tiny(UI(hint), (uint8_t)((128u - slen(UI(hint)) * 4u) / 2u), HINT_Y,
                  false, true);
}

static void plot(int16_t x, int16_t y, bool black)
{
    if ((uint16_t)x >= 128u || (uint16_t)y >= 56u)
        return;
    uint8_t *b = &A->fb[y >> 3][x];
    const uint8_t mask = (uint8_t)(1u << (y & 7));
    *b = black ? (uint8_t)(*b | mask) : (uint8_t)(*b & ~mask);
}

/* Bresenham: the resident draw_line leaves gaps in steep lines. */
static void segment(int16_t x0, int16_t y0, int16_t x1, int16_t y1)
{
    const int16_t dx = x1 > x0 ? x1 - x0 : x0 - x1;
    const int16_t dy = y1 > y0 ? y0 - y1 : y1 - y0;   /* -|dy| */
    const int16_t sx = x0 < x1 ? 1 : -1, sy = y0 < y1 ? 1 : -1;
    int16_t err = dx + dy;
    for (;;) {
        plot(x0, y0, true);
        if (x0 == x1 && y0 == y1) return;
        const int16_t e2 = 2 * err;
        if (e2 >= dy) { err += dy; x0 += sx; }
        if (e2 <= dx) { err += dx; y0 += sy; }
    }
}

/* The static compass geometry is generated alongside the dial bitmap. */
static void arrow(int8_t p[8], unsigned heading, bool selected)
{
    unsigned angle=heading>180 ? 360-heading : heading;
    A->asset_read(ARROWS + (angle>90 ? 180-angle : angle)*8u, p, 8);
    for (unsigned axis=0; axis<2; axis++) {
        if (axis ? angle>90 : heading>180) {
            for (unsigned i=axis; i<6; i+=2) p[i]=2*CX-p[i];
            p[6+axis]=-p[6+axis];
        }
    }
    if (!selected) return;
    segment(CX, CX, p[0], p[1]);
    for (unsigned i=2; i<=4; i+=2)
        segment(p[0], p[1], p[i], p[i+1]);
}

static void row(const char *label, const char *value, uint8_t right, uint8_t y)
{
    A->print_tiny(label, COL_X + 2u, y, false, true);
    A->print_tiny(value, (uint8_t)(right - slen(value) * 4u), y, false, true);
}

static void degree_ring(uint8_t x, uint8_t y)
{
    A->draw_rect(A->fb, x, y, (int16_t)(x + 2u), (int16_t)(y + 2u), true);
}

static void draw_navigation(const char *ui, const struct tracks *t,
                            int32_t home_lat, int32_t home_lon)
{
    char line[24], table[T_DIR_STRIDE];
    char *out;
    int8_t p[8];
    unsigned sel=t->selected;
    const geonav_handoff_t *target=&t->list[sel].msg;
    uint16_t headings[HISTORY];
    uint32_t distances[HISTORY], farthest=0;
    for (unsigned i=0;i<t->count;i++) {
        const geonav_handoff_t *m=&t->list[i].msg;
        distances[i]=navigation(home_lat,home_lon,m->lat_cas,m->lon_cas,&headings[i]);
        if (distances[i]>farthest) farthest=distances[i];
    }
    uint32_t distance_m=distances[sel];
    uint16_t heading=headings[sel];
    A->display_clear();

    /* Fixed dial, then the azimuth: a radial from home to the rim, ended by
     * an arrow tip on the graduation. */
    for (uint8_t page = 0u; page < DIAL_PAGES; page++)
        A->asset_read((uint16_t)(DIAL + page * DIAL_W), A->fb[page], DIAL_W);
    arrow(p, heading,true);

    /* 1-2-5 range ring: twice the ring covers at least 1.25 x the distance,
     * so the target never reaches the arrow tip. */
    uint32_t ring_m = 100u;
    for (uint8_t k = 0u; ring_m * 8u < farthest * 5u; k = k == 2u ? 0u : (uint8_t)(k + 1u))
        ring_m = k == 1u ? ring_m * 5u / 2u : ring_m * 2u;
    /* Roster has no labelled ring. Spread the group across the available
     * pixels while keeping a single linear distance scale for all IDs. */
    if (roster && farthest) ring_m=farthest*DIAL_RING/20+1;
    /* Shared scale across all IDs. Draw the selected marker last. */
    for (unsigned j=t->count;j--;) {
        unsigned i=(sel+j)%t->count;
        arrow(p,headings[i],false);
        int radius=(int)(distances[i]*DIAL_RING/ring_m);
        int x=CX+((p[6]*radius+32)>>6), y=CX+((p[7]*radius+32)>>6);
        if (roster) {
            char id[3]={'1'+i,0,0};
            for (int dy=-3;dy<=3;dy++)
                for (int dx=-2;dx<=2;dx++) plot(x+dx,y+dy,true);
            A->print_tiny(id,x-1,y-2,false,false);
            id[1]=i==sel ? '>' : ' ';
            A->print_tiny(id,COL_X,3+10*i,false,true);
            A->print_tiny(t->list[i].msg.label,COL_X+10,3+10*i,false,true);
        } else if (j) A->draw_rect(A->fb,x-2,y-2,x+2,y+2,true);
        else for (int dy=-3;dy<=3;dy++)
            for (int dx=-3;dx<=3;dx++) {
                int d=abs32(dx)+abs32(dy);
                if (d<=3) plot(x+dx,y+dy,d<3);
            }
    }
    if (roster) return;
    A->draw_rect(A->fb, CX - 1, CX - 1, CX + 1, CX + 1, true);
    /* Distance in big digits, its unit beside them. */
    const char *unit = UI(T_KM) + 1;
    out = line;
    if (distance_m < 1000u) {
        out = A->append_u32(out, distance_m); unit = UI(T_M) + 1;
    } else if (distance_m < 100000u) {
        out = A->append_u32(out, distance_m / 1000u); *out++ = '.';
        *out++ = (char)('0' + (distance_m % 1000u) / 100u);
    } else {
        out = A->append_u32(out, (distance_m + 500u) / 1000u);
    }
    *out = '\0';
    A->display_freq(line, COL_X, 0u, false);
    uint8_t x = COL_X;
    for (const char *c = line; *c; c++) x = (uint8_t)(x + (*c == '.' ? 3u : 13u));
    A->print_normal(unit, (uint8_t)(x + 2u), 0u, 1u);

    /* "AZ 327° NNW": tag, whole degrees, ring, 16-point direction. */
    const uint8_t direction = (uint8_t)(((uint32_t)heading * 2u + 22u) / 45u) & 15u;
    A->asset_read((uint16_t)(T_DIR + direction * T_DIR_STRIDE), table, T_DIR_STRIDE);
    A->print_inverse(UI(T_AZ), COL_X + 2u, 2u, false, true, COL_X + 10u);
    out = A->append_u32(line, heading); *out = '\0';
    A->print_bold(line, COL_X + 14u, 0u, 2u);
    x = (uint8_t)(COL_X + 14u + (uint8_t)(out - line) * 7u);
    degree_ring(x, 16u);
    A->print_normal(table, (uint8_t)(x + 5u), 0u, 2u);

    for (x = COL_X + 2u; x < 128u; x += 2u)
        A->fb[RULE_Y >> 3][x] |= (uint8_t)(1u << (RULE_Y & 7u));

    if (target->flags & GEONAV_HAS_ALT)
        out = put(A->append_i32(line, target->alt_m), UI(T_M));
    else {
        line[0] = line[1] = '-';
        out = line + 2;
    }
    *out = '\0';
    row(UI(T_ALT), line, 128u, ROW_ALT_Y);

    /* Elevation over a flat horizon, from the target altitude. */
    if (target->flags & GEONAV_HAS_ALT) {
        out = A->append_u32(line, bearing(target->alt_m > 0 ? target->alt_m : 0,
                                          (int32_t)distance_m));
        *out = '\0';
        row(UI(T_EL), line, 123u, ROW_EL_Y);
        degree_ring(124u, ROW_EL_Y);
    } else {
        row(UI(T_EL), line, 128u, ROW_EL_Y);   /* line still holds the ALT row's "--" */
    }

    out = ring_m < 1000u ? put(A->append_u32(line, ring_m), UI(T_M))
                         : put(A->append_u32(line, ring_m / 1000u), UI(T_KM));
    *out = '\0';
    row(UI(T_SCALE), line, 128u, ROW_SCALE_Y);
}

/* No libc is linked into overlays. */
void *memset(void *d, int c, size_t n)
{
    for (size_t i=0; i<n; i++) ((uint8_t *)d)[i]=c;
    return d;
}
void *memcpy(void *d, const void *s, size_t n)
{
    for (size_t i=0; i<n; i++) ((uint8_t *)d)[i]=((const uint8_t *)s)[i];
    return d;
}

/* While the dial owns the overlay, use the resident Bell 202 modem.
 * Yield between frames for keys/GPS. Never block EXIT on a noisy signal. */
struct listener {
    struct aprs_demodulator demod;
    int32_t dc;
};

static bool listen(struct listener *rx, struct aprs_session *s)
{
    struct aprs_packet pkt;
    uint32_t next=A->cycles_48mhz();
    for (unsigned i=1; ; i++) {
        while ((int32_t)(A->cycles_48mhz()-next)<0) {}
        next+=48000000u/8000;
        int sample=A->af_capture_sample();
        rx->dc+=sample-(rx->dc>>8);
        unsigned n=A->aprs_sample(&rx->demod,sample-(rx->dc>>8),&pkt);
        if (n) {
            s->count=A->aprs_push(s,s->count,rx->demod.frame,n);
            s->nOk++;
            if (++s->cur>=s->count) { s->cur=0; s->top=0; }
            return true;
        }
        if (i>=400 && (!rx->demod.active || !rx->demod.length || i>=20000)) return false;
    }
}

__attribute__((section(".text.entry"), used))
void app_main(const app_api_t *api)
{
    /* Sonde handoffs remain snapshots. APRS sessions follow the selected source. */
    struct tracks snapshot={.count=1};
    struct tracks *t=&snapshot;
    geonav_handoff_t *msg=&t->list[0].msg;
    char from[APP_NAME_LEN + 1];
    char ui[UI_SIZE];
    int32_t home_lat=0, home_lon=0;
    A=api;
    int16_t received=A->handoff_read(msg,sizeof(*msg),from);
    bool have_target=target_valid(msg,received);
    struct aprs_session *s=have_target ? *api->rx_session : NULL;
    unsigned n=0;
    while (have_target && n<sizeof(msg->label)-1 && (unsigned)(msg->label[n]-' ')<=94) n++;
    /* Preserve the sender's full fixed-width identifier on sonde return. */
    char saved=msg->label[n];
    msg->label[n]=0;
    if (s) {
        s->tracking=1;
        t=&s->team;
        unsigned i=0;
        for (;i<t->count;i++) {
            unsigned k=0;
            while (msg->label[k] && msg->label[k]==t->list[i].msg.label[k]) k++;
            if (msg->label[k]==t->list[i].msg.label[k]) break;
        }
        if (i==t->count) {
            if (i==HISTORY) i=t->selected;
            else t->count++;
            t->list[i]=snapshot.list[0];
            t->list[i].index=s->cur;
            t->list[i].received=s->received[s->cur];
        }
        t->selected=i;
    }
    A->asset_read(T_TITLE, ui, UI_SIZE);
    A->backlight_on();
    struct listener rx={.dc=2048*256};
    if (s) {
        api->af_capture_open();
        api->set_af(APP_AF_FM);
    }
    uint8_t previous=APP_KEY_INVALID;
    uint32_t check_at=0, battery_at=A->ticks_ms()-BATTERY_MS;
    bool refresh=true;
    unsigned source=0;
    for (;;) {
        struct station *st=&t->list[t->selected];
        uint32_t now=A->ticks_ms();
        bool battery=now-battery_at>=BATTERY_MS;
        if (battery) { battery_at=now; A->battery_sample(); }
        if (refresh || battery || now-check_at>=1000) {
            check_at=now;
            int32_t lat=0,lon=0;
            unsigned next=home_position(s?s->source:0,&lat,&lon);
            if (refresh || next!=source || lat!=home_lat || lon!=home_lon) {
                source=next;
                home_lat=lat;
                home_lon=lon;
                if (!have_target) message_screen(ui,T_NO_TARGET,T_OPEN_SOURCE,T_BACK);
                else if (!source) message_screen(ui,T_QTH_MISSING,T_SET_HOME,T_BACK);
                else draw_navigation(ui,t,lat,lon);
                A->blit_full();
            }
            status(ui,st,source,s);
        }
        refresh=s && listen(&rx,s);
        uint8_t key=A->get_key();
        if (key!=previous && key==APP_KEY_EXIT) {
            if (s) {
                s->tracking=0;
                A->af_capture_close();
                A->set_af(APP_AF_MUTE);
                unsigned index=st->index<s->count ? st->index : 0;
                if (s->cur!=index || st->index>=s->count) s->top=0;
                s->cur=index;
            } else msg->label[n]=saved;
            if (received>=0 && from[0]) A->handoff(from,&st->msg,(uint8_t)received);
            return;
        }
        if (s && previous!=key && (key==APP_KEY_UP || key==APP_KEY_DOWN)) {
            t->selected=(t->selected+(key==APP_KEY_UP ? t->count-1 : 1))%t->count;
            refresh=true;
            A->backlight_on();
        }
        if (s && previous!=key && key==APP_KEY_0) {
            if (++s->source>2) s->source=0;
            refresh=true;
        }
        if (s && previous!=key && key==APP_KEY_1) {
            roster=!roster;
            refresh=true;
        }
        previous=key;
        A->backlight_update();
        if (!s) A->delay_ms(LOOP_MS);
    }
}
