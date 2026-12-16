/* UV-K10 Pro built-in GNSS (CASIC AT6558-class module).
 *
 * Hardware (stock 8.02.16): module power = BK4829 GPIO6, NMEA on USART1
 * (PA9/PA10, shared with the K-port programming cable). The module talks at
 * 9600 baud (measured 2026-12-05: at 115200 only 0x00 bytes arrive, so no
 * sentence was ever parsed). Request GGA and RMC once after power-on.
 * The GPS setting, an open position page, or a live APRS timer can own power.
 * With no owner, restore 38400 baud for K-port programming. */

#include "app/k10_text.h"
#include <string.h>
#include "app/k10_gps.h"
#include "app/k10_aprs.h"
#include "app/k10_aprs_modem.h"
#include "driver/bk4819.h"
#include "driver/keyboard.h"
#include "driver/st7565.h"
#include "driver/system.h"
#include "driver/uart.h"
#include "external/printf/printf.h"
#include "misc.h"
#include "settings.h"
#include "scheduler.h"
#include "ui/helper.h"
#include "ui/ui.h"
#ifdef ENABLE_OLAFI
#include "ui/menu.h"
#endif
#include "py32f071_ll_dma.h"

#define GPS_DMA_CHANNEL LL_DMA_CHANNEL_2   /* same channel as driver/uart.c */

typedef struct {
    char time[9];      /* hh:mm:ss */
    char date[9];      /* dd/mm/yy */
    char lat[13];      /* ddmm.mmmmm N */
    char lon[14];      /* dddmm.mmmmm E */
    char alt[9];       /* metres */
    char sats[3];
    uint32_t sentences;
} gps_info_t;

static gps_info_t gGps;
static uint32_t powerTick, lastRmc, lastFixReport;
static uint32_t firstFixTicks;
static bool firstFixSeen, configurePending;
static bool reportedFix;
static bool pagePower;
static char       gLine[96];
static uint8_t    gLineLen;

static uint8_t hexval(char c)
{
    if (c >= '0' && c <= '9') return (uint8_t)(c - '0');
    if (c >= 'A' && c <= 'F') return (uint8_t)(c - 'A' + 10);
    return 0xFF;
}

/* Copy NMEA field n (0 = talker+type) of the current line into dst. */
static bool field(unsigned n, char *dst, unsigned size)
{
    const char *p = gLine;
    while (n && *p) { if (*p++ == ',') n--; }
    unsigned i = 0;
    while (*p && *p != ',' && *p != '*' && i + 1 < size) dst[i++] = *p++;
    dst[i] = 0;
    return *p == ',' || *p == '*';
}

/* "hhmmss..." -> "hh:mm:ss" (sep ':') or "ddmmyy" -> "dd/mm/yy" */
static void split3(char *dst, const char *f, char sep)
{
    dst[0] = f[0]; dst[1] = f[1]; dst[2] = sep;
    dst[3] = f[2]; dst[4] = f[3]; dst[5] = sep;
    dst[6] = f[4]; dst[7] = f[5]; dst[8] = 0;
}

/* Keep the display precision. APRS takes the first two fractional minute digits. */
static bool coordinate(unsigned n, unsigned deg, char *out)
{
    char f[20], h[2];
    if (!field(n, f, sizeof(f)) || !field(n + 1, h, sizeof(h)) ||
        !(deg == 2 ? h[0] == 'N' || h[0] == 'S' : h[0] == 'E' || h[0] == 'W'))
        return false;
    unsigned len = strlen(f);
    unsigned dot = deg + 2;
    if (len <= dot + 1 || f[dot] != '.' || f[deg] > '5') return false;
    unsigned degrees = 0;
    bool minutes = false;
    for (unsigned i = 0; i < len; ++i) {
        if (i == dot) continue;
        if (f[i] < '0' || f[i] > '9') return false;
        if (i < deg) degrees = degrees * 10 + f[i] - '0';
        else minutes |= f[i] != '0';
    }
    unsigned limit = deg == 2 ? 90 : 180;
    if (degrees > limit || (degrees == limit && minutes)) return false;
    if (len > dot + 6) len = dot + 6;
    memcpy(out, f, len);
#ifdef ENABLE_OLAFI
    /* Fixed-width minutes keep the hemisphere at a known offset. */
    while (len < dot + 6) out[len++] = '0';
#else
    if (len == dot + 2) out[len++] = '0';
#endif
    out[len++] = ' ';
    out[len++] = h[0];
    out[len] = 0;
    return true;
}

static bool six_digits(const char *f)
{
    for (unsigned i = 0; i < 6; ++i)
        if (f[i] < '0' || f[i] > '9') return false;
    return true;
}

