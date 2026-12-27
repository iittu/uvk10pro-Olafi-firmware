/* Native 12x12 Dondji/WenQuanYi glyphs, with a 1-column advance space. */
#include "ui/k10_zh.h"
#include "driver/st7565.h"
#include "font.h"
#ifdef ENABLE_OLAFI
#include "olafi_lcd.h"
#include "ui/olafi_resources.h"
#else
#include "k10_font_resource.h"
#endif
#include "apps/app_overlay.h"
#include "driver/py25q16.h"
#include <string.h>
#include "ui/language.h"

/* Keep the bilingual renderer within the K10's 120 KiB firmware window. */
#pragma GCC optimize ("Oz")

uint8_t gK10EnglishPreference;
static bool font_pack_ready;
#ifdef ENABLE_OLAFI
// Cache offsets only. Strings stay in NOR and retain caller-specific clipping.
static uint16_t label_index[8][2];
#else
static bool pinyin_ready;
#endif

void ZH_RefreshLanguage(void)
{
#ifdef ENABLE_OLAFI
    memset(label_index, 0, sizeof(label_index));
    uint32_t header[4];
    PY25Q16_ReadBufferPhysical(OLAFI_RES_BASE, header, sizeof(header));
    font_pack_ready = header[0] == OLAFI_RES_MAGIC && header[1] == OLAFI_PAYLOAD_CRC &&
                      header[2] == OLAFI_PAYLOAD_BYTES && header[3] == OLAFI_RES_READY;
    gK10English = gK10EnglishPreference || !font_pack_ready;
#else
    app_header_t h;
    PY25Q16_ReadBuffer(APP_SLOT_BASE(K10_FONT_SLOT), &h, sizeof(h));
    const bool valid = h.magic == APP_MAGIC && (h.flags & APP_FLAG_COMMITTED) &&
                       h.asset_crc == ZH_FONT_ASSET_CRC;
    const bool has_table = valid && h.code_crc32 == ZH_FONT_CODE_CRC;
    font_pack_ready = has_table || (valid && h.code_crc32 == ZH_FONT_LEGACY_CODE_CRC);
    gK10English = gK10EnglishPreference;
    pinyin_ready = false;
    if (!gK10English) {
        uint32_t factory_glyph;
        /* Check the center stroke of 中 in the factory GB2312 table. */
        PY25Q16_ReadBufferPhysical(0x7e0a8u, &factory_glyph, sizeof(factory_glyph));
        const bool factory_ready = factory_glyph == 0x080808feu;
        gK10English = !font_pack_ready && !factory_ready;
        pinyin_ready = has_table && factory_ready;
    }
#endif
}

bool __attribute__((noinline)) ZH_IsPair(const uint8_t *p)
{
    return p[0] >= 0xa1 && p[0] <= 0xf7 && p[1] >= 0xa1 && p[1] <= 0xfe;
}

bool ZH_HasText(const char *text)
{
    for (const uint8_t *p = (const uint8_t *)text; *p; ++p)
        if (*p >= 0x80) return true;
    return false;
}

static unsigned text_width(const char *text, unsigned pitch, unsigned zh_pitch)
{
    unsigned w = 0;
    for (const uint8_t *p = (const uint8_t *)text; *p; ++p) {
        if (ZH_IsPair(p)) { w += zh_pitch; ++p; }
        else w += pitch;
    }
    return w;
}

#ifndef ENABLE_OLAFI
static const uint8_t *glyph(const uint8_t *p, uint8_t rows[18])
{
    uint16_t key = ((unsigned)p[0] << 8) | p[1];
    unsigned block = 0;
    while (block + 1 < sizeof(zh_blocks)/sizeof(*zh_blocks) && zh_blocks[block+1] <= key)
        block++;
    uint16_t keys[16];
    unsigned start = block * 16, count = ZH_FONT_COUNT - start < 16 ? ZH_FONT_COUNT - start : 16;
    PY25Q16_ReadBuffer(APP_SLOT_BASE(K10_FONT_SLOT) + APP_CODE_OFFSET + ZH_FONT_INDEX +
                       2u * start, keys, count * sizeof(*keys));
    for (unsigned i = 0; i < count; i++) {
        if (keys[i] == key) {
            unsigned idx = start + i;
            uint32_t offset = idx < ZH_FONT_FIRST ? APP_ASSET_OFFSET + 18u * idx :
                APP_CODE_OFFSET + 2u + 18u * (idx - ZH_FONT_FIRST);
            PY25Q16_ReadBuffer(APP_SLOT_BASE(K10_FONT_SLOT) + offset, rows, 18);
            return rows;
        }
    }
    return NULL;
}
#endif

unsigned ZH_Width(const char *text, unsigned pitch)
{
#ifdef ENABLE_OLAFI
    return text_width(text, pitch, 12);
#else
    return text_width(text, pitch, 13);
#endif
}

