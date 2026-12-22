/* Resident K10 position beacon and AX.25 monitor. RF audio is on PB1 / ADC9. */
#include "app/k10_text.h"
#ifdef ENABLE_K10_ZH
#include "ui/k10_zh.h"
#endif
#include "font.h"
#include <string.h>
#include "app/k10_aprs.h"
#include "apps/aprs_station.h"
#ifdef ENABLE_OLAFI
#include "apps/aprs_history.h"
#include "apps/aprs_log.h"
#include "app/uart.h"
#include "driver/k10_ble.h"
#endif
#include "app/k10_aprs_modem.h"
#include "app/k10_gps.h"
#include "driver/bk4819.h"
#include "driver/keyboard.h"
#include "driver/py25q16.h"
#include "driver/st7565.h"
#include "driver/system.h"
#include "external/printf/printf.h"
#include "frequencies.h"
#include "helper/battery.h"
#include "misc.h"
#include "scheduler.h"
#include "radio.h"
#include "settings.h"
#include "functions.h"
#include "app/scanner.h"
#include "app/chFrScanner.h"
#include "ui/helper.h"
#include "ui/ui.h"
#include "py32f071_ll_adc.h"

#define PROFILE_ADDR 0x00A180u /* logical custom settings bank */
struct aprs_station profile;
static const uint8_t minutes[] = {0, 1, 5, 10, 30};
static uint32_t last_beacon, last_attempt;

uint32_t K10_APRS_BeaconFrequency(void) { return profile.seconds ? profile.frequency : 0; }
bool K10_APRS_NeedsGPS(void) { return profile.seconds && !profile.saved; }

static void load_profile(void)
{
    if (profile.version == 3)
        return;
    PY25Q16_ReadBuffer(PROFILE_ADDR, &profile, sizeof(profile));
    if (profile.version < 1 || profile.version > 3)
        memset(&profile, 0, sizeof(profile));
    if (profile.version != 3) {
        profile.seconds = profile.version == 2 && profile.power < sizeof(minutes)
                        ? minutes[profile.power] * 60u : 0;
        profile.power = OUTPUT_POWER_LOW1;
        profile.bandwidth = BANDWIDTH_WIDE;
    }
    if (profile.seconds < 5 || profile.seconds > 3600 ||
        profile.power > OUTPUT_POWER_HIGH || profile.bandwidth > BANDWIDTH_NARROW)
        profile.seconds = 0;
    profile.version = 3;
    profile.saved = profile.saved == 1;
    profile.call[6] = profile.lat[8] = profile.lon[9] = 0;
    for (unsigned i = 0; profile.call[i]; i++)
        if (!aprs_call_char(profile.call[i]))
            profile.call[i] = 0;
    int32_t lat, lon;
    if (!K10_GPS_ParseAprs(profile.lat, profile.lon, &lat, &lon)) {
        profile.saved = 0;
        profile.lat[0] = profile.lon[0] = 0;
    }
#ifdef ENABLE_OLAFI
    for (unsigned i=0; i<6 && profile.device[i]; i++)
        if (!aprs_call_char(profile.device[i])) profile.tag=0;
    if (profile.tag != APRS_STATION_TAG || profile.route >= 64 || profile.symbol >= 48 ||
        profile.comment_len > sizeof(profile.comment) || !profile.device[0] || profile.device[6]) {
        memset(&profile.tag, 0, sizeof(profile) - offsetof(struct aprs_station, tag));
        memcpy(profile.device, "APZK10", 6);
        memcpy(profile.icon, "/[", 2);
        profile.symbol = 5;
    }
#endif
    last_attempt = last_beacon = SCHEDULER_GetTick10ms();
}

static void save_profile(void)
{
    PY25Q16_WriteBuffer(PROFILE_ADDR, &profile, sizeof(profile), false);
}

#ifdef ENABLE_OLAFI
static bool station_dirty;

struct aprs_station *K10_APRS_Station(bool changed)
{
    load_profile();
    if (changed) {
        profile.tag = APRS_STATION_TAG;
        K10_GPS_PagePower(!profile.saved);
        station_dirty = true;
    }
    return &profile;
}
_Static_assert(offsetof(struct aprs_station, lon) == offsetof(struct aprs_station, lat) + 9, "coordinate layout");