static void parse_line(void)
{
    if (gLineLen < 10 || gLine[0] != '$' || gLine[6] != ',') return;
    const char *star = gLine + gLineLen - 3;
    if (*star != '*' || hexval(star[1]) > 15 || hexval(star[2]) > 15) return;
    uint8_t sum = 0;
    for (const char *p = gLine + 1; p < star; p++) sum ^= (uint8_t)*p;
    if (sum != (uint8_t)(hexval(star[1]) << 4 | hexval(star[2]))) return;

    const bool rmc = memcmp(gLine + 3, "RMC", 3) == 0;
    if (!rmc && memcmp(gLine + 3, "GGA", 3) != 0) return;
    char f[16];
    unsigned pos = rmc ? 3 : 2;
    field(rmc ? 2 : 6, f, sizeof(f));
    reportedFix = f[0] && !f[1] && (rmc ? f[0] == 'A' : f[0] >= '1' && f[0] <= '5') &&
                  coordinate(pos, 2, gGps.lat) && coordinate(pos + 2, 3, gGps.lon);
    lastFixReport = SCHEDULER_GetTick10ms();
    if (reportedFix && !firstFixSeen) {
        firstFixSeen = true;
        firstFixTicks = lastFixReport - powerTick;
    }
    if (rmc) {
        lastRmc = lastFixReport;
        gGps.time[0] = gGps.date[0] = 0;
        field(1, f, sizeof(f));
        if (reportedFix && six_digits(f) && (f[0] < '2' || (f[0] == '2' && f[1] <= '3')) &&
            f[2] < '6' && f[4] < '6') split3(gGps.time, f, ':');
        field(9, f, sizeof(f));
        if (reportedFix && strlen(f) == 6 && six_digits(f)) split3(gGps.date, f, '/');
    } else {
        field(7, gGps.sats, sizeof(gGps.sats));
        field(9, gGps.alt, sizeof(gGps.alt));
    }
    gGps.sentences++;
#ifdef ENABLE_OLAFI
    if (reportedFix && gScreenToDisplay == DISPLAY_MENU && UI_MENU_GetCurrentMenuId() == MENU_K10_POSITION)
        gUpdateDisplay = true;
#endif
}

static void feed(uint8_t c)
{
    if (c == '$') gLineLen = 0;
    if (c == '\r' || c == '\n') {
        if (gLineLen) {
            gLine[gLineLen] = 0;
            parse_line();
        }
        gLineLen = 0;
        return;
    }
    if (gLineLen < sizeof(gLine) - 1)
        gLine[gLineLen++] = (char)c;
}

#ifdef ENABLE_K10_ZH
#include "ui/k10_zh.h"
static bool details_page;
#endif

#ifdef ENABLE_OLAFI
/* Keep all five fractional minute digits for the LCD. Only APRS truncates
 * to hundredths of a minute. Rounding the total carries 60 seconds into
 * the next minute or degree, including at the poles and the date line. */
static void draw_angle(const char *p, unsigned digits, unsigned y)
{
    char line[16];  /* DDD°MM'SS.ss" H, using the LCD degree glyph at 0x7f */
    if (p) {
        unsigned deg = 0, minutes = 0;
        for (unsigned i = 0; i < digits; ++i)
            deg = deg * 10 + *p++ - '0';
        for (unsigned i = 0; i < 8; ++i) {
            if (i == 2) { ++p; continue; }  /* decimal point */
            minutes = minutes * 10 + *p++ - '0';
        }
        /* Each 0.00001 minute contributes 0.06 centiseconds. */
        unsigned cs = deg * 360000 + (minutes * 6 + 50) / 100;
        unsigned seconds = cs / 100;
        unsigned mins = seconds / 60;
        sprintf(line, "%3u\x7f%02u'%02u.%02u\" %c", mins / 60, mins % 60,
                seconds % 60, cs % 100, p[1]);
    }
    ZH_Draw(p ? line : " --", LCD_WIDTH - 15 * 6 - 4, 0, y, 6);
}

void K10_GPS_DrawDMS(bool fix)
{
    draw_angle(fix ? gGps.lat : NULL, 2, 14);
    draw_angle(fix ? gGps.lon : NULL, 3, 28);
}
#endif