unsigned ZH_WidthSmall(const char *text, unsigned pitch)
{
    return text_width(text, pitch, 9);
}

static void draw_column(unsigned x, unsigned y, unsigned ink)
{
    ink <<= y & 7u;
    for (unsigned page = y / 8; ink; ++page, ink >>= 8)
        gFrameBuffer[page][x] |= ink;
}

static void draw_glyph(const uint8_t *p, unsigned x, unsigned y, bool small)
{
    uint16_t column[12] = {0};
#ifdef ENABLE_OLAFI
    /* Packing follows losehu ui/helper.c: the first page of all eleven
     * columns, then four more bits for each column. */
    if (!font_pack_ready || p[0] < 0xb0u || (p[0] == 0xd7u && p[1] > 0xf9u))
        return;
    const unsigned index = (p[0] - 0xb0u) * 94u + p[1] - 0xa1u - (p[0] >= 0xd8u ? 5u : 0u);
    unsigned at = 132u * index;
    uint8_t raw[17];
    PY25Q16_ReadBufferPhysical(OLAFI_RES_BASE + OLAFI_RES_HEADER_SIZE + at / 8u, raw, sizeof(raw));
    // 132 bits per glyph: first column starts on bit 0 or 4.
    unsigned shift = at & 4u;
    for (unsigned i = 0; i < 11; ++i) {
        const unsigned pair = raw[i] | (raw[i+1] << 8);
        const unsigned nibble = i + (shift >> 2);
        const unsigned high = raw[11 + (nibble >> 1)] >> ((nibble & 1) * 4);
        column[i] = (uint8_t)(pair >> shift) | ((high & 15u) << 8);
    }
#else
    uint8_t raw[32];
    if (font_pack_ready && glyph(p, raw)) {
        for (unsigned row = 0; row < 12; row++) {
            const uint8_t *pair = raw + 3u * (row / 2u);
            unsigned bits = (row & 1u) ? ((pair[1] & 15u) << 8 | pair[2])
                                       : (pair[0] << 4 | pair[1] >> 4);
            for (unsigned col = 0; col < 12; col++)
                if (bits & (0x800u >> col)) column[col] |= 1u << row;
        }
    } else {
        /* Fold the outer strokes of the factory 16x16 glyph into 12x12. */
        unsigned index = (p[0] - 0xa1u) * 94u + p[1] - 0xa1u;
        PY25Q16_ReadBufferPhysical(0x56c00u + 32u * index, raw, sizeof(raw));
        raw[13] |= raw[14];
        raw[29] |= raw[30];
        for (unsigned i = 0; i < 12; ++i) {
            unsigned ink = raw[i + 2] | (raw[i + 18] << 8);
            column[i] = ink == 0xffffu ? 0x801u : ((ink >> 2) & 0xfffu) |
                        ((ink >> 1) & 1u) | ((ink >> 3) & 0x800u);
        }
    }

#endif
    if (!small) {
        for (unsigned i = 0; i < 12; ++i)
            draw_column(x + i, y, column[i]);
        return;
    }

    /* Map every three source rows/columns to two, keeping thin strokes. */
    for (unsigned i = 0; i < 8; ++i) {
        unsigned col = i + (i + 1) / 2;
        unsigned ink = column[col];
        if (!(i & 1u)) ink |= column[col + 1];
        unsigned compact = 0;
        for (unsigned row = 0; row < 8; row += 2, ink >>= 3)
            compact |= (((ink | ink >> 1) & 1u) | ((ink >> 1) & 2u)) << row;
        draw_column(x + i, y, compact);
    }
}