unsigned K10_APRS_ReadPosition(char pos[19], bool live)
{
    if (live && K10_GPS_AprsPos(pos, pos + 9)) return 2;
    load_profile();
    if (!profile.lat[0]) return 0;
    memcpy(pos, (const char *)&profile + offsetof(struct aprs_station, lat), 19);
    return 1;
}

bool K10_APRS_StagePosition(const char pos[19])
{
    int32_t lat, lon;
    if (pos[8] || pos[18] || !K10_GPS_ParseAprs(pos, pos + 9, &lat, &lon)) return false;
    load_profile();
    /* Changing the saved point must not change GPS/MEM or re-arm a timer. */
    memcpy((char *)&profile + offsetof(struct aprs_station, lat), pos, 19);
    station_dirty = true;
    return true;
}

void K10_APRS_CommitPosition(void)
{
    if (station_dirty) {
        save_profile();
        station_dirty = false;
    }
}
#endif

/* Yield to voice during both settling delays. A cancelled attempt must
 * restore the caller's VFO and must not advance last_beacon. */
static bool settle(unsigned ms, bool automatic)
{
    do {
        if (automatic && KEYBOARD_K10TxKeyDown()) return false;
        SYSTEM_DelayMs(5);
        ms -= 5;
    } while (ms);
    return true;
}

static const char *transmit(const uint8_t *frame, unsigned len, bool automatic)
{
#ifndef ENABLE_K10_TX
    return K10_TEXT("TX disabled", "发射禁用");
#else
    uint32_t ranks = ADC1->SQR3, sampling = ADC1->SMPR3;
    LL_ADC_REG_SetSequencerRanks(ADC1, LL_ADC_REG_RANK_1, LL_ADC_CHANNEL_8);
    BATTERY_Sample(false);
    ADC1->SQR3 = ranks;
    ADC1->SMPR3 = sampling;
    if ((automatic && KEYBOARD_K10TxKeyDown()) || gTxVfo->Modulation != MODULATION_FM || TX_freq_check(gTxVfo->pTX->Frequency) ||
        SerialConfigInProgress() || !gBatteryDisplayLevel || gBatteryDisplayLevel > 6 ||
        (gTxVfo->BUSY_CHANNEL_LOCK && (BK4819_ReadRegister(BK4819_REG_0C) & 2)))
        return K10_TEXT("TX denied", "发射受限");

    struct aprs_modulator tx;
    aprs_modulator_start(&tx, frame, len, 300);
    RADIO_SetTxParameters();
    // Olafi manual packets keep the TX VFO sub-tone. Timed packets use
    // the private, tone-free simplex VFO prepared in beacon_due().
#ifndef ENABLE_OLAFI
    BK4819_WriteRegister(BK4819_REG_51, 0);
#endif
    BK4819_TransmitTone(false, 1200);
    bool cancelled = !settle(50, automatic);
    uint32_t deadline = SCHEDULER_Cycles();
    uint16_t tone, last = 0;
    const uint32_t cycles_per_bit = SystemCoreClock / 1200;
    while (!cancelled && (tone = aprs_modulator_step(&tx))) {
        if (automatic && KEYBOARD_K10TxKeyDown()) {
            cancelled = true;
            break;
        }
        if (tone != last)
            BK4819_WriteRegister(BK4819_REG_71, tone);
        last = tone;
        deadline += cycles_per_bit;
        while ((int32_t)(SCHEDULER_Cycles() - deadline) < 0) {
        }
    }
    BK4819_EnterTxMute();
    BK4819_ToggleGpioOut(BK4819_GPIO1_PIN29_PA_ENABLE, false);
    BK4819_WriteRegister(BK4819_REG_70, 0);  /* release the AFSK tone generator */
#ifdef ENABLE_OLAFI
    if (!cancelled && !automatic) APRS_Record(frame,len,true);
#endif
    return cancelled ? K10_TEXT("Listening", "接收中") : NULL;
#endif
}

/* Both transmitters require a current fix in GPS mode. Never substitute
 * a stored location for an explicitly selected live position. */
unsigned K10_APRS_Frame(uint8_t *frame)
{
    char lat[9], lon[10];
    if (!profile.call[0]) return 0;
    if (profile.saved)
        return aprs_position_frame(frame,profile.call,profile.lat,profile.lon);
    int32_t la, lo;
    if (!K10_GPS_AprsPos(lat, lon) || !K10_GPS_ParseAprs(lat, lon, &la, &lo)) return 0;
    return aprs_position_frame(frame,profile.call,lat,lon);
}