static void draw(void)
{
    char s[36];
    UI_DisplayClear();
#ifdef ENABLE_K10_ZH
    UI_StatusClear();
    sprintf(s, "GPS %s   < >   %u/2", gSetting_k10_gps ? "ON" : "PAGE", details_page + 1u);
    GUI_DisplaySmallest(s, 2, 1, true, true);
    ST7565_BlitStatusLine();
    const bool fix = K10_GPS_HasFix();
    if (details_page) {
        ZH_Draw(K10_TEXT("GPS details", "定位详情"), 0, 127, 0, 6);
        sprintf(s, "UTC %s %s", gGps.time[0] ? gGps.time : "--:--:--", gGps.date);
        ZH_DrawSmall(s, 1, 0, 13, 6);
        sprintf(s, "NMEA %u", (unsigned)gGps.sentences);
        ZH_DrawSmall(s, 1, 0, 22, 6);
        sprintf(s, firstFixSeen ? K10_TEXT("First fix %us", "首次定位 %u秒") :
                                 K10_TEXT("Searching %us", "搜星 %u秒"),
                (unsigned)((firstFixSeen ? firstFixTicks : SCHEDULER_GetTick10ms() - powerTick) / 100));
        ZH_Draw(s, 1, 0, 31, 6);
        ZH_Draw(K10_TEXT("* GPS ON/OFF  EXIT", "*开关定位  EXIT"), 0, 127, 44, 6);
    } else {
        ZH_Draw(fix ? K10_TEXT("GPS fix", "已定位") : K10_TEXT("No GPS fix", "未定位"), 0, 127, 0, 6);
#ifdef ENABLE_OLAFI
        ZH_Draw(K10_TEXT("Lat", "纬度"), 4, 0, 14, 6);
        ZH_Draw(K10_TEXT("Lon", "经度"), 4, 0, 28, 6);
        K10_GPS_DrawDMS(fix);
#else
        sprintf(s, K10_TEXT("Lat  %s", "纬度  %s"), fix ? gGps.lat : "-");
        ZH_Draw(s, 2, 0, 14, 6);
        sprintf(s, K10_TEXT("Lon  %s", "经度  %s"), fix ? gGps.lon : "-");
        ZH_Draw(s, 2, 0, 28, 6);
#endif
        sprintf(s, K10_TEXT("Alt %sm  Sat %s", "海拔 %sm  星 %s"),
                fix && gGps.alt[0] ? gGps.alt : "--", fix && gGps.sats[0] ? gGps.sats : "--");
        ZH_Draw(s, 0, 127, 43, 6);
    }
#else
    sprintf(s, "GPS %s  %s", gSetting_k10_gps ? K10_TEXT("ON", "开") : K10_TEXT("PAGE", "查看"),
            K10_GPS_HasFix() ? K10_TEXT("FIX", "已定位") : (gGps.sentences ? K10_TEXT("NO FIX", "未定位") : "--"));
    UI_PrintStringSmallBold(s, 0, 0, 0);
    sprintf(s, "UTC %s %s", gGps.time[0] ? gGps.time : "--:--:--", gGps.date);
    UI_PrintStringSmallNormal(s, 0, 0, 1);
    sprintf(s, K10_TEXT("LAT %s", "纬度 %s"), K10_GPS_HasFix() && gGps.lat[0] ? gGps.lat : "-");
    UI_PrintStringSmallNormal(s, 0, 0, 2);
    sprintf(s, K10_TEXT("LON %s", "经度 %s"), K10_GPS_HasFix() && gGps.lon[0] ? gGps.lon : "-");
    UI_PrintStringSmallNormal(s, 0, 0, 3);
    sprintf(s, K10_TEXT("ALT %sm SAT %s", "海拔 %sm 星数 %s"), gGps.alt[0] ? gGps.alt : "-", gGps.sats[0] ? gGps.sats : "-");
    UI_PrintStringSmallNormal(s, 0, 0, 4);
    sprintf(s, "NMEA %u", (unsigned)gGps.sentences);
    UI_PrintStringSmallNormal(s, 0, 0, 5);
    UI_PrintStringSmallNormal(gSetting_k10_gps ? K10_TEXT("* GPS OFF  EXIT", "* 关闭定位 EXIT") : K10_TEXT("* GPS ON   EXIT", "* 开启定位 EXIT"), 0, 0, 6);

#endif
    ST7565_BlitFullScreen();
}

/* ---- background service: the "GPS" setting keeps the module on ---- */
static bool    gApplied;        /* hardware state currently applied */
static uint8_t gRd;             /* our read index in the USART1 RX DMA ring */

static void apply(bool on)
{
    if (on == gApplied)
        return;
    gApplied = on;
    gUpdateStatus = true;
    K10_GpsPower(on);
    UART_SetBaudRate(on ? 9600 : 38400);     /* GPS 9600 / K-port programming 38400 */
    gRd = (uint8_t)(sizeof(UART_DMA_Buffer) - LL_DMA_GetDataLength(DMA1, GPS_DMA_CHANNEL));
    if (on) {
        reportedFix = firstFixSeen = false;
        powerTick = SCHEDULER_GetTick10ms();
        configurePending = true;
        memset(&gGps, 0, sizeof(gGps));
        gLineLen = 0;
    }
}

