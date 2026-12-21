/* Dual-VFO layout adapted from losehu ui/main.c for the K10 framebuffer.
 * SPDX-License-Identifier: Apache-2.0 */
#include "ui/olafi_vfo_icons.inc"
#include "app/k10_aprs.h"
#include "app/k10_cps.h"
#include "app/k10_text.h"

/* Outline the printed glyphs across LCD page boundaries. Fill each column
 * between its first and last ink pixel so counters in 0 and 8 stay legible. */
static void olafi_highlight_frequency(unsigned page)
{
    uint8_t *upper = gFrameBuffer[page];
    uint8_t *lower = gFrameBuffer[page + 1u];
    unsigned left2 = 0, left = 0, current = 0, right = 0;
    /* Read two columns ahead so dilation never samples an inverted pixel. */
    // Only the single-watch dial spans the full display width.
    for (unsigned x = page == 2 ? 0 : 30; x < LCD_WIDTH; ++x) {
        unsigned right2 = 0;
        if (x + 2u < LCD_WIDTH) {
            unsigned ink = upper[x + 2u];
            ink |= (unsigned)lower[x + 2u] << 8;
            for (unsigned bit = ink & -ink; bit && bit <= ink; bit <<= 1)
                right2 |= bit;
        }
        unsigned mask = left | current | right;
        /* Two dots on each side, one above and below, rounded ends. */
        mask |= (mask << 1) | (mask >> 1) | left2 | right2;
        lower[x] ^= (uint8_t)(mask >> 8);
        upper[x] ^= (uint8_t)mask;
        left2 = left;
        left = current;
        current = right;
        right = right2;
    }
}

static unsigned olafi_power_index(const VFO_Info_t *vfo)
{
    return RADIO_TurboSelected(vfo) ? 3 : RADIO_K10PowerLevel(vfo->OUTPUT_POWER);
}

static void olafi_draw_tone(uint8_t x, uint8_t y, char side, const FREQ_Config_t *config)
{
    char text[8];
    if (config->CodeType == CODE_TYPE_CONTINUOUS_TONE && config->Code < ARRAY_SIZE(CTCSS_Options)) {
        unsigned hz10 = CTCSS_Options[config->Code];
        sprintf(text, "%c%u.%u", side, hz10 / 10, hz10 % 10);
    } else if ((config->CodeType == CODE_TYPE_DIGITAL || config->CodeType == CODE_TYPE_REVERSE_DIGITAL) &&
               config->Code < DCS_OPTION_COUNT) {
        sprintf(text, "%c%03o%c", side, DCS_GetOption(config->Code),
                config->CodeType == CODE_TYPE_DIGITAL ? 'N' : 'I');
    } else {
        return;
    }
    GUI_DrawTiny(text, x, y);
}