static const char *send_position(const struct aprs_station *p, bool automatic)
{
    uint8_t frame[APRS_MAX_POSITION];
    unsigned n = K10_APRS_Frame(frame);
    if (!n) return p->call[0] ? K10_TEXT("No GPS fix", "尚未定位") :
                                K10_TEXT("1:Call", "按1设置呼号");
    return transmit(frame, n, automatic);
}

static bool panel_idle(void)
{
    return KEYBOARD_GetKey() == KEY_INVALID && !KEYBOARD_K10ExtraKey() && !KEYBOARD_K10BeaconDown();
}

/* Shared deadline for the main loop and the foreground APRS receiver. */
static const char *beacon_due(bool in_page)
{
    load_profile();
    uint32_t now = SCHEDULER_GetTick10ms();
    if (!profile.seconds || now - last_beacon < profile.seconds * 100u ||
        now - last_attempt < 500u || !gTxVfo || !gRxVfo || !gCurrentVfo ||
        !profile.call[0] || (K10_APRS_NeedsGPS() && !K10_GPS_HasFix()) ||
        gScanStateDir != SCAN_OFF || gMonitor || gCssBackgroundScan || SCANNER_IsScanning() ||
        SerialConfigInProgress() || gPttIsPressed || gFlagPrepareTX ||
#ifdef ENABLE_DTMF_CALLING
        gSetting_KILLED ||
#endif
#ifdef ENABLE_FEAT_F4HWN_SLEEP
        gWakeUp ||
#endif
        (!in_page && (g_SquelchLost ||
         (gScreenToDisplay != DISPLAY_MAIN && gScreenToDisplay != DISPLAY_MENU) ||
         (gCurrentFunction != FUNCTION_FOREGROUND &&
          (gCurrentFunction != FUNCTION_POWER_SAVE || gRxIdleMode)))))
        return NULL;
    if (!panel_idle() || (BK4819_ReadRegister(BK4819_REG_0C) & 2))
        return NULL;
    last_attempt = now;
    if (TX_freq_check(profile.frequency)) return NULL;

    /* Use a private simplex VFO for carrier sensing and TX. Neither A/B nor
     * its persisted channel/offset is edited, even when dual watch is active. */
    VFO_Info_t packet = {0};
    VFO_Info_t *rx = gRxVfo, *tx = gTxVfo, *current = gCurrentVfo;
    const int16_t rssi_offset = gK10RssiOffset;
    packet.CHANNEL_SAVE = FREQ_CHANNEL_FIRST;
    packet.Band = FREQUENCY_GetBand(profile.frequency);
    packet.pRX = packet.pTX = &packet.freq_config_RX;
    packet.pTX->Frequency = profile.frequency;
    packet.Modulation = MODULATION_FM;
    packet.OUTPUT_POWER = profile.power;
    packet.CHANNEL_BANDWIDTH = profile.bandwidth;
    packet.BUSY_CHANNEL_LOCK = true;
    RADIO_ConfigureSquelchAndOutputPower(&packet);
    gRxVfo = gTxVfo = gCurrentVfo = &packet;
    RADIO_SetupRegisters(false);
    const char *status = NULL;
    if (settle(80, true) && !(BK4819_ReadRegister(BK4819_REG_0C) & 2) && panel_idle()) {
        status = send_position(&profile, true);
        if (!status) {
            last_beacon = SCHEDULER_GetTick10ms();
            status = K10_TEXT("Packet sent", "已发送");
        }
    }
    gRxVfo = rx;
    gTxVfo = tx;
    gCurrentVfo = current;
    gK10RssiOffset = rssi_offset;
    RADIO_SetupRegisters(true);
    if (in_page) BK4819_SetAF(BK4819_AF_FM);
    return status;
}

#ifdef ENABLE_OLAFI
/* On the selected FM channel, sample only when the receiver actually opens.
 * Hand control back after a short search on ordinary speech. A real HDLC
 * frame gets a continuous sampling interval with a hard limit and PTT abort. */
