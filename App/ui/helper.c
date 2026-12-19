/* Copyright 2023 Dual Tachyon
 * https://github.com/DualTachyon
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 *     Unless required by applicable law or agreed to in writing, software
 *     distributed under the License is distributed on an "AS IS" BASIS,
 *     WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 *     See the License for the specific language governing permissions and
 *     limitations under the License.
 */

#include "ui/language.h"
#ifdef ENABLE_K10_ZH
#include "ui/k10_zh.h"
#endif
#include <string.h>

#include "driver/st7565.h"
#include "external/printf/printf.h"
#include "font.h"
#include "ui/language.h"
#include "fw_assets.h"
#include "ui/helper.h"
#include "ui/inputbox.h"
#include "misc.h"
#include "settings.h"

#ifdef ENABLE_OLAFI
// Store consecutive labels in enum order without 32-bit pointers.
#define UI_LABEL(id, text) text "\0"
static const char gUiText[] =
#else
#define UI_LABEL(id, text) [id] = text,
static const char gUiText[UI_TEXT_COUNT][UI_TEXT_SIZE] FW_ASSET = {
#endif
    UI_LABEL(UI_TEXT_VFO_NORMAL, "")
    UI_LABEL(UI_TEXT_VFO_BUSY, LCD_LABEL(L_BUSY, "BUSY", "占用"))
    UI_LABEL(UI_TEXT_VFO_BAT_LOW, LCD_LABEL(L_BAT_LOW, "BAT LOW", "电压低"))
    UI_LABEL(UI_TEXT_VFO_TX_DISABLE, LCD_LABEL(L_TX_DISABLE, "TX DISABLE", "禁止发射"))
    UI_LABEL(UI_TEXT_VFO_TIMEOUT, LCD_LABEL(L_TIMEOUT, "TIMEOUT", "超时"))
    UI_LABEL(UI_TEXT_VFO_VOLT_HIGH, LCD_LABEL(L_VOLT_HIGH, "VOLT HIGH", "电压高"))
    UI_LABEL(UI_TEXT_LOW_BATTERY, LCD_LABEL(L_LOW_BATTERY, "LOW BATTERY", "电量低"))
    UI_LABEL(UI_TEXT_SCAN_LIST, LCD_LABEL(L_SCAN_LIST, "SCAN LIST ", "扫描表 "))
#ifdef ENABLE_OLAFI
    UI_LABEL(UI_TEXT_TRIPLE_WATCH, "") UI_LABEL(UI_TEXT_QUAD_WATCH, "") UI_LABEL(UI_TEXT_UNLOCK_KEYBOARD, "")
#else
    UI_LABEL(UI_TEXT_TRIPLE_WATCH, LCD_LABEL(L_TRIPLE_WATCH, "TRIPLE WATCH", "三守"))
    UI_LABEL(UI_TEXT_QUAD_WATCH, LCD_LABEL(L_QUAD_WATCH, "QUAD WATCH", "四守"))
    UI_LABEL(UI_TEXT_UNLOCK_KEYBOARD, LCD_LABEL(L_UNLOCK_KEYBOARD, "UNLOCK KEYBOARD", "解锁键盘"))
#endif
    UI_LABEL(UI_TEXT_SCANNER_SAVE_PROMPT, LCD_LABEL(L_SAVE, "Save?", "保存?"))
    UI_LABEL(UI_TEXT_SCANNER_SAVE_PREFIX, LCD_LABEL(L_SAVE_ALT212, "Save:", "保存:"))
    UI_LABEL(UI_TEXT_SCANNER_SEARCH_FREQ, LCD_LABEL(L_SEARCH_FREQ, "Search Freq", "搜索频率"))
    UI_LABEL(UI_TEXT_SCANNER_SEARCH_TONE, LCD_LABEL(L_SEARCH_TONE, "Search Tone", "搜索亚音"))
    UI_LABEL(UI_TEXT_SCANNER_COMPLETE, LCD_LABEL(L_SCAN_COMPLETE, "Scan Complete", "扫描完成"))
    UI_LABEL(UI_TEXT_SCANNER_FAILED, LCD_LABEL(L_SCAN_FAILED, "Scan Failed", "扫描失败"))
    UI_LABEL(UI_TEXT_SCANNER_FREQ_UNKNOWN, LCD_LABEL(L_FREQ_ALT217, "Freq:---.-----", "频率:---.-----"))
    UI_LABEL(UI_TEXT_SCANNER_TONE_UNKNOWN, LCD_LABEL(L_TONE, "Tone:---", "亚音:---"))
    UI_LABEL(UI_TEXT_SCANNER_TONE_NONE, LCD_LABEL(L_TONE_NONE, "Tone:None", "亚音:无"))
#ifdef ENABLE_OLAFI
    UI_LABEL(UI_TEXT_APP_TITLE, LCD_LABEL(L_F4HWN_APPS, "Olafi Apps", "应用列表"))
#else
    UI_LABEL(UI_TEXT_APP_TITLE, LCD_LABEL(L_F4HWN_APPS, "F4HWN APPS", "应用列表"))
#endif
    UI_LABEL(UI_TEXT_APP_ERROR, LCD_LABEL(L_APP_ERROR, "APP ERROR", "应用错误"))
    UI_LABEL(UI_TEXT_PRESS_ANY_KEY, LCD_LABEL(L_PRESS_ANY_KEY, "Press any key", "按任意键"))
    UI_LABEL(UI_TEXT_NO_APPS, LCD_LABEL(L_NO_APPS, "NO APPS", "无应用"))
    UI_LABEL(UI_TEXT_BAD_SLOT, LCD_LABEL(L_BAD_SLOT, "BAD SLOT", "槽位错误"))
    UI_LABEL(UI_TEXT_NO_APP, LCD_LABEL(L_NO_APP, "NO APP", "无应用"))
    UI_LABEL(UI_TEXT_UPDATE_APP, LCD_LABEL(L_UPDATE_APP, "UPDATE APP", "更新应用"))
    UI_LABEL(UI_TEXT_UPDATE_FIRMWARE, LCD_LABEL(L_UPDATE_FIRMWARE, "UPDATE FIRMWARE", "更新固件"))
    UI_LABEL(UI_TEXT_REINSTALL_APP, LCD_LABEL(L_REINSTALL_APP, "REINSTALL APP", "重装应用"))
    UI_LABEL(UI_TEXT_AUTH, LCD_LABEL(L_AUTH, "AUTH", "授权"))
    UI_LABEL(UI_TEXT_NOT_SUPPORTED, LCD_LABEL(L_NOT_SUPPORTED, "NOT SUPPORTED", "不支持"))
    UI_LABEL(UI_TEXT_ERROR, LCD_LABEL(L_ERROR, "ERROR", "错误"))
#ifdef ENABLE_OLAFI
;
const char *UI_LabelAt(const char *name, unsigned index)
{
    while (index--) name += strlen(name) + 1;
    return name;
}
#else
};
#endif
#undef UI_LABEL