static __attribute__((noinline)) void olafi_draw_vfo(unsigned v, uint8_t line, bool selected, bool active)
{
    const VFO_Info_t *vfo = &gEeprom.VfoInfo[v];
    const uint16_t channel = gEeprom.ScreenChannel[v];
    const bool memory = IS_MR_CHANNEL(channel);
    const unsigned display = gEeprom.CHANNEL_DISPLAY_MODE;
    const bool name_freq = display == MDF_NAME_FREQ;
    const bool transmit = active && gCurrentFunction == FUNCTION_TRANSMIT;
    char text[25];
    const bool solo = olafi_status_page() == 6;
    if (!solo) {
        memcpy(gFrameBuffer[line] + 1, selected ? olafi_VFO_Default : olafi_VFO_NotDefault,
               sizeof(olafi_VFO_Default));
        if (active)
            memcpy(gFrameBuffer[line] + 14, transmit ? olafi_SEND : olafi_RECV, sizeof(olafi_SEND));
        else if (gLastHeard == ((vfo->pRX->Frequency << 1) | v))
            GUI_DrawTiny("LAST", 12, line * 8u + 1);
    }
    if (memory) {
        if (gInputBoxIndex && selected)
            sprintf(text, "M%.4s", INPUTBOX_GetAscii());
        else
            sprintf(text, "M%04u", channel + 1u);
    } else if (IS_NOAA_CHANNEL(channel)) {
        sprintf(text, "N%u", channel - NOAA_CHANNEL_FIRST + 1u);
    } else {
        sprintf(text, "F%u", vfo->Band + 1u);
    }
    if (solo) {
        // Two pages for identity, two for the dial, then rule, settings and live data.
        UI_PrintStringSmallNormalInverse(text, 1, 0, 0);
        if (active)
            memcpy(gFrameBuffer[0] + 108, transmit ? olafi_SEND : olafi_RECV, sizeof(olafi_SEND));
        else {
            sprintf(text, "SQL%u", gEeprom.SQUELCH_LEVEL);
            GUI_DrawTiny(text, 108, 1);
        }
        // Align the badges with the middle of the 12-pixel name.
        for (unsigned x = 0; x < LCD_WIDTH; ++x) {
            gFrameBuffer[1][x] = gFrameBuffer[0][x] >> 5;
            gFrameBuffer[0][x] <<= 3;
        }
        text[0] = 0;
        if (memory && display != MDF_CHANNEL)
            SETTINGS_FetchChannelName(text, channel);
        if (!text[0])
            sprintf(text, "%u.%02u kHz", vfo->StepFrequency / 100, vfo->StepFrequency % 100);
        ZH_Draw(text, 34, 105, 1, 7);
        memset(gFrameBuffer[4] + 3, 0x08, 122);
        line = 2;
    } else {
        GUI_DrawTiny(text, 1, (line + 1u) * 8u);
    }

    if (VfoState[v] != VFO_STATE_NORMAL && VfoState[v] < _VFO_STATE_LAST_ELEMENT) {
        UI_LoadText(text, sizeof(text), (UI_Text_t)(UI_TEXT_VFO_NORMAL + VfoState[v]));
        ZH_Draw(text, solo ? 0 : 32, 127, line * 8u, 7);
        return;
    }

    const uint32_t f = transmit ? vfo->pTX->Frequency : vfo->pRX->Frequency;
    if (gInputBoxIndex && selected && IS_FREQ_CHANNEL(channel)) {
        const char *input = INPUTBOX_GetAscii();
        const unsigned whole = f >= _1GHz_in_KHz ? 4u : 3u;
        sprintf(text, "%.*s.%.3s", whole, input, input + whole);
        if (solo)
            UI_DisplayFrequency(text, whole == 4 ? 17 : 24, line, false);
        else if (f >= _1GHz_in_KHz)
            UI_PrintStringSmallNormal(text, 32, 0, line);
        else
            UI_DisplayFrequency(text, 32, line, false);
    } else if (solo) {
        int length = UI_FormatMHz(text, f);
        UI_DisplayFrequency(text, (125 - (length - 1) * 13) / 2, line, false);
        if (active) olafi_highlight_frequency(line);
    } else if (memory && (name_freq || (!transmit && display != MDF_FREQUENCY))) {
        text[0] = 0;
        if (display != MDF_CHANNEL)
            SETTINGS_FetchChannelName(text, channel);
        if (!text[0]) sprintf(text, "CH-%04u", channel + 1u);
        if (name_freq) {
            // 28 columns for identity, 10 GB2312 bytes at 6 px per byte,
            // and 40 for the complete dial (including four-digit MHz).
            ZH_Draw(text, 28, 87, line * 8u + 1, 6);
            int len = UI_FormatMHz(text, f);
            GUI_DrawTiny(text, 108 - 2 * len, line * 8u + 5);
            if (active) {
                for (unsigned x = 88; x < LCD_WIDTH; ++x) {
                    gFrameBuffer[line][x] ^= 0xf8;
                    gFrameBuffer[line + 1][x] ^= 0x0f;
                }
            }
        } else {
            ZH_Draw(text, 32, 127, line * 8u, 7);
        }
    } else {
        // K10 starts at 18 MHz. Pad two-digit MHz values so that
        // the two fine digits always begin at column seven.
        text[0] = ' ';
        UI_FormatMHz(text + (f < 10000000u), f);
        if (f < _1GHz_in_KHz) {
            UI_PrintStringSmallNormal(text + 7, 113, 0, line + 1u);
            text[7] = 0;
            UI_DisplayFrequency(text, 32, line, false);
        } else {
            /* Leave room for the top edge on four-digit MHz values too. */
            ZH_DrawSmall(text, 33, 0, line * 8u + 1u, FONT_SMALL_PITCH);
        }
        if (active) olafi_highlight_frequency(line);
    }

    const char *mod = gModulationStr[MIN((unsigned)vfo->Modulation, MODULATION_USB)];
    const uint32_t rx = vfo->pRX->Frequency, tx = vfo->pTX->Frequency;
    /* Keep a blank row between the frequency border and the tiny labels. */
    const uint8_t y = solo ? 41 : (line + 2u) * 8u + 1u;
    // The offset has eleven tiny-font cells. Even a cross-band split at
    // 10 Hz precision fits before modulation, power and bandwidth at x=44.
    if (tx != rx) {
        text[0] = tx > rx ? '+' : '-';
        int end = 1 + UI_FormatMHz(text + 1, tx > rx ? tx - rx : rx - tx);
        for (unsigned i = 0; i < 2 && text[end-1] == '0'; ++i)
            text[--end] = 0;
        GUI_DrawTiny(text, 0, y);
    }
    if (vfo->pRX == vfo->pTX)
        GUI_DrawTiny(vfo->pTX == &vfo->freq_config_TX ? "R DIR" : "T DIR", 2, y);
    else if (solo && tx == rx) GUI_DrawTiny("SIMPLEX", 2, y);
    if (solo && !vfo->pRX->CodeType && !vfo->pTX->CodeType)
        GUI_DrawTiny("TONE OFF", 94, y);
    sprintf(text, "%s %c %c%c", mod, "LMHT"[olafi_power_index(vfo)],
            vfo->CHANNEL_BANDWIDTH == BANDWIDTH_WIDE ? 'W' : 'N', vfo->FrequencyReverse && vfo->pRX != vfo->pTX ? 'R' : ' ');
    GUI_DrawTiny(text, solo ? 46 : 44, y);
    olafi_draw_tone(76, y, 'R', vfo->pRX);
    olafi_draw_tone(104, y, 'T', vfo->pTX);
}