static __attribute__((noinline)) void watch_packet(void)
{
    struct aprs_demodulator rx={0};
    struct aprs_packet packet;
    uint32_t ranks=ADC1->SQR3, sampling=ADC1->SMPR3;
    LL_ADC_SetChannelSamplingTime(ADC1,LL_ADC_CHANNEL_9,LL_ADC_SAMPLINGTIME_41CYCLES_5);
    LL_ADC_REG_SetSequencerRanks(ADC1,LL_ADC_REG_RANK_1,LL_ADC_CHANNEL_9);
    uint32_t deadline=SCHEDULER_Cycles(), period=SystemCoreClock/8000;
    int32_t dc=2048*256;
    unsigned len=0;
    for (unsigned i=0;i<21600;i++) {
        if (!(i%80) && (KEYBOARD_K10TxKeyDown() || (i>=160 && !rx.active))) break;
        deadline+=period;
        while ((int32_t)(SCHEDULER_Cycles()-deadline)<0) {}
        LL_ADC_REG_StartConversionSWStart(ADC1);
        unsigned timeout=2000;
        while(!LL_ADC_IsActiveFlag_EOS(ADC1) && --timeout) {}
        if (!timeout) break;
        int sample=LL_ADC_REG_ReadConversionData12(ADC1);
        dc+=sample-(dc>>8);
        len=aprs_receive_sample(&rx,sample-(dc>>8),&packet);
        if (len) break;
    }
    ADC1->SMPR3=sampling;
    ADC1->SQR3=ranks;
    if (len) APRS_Record(rx.frame,len,false);
}
#endif

#ifdef ENABLE_OLAFI
__attribute__((noinline))
#endif
void K10_APRS_Service(void)
{
#ifdef ENABLE_OLAFI
    if (UART_K10_BleProgramming()) return;
    if (aprs_log.frequency && gCurrentFunction==FUNCTION_RECEIVE &&
        gScreenToDisplay==DISPLAY_MAIN && g_SquelchLost && !gPttIsPressed &&
        gScanStateDir==SCAN_OFF && !SerialConfigInProgress() &&
        gRxVfo->Modulation==MODULATION_FM && gRxVfo->pRX->Frequency==aprs_log.frequency)
        watch_packet();
#endif
    (void)beacon_due(false);
}

static KEY_Code_t editor_key(KEY_Code_t *last)
{
    KEY_Code_t key;
    do {
        SYSTEM_DelayMs(10);
        K10_GPS_Service10ms();
        key = KEYBOARD_GetKey();
        if (key == KEY_INVALID) *last = key;
    } while (key == *last);
    *last = key;
    return key;
}

static __attribute__((noinline)) const char *edit_interval(void)
{
    KEY_Code_t last = KEYBOARD_GetKey();
    unsigned seconds = profile.seconds;
    bool replace = true;
    for (;;) {
        char line[24];
        UI_DisplayClear();
        UI_PrintStringSmallBold(K10_TEXT("Interval", "信标间隔"), 0, 127, 0);
        sprintf(line, "%u s", seconds);
        UI_PrintStringSmallNormal(line, 1, 0, 2);
        memcpy(line, "TX ", 3);
        UI_FormatMHz(line + 3, gTxVfo->pTX->Frequency);
        GUI_DrawTiny(line, 59, 18);
        UI_PrintStringSmallNormal(K10_TEXT("0=OFF  5-3600 s", "0关闭 5-3600秒"), 0, 127, 4);
        UI_PrintStringSmallNormal("MENU OK  * DEL", 0, 127, 6);
        ST7565_BlitFullScreen();
        KEY_Code_t key = editor_key(&last);
        if (key == KEY_EXIT) return K10_TEXT("Listening", "接收中");
        if (key == KEY_MENU && (!seconds || (seconds >= 5 && seconds <= 3600))) {
            if (seconds && !profile.call[0]) return K10_TEXT("1:Call", "按1设置呼号");
            if (seconds && (TX_freq_check(gTxVfo->pTX->Frequency) ||
                            gTxVfo->Modulation != MODULATION_FM)) return K10_TEXT("TX denied", "发射受限");
            profile.seconds = seconds;
            profile.frequency = gTxVfo->pTX->Frequency;
            profile.power = gTxVfo->OUTPUT_POWER;
            if (profile.power == OUTPUT_POWER_USER)
                profile.power = gSetting_set_pwr == 2 ? OUTPUT_POWER_HIGH :
                                gSetting_set_pwr == 1 ? OUTPUT_POWER_MID : OUTPUT_POWER_LOW1;
            profile.bandwidth = gTxVfo->CHANNEL_BANDWIDTH;
            last_attempt = last_beacon = SCHEDULER_GetTick10ms();
            save_profile();
            return K10_TEXT("Saved", "已保存");
        }
        if (key <= KEY_9 && (replace || seconds < 1000)) {
            seconds = (replace ? 0 : seconds * 10) + key;
            replace = false;
        } else if (key == KEY_STAR) {
            seconds /= 10;
            replace = false;
        }
    }
}