static void drain(void)
{
    const uint8_t wr = (uint8_t)(sizeof(UART_DMA_Buffer) - LL_DMA_GetDataLength(DMA1, GPS_DMA_CHANNEL));
    while (gRd != wr)
        feed(UART_DMA_Buffer[gRd++]);
}

void K10_GPS_SetEnabled(bool on)
{
    gSetting_k10_gps = on;
    K10_GPS_Service10ms();
}

K10_GpsState K10_GPS_State(void)
{
    if (!gApplied) return GPS_OFF;
    if (!gGps.sentences) return GPS_STARTING;
    return K10_GPS_HasFix() ? GPS_LOCKED : GPS_SEARCHING;
}

bool K10_GPS_HasFix(void)
{
    return gApplied && reportedFix && SCHEDULER_GetTick10ms() - lastFixReport < 1500;
}

/* APRS position "ddmm.mmN" / "dddmm.mmE" from the latest valid GGA or RMC */
bool K10_GPS_AprsPos(char lat[9], char lon[10])
{
    if (!K10_GPS_HasFix())
        return false;
    /* Preserve APRS minute truncation even if the LCD rounds up. */
    memcpy(lat, gGps.lat, 7);
    memcpy(lon, gGps.lon, 8);
#ifdef ENABLE_OLAFI
    lat[7] = gGps.lat[sizeof(gGps.lat) - 2];
    lon[8] = gGps.lon[sizeof(gGps.lon) - 2];
#else
    lat[7] = gGps.lat[strlen(gGps.lat) - 1];
    lon[8] = gGps.lon[strlen(gGps.lon) - 1];
#endif
    lat[8] = lon[9] = 0;
    return true;
}

/* own position in microdegrees (fix only) */
bool K10_GPS_Pos(int32_t *lat_ude, int32_t *lon_ude)
{
    char la[9], lo[10];
    if (!K10_GPS_AprsPos(la, lo))
        return false;
    return K10_GPS_ParseAprs(la, lo, lat_ude, lon_ude);
}

/* Convert the common decoder's centi-arcseconds to microdegrees.
 * Divide by 60 first: input precision is 0.01 minute, even at 180°. */
bool K10_GPS_ParseAprs(const char *la, const char *lo, int32_t *lat_ude, int32_t *lon_ude)
{
    char q[18];
    memcpy(q,la,8);
    memcpy(q+9,lo,9);
    int32_t lat,lon;
    if (!aprs_point(q,&lat,&lon)) return false;
    *lat_ude=lat/60*500/3;
    *lon_ude=lon/60*500/3;
    return true;
}

/* UTC hh mm ss of the last RMC (fix only) */
bool K10_GPS_Utc(uint8_t hms[3])
{
    if (!K10_GPS_HasFix() || !gGps.time[0] || SCHEDULER_GetTick10ms() - lastRmc >= 1500)
        return false;
    hms[0] = (uint8_t)((gGps.time[0] - '0') * 10 + gGps.time[1] - '0');
    hms[1] = (uint8_t)((gGps.time[3] - '0') * 10 + gGps.time[4] - '0');
    hms[2] = (uint8_t)((gGps.time[6] - '0') * 10 + gGps.time[7] - '0');
    return true;
}

/* Unix seconds from the last RMC (fix, date and time) */
bool K10_GPS_Epoch(uint32_t *t)
{
    uint8_t hms[3];
    if (!K10_GPS_Utc(hms) || !gGps.date[0])
        return false;
    uint32_t d = (uint32_t)((gGps.date[0] - '0') * 10 + gGps.date[1] - '0');
    uint32_t m = (uint32_t)((gGps.date[3] - '0') * 10 + gGps.date[4] - '0');
    int32_t  y = 2000 + (gGps.date[6] - '0') * 10 + gGps.date[7] - '0';
    if (m < 1 || m > 12 || d < 1 || d > 31 || y < 2024)
        return false;
    y -= m <= 2;
    const uint32_t yoe = (uint32_t)(y - 2000);            /* era 5 starts in 2000 */
    const uint32_t doy = (153 * (m > 2 ? m - 3 : m + 9) + 2) / 5 + d - 1;
    const uint32_t doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
    const uint32_t days = 5u * 146097u + doe - 719468u;
    *t = days * 86400u + hms[0] * 3600u + hms[1] * 60u + hms[2];
    return true;
}

