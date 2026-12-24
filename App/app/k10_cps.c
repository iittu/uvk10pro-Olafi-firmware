#include <string.h>
#include "app/k10_cps.h"
#include "dcs.h"
#include "driver/py25q16.h"
#include "frequencies.h"
#include "misc.h"
#include "settings.h"
#include "radio.h"
#ifdef ENABLE_OLAFI
#include "ui/k10_zh.h"
#include "scheduler.h"
#endif

bool gK10ChannelProgramming = true;
enum { RECORD = 64, ATTR = 0x11000 };
typedef struct {
    uint8_t data[16], name[16];
    ChannelAttributes_t attr;
} channel_t;

static uint32_t get32(const uint8_t *p)
{
    uint32_t v;
    memcpy(&v, p, sizeof(v));
    return v;
}

static void load(unsigned ch, channel_t *c)
{
    PY25Q16_ReadBuffer(16 * ch, c->data, 16);
    PY25Q16_ReadBuffer(0x4000 + 16 * ch, c->name, 16);
    MR_LoadChannelAttributesFromFlash(ch, &c->attr);
}

static bool empty(const channel_t *c)
{
    return c->attr.band == 7 || !get32(c->data) || get32(c->data) == UINT32_MAX;
}

/* The mobile client's band boundaries differ from the F4HWN bands. */
static uint8_t mobile_band(unsigned ch)
{
    static const uint32_t upper[] = {7600000, 13600000, 17400000, 35000000, 40000000, 47000000};
    // Empty pages are common after a short list. Avoid 256 data/name
    // transfers per page. Only the native validity flag and RX are needed.
    ChannelAttributes_t attr;
    MR_LoadChannelAttributesFromFlash(ch, &attr);
    if (attr.band == 7) return 0xff;
    uint32_t freq;
    PY25Q16_ReadBuffer(16 * ch, &freq, sizeof(freq));
    if (!freq || freq == UINT32_MAX) return 0xff;
    unsigned i = 0;
    while (i < sizeof(upper) / sizeof(upper[0]) && freq >= upper[i])
        i++;
    return i;
}

static uint16_t tone_value(unsigned type, unsigned index)
{
    if (type == CODE_TYPE_CONTINUOUS_TONE && index < 50)
        return CTCSS_Options[index];
    if ((type == CODE_TYPE_DIGITAL || type == CODE_TYPE_REVERSE_DIGITAL) && index < DCS_OPTION_COUNT)
        return DCS_GetOption(index);
    return 0;
}

// K8 puts the step at 0x0e. The legacy BLE editor instead uses the
// native index at 0x17. Retain the existing nearest import for 1.5/2 kHz.
static const uint8_t steps[] = {
    STEP_1kHz, STEP_1_25kHz, STEP_2_5kHz, STEP_2_5kHz, STEP_5kHz,
    STEP_6_25kHz, STEP_8_33kHz, STEP_9kHz, STEP_10kHz, STEP_12_5kHz,
    STEP_15kHz, STEP_20kHz, STEP_25kHz
};

static void encode(const channel_t *c, uint8_t out[RECORD])
{
    if (empty(c)) {
        memset(out, 0xff, RECORD);
        return;
    }
    memset(out, 0, RECORD);
    memcpy(out, c->data, 8);
    out[12] = c->data[11] & 15;
    out[13] = (c->data[12] >> 1) & 1;
    unsigned power = (c->data[12] >> 2) & 7;
    out[16] = power == OUTPUT_POWER_HIGH ? 2 : power == OUTPUT_POWER_MID ? 1 : 0;
    out[21] = c->data[11] >> 4;
    out[23] = c->data[14];
#ifdef ENABLE_OLAFI
    // Prefer the exact K8 2.5 kHz index (3), not the import alias (2).
    for (unsigned i = 3; i < sizeof(steps); i++)
        if (steps[i] == out[23]) out[14] = i;
#endif
    for (unsigned i = 0; i < 10 && c->name[i] && c->name[i] != 0xff; i++)
        out[24 + i] = c->name[i];
    for (unsigned i = 0; i < 2; i++) {
        unsigned type = (c->data[10] >> (4 * i)) & 15, index = c->data[8 + i];
        uint32_t value = tone_value(type, index);
        if (value) {
            out[10 + i] = type;
            memcpy(out + 40 + 4 * i, &value, 4);
        }
    }
}