void UI_LoadText(char *buffer, uint32_t size, UI_Text_t text)
{
    if (size == 0u)
        return;

    if ((unsigned)text >= UI_TEXT_COUNT)
    {
        buffer[0] = '\0';
        return;
    }

#ifdef ENABLE_OLAFI
    K10_ReadLabel(buffer, UI_LabelAt(gUiText, text), MIN(size, UI_TEXT_SIZE));
#else
    FW_ASSETS_ReadStr(buffer, gUiText[text], MIN(size, UI_TEXT_SIZE));
#endif
}


void UI_GenerateChannelStringEx(char *pString, const bool bShowPrefix, const uint16_t ChannelNumber)
{
    if (gInputBoxIndex > 0) {
        for (unsigned int i = 0; i < 4; i++) {
            pString[i] = (gInputBox[i] == 10) ? '-' : gInputBox[i] + '0';
        }

        pString[4] = 0;
        return;
    }

    if (bShowPrefix) {
        // BUG here? Prefixed NULLs are allowed
        sprintf(pString, "CH-%04u", ChannelNumber + 1);
    } else if (ChannelNumber == MR_CHANNEL_LAST + 1) {
        strcpy(pString, "None");
    } else if (ChannelNumber == 0xFFFF) {
        strcpy(pString, "NULL");
    } else {
        sprintf(pString, "%04u", ChannelNumber + 1);
    }
}