static void draw_text(const char *text, unsigned x, unsigned end, unsigned y,
                      unsigned pitch, unsigned size)
{
    if (x >= LCD_WIDTH || y + size > FRAME_LINES * 8) return;
    const unsigned limit = end > x && end < LCD_WIDTH ? end + 1 : LCD_WIDTH;
#ifdef ENABLE_OLAFI
    const unsigned chinese_pitch = size == 12 ? 12u : 9u;
    const unsigned ascii_width = sizeof(gOlafiAscii[0]);
#else
    const unsigned chinese_pitch = size + 1u;
    const unsigned ascii_width = 5u;
#endif
    if (end > x) {
        const unsigned width = text_width(text, pitch, chinese_pitch);
        if (width < limit - x) x += (limit - x - width) / 2;
    }
    for (const uint8_t *p = (const uint8_t *)text; *p; ++p) {
        if (ZH_IsPair(p)) {
            if (x + size > limit) break;
            draw_glyph(p++, x, y, size == 8);
            x += chinese_pitch;
        } else {
            if (x + ascii_width > limit) break;
#ifdef ENABLE_OLAFI
            if (*p > ' ' && *p <= 127) {
                const uint8_t *g = gOlafiAscii[*p - 33];
#else
            if (*p > ' ' && *p < 127) {
                const uint8_t *g = gFontSmallK10[*p - 33];
#endif
                for (unsigned col = 0; col < ascii_width; col++)
                    draw_column(x + col, y + (size == 12 ? 2u : 0u), g[col]);
            }
            x += pitch;
        }
    }
}

void ZH_Draw(const char *text, unsigned x, unsigned end, unsigned y, unsigned pitch)
{
    draw_text(text, x, end, y, pitch, 12);
}

void ZH_DrawSmall(const char *text, unsigned x, unsigned end, unsigned y, unsigned pitch)
{
    draw_text(text, x, end, y, pitch, 8);
}

bool ZH_PinyinAvailable(void)
{
#ifdef ENABLE_OLAFI
    return font_pack_ready;
#else
    return pinyin_ready;
#endif
}

#ifdef ENABLE_OLAFI
#include "ui/olafi_ime.inc"
#else
unsigned __attribute__((noipa)) ZH_PinyinCandidates(uint32_t keys, unsigned skip, uint16_t out[ZH_CANDIDATES])
{
    uint32_t addr = APP_SLOT_BASE(K10_FONT_SLOT) + APP_CODE_OFFSET + ZH_PINYIN_OFFSET;
    unsigned index = 0, found = 0;
    for (unsigned remaining = ZH_PINYIN_SIZE; remaining;) {
        uint8_t runs[72];
        unsigned size = remaining < sizeof(runs) ? remaining : sizeof(runs);
        PY25Q16_ReadBuffer(addr, runs, size);
        for (unsigned i = 0; i < size; i += 3) {
            uint32_t run = runs[i] | ((uint32_t)runs[i + 1] << 8) |
                           ((uint32_t)runs[i + 2] << 16);
            unsigned count = (run & 31u) + 1u;
            if ((run >> 5) == keys && skip >= count)
                skip -= count;
            else if ((run >> 5) == keys) {
                for (unsigned j = skip; j < count; j++) {
                    unsigned ch = index + j;
                    out[found++] = ((0xb0u + ch / 94) << 8) | (0xa1u + ch % 94);
                    if (found == ZH_CANDIDATES)
                        return found;
                }
                skip = 0;
            }
            index += count;
        }
        addr += size;
        remaining -= size;
    }
    return found;
}
#endif

#ifdef ENABLE_OLAFI
/* The English text lives in each fixed-width firmware table so a radio can
 * boot before Studio has installed the matching Chinese resources. */
void ZH_Label(char *dst, uint32_t size, const char *src, uint32_t width)
{
    if (!size) return;
    size_t n = 0;
    uint16_t hash = 5381;
    while (n < width && src[n]) hash = (uint16_t)(hash * 33u + (uint8_t)src[n++]);
    if (!gK10English) {
        unsigned lo = 0, hi = OLAFI_LABEL_COUNT;
        const uint32_t base = OLAFI_RES_BASE + OLAFI_RES_HEADER_SIZE + OLAFI_LABEL_OFFSET;
        uint16_t *entry = label_index[hash & 7u];
        uint16_t offset = entry[0] == hash ? entry[1] : 0;
        while (!offset && lo < hi) {
            unsigned mid = (lo + hi) / 2;
            uint16_t record[2];
            PY25Q16_ReadBufferPhysical(base + mid*4u, record, sizeof(record));
            if (hash < record[0]) hi = mid;
            else if (hash > record[0]) lo = mid + 1;
            else {
                entry[0] = hash;
                offset = entry[1] = record[1];
                break;
            }
        }
        if (offset) {
            PY25Q16_ReadBufferPhysical(base + offset, dst, size-1);
            dst[size-1] = 0;
            for (unsigned i=0; dst[i]; ++i) {
                if ((uint8_t)dst[i] >= 0x80) {
                    if (!dst[i+1]) { dst[i]=0; break; }
                    ++i;
                }
            }
            return;
        }
    }
    if (n >= size) n=size-1;
    memcpy(dst,src,n);
    dst[n]=0;
}
void K10_ReadLabel(char *dst, const char *src, uint32_t size)
{
    ZH_Label(dst,size,src,size);
}

#else
#include "ui/k10_labels.inc"

void K10_ReadLabel(char *dst, const char *src, uint32_t size)
{
    if (!size) return;
    const uint8_t tag = (uint8_t)src[0];
    if (tag && tag < 32u) {
        src = k10_labels + (tag - 1u) * 256u + (uint8_t)src[1];
        if (!gK10English) {
            src += strlen(src) + 1u;
            while (*src && --size) {
                uint8_t ch = *src++;
                if (ch >= 0x80u && ch <= 0xa0u) {
                    if (size < 2) break;
                    uint16_t pair = k10_label_pairs[ch - 0x80u];
                    *dst++ = pair >> 8;
                    ch = pair;
                    size--;
                }
                *dst++ = ch;
            }
            *dst = 0;
            return;
        }
    }
    strncpy(dst, src, size - 1u);
    dst[size - 1u] = 0;
}

#endif