// A pristine replay (including an already empty slot) is distinct from
// an actual deletion. Validate both halves before acting on either.
enum change { INVALID, UNCHANGED, UPDATE, REMOVE };
static enum change decode(const uint8_t *in, channel_t *c, bool advance)
{
    uint8_t before[RECORD];
    encode(c, before);
    if (!memcmp(before, in, RECORD))
        return UNCHANGED;
    uint32_t freq = get32(in), offset = get32(in + 4);
    if (freq == 0 || freq == UINT32_MAX) {
        /* UV CPS sends an all-zero record for an empty channel. */
        const uint8_t blank = (uint8_t)freq;
        for (unsigned i = 0; i < RECORD; i++)
            if (in[i] != blank)
                return INVALID;
        if (empty(c)) return UNCHANGED;
        memset(c, 0xff, sizeof(*c));
        return REMOVE;
    }
    if (RX_freq_check(freq) || in[12] > 2 || in[13] > 1 || in[16] > 2 || in[21] > MODULATION_USB ||
        in[23] >= STEP_N_ELEM || offset >= 100000000u || (in[12] == 2 && offset >= freq))
        return INVALID;
    if (in[12] && RX_freq_check(in[12] == 1 ? freq + offset : freq - offset))
        return INVALID;
    if (empty(c)) {
        memset(c, 0, sizeof(*c));
        c->data[12] = (OUTPUT_POWER_LOW1 << 2) | 0x40; /* standard TX lock */
    }
    memcpy(c->data, in, 8);
    c->attr.band = FREQUENCY_GetBand(freq);
    c->data[11] = (in[21] << 4) | in[12];
    c->data[12] = (c->data[12] & ~2u) | (in[13] << 1);
    if (in[16] != before[16]) {
        static const uint8_t levels[] = {OUTPUT_POWER_LOW1, OUTPUT_POWER_MID, OUTPUT_POWER_HIGH};
        c->data[12] = (c->data[12] & ~0x1cu) | (levels[in[16]] << 2);
    }
    c->data[14] = in[23];
#ifdef ENABLE_OLAFI
    // UV CPS uses the advance flag, unlike the legacy BLE editor. Use
    // only unambiguous K8 indices on that path. Zero may be padding.
    // Decide from the packet, never from the prior step (retries).
    if (advance && in[14] >= 3 && in[14] < sizeof(steps))
        c->data[14] = steps[in[14]];
#endif
    memset(c->name, 0, sizeof(c->name));
    for (unsigned i = 0; i < 10 && in[24 + i] && in[24 + i] != 0xff; i++) {
        if (in[24 + i] < 32) return INVALID;
#ifdef ENABLE_OLAFI
        // Do not split a GB2312 pair at the ten-byte name boundary.
        if (i == 9 && in[24 + i] >= 0x80) break;
        if (ZH_IsPair(in + 24 + i)) {
            c->name[i] = in[24 + i];
            ++i;
        }
#endif
        c->name[i] = in[24 + i];
    }
    for (unsigned i = 0; i < 2; i++) {
        unsigned type = in[10 + i], index = 0;
        if (type > CODE_TYPE_REVERSE_DIGITAL) return INVALID;
        if (type) {
            unsigned count = type == CODE_TYPE_CONTINUOUS_TONE ? 50 : DCS_OPTION_COUNT;
            uint32_t tone = get32(in + 40 + 4 * i);
            while (index < count && tone_value(type, index) != tone) index++;
            if (index == count) return INVALID;
        }
        c->data[8 + i] = index;
        c->data[10] = (c->data[10] & ~(15u << (4 * i))) | (type << (4 * i));
    }
    return UPDATE;
}

