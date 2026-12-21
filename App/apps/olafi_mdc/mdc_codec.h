/* MDC1200 single-word codec adapted from losehu app/mdc1200.c.
 * SPDX-License-Identifier: Apache-2.0 */
#pragma once
#include <stdbool.h>
#include <stdint.h>

enum { MDC_DATA = 14, MDC_FRAME = 22 };

static inline uint16_t mdc_crc(const uint8_t *data)
{
    uint16_t crc = 0;
    for (unsigned i = 0; i < 4; ++i) {
        crc ^= data[i];
        for (unsigned b = 0; b < 8; ++b)
            crc = (crc >> 1) ^ ((crc & 1u) ? 0x8408u : 0u);
    }
    return (uint16_t)~crc;
}

static inline unsigned mdc_parity(uint8_t shift)
{
    return (shift ^ (shift >> 2) ^ (shift >> 5) ^ (shift >> 6)) & 1u;
}

/* Seven rows of sixteen bits, filled by column and transmitted by row. */
static inline unsigned mdc_data_bit(unsigned wire_bit)
{
    return 7u * (wire_bit & 15u) + (wire_bit >> 4);
}

static inline void mdc_encode(uint8_t frame[MDC_FRAME], uint8_t op, uint8_t arg, uint16_t id)
{
    /* Differential form of 00 00 00 07 09 2A 44 6F. */
    static const uint8_t prefix[] = {0xff, 0xff, 0xff, 0xfb, 0x72, 0x40, 0x99, 0xa7};
    uint8_t data[MDC_DATA] = {op, arg, (uint8_t)(id >> 8), (uint8_t)id};
    const uint16_t crc = mdc_crc(data);
    data[4] = (uint8_t)crc;
    data[5] = (uint8_t)(crc >> 8);
    uint8_t shift = 0;
    for (unsigned i = 0; i < 7; ++i)
        for (unsigned b = 0; b < 8; ++b) {
            shift = (uint8_t)(shift << 1) | ((data[i] >> b) & 1u);
            data[i + 7u] |= mdc_parity(shift) << b;
        }
    for (unsigned i = 0; i < sizeof(prefix); ++i) frame[i] = prefix[i];
    unsigned previous = 1;
    for (unsigned i = 0; i < MDC_DATA; ++i) {
        uint8_t out = 0;
        for (unsigned b = 0; b < 8; ++b) {
            unsigned src = mdc_data_bit(i * 8u + b);
            unsigned bit = (data[src >> 3] >> (src & 7u)) & 1u;
            out = (out << 1) | (1u ^ bit ^ previous);
            previous = bit;
        }
        frame[sizeof(prefix) + i] = out;
    }
}

/* The final sync bit of the undifferenced 07 09 2A 44 6F is known.
 * Hardware consumes 72 40 99 A7, leaving seven complete FIFO words. */
#ifdef ENABLE_OLAFI
/* Avoid specializing this routine for the shared RX buffer under ARM LTO. */
__attribute__((noinline, noclone))
#endif
static bool mdc_try(const uint8_t payload[MDC_DATA], bool inverted,
                    uint8_t *op, uint8_t *arg, uint16_t *id)
{
    uint8_t data[MDC_DATA] = {0};
    unsigned previous = 1; /* last raw bit of 07 09 2A 44 6F */
    for (unsigned i = 0; i < MDC_DATA * 8u; ++i) {
        previous ^= (unsigned)!inverted ^ ((payload[i >> 3] >> (7u - (i & 7u))) & 1u);
        unsigned dest = mdc_data_bit(i);
        data[dest >> 3] |= previous << (dest & 7u);
    }
    uint8_t shift = 0, syndrome = 0;
    for (unsigned b = 0; b < 56u; ++b) {
        unsigned i = b / 8u, bit = b & 7u;
        shift = (uint8_t)(shift << 1) | ((data[i] >> bit) & 1u);
        syndrome = (uint8_t)(syndrome << 1) | (mdc_parity(shift) ^ ((data[i + 7u] >> bit) & 1u));
        unsigned errors = ((syndrome >> 7) & 1u) + ((syndrome >> 5) & 1u) +
                          ((syndrome >> 2) & 1u) + ((syndrome >> 1) & 1u);
        if (errors >= 3u) {
            if (b >= 7u) data[(b - 7u) / 8u] ^= 1u << ((b - 7u) & 7u);
            syndrome ^= 0xa6u;
        }
    }
    if (mdc_crc(data) != (data[4] | (uint16_t)data[5] << 8)) return false;
    *op = data[0];
    *arg = data[1];
    *id = (uint16_t)data[2] << 8 | data[3];
    return true;
}

/* The FIFO may already be polarity-corrected. Require a valid CRC in
 * either orientation, without changing the shared SMS bytes. */
static inline bool mdc_decode(const uint8_t payload[MDC_DATA], uint8_t *op,
                              uint8_t *arg, uint16_t *id)
{
    return mdc_try(payload, false, op, arg, id) || mdc_try(payload, true, op, arg, id);
}
