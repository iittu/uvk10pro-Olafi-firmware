/* Adapted from guanzi008/uv-k10pro-firmware v7/board/aprs_modem.c. See k10_aprs.LICENSE. */
#include "app/k10_aprs_modem.h"
#include <string.h>
#include "driver/k10_ble.h"

/* 原厂 TIM16 中断 0x0801C2F4，每次推进一个空口比特。REG71 使用原厂 1200/2200 Hz 字。 */
enum { MARK_WORD = 12389, SPACE_WORD = 22714 };
void aprs_modulator_start(struct aprs_modulator *tx, const uint8_t *data, unsigned length,
                          uint16_t delay_ms)
{
    memset(tx, 0, sizeof *tx);
    if (!data || !length || length > 255 || delay_ms < 30 || delay_ms > 1000)
        return;
    tx->data = data;
    tx->length = (uint8_t)length;
    tx->flags = (uint8_t)(delay_ms * 1200u / 8000u);
    tx->stage = 1;
}

uint16_t aprs_modulator_step(struct aprs_modulator *tx)
{
    if (!tx->stage)
        return 0;
    bool data = tx->stage == 2;
    uint8_t word = data ? tx->data[tx->cursor] : 0x7e;
    bool one = (word >> tx->bit) & 1u;
    if (tx->ones == 5) {
        tx->ones = 0;
        one = false;
    } else {
        tx->ones = data && one ? tx->ones + 1u : 0;
        if (++tx->bit == 8) {
            tx->bit = 0;
            if (data) {
                if (++tx->cursor == tx->length) {
                    tx->stage = 3;
                    tx->flags = 5;
                }
            } else if (!--tx->flags) {
                tx->stage = tx->stage == 1 ? 2 : 0;
            }
        }
    }
    if (!one)
        tx->space = !tx->space;
    return tx->space ? SPACE_WORD : MARK_WORD;
}

static unsigned hdlc_bit(struct aprs_demodulator *rx, bool one, struct aprs_packet *out)
{
    rx->window |= (uint8_t)one << rx->count;
    if (++rx->count != 8)
        return false;
    /* 保留未来 7 位，完整看见 0x7E 后才提交它前面的最后一个数据位。 */
    if (rx->window == 0x7e) {
        unsigned length =
            rx->active && !rx->bits && aprs_unpack(out, rx->frame, rx->length) ? rx->length : 0;
        rx->active = true;
        rx->length = 0;
        rx->count = rx->window = rx->ones = rx->byte = rx->bits = 0;
        return length;
    }
    one = rx->window & 1u;
    rx->window >>= 1;
    --rx->count;
    if (!rx->active)
        return false;
    if (one) {
        if (++rx->ones > 5) {
            rx->active = false;
            return false;
        }
    } else {
        bool stuffed = rx->ones == 5;
        rx->ones = 0;
        if (stuffed)
            return false;
    }
    rx->byte |= (uint8_t)one << rx->bits;
    if (++rx->bits == 8) {
        if (rx->length == sizeof rx->frame) {
            rx->active = false;
            return false;
        }
        rx->frame[rx->length++] = rx->byte;
        rx->byte = rx->bits = 0;
    }
    return false;
}

unsigned aprs_receive_sample(struct aprs_demodulator *rx, int16_t sample, struct aprs_packet *packet)
{
    /* 对板载 ADC 的实际 8 kHz 输入做双频正交相关。相关窗约一个比特；
     * 两音交界给采样时钟纠相，在每个比特中心判决，再进行 NRZI 解码。 */
    /* Adjacent coefficients for the same sample keep the inner loop linear. */
    static const int8_t weights[7][4] = {
        {32,   0,  32,   0}, { 19,  26,  -5,  32}, {-10,  30, -30, -10},
        {-30, 10,  15, -29}, {-26, -19,  26,  19}, {  0, -32, -23,  23},
        {26, -19, -19, -26}
    };
    // Preserve low ADC levels through correlation. For 12-bit differences
    // the worst pair of squared sums fits int32 after division by 32.
    rx->history[rx->sample] = sample;
    if (++rx->sample == 7)
        rx->sample = 0;
    int32_t sum[4] = {0};
    unsigned index = rx->sample;
    for (unsigned i = 0; i < 7; ++i) {
        for (unsigned j = 0; j < 4; ++j)
            sum[j] += rx->history[index] * weights[i][j];
        if (++index == 7)
            index = 0;
    }
    for (unsigned i = 0; i < 4; ++i)
        sum[i] /= 32;
    bool tone = sum[2] * sum[2] + sum[3] * sum[3] > sum[0] * sum[0] + sum[1] * sum[1];
    if (tone != rx->tone) {
        rx->tone = tone;
        /* 40 个相位单位为一个比特；每个 8 kHz 样本前进 6 单位。 */
        rx->phase = rx->phase < 20 ? rx->phase / 2u : (rx->phase + 40u) / 2u;
    }
    unsigned phase = rx->phase + 6u;
    bool center = rx->phase < 20 && phase >= 20;
    rx->phase = phase >= 40u ? phase - 40u : phase;
    if (!center)
        return false;
    bool one = tone == rx->previous;
    rx->previous = tone;
    return hdlc_bit(rx, one, packet);
}