void UI_PrintStringBuffer(const char *pString, uint8_t *buffer, const uint8_t *font)
{
    const size_t Length = strlen(pString);
    const unsigned int char_spacing = FONT_SMALL_PITCH;
#ifdef ENABLE_OLAFI
    (void)font;
    for (size_t i = 0; i < Length; i++) {
        const uint8_t c = (uint8_t)pString[i];
        if (c > ' ' && c < 127)
            memcpy(buffer + i * char_spacing + 1u, gOlafiAscii[c - 33], sizeof(gOlafiAscii[0]));
    }
#else
#ifdef ENABLE_K10
#ifdef ENABLE_SMALL_BOLD
    if (!LCD_IS_ENGLISH && font != gFontSmallBoldPacked)   /* bold keeps the F4HWN bold font (7 px pitch) */
#else
    if (!LCD_IS_ENGLISH)
#endif
    {                                   /* normal: the stock K10 font, 6 px pitch */
    for (size_t i = 0; i < Length; i++) {
        const uint8_t c = (uint8_t)pString[i];
        if (c > ' ' && c <= 127)
            memcpy(buffer + i * char_spacing, gFontSmallK10[c - 33], 5);
    }
    return;
    }
#endif
    for (size_t i = 0; i < Length; i++) {
        const unsigned int index = pString[i] - ' ' - 1;
        if (pString[i] > ' ' && pString[i] < 127) {
#ifdef ENABLE_K10
            const uint32_t offset = i * (FONT_SMALL_WIDTH + 1u) + 1;   /* bold: 7 px pitch */
#else
            const uint32_t offset = i * char_spacing + 1;
#endif
#ifdef ENABLE_FEAT_F4HWN_FW_ASSETS
            FW_ASSETS_Read(font + index * FONT_SMALL_WIDTH,
                           buffer + offset, FONT_SMALL_WIDTH);
#else
            uint16_t bit = index * FONT_SMALL_WIDTH * 7u;

            for (uint8_t column = 0; column < FONT_SMALL_WIDTH; column++) {
                const uint16_t byte = bit >> 3;
                const uint16_t packed = font[byte] | ((uint16_t)font[byte + 1u] << 8);
                buffer[offset + column] = (packed >> (bit & 7u)) & 0x7Fu;
                bit += 7u;
            }
#endif
        }
    }
#endif
}

#ifdef ENABLE_FEAT_F4HWN_SET_FNT
void UI_PrintStringWithFont(const char *pString, uint8_t Start, uint8_t End,
                            uint8_t Line, uint8_t Width, uint8_t font)
#else
void UI_PrintString(const char *pString, uint8_t Start, uint8_t End, uint8_t Line, uint8_t Width)
#endif
{
#if defined(ENABLE_OLAFI)
    ZH_Draw(pString, Start, End, Line * 8u + 2u, Width);
    return;
#elif defined(ENABLE_K10_ZH)
    if (ZH_HasText(pString)) { ZH_Draw(pString, Start, End, Line * 8u + 2u, Width); return; }
#endif
    size_t i;
    size_t Length = strlen(pString);

    if (End > Start)
    {
        const size_t available = (size_t)End - Start + 1u;
        const size_t required = Length * Width;

        if (available > required)
            Start += (available - required) / 2u;
    }

    for (i = 0; i < Length; i++)
    {
        const unsigned int ofs   = (unsigned int)Start + (i * Width);
        if (pString[i] > ' ' && pString[i] < 127)
        {
            const unsigned int index = pString[i] - ' ' - 1;
            #ifdef ENABLE_FEAT_F4HWN_SET_FNT
                FONT_DrawBigGlyphWithVariant(font, index,
                                             gFrameBuffer[Line + 0] + ofs,
                                             gFrameBuffer[Line + 1] + ofs);
            #else
                FONT_DrawBigGlyph(index,
                                  gFrameBuffer[Line + 0] + ofs,
                                  gFrameBuffer[Line + 1] + ofs);
            #endif
        }
    }
}

#ifdef ENABLE_FEAT_F4HWN_SET_FNT
void UI_PrintString(const char *pString, uint8_t Start, uint8_t End, uint8_t Line, uint8_t Width)
{
    UI_PrintStringWithFont(pString, Start, End, Line, Width, UI_FONT_SETTING);
}
#endif