static unsigned olafi_signal_level(int dbm)
{
    if (dbm < -141) return 0;
    if (dbm < -93) return (unsigned)(dbm + 147) / 6u;
    return 9u + MIN((unsigned)(dbm + 93) / 10u, 4u);
}

static void olafi_draw_main(void)
{
    /* A/B on the LCD are screen positions. Keep radio and memory IDs intact. */
    const unsigned rows = isMainOnly() ? 1u : 2u;
    const VFO_Info_t *active = gCurrentFunction == FUNCTION_TRANSMIT ? gCurrentVfo :
                               FUNCTION_IsRx() ? gRxVfo : NULL;
    /* A fixed-side PTT can temporarily transmit on the hidden VFO. */
    const unsigned selected = rows == 1 && gCurrentFunction == FUNCTION_TRANSMIT
                              ? active == &gEeprom.VfoInfo[1] : gEeprom.TX_VFO;
    char text[22];
    if (gCpsDelete) {
        center_line = CENTER_LINE_IN_USE;
        sprintf(text, "M%04u ", gCpsDelete);
        UI_FormatMHz(text + 6, SETTINGS_FetchChannelFrequency(gCpsDelete - 1));
        UI_PrintStringSmallNormal(text, 0, 127, 0);
        SETTINGS_FetchChannelName(text, gCpsDelete - 1);
        ZH_Draw(text, 0, 127, 12, 7);
        ZH_Draw(K10_TEXT("BT Delete CH?", "蓝牙删除信道?"), 0, 127, 28, 7);
        UI_PrintStringSmallNormal(K10_TEXT("MENU Yes  EXIT No", "MENU确认 EXIT取消"), 0, 127, 6);
        ST7565_BlitFullScreen();
        if (gCpsPhase == CPS_WAIT_DISPLAY && gKeyReading0 == KEY_INVALID && gKeyReading1 == KEY_INVALID)
            gCpsPhase = CPS_VISIBLE;
        return;
    }
    for (unsigned row = 0; row < 2; ++row) {
        const unsigned v = selected ^ row;
        const unsigned line = row * 4u;
        const bool in_use = active == &gEeprom.VfoInfo[v];
        if (gScanRangeStart && v != selected && !in_use) {
            ZH_DrawSmall(LCD_STR("Scan range", "扫描范围"), 2, 0, line * 8u, 7);
            UI_FormatMHz(text, gScanRangeStart);
            UI_PrintStringSmallNormal(text, 57, 0, line + 1u);
            UI_FormatMHz(text, gScanRangeStop);
            UI_PrintStringSmallNormal(text, 57, 0, line + 2u);
        } else if (row < rows) {
            olafi_draw_vfo(v, line, row == 0, in_use);
        }
    }

    const unsigned page = olafi_status_page();
    const unsigned y = page * 8;
    center_line = CENTER_LINE_IN_USE;
    if (gEeprom.KEY_LOCK && gKeypadLocked) {
        ZH_DrawSmall(LCD_STR("Hold # to unlock", "长按井键解锁"), 0, 127, y, 7);
    } else if (gDTMF_InputMode) {
        GUI_DrawTiny(gDTMF_InputBox, 2, y + 1);
    } else if (gSetting_live_DTMF_decoder && gDTMF_RX_live[0]) {
        center_line = CENTER_LINE_DTMF_DEC; // Let the 500 ms expiry timer run.
        GUI_DrawTiny(gDTMF_RX_live, 2, y + 1);
    } else if (gCurrentFunction == FUNCTION_TRANSMIT) {
        const unsigned power = olafi_power_index(gCurrentVfo);
        sprintf(text, "TX %c", "LMHT"[power]);
        GUI_DrawTiny(text, 1, y + 1);
        for (unsigned i = 0; i < (power == 3 ? 9u : 3u * (power + 1u)); ++i)
            memset(&gFrameBuffer[page][24u + i*5u], 0x3e, 4);
#ifdef ENABLE_AUDIO_BAR
        if (gSetting_mic_bar) {
            center_line = CENTER_LINE_AUDIO_BAR;
            GUI_DrawTiny("MIC", 72, y + 1);
            olafi_draw_mic_level(page);
        }
#endif
    } else if (gCpsDisplay_500ms) {
        unsigned address = gCpsAddress;
        bool attr = address >= 0x11000;
        sprintf(text, "BT %c%04u %c", attr ? 'A' : 'M',
                1 + (attr ? address - 0x11000 : address / 64), gCpsResult);
        UI_PrintStringSmallNormal(text, 2, 0, page);
    } else if (FUNCTION_IsRx()) {
        /* Mooi's 13-segment geometry, using K10's band-corrected dBm and
         * VHF/UHF scale (S9 = -93 dBm, 6 dB/S-unit, 10 dB/over-range bar). */
        const int dbm = gK10VfoRssi[gEeprom.RX_VFO];
        if (dbm > -200) {
            unsigned s = olafi_signal_level(dbm);
            unsigned over = dbm > -93 ? (unsigned)(dbm + 93) : 0u;
            sprintf(text, over >= 10 ? "%d +%u" : "%d S%u", dbm, over >= 10 ? over : s);
            UI_PrintStringSmallNormal(text, 2, 0, page);
            DrawLevelBar(62, page, s, 13);
        } else {
            UI_PrintStringSmallNormal("-- dBm", 2, 0, page);
        }
    } else if (gOlafiMailbox.unread) {
        sprintf(text, "SMS %u", gOlafiMailbox.unread);
        GUI_DrawTiny(text, 2, y + 1);
    } else if (gOlafiMdcTime && SCHEDULER_GetTick10ms() - gOlafiMdcTime < 500u) {
        // Minimal printf does not implement %X. Preserve leading zeroes and A-F.
        memcpy(text, "MDC ", 4);
        uint16_t id = gOlafiMdcHeard;
        for (unsigned i = 8; i > 4; id >>= 4)
            text[--i] = "0123456789ABCDEF"[id & 15u];
        text[8] = 0;
        GUI_DrawTiny(text, 2, y + 1);
    } else if (gScanStateDir != SCAN_OFF) {
        ZH_DrawSmall(LCD_STR("Scanning", "扫描"), 0, 127, y, 7);
    } else {
        const uint32_t beacon = K10_APRS_BeaconFrequency();
        if (rows == 1) {
            const int dbm = gK10VfoRssi[selected];
            if (dbm > -200) {
                sprintf(text, "%d dBm", dbm);
                if (!beacon) DrawLevelBar(38, page, olafi_signal_level(dbm), 13);
            } else strcpy(text, "-- dBm");
            GUI_DrawTiny(text, 2, y + 1);
        } else {
            for (unsigned row = 0; row < rows; ++row) {
                const unsigned v = selected ^ row;
                if (gK10VfoRssi[v] > -200)
                    sprintf(text, "%c%d", 'A' + row, gK10VfoRssi[v]);
                else
                    sprintf(text, "%c---", 'A' + row);
                GUI_DrawTiny(text, beacon ? row * 20 : (row ? 40 : 2), y + 1);
            }
        }
        if (K10_Clock_Utc()) {
            k10_tm_t local;
            K10_Clock_Split(K10_Clock_Local(), &local);
            sprintf(text, "%02u:%02u", local.hour, local.min);
            GUI_DrawTiny(text, beacon ? 108 : 106, y + 1);
        }
        if (beacon) {
            /* A/B are live TX-frequency matches, never the source of the timer. */
            bool a = gEeprom.VfoInfo[selected].pTX->Frequency == beacon;
            bool b = rows == 2 && gEeprom.VfoInfo[selected ^ 1u].pTX->Frequency == beacon;
            int end = sprintf(text, "APRS %s", a ? (b ? "AB " : "A ") : (b ? "B " : ""));
            UI_FormatMHz(text + end, beacon);
            GUI_DrawTiny(text, 40, y + 1);
        }
    }
    ST7565_BlitFullScreen();
}