bool K10_CPS_Read(uint32_t addr, uint8_t *dst, unsigned n)
{
    if (!n || n > 128)
        return false;
    channel_t c;
    if (addr >= ATTR && addr - ATTR <= MR_CHANNELS_MAX - n) {
        for (unsigned i = 0; i < n; i++) {
            dst[i] = mobile_band(addr - ATTR + i);
        }
        return true;
    }
    if (addr > RECORD * MR_CHANNELS_MAX - n)
        return false;
    while (n) {
        uint8_t wire[RECORD];
        unsigned off = addr % RECORD, take = RECORD - off < n ? RECORD - off : n;
        load(addr / RECORD, &c);
        encode(&c, wire);
        memcpy(dst, wire + off, take);
        addr += take;
        dst += take;
        n -= take;
    }
    return true;
}

static bool store(unsigned ch, const channel_t *c)
{
    channel_t actual;
    load(ch, &actual);
    if (!memcmp(c, &actual, sizeof(actual))) return true;
    PY25Q16_WriteBuffer(16 * ch, c->data, 16, false);
    PY25Q16_WriteBuffer(0x4000 + 16 * ch, c->name, 16, false);
    MR_SetChannelAttributes(ch, &c->attr);
    load(ch, &actual);
    return !memcmp(c, &actual, sizeof(actual));
}

#ifdef ENABLE_OLAFI
uint16_t gCpsDelete;
uint8_t gCpsPhase;
static channel_t original;
static uint16_t refused;
static uint32_t refused_at;
enum { DELETE_RETRY_IDLE_TICKS = 30u * 100u };  // 10 ms scheduler ticks

void K10_CPS_Cancel(void)
{
    refused = gCpsDelete;
    refused_at = SCHEDULER_GetTick10ms();
}

// Allow LTO to share each caller's rejection path on the 120 KiB target.
static inline __attribute__((always_inline)) bool request_delete(unsigned number)
{
    // UV CPS can retry more than 12 s after EXIT, sometimes using
    // a new handshake or record format. Only a validated retry for this
    // channel restarts the quiet period. Never renew a pending prompt.
    const uint32_t now = SCHEDULER_GetTick10ms();
    if (number == refused && now - refused_at < DELETE_RETRY_IDLE_TICKS) {
        refused_at = now;
        gCpsResult = 'X';
        return false;
    }
    load(number - 1, &original);
    gCpsDelete = number;
    gCpsPhase = CPS_WAIT_DISPLAY;
    gCpsResult = 'D';
    gUpdateDisplay = true;
    return false; // UART defers the reply until the operator decides.
}

bool K10_CPS_Confirm(void)
{
    if (!gCpsDelete || gCpsPhase != CPS_PRESSED) return false;
    channel_t current;
    unsigned ch = gCpsDelete - 1;
    load(ch, &current);
    if (memcmp(&current, &original, sizeof(current))) return false;
    memset(&current, 0xff, sizeof(current));
    if (store(ch, &current)) return true;
    // A failed readback must not leave a cached deletion visible.
    PY25Q16_InvalidateCache();
    MR_InvalidateChannelAttributesCache();
    return false;
}
#endif

/* One-time merge by channel number. Commit the marker only after all writes
 * read back. A reset during import can resume without replacing native slots. */