void UI_PrintStringSmall(const char *pString, uint8_t Start, uint8_t End, uint8_t Line, const uint8_t *font)
{
    const size_t Length = strlen(pString);
    unsigned int char_spacing = FONT_SMALL_PITCH;
#if defined(ENABLE_K10) && defined(ENABLE_SMALL_BOLD)
    if (font == gFontSmallBoldPacked)
        char_spacing = FONT_SMALL_WIDTH + 1u;
#endif

#ifdef ENABLE_K10_ZH
    if (ZH_HasText(pString)) {
        unsigned x = Start % LCD_WIDTH, page = Line + Start / LCD_WIDTH;
        if (page >= FRAME_LINES) return;
        ZH_DrawSmall(pString, x, End, page * 8u, char_spacing);
        return;
    }
#endif
    if (End > Start) {
        unsigned available = End - Start + 1u;
        if (Length * char_spacing < available)
            Start += (available - Length * char_spacing) / 2u;
    }

    unsigned page = Line + Start / LCD_WIDTH, x = Start % LCD_WIDTH;
    if (page >= FRAME_LINES) return;
    if (Length * char_spacing <= LCD_WIDTH - x) {
        UI_PrintStringBuffer(pString, gFrameBuffer[page] + x, font);
    } else {
        char clipped[1 + LCD_WIDTH / 6u];
        unsigned n = (LCD_WIDTH - x) / char_spacing;
        memcpy(clipped, pString, n);
        clipped[n] = 0;
        UI_PrintStringBuffer(clipped, gFrameBuffer[page] + x, font);
    }
}


// Radio frequencies use units of 10 Hz.
int UI_FormatMHz(char *text, uint32_t frequency)
{
    return sprintf(text, "%u.%05u", frequency / 100000u, frequency % 100000u);
}

void UI_PrintStringSmallNormal(const char *pString, uint8_t Start, uint8_t End, uint8_t Line)
{
    UI_PrintStringSmall(pString, Start, End, Line, FONT_GetSmallFont(UI_FONT_SETTING, false));
}

void UI_PrintStringSmallNormalInverse(const char *pString, uint8_t Start, uint8_t End, uint8_t Line)
{
    // First draw the string normally
    UI_PrintStringSmallNormal(pString, Start, End, Line);

    // Now invert the framebuffer bits for the rendered area
    uint8_t char_width = FONT_SMALL_PITCH;

    uint8_t x_start = Start;
#ifdef ENABLE_K10_ZH
    uint8_t x_end = MIN(Start + ZH_WidthSmall(pString, char_width) + 1u, LCD_WIDTH - 1u);
#else
    uint8_t x_end = Start + (strlen(pString) * char_width) + 1;
#endif

    if (End != 0 && x_end > End)
        x_end = End;

    //gFrameBuffer[Line][x_start - 2] ^= 0x3E;
    gFrameBuffer[Line][x_start - 1] ^= 0x7F;
    //gFrameBuffer[Line][x_start - 1] ^= 0xFF;
    for (uint8_t x = x_start; x < x_end; x++)
    {
        gFrameBuffer[Line][x] ^= 0xFF;
        gFrameBuffer[Line - 1][x] ^= 0x80;
    }
    //gFrameBuffer[Line][x_end + 0] ^= 0xFF;
    gFrameBuffer[Line][x_end + 0] ^= 0x7F;
    //gFrameBuffer[Line][x_end + 1] ^= 0x3E;
}


void UI_PrintStringSmallBold(const char *pString, uint8_t Start, uint8_t End, uint8_t Line)
{
    UI_PrintStringSmall(pString, Start, End, Line, FONT_GetSmallFont(UI_FONT_SETTING, true));
}

void UI_PrintStringSmallBufferNormal(const char *pString, uint8_t * buffer)
{
    UI_PrintStringBuffer(pString, buffer, FONT_GetSmallFont(UI_FONT_SETTING, false));
}

void UI_PrintStringSmallBufferBold(const char *pString, uint8_t * buffer)
{
    UI_PrintStringBuffer(pString, buffer, FONT_GetSmallFont(UI_FONT_SETTING, true));
}

#ifdef ENABLE_FEAT_F4HWN_SET_FNT
void UI_DisplayFrequencyWithFont(const char *string, uint8_t X, uint8_t Y,
                                 bool center, uint8_t font)
#else
void UI_DisplayFrequency(const char *string, uint8_t X, uint8_t Y, bool center)
#endif
{
#ifndef ENABLE_FEAT_F4HWN_SET_FNT
    const uint8_t font = FONT_BIG_DIGITS_DEFAULT;
#endif
    const unsigned int char_width  = 13;
    uint8_t           *pFb0        = gFrameBuffer[Y] + X;
    uint8_t           *pFb1        = pFb0 + 128;
    bool               bCanDisplay = false;

    uint8_t len = strlen(string);
    for(int i = 0; i < len; i++) {
        char c = string[i];
        if(c=='-') c = '9' + 1;
        if (bCanDisplay || c != ' ')
        {
            bCanDisplay = true;
            if(c>='0' && c<='9' + 1) {
                FONT_DrawBigDigit(font, c - '0', pFb0, pFb1);
            }
            else if(c=='.') {
                *pFb1 = 0x60; pFb0++; pFb1++;
                *pFb1 = 0x60; pFb0++; pFb1++;
                *pFb1 = 0x60; pFb0++; pFb1++;
                continue;
            }

        }
        else if (center) {
            pFb0 -= 6;
            pFb1 -= 6;
        }
        pFb0 += char_width;
        pFb1 += char_width;
    }
}