void K10_GPS_Service10ms(void)
{
    K10_GPS_ServiceRX(false);
}

void K10_GPS_ServiceRX(bool receiving)
{
#ifdef ENABLE_FEAT_F4HWN_SLEEP
    apply(pagePower || ((gSetting_k10_gps || K10_APRS_NeedsGPS()) && !gWakeUp));      /* follows the menu / side-key setting, off in deep sleep */
#else
    apply(pagePower || gSetting_k10_gps || K10_APRS_NeedsGPS());      /* follows the menu / side-key setting */
#endif
    if (gApplied) {
        // Sending the setup sentence synchronously at 9600 baud interrupts
        // 8 kHz sampling. Keep draining DMA but defer setup during a packet.
        if (!receiving && configurePending && SCHEDULER_GetTick10ms() - powerTick >= 100) {
            configurePending = false;
            static const char pcas[] = "$PCAS03,1,0,0,0,1,0,0,0*02\r\n";
            UART_Send(pcas, sizeof(pcas) - 1);
        }
        drain();
    }
    {   /* status-bar "G" icon: redraw when NMEA starts or the fix changes */
        static uint8_t shown = 0xFF;
        const uint8_t now = K10_GPS_State();
        if (now != shown) {
            shown = now;
            gUpdateStatus = true;
#ifdef ENABLE_OLAFI
            if (gScreenToDisplay == DISPLAY_MENU) gUpdateDisplay = true;
#endif
        }
    }
}

/* Status page. With the GPS setting off the module is powered only while the
 * page is open; '*' toggles the setting itself (saved). */
void K10_GPS_PagePower(bool on)
{
    pagePower = on;
    K10_GPS_Service10ms();
}

void K10_GPS_Page(void)
{
    KEY_Code_t last = KEYBOARD_Poll();       /* the key that opened us is still down */
    bool beacon_was = true, armed = false;   /* opened by a beacon-key press */
    uint8_t tick = 0;

#ifdef ENABLE_K10_ZH
    details_page = false;
#endif
    K10_GPS_PagePower(true);
    draw();

    for (;;) {
        K10_GPS_Service10ms();
        SYSTEM_DelayMs(10);

        /* keys act on release */
        const KEY_Code_t key = KEYBOARD_Poll();
        const bool beacon = KEYBOARD_K10BeaconDown();
        if (key != last) {
            if (key == KEY_INVALID) {
                if (last == KEY_EXIT)
                    break;
#ifdef ENABLE_K10_ZH
                if (last == KEY_UP || last == KEY_DOWN) {
                    details_page = !details_page;
                    draw();
                }
#endif
                if (last == KEY_STAR) {
                    gSetting_k10_gps = !gSetting_k10_gps;
                    SETTINGS_SaveSettings();
                    draw();
                }
            }
            last = key;
        }
        if (beacon_was && !beacon) {   /* beacon key released: the first one is the opening press */
            if (armed)
                break;
            armed = true;
        }
        beacon_was = beacon;

        if (++tick >= 50) {          /* redraw twice a second */
            tick = 0;
            draw();
        }
    }

    gUpdateStatus = true;
    K10_GPS_PagePower(false);         /* back to the saved setting */
}

/* ------------------------------------------------ position for the apps */
static bool    gPhoneValid;
static int32_t gPhoneLat, gPhoneLon;     /* microdegrees */

static int32_t ddmm_to_ude(uint32_t v)   /* ddmm.mmmm x 10000 -> microdegrees */
{
    return (int32_t)((v / 1000000u) * 1000000u + (v % 1000000u) * 10u / 6u);
}

void K10_GPS_SetPhonePos(uint32_t lat, char ns, uint32_t lon, char ew)
{
    if (lat > 90000000u || lon > 180000000u)
        return;
    gPhoneLat = ddmm_to_ude(lat);
    gPhoneLon = ddmm_to_ude(lon);
    if (ns == 'S') gPhoneLat = -gPhoneLat;
    if (ew == 'W') gPhoneLon = -gPhoneLon;
    gPhoneValid = true;
}

bool K10_GPS_AppPos(int32_t *lat_cas, int32_t *lon_cas)
{
    int32_t la, lo;
    if (!K10_GPS_Pos(&la, &lo)) {
        if (!gPhoneValid)
            return false;
        la = gPhoneLat;
        lo = gPhoneLon;
    }
    *lat_cas = la / 25 * 9 + (la % 25) * 9 / 25;   /* x 0.36 without overflow */
    *lon_cas = lo / 25 * 9 + (lo % 25) * 9 / 25;
    return true;
}