static const char *save_position(const char *lat, const char *lon)
{
    memcpy(profile.lat, lat, sizeof(profile.lat));
    memcpy(profile.lon, lon, sizeof(profile.lon));
    profile.saved = 1;
    save_profile();
    return K10_TEXT("Saved", "已保存");
}

static const char *save_current_position(void)
{
    char lat[9], lon[10];
    if (K10_GPS_AprsPos(lat, lon))
        return save_position(lat, lon);
    return K10_TEXT("No GPS fix", "尚未定位");
}

static const char *edit_position(void)
{
    char lat[9] = "0000.00N", lon[10] = "00000.00E";
    bool ready = profile.lat[0] != 0;
    if (ready) {
        memcpy(lat, profile.lat, sizeof(lat));
        memcpy(lon, profile.lon, sizeof(lon));
    } else {
        ready = K10_GPS_AprsPos(lat, lon);
    }
    unsigned cursor = 0;
    const char *hint = K10_TEXT("MENU Save", "MENU保存");
    KEY_Code_t previous = KEYBOARD_GetKey();
    for (;;) {
        unsigned column = cursor < 6 ? cursor : cursor - 6;
        if (column >= (cursor < 6 ? 4u : 5u)) column++;
        char *field = cursor < 6 ? lat : lon;
        UI_DisplayClear();
        UI_PrintStringSmallBold(K10_TEXT("Saved position", "保存位置"), 0, 127, 0);
        /* Use native ASCII glyphs and a separate caret row at the active digit. */
        unsigned pitch = FONT_SMALL_PITCH;
        UI_PrintStringSmallNormal(lat, 2, 0, 2);
        UI_PrintStringSmallNormal(lon, 2, 0, 4);
        gFrameBuffer[cursor < 6 ? 3 : 5][2 + column*pitch] |= 1;
        GUI_DrawTiny("*GPS #N/S,E/W", 68, 20);
        UI_PrintStringSmallNormal(hint, 0, 127, 6);
        ST7565_BlitFullScreen();
        KEY_Code_t key = editor_key(&previous);
        if (key == KEY_EXIT) return K10_TEXT("Listening", "接收中");
        if (key == KEY_MENU) {
            int32_t la, lo;
            if (ready && K10_GPS_ParseAprs(lat, lon, &la, &lo))
                return save_position(lat, lon);
            hint = K10_TEXT("Invalid position", "位置无效");
        } else if (key == KEY_STAR) {
            if (K10_GPS_AprsPos(lat, lon)) {
                ready = true;
                hint = K10_TEXT("MENU Save", "MENU保存");
            } else hint = K10_TEXT("No GPS fix", "尚未定位");
        } else if (key == KEY_F) {
            if (cursor < 6) lat[7] = lat[7] == 'N' ? 'S' : 'N';
            else lon[8] = lon[8] == 'E' ? 'W' : 'E';
        } else if (key <= KEY_9 || key == KEY_DOWN) {
            if (key <= KEY_9) {
                field[column] = '0' + key;
                ready = true;
            }
            cursor = (cursor + 1) % 13;
        } else if (key == KEY_UP) cursor = (cursor + 12) % 13;
    }
}