#ifdef ENABLE_FEAT_F4HWN_SET_FNT
// Big digits in the SetFnt font, for every screen. Kept as a function because
// overlay apps call it through the app API and must follow the setting too.
void UI_DisplayFrequency(const char *string, uint8_t X, uint8_t Y, bool center)
{
    UI_DisplayFrequencyWithFont(string, X, Y, center, UI_FONT_SETTING);
}
#endif

void UI_DrawPixelBuffer(uint8_t (*buffer)[128], uint8_t x, uint8_t y, bool black)
{
    const uint8_t pattern = 1 << (y % 8);
    if(black)
        buffer[y/8][x] |= pattern;
    else
        buffer[y/8][x] &= ~pattern;
}

static void sort(int16_t *a, int16_t *b)
{
    if(*a > *b) {
        int16_t t = *a;
        *a = *b;
        *b = t;
    }
}

#ifdef ENABLE_FEAT_F4HWN
    /*
    void UI_DrawLineDottedBuffer(uint8_t (*buffer)[128], int16_t x1, int16_t y1, int16_t x2, int16_t y2, bool black)
    {
        if(x2==x1) {
            sort(&y1, &y2);
            for(int16_t i = y1; i <= y2; i+=2) {
                UI_DrawPixelBuffer(buffer, x1, i, black);
            }
        } else {
            const int multipl = 1000;
            int a = (y2-y1)*multipl / (x2-x1);
            int b = y1 - a * x1 / multipl;

            sort(&x1, &x2);
            for(int i = x1; i<= x2; i+=2)
            {
                UI_DrawPixelBuffer(buffer, i, i*a/multipl +b, black);
            }
        }
    }
    */

    void PutPixel(uint8_t x, uint8_t y, bool fill) {
      UI_DrawPixelBuffer(gFrameBuffer, x, y, fill);
    }

    void PutPixelStatus(uint8_t x, uint8_t y, bool fill) {
      UI_DrawPixelBuffer(&gStatusLine, x, y, fill);
    }

    void GUI_DisplaySmallest(const char *pString, uint8_t x, uint8_t y,
                                    bool statusbar, bool fill) {
#ifdef ENABLE_K10_ZH
      if (ZH_HasText(pString)) {
          if (!statusbar) ZH_DrawSmall(pString, x, 0, y, 6);
          return;
      }
#endif
      uint8_t (*buffer)[LCD_WIDTH] = statusbar ? &gStatusLine : gFrameBuffer;
#ifdef ENABLE_OLAFI
      const unsigned height = statusbar ? 8u : 56u;
      if (y >= height) return;
      const unsigned rows = MIN(6u, height - y);
#else
      const unsigned rows = 6;
#endif
      const uint8_t *p = (const uint8_t *)pString;
      while (*p) {
        uint8_t c = *p++ - ' ';
#ifdef ENABLE_OLAFI
        if (x > LCD_WIDTH - 3) break;
        const uint8_t *glyph = gOlafiTiny[c < 96 ? c : '?' - ' '];
#else
        uint8_t glyph[3];
        FW_ASSETS_Read(gFont3x5[c], glyph, sizeof(glyph));
#endif
        for (unsigned i = 0; i < 3; ++i) {
          unsigned pixels = glyph[i];
          for (unsigned j = 0; j < rows; ++j) {
            if (pixels & 1)
              UI_DrawPixelBuffer(buffer, x + i, y + j, fill);
            pixels >>= 1;
          }
        }
        x += 4;
      }
    }

    // Keep the common framebuffer case within the four Thumb argument registers.
    __attribute__((noinline)) void GUI_DrawTiny(const char *text, uint8_t x, uint8_t y)
    {
        GUI_DisplaySmallest(text, x, y, false, true);
    }

    void GUI_DisplaySmallestInverse(const char *pString, uint8_t x, uint8_t Line,
                                bool statusbar, bool fill, uint8_t end)
    {
        // First draw the string normally
        GUI_DisplaySmallest(pString, x, (Line * 8) + 1, statusbar, fill);

        // Now invert the framebuffer/statusline bits for the rendered area
        uint8_t start = (x - 2);
        uint8_t *buffer = statusbar ? gStatusLine : gFrameBuffer[Line];

        buffer[start] ^= 0x3E;
        for (uint8_t i = start + 1; i < end; i++) {
            buffer[i] ^= 0x7F;
        }
        buffer[end] ^= 0x3E;
    }

    void UI_DisplayUnlockKeyboard(uint8_t shift) {
        if (gEeprom.KEY_LOCK && gKeypadLocked > 0)
        {   // tell user how to unlock the keyboard
            char text[UI_TEXT_SIZE];

            UI_LoadText(text, sizeof(text), UI_TEXT_UNLOCK_KEYBOARD);
            UI_PrintStringSmallBold(text, 12, 0, shift);

            /*
            for (uint8_t i = 12; i < 116; i++)
            {
                gFrameBuffer[shift][i] ^= 0xFF;
            }
            */
        }
    }

    bool IsEmptyName(const char *name, uint8_t len) {
        if (name[0] == '\0' || name[0] == '\xff')
            return true;
        for (uint8_t i = 0; i < len; i++) {
            if (name[i] != ' ' && name[i] != '\xff' && name[i] != '\0')
                return false;
        }
        return true;
    }