bool aprs_call_char(char c) { return (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'); }

/* Read both the saved point and the on-air DDMM.hhN/DDDMM.hhE form.
 * The separator is NUL in the saved profile and a symbol table on air. */
bool aprs_point(const char *q, int32_t *lat, int32_t *lon)
{
    for (unsigned h=0; h<2; h++, q+=9) {
        unsigned deg=0, v=0;
        for (unsigned k=0; k<7+h; k++) {
            if (k==2+h) { deg=v; v=0; }
            if (k==4+h && q[k]=='.') continue;
            unsigned digit=(unsigned)(q[k]-'0');
            if (digit>9 || k==4+h) return false;
            v=v*10+digit;
        }
        int32_t cas=(deg*6000+v)*60;
        if (v>=6000 || cas>(32400000L<<h)) return false;
        if (q[7+h]==(h ? 'W' : 'S')) cas=-cas;
        else if (q[7+h]!=(h ? 'E' : 'N')) return false;
        *(h ? lon : lat)=cas;
    }
    return true;
}

bool aprs_sender(char *sender, const uint8_t *f)
{
    unsigned k = 0;
    while (k < 6 && f[7 + k] != (' ' << 1)) {
        sender[k] = f[7 + k] >> 1;
        k++;
    }
    if (!k)
        return false;
    unsigned ssid = (f[13] >> 1) & 15;
    if (ssid) {
        sender[k++] = '-';
        if (ssid >= 10)
            sender[k++] = '1';
        sender[k++] = '0' + ssid % 10;
    }
    sender[k] = 0;
    return true;
}

bool aprs_unpack(struct aprs_packet *out, const uint8_t *f, unsigned n)
{
    if (n < 19 || n > APRS_FRAME_MAX ||
        K10_BLE_Crc8408(f, n - 2) != (uint16_t)(f[n - 2] | f[n - 1] << 8))
        return false;
    unsigned pos = 0;
    do {
        if (pos >= 70 || pos + 12 > n || (!pos && (f[6] & 1)))
            return false;
        for (unsigned i = 0; i < 6; i++) {
            char c = f[pos + i] >> 1;
            if ((f[pos + i] & 1) || (c != ' ' && !aprs_call_char(c)))
                return false;
        }
        pos += 7;
    } while (!(f[pos - 1] & 1));
    if (f[pos++] != 3 || f[pos++] != 0xf0)
        return false;
    if (!aprs_sender(out->sender, f)) return false;
    unsigned k = 0;
    while (pos < n - 2 && k < sizeof(out->text) - 1) {
        char c = f[pos++];
        out->text[k++] = c >= 32 && c <= 126 ? c : '.';
    }
    out->text[k] = 0;
    return true;
}

#ifdef ENABLE_OLAFI
#include "apps/aprs_station.h"
extern struct aprs_station profile;
#endif

static unsigned frame_header(uint8_t *frame, const char *call)
{
#ifdef ENABLE_OLAFI
    const char *device = profile.device;
    unsigned route = profile.route;
#else
    const char *device = "APZK10";
    unsigned route = 0;
#endif
    for (unsigned i = 0; i < 6; i++) {
        frame[i] = (*device ? *device++ : ' ') << 1;
        frame[7 + i] = (*call ? *call++ : ' ') << 1;
    }
    frame[6] = 0x60;
    frame[13] = 0x60 | ((route & 15) << 1);
    unsigned n = 14;
    unsigned path = route >> 4;
    if (path) {
        /* The seventh byte is ASCII '0' or '1': shifted left it encodes
         * the AX.25 reserved bits and SSID 0 or 1. */
        const char *hops = path == 3 ? "ARISS 0" : "WIDE1 1WIDE2 1";
        unsigned bytes = path == 2 ? 14 : 7;
        for (unsigned i = 0; i < bytes; ++i) frame[n++] = hops[i] << 1;
    }
    frame[n-1] |= 1;
    frame[n++] = 3;
    frame[n++] = 0xf0;
    return n;
}

static unsigned finish(uint8_t *frame, unsigned len)
{
    uint16_t fcs = K10_BLE_Crc8408(frame, len);
    frame[len++] = fcs;
    frame[len++] = fcs >> 8;
    return len;
}

unsigned aprs_message_frame(uint8_t *frame, const char *call, const char *to, const char *text)
{
    size_t n = strlen(text), dest = strlen(to);
    if (!dest || dest > 9 || !n || n > 67)
        return 0;
    for (size_t i = 0; i < dest; i++)
        if (!aprs_call_char(to[i]) && to[i] != '-')
            return 0;
    unsigned off = frame_header(frame, call);
    frame[off++] = ':';
    memset(frame + off, ' ', 9);
    memcpy(frame + off, to, dest);
    frame[off + 9] = ':';
    memcpy(frame + off + 10, text, n);
    return finish(frame, off + 10 + n);
}

unsigned aprs_position_frame(uint8_t *frame, const char *call, const char *lat, const char *lon)
{
    unsigned off = frame_header(frame, call);
    frame[off++] = '!';
    memcpy(frame + off, lat, 8);
    memcpy(frame + off + 9, lon, 9);
#ifdef ENABLE_OLAFI
    frame[off + 8] = profile.icon[0];
    frame[off + 18] = profile.icon[1];
    memcpy(frame + off + 19, profile.comment, profile.comment_len);
    off += profile.comment_len;
#else
    frame[off + 8] = '/';
    frame[off + 18] = '[';
#endif
    return finish(frame, off + 19);
}