#ifdef ENABLE_OLAFI
__attribute__((noinline))
#endif
void K10_CPS_ImportStock(void)
{
#ifdef ENABLE_OLAFI
    // The previous marker shared the low byte of the MDC ID.
    enum { IMPORT_MARK = 0xa17f, STOCK_CHANNELS = 999 };
#else
    enum { IMPORT_MARK = 0xa178, STOCK_CHANNELS = 999 };
#endif
    const uint8_t done = 0x51;
    uint8_t marker, attrs[64], wire[RECORD];
    PY25Q16_ReadBuffer(IMPORT_MARK, &marker, 1);
    if (marker == done) return;
#ifdef ENABLE_OLAFI
    uint16_t old_id;
    PY25Q16_ReadBuffer(0xa178, &old_id, sizeof(old_id));
    if (old_id != UINT16_MAX) {
        PY25Q16_WriteBuffer(IMPORT_MARK, &done, 1, false);
        return;
    }
#endif
    for (unsigned ch = 0; ch < STOCK_CHANNELS; ch++) {
        if (!(ch % sizeof(attrs)))
            PY25Q16_ReadBufferPhysical(ATTR + ch, attrs, sizeof(attrs));
        if ((attrs[ch % sizeof(attrs)] & 15) >= 7) continue;
        channel_t c;
        load(ch, &c);
        if (!empty(&c)) continue;
        PY25Q16_ReadBufferPhysical(RECORD * ch, wire, RECORD);
        if (!get32(wire) || get32(wire) == UINT32_MAX) continue;
        /* Convert the stock field before passing it to the shared decoder. */
        wire[23] = wire[14] < sizeof(steps) ? steps[wire[14]] : STEP_25kHz;
        if (decode(wire, &c, false) == INVALID) continue;
        if (wire[17] == 1) c.data[12] |= 0x20;
        if (wire[18] == 1) c.data[12] |= 1;
        if (!store(ch, &c)) return;
    }
    PY25Q16_WriteBuffer(IMPORT_MARK, &done, 1, false);
}

bool K10_CPS_Write(uint32_t addr, const uint8_t *src, unsigned n, bool advance)
{
    if (!n || n > 128)
        return false;
#ifdef ENABLE_OLAFI
    unsigned remove = 0, changed = 0;
    // UV CPS also writes back stock scan-list pages after the channel
    // attributes (#5). These are read-only: acknowledge an exact replay
    // only, never claim a changed page was stored or touch factory NOR.
    if (addr >= 0x16000 && addr <= 0x1a000 - n) {
        uint8_t page[128];
        PY25Q16_ReadBufferPhysical(addr, page, n);
        for (unsigned i = 0; i < n; ++i)
            if (page[i] != src[i]) {
                gCpsAddress = addr + i;
                gCpsResult = 'S';
                return false;
            }
        return true;
    }
#endif
    if (addr >= ATTR && addr - ATTR <= MR_CHANNELS_MAX - n) {
        // The record write already committed the native attributes. Stock
        // marks unused slots by a low nibble >= 7. A full page may also
        // contain zero padding. Never treat a populated slot as padding.
        for (unsigned i = 0; i < n; i++) {
            unsigned actual = mobile_band(addr - ATTR + i);
            if (actual == src[i]) continue;
            if (actual != 0xff || ((src[i] & 15) < 7 && (n != 128 || src[i]))) {
#ifdef ENABLE_OLAFI
                gCpsAddress = addr + i;
                // Accept a single explicit FF only after checking the entire
                // page. Padding and multiple differences are not consent.
                if (!remove && src[i] == 0xff) {
                    remove = addr - ATTR + i + 1;
                    continue;
                }
#endif
                return false;
            }
        }
#ifdef ENABLE_OLAFI
        if (remove) return request_delete(remove);
#endif
        return true;
    }
    if (addr % RECORD || n % RECORD || addr > RECORD * MR_CHANNELS_MAX - n)
        return false;
    channel_t batch[2];
    unsigned count = n / RECORD, start = addr / RECORD;
    for (unsigned i = 0; i < count; i++) {
        load(start + i, &batch[i]);
        enum change action = decode(src + i * RECORD, &batch[i], advance);
        if (action == INVALID) return false;
#ifdef ENABLE_OLAFI
        // No multi-delete or mixed delete/edit operations. A pristine
        // neighbour in the same 128-byte packet may be replayed.
        changed += action != UNCHANGED;
        if (action == REMOVE) remove = start + i + 1;
#endif
    }
#ifdef ENABLE_OLAFI
    if (remove) return changed == 1 && request_delete(remove);
#endif
    for (unsigned i = 0; i < count; i++) {
        if (!store(start + i, &batch[i])) return false;
    }
    return true;
}