static void show(const struct aprs_station *p, const struct aprs_packet *pkt, unsigned offset,
                 const char *status)
{
    char line[24];
    UI_DisplayClear();
#ifdef ENABLE_K10_ZH
    UI_StatusClear();
    sprintf(line, "APRS %s %s", p->saved ? "MEM" : "GPS", p->call);
    GUI_DisplaySmallest(line, 0, 1, true, true);
    sprintf(line, "5:%us", p->seconds);
    GUI_DisplaySmallest(line, 94, 1, true, true);
#ifdef ENABLE_OLAFI
    GUI_DisplaySmallest("MENU Geo", 61, 1, true, true);
#endif
    ST7565_BlitStatusLine();
    ZH_Draw(status, 2, 0, 0, 6);
    ZH_DrawSmall(pkt->sender, 2, 0, 13, 6);
    unsigned take = MIN(strlen(pkt->text) - offset, 20u);
    memcpy(line, pkt->text + offset, take);
    line[take] = 0;
    ZH_DrawSmall(line, 2, 0, 23, 6);
#ifdef ENABLE_OLAFI
    ZH_Draw(K10_TEXT("0Set 1ID 2Src 3Pos", "0设置1呼号2来源3坐标"), 1, 0, 31, 6);
#else
    ZH_Draw(K10_TEXT("1Call 2Source 3Edit", "1呼号 2来源 3改坐标"), 1, 0, 31, 6);
#endif
    ZH_Draw(K10_TEXT("4Msg 5Timer 6Save GPS", "4消息 5周期 6存定位"), 1, 0, 44, 6);
#else
    sprintf(line, "APRS %s %s", p->saved ? "SAVED" : "GPS", p->call);
    UI_PrintStringSmallBold(line, 0, 0, 0);
    sprintf(line, "5:%us", p->seconds);
    GUI_DrawTiny(line, 89, 1);
    UI_PrintStringSmallNormal(status, 0, 127, 1);
    UI_PrintStringSmallBold(pkt->sender, 0, 127, 2);
    for (unsigned i = 0; i < 2; i++) {
        unsigned start = offset + 18 * i;
        if (strlen(pkt->text) <= start)
            break;
        unsigned take = MIN(18u, strlen(pkt->text) - start);
        memcpy(line, pkt->text + start, take);
        line[take] = 0;
        UI_PrintStringSmallNormal(line, 0, 127, 3 + i);
    }
    UI_PrintStringSmallNormal(K10_TEXT("1 Call 2 Src 3 Pos", "1呼号 2来源 3存位置"), 0, 127, 5);
    UI_PrintStringSmallNormal(K10_TEXT("4Msg 5Time 6GPS", "4消息 PTT发位置 EXIT"), 0, 127, 6);
#endif
    ST7565_BlitFullScreen();
}

/* APRS Edit keys. Keep the draft local until MENU confirms. */
static bool edit_text(const char *title, char *text, unsigned limit, const char *action)
{
    static const char *const groups[] = {" 0", ".,?-1", "ABC2", "DEF3", "GHI4",
                                         "JKL5", "MNO6", "PQRS7", "TUV8", "WXYZ9"};
    unsigned n=strlen(text), cursor=n, letter=0, mode=0;
    uint32_t at=0;
    KEY_Code_t last=KEYBOARD_GetKey(), previous=KEY_INVALID;
    for (;;) {
        char hint[36];
        sprintf(hint,"%s *MODE #DEL <> %u/%u", mode==2?"123":mode?"abc":"ABC",n,limit);
        UI_StatusClear();
        GUI_DisplaySmallest(hint, 1, 1, true, true);
        ST7565_BlitStatusLine();
        UI_DisplayClear();
        UI_PrintStringSmallBold(title, 0, 127, 0);
        unsigned first=cursor>=54 ? 18 : 0;
        for (unsigned i=first;i<n && i<first+54;i+=18) {
            char line[19];
            unsigned take=MIN(n-i,18u);
            memcpy(line,text+i,take);
            line[take]=0;
            UI_PrintStringSmallNormal(line,1,0,1+(i-first)/18);
        }
        gFrameBuffer[1+(cursor-first)/18][(cursor%18)*FONT_SMALL_PITCH]^=0x7f;
        UI_PrintStringSmallNormal(action,0,127,6);
        ST7565_BlitFullScreen();
        KEY_Code_t key=editor_key(&last);
        if (key==KEY_EXIT) return false;
        if (key==KEY_MENU && n) return true;
        uint32_t now=SCHEDULER_GetTick10ms();
        if (key<=KEY_9) {
            const char *group=groups[key];
            if (mode!=2 && key==previous && now-at<80 && cursor) {
                letter=(letter+1)%strlen(group);
            } else {
                if (n==limit) continue;
                memmove(text+cursor+1,text+cursor,n-cursor+1);
                cursor++;
                n++;
                letter=0;
            }
            char c=mode==2 ? '0'+key : group[letter];
            text[cursor-1]=mode==1 && c>='A' ? c+32 : c;
            at=now;
            previous=key;
        } else {
            previous=KEY_INVALID;
            if (key==KEY_STAR) mode=mode==0 ? (limit==67 ? 1 : 2) : mode==1 ? 2 : 0;
            /* K10 matrix reports the left arrow as DOWN. */
            if (key==KEY_DOWN) cursor=cursor ? cursor-1 : n;
            if (key==KEY_UP) cursor=cursor<n ? cursor+1 : 0;
            if (key==KEY_F && cursor) {
                memmove(text+cursor-1,text+cursor,n-cursor+1);
                cursor--;
                n--;
            }
        }
    }
}