#endif
    
void UI_DrawLineBuffer(uint8_t (*buffer)[128], int16_t x1, int16_t y1, int16_t x2, int16_t y2, bool black)
{
    if(x2==x1) {
        sort(&y1, &y2);
        for(int16_t i = y1; i <= y2; i++) {
            UI_DrawPixelBuffer(buffer, x1, i, black);
        }
    } else {
        const int multipl = 1000;
        int a = (y2-y1)*multipl / (x2-x1);
        int b = y1 - a * x1 / multipl;

        sort(&x1, &x2);
        for(int i = x1; i<= x2; i++)
        {
            UI_DrawPixelBuffer(buffer, i, i*a/multipl +b, black);
        }
    }
}

void UI_DrawRectangleBuffer(uint8_t (*buffer)[128], int16_t x1, int16_t y1, int16_t x2, int16_t y2, bool black)
{
    UI_DrawLineBuffer(buffer, x1,y1, x1,y2, black);
    UI_DrawLineBuffer(buffer, x1,y1, x2,y1, black);
    UI_DrawLineBuffer(buffer, x2,y1, x2,y2, black);
    UI_DrawLineBuffer(buffer, x1,y2, x2,y2, black);
}


void UI_DisplayPopup(const char *string)
{
    UI_DisplayClear();

    // for(uint8_t i = 1; i < 5; i++) {
    //  memset(gFrameBuffer[i]+8, 0x00, 111);
    // }

    // for(uint8_t x = 10; x < 118; x++) {
    //  UI_DrawPixelBuffer(x, 10, true);
    //  UI_DrawPixelBuffer(x, 46-9, true);
    // }

    // for(uint8_t y = 11; y < 37; y++) {
    //  UI_DrawPixelBuffer(10, y, true);
    //  UI_DrawPixelBuffer(117, y, true);
    // }
    // DrawRectangle(9,9, 118,38, true);
    UI_PrintString(string, 9, 118, 2, 8);
    UI_PrintStringSmallNormal("Press EXIT", 9, 118, 6);
}

void UI_DisplayClear(void)
{
    memset(gFrameBuffer, 0, sizeof(gFrameBuffer));
}

void UI_StatusClear(void)
{
    memset(gStatusLine, 0, sizeof(gStatusLine));
}

#if defined(ENABLE_FEAT_F4HWN_MULTIBOOT) || defined(ENABLE_FEAT_F4HWN_OVERLAY_APPS)
/* Shared bottom row for the Apps and Multiboot selectors. The EXIT action
 * ends at x=124; both key capsules and labels keep their original positions. */
void UI_DrawMenuKeyHints(const char *act_menu, const char *act_exit)
{
    const uint8_t sp = 6u;
    const uint8_t ae = (uint8_t)strlen(act_exit);
    const uint8_t xm = 4u;
    const uint8_t xe = (uint8_t)(124u - ae * 4u - sp - 16u);

    GUI_DisplaySmallestInverse("MENU", xm, 6, false, true, (uint8_t)(xm + 16u));
    GUI_DrawTiny(act_menu, (uint8_t)(xm + 16u + sp), 49);

    GUI_DisplaySmallestInverse("EXIT", xe, 6, false, true, (uint8_t)(xe + 16u));
    GUI_DrawTiny(act_exit, (uint8_t)(xe + 16u + sp), 49);
}
#endif