static const char *edit_call(struct aprs_station *p)
{
    char call[7];
    strcpy(call, p->call);
    if (!edit_text(K10_TEXT("Source callsign", "本机呼号"), call, 6, K10_TEXT("MENU Save", "MENU保存")))
        return K10_TEXT("Listening", "接收中");
    for (unsigned i = 0; call[i]; i++)
        if (!aprs_call_char(call[i]))
            return K10_TEXT("Invalid callsign", "呼号无效");
    strcpy(p->call, call);
    save_profile();
    return K10_TEXT("Saved", "已保存");
}

static const char *send_message(const struct aprs_station *p, const char *sender)
{
    if (!p->call[0])
        return K10_TEXT("1:Call", "按1设置呼号");
    char to[10] = "", text[68] = "";
#ifdef ENABLE_OLAFI
    if (aprs_log.ack[0]) {
        strcpy(to,aprs_log.to);
        strcpy(text,aprs_log.ack);
        aprs_log.ack[0]=0;  /* Cancel also consumes it. No background reply. */
    } else
#endif
        strcpy(to,sender);
    if (!edit_text(K10_TEXT("To: call-SSID", "目标呼号"), to, 9, K10_TEXT("MENU Next", "MENU继续")) ||
        !edit_text(K10_TEXT("Message", "消息正文"), text, 67, K10_TEXT("MENU Send", "MENU发送")))
        return K10_TEXT("Listening", "接收中");
    uint8_t frame[APRS_MAX_MESSAGE];
    unsigned len = aprs_message_frame(frame, p->call, to, text);
    return len ? transmit(frame, len, false) : K10_TEXT("Invalid address", "地址无效");
}

#ifdef ENABLE_OLAFI
static __attribute__((noinline)) KEY_Code_t receive_page(struct aprs_session *s)
#else
void K10_APRS_Page(void)
#endif
{
    load_profile();
    const uint8_t old_vfo = gEeprom.RX_VFO;
    VFO_Info_t *old_rx = gRxVfo, *old_current = gCurrentVfo;
    gEeprom.RX_VFO = gEeprom.TX_VFO;
    gCurrentVfo = gRxVfo = gTxVfo;
    RADIO_SetupRegisters(true);
    BK4819_SetAF(BK4819_AF_FM);
    const uint32_t ranks = ADC1->SQR3, sampling = ADC1->SMPR3;
    LL_ADC_SetChannelSamplingTime(ADC1, LL_ADC_CHANNEL_9, LL_ADC_SAMPLINGTIME_41CYCLES_5);
    LL_ADC_REG_SetSequencerRanks(ADC1, LL_ADC_REG_RANK_1, LL_ADC_CHANNEL_9);
    K10_GPS_PagePower(true);
    struct aprs_demodulator rx = {0};
    struct aprs_packet packet = {0};
    unsigned offset = 0;
    const char *status = K10_TEXT("Listening", "接收中");
    show(&profile, &packet, offset, status);
    KEY_Code_t last = KEYBOARD_GetKey();
    uint32_t deadline = SCHEDULER_Cycles(), poll = SCHEDULER_GetTick10ms();
#ifdef ENABLE_OLAFI
    char received[12];
#endif
    const uint32_t cycles_per_sample = SystemCoreClock / 8000;
    int32_t dc = 2048 * 256;
    for (;;) {
        deadline += cycles_per_sample;
        while ((int32_t)(SCHEDULER_Cycles() - deadline) < 0) {
        }
        LL_ADC_REG_StartConversionSWStart(ADC1);
        while (!LL_ADC_IsActiveFlag_EOS(ADC1)) {
        }
        int sample = LL_ADC_REG_ReadConversionData12(ADC1);
        dc += sample - (dc >> 8);
        unsigned len=aprs_receive_sample(&rx, sample - (dc >> 8), &packet);
        if (len) {
#ifdef ENABLE_OLAFI
            s->count=aprs_push(s,s->count,rx.frame,len);
            sprintf(received, "RX %u", ++s->nOk);
            status = received;
#else
            status = K10_TEXT("Received", "已收到");
#endif
            offset = 0;
            show(&profile, &packet, offset, status);
            deadline = SCHEDULER_Cycles();
        }
        uint32_t now = SCHEDULER_GetTick10ms();
        // Like GeoNav, yield between frames. A 330-byte AX.25 body with
        // stuffing fits in 2.7 s. Bound the wait even on continuous noise.
        if (now - poll < 5 || (rx.active && rx.length && now - poll < 270))
            continue;
        poll = now;
        K10_GPS_ServiceRX(rx.active);
#ifdef ENABLE_OLAFI
        if (aprs_log.ble) K10_BLE_Service10ms();
#endif
        KEY_Code_t key = KEYBOARD_GetKey();
        if (key != last && key != KEY_INVALID) {
            if (key == KEY_EXIT) { last=key; break; }
#ifdef ENABLE_OLAFI
            if (key == KEY_0) {
                if (APP_AprsReady(true)) { last=key; break; }
                status=K10_TEXT("Update APRS Edit","请更新APRS Edit");
            }
            if (key == KEY_MENU) {
                if (s->team.count && APP_AprsReady(false)) { last=key; break; }
                status=s->team.count ? K10_TEXT("Update RX + Geo","请更新RX和Geo") :
                                       K10_TEXT("No position","暂无位置");
            }
#endif
            if (key == KEY_1)
                status = edit_call(&profile);
            if (key == KEY_4)
                status = send_message(&profile,packet.sender);
            if (key == KEY_UP && offset + 20 < strlen(packet.text))
                offset += 18;
            if (key == KEY_DOWN && offset >= 18)
                offset -= 18;
            if (key == KEY_2) {
                if (!profile.saved && !profile.lat[0]) status = edit_position();
                else {
                    profile.saved = !profile.saved;
                    save_profile();
                    status = K10_TEXT("Saved", "已保存");
                }
            }
            if (key == KEY_3) status = edit_position();
            if (key == KEY_5) status = edit_interval();
            if (key == KEY_6) status = save_current_position();
            if (key == KEY_PTT)
                status = send_position(&profile, false);
            if (!status) {
                status = K10_TEXT("Packet sent", "已发送");
                RADIO_SetupRegisters(true);
                BK4819_SetAF(BK4819_AF_FM);
            }
            show(&profile, &packet, offset, status);
            key = KEYBOARD_GetKey();
        }
        if (key == KEY_INVALID && !(rx.active && rx.length)) {
            const char *result = beacon_due(true);
            if (result) show(&profile, &packet, offset, result);
        }
        last = key;
        deadline = SCHEDULER_Cycles();
    }
    ADC1->SMPR3 = sampling;
    ADC1->SQR3 = ranks;
#ifdef ENABLE_OLAFI
    if (last==KEY_EXIT)
#endif
        K10_GPS_PagePower(false);
    gEeprom.RX_VFO = old_vfo;
    gRxVfo = old_rx;
    gCurrentVfo = old_current;
    RADIO_SetupRegisters(true);
    while (KEYBOARD_GetKey() != KEY_INVALID)
        SYSTEM_DelayMs(10);
    gUpdateStatus = gUpdateDisplay = true;
#ifdef ENABLE_OLAFI
    return last;
#endif
}

#ifdef ENABLE_OLAFI
void K10_APRS_Page(void)
{
    struct aprs_session session={0};
    KEY_Code_t key;
    while ((key=receive_page(&session))==KEY_0)
        APP_OpenTeam(NULL);
    if (key==KEY_MENU) APP_OpenTeam(&session);
}
#endif
