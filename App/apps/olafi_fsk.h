/* Olafi FFSK overlay tools. SPDX-License-Identifier: Apache-2.0 */
#ifndef OLAFI_FSK_H
#define OLAFI_FSK_H
#include "app_api.h"

enum {
    FSK_TX_DONE = 0x8000u,
    FSK_RX_DONE = 0x2000u,
    FSK_RX_FIFO = 0x1000u,
    FSK_RX_SYNC = 0x0002u
};

static inline uint16_t olafi_irq(const app_api_t *api)
{
    if (!(api->bk_read(0x0c) & 1u))
        return 0;
    api->bk_write(0x02, 0);
    return api->bk_read(0x02);
}

static inline void olafi_fsk_stop(const app_api_t *api)
{
    api->bk_write(0x59, 0);
    api->bk_write(0x58, 0);
    api->bk_write(0x70, 0);
    api->bk_write(0x3f, 0);
    api->bk_write(0x02, 0);
}

static inline void olafi_fsk_rx(const app_api_t *api, bool sms)
{
    olafi_fsk_stop(api);
    api->bk_write(0x58, 0x3f03u); /* 1200 baud, 1200/1800 Hz FFSK */
    api->bk_write(0x70, 0x00e0u);
    api->bk_write(0x72, 0x3065u);
    /* Match the resident sync. MDC is exactly seven words after A7. */
    api->bk_write(0x5a, 0x7240u);
    api->bk_write(0x5b, 0x99a7u);
    api->bk_write(0x5c, 0x5625u);
    api->bk_write(0x5d, sms ? 0x3600u : 0x0d00u);
    api->bk_write(0x5e, 0x0201u); /* report each complete word */
    api->bk_write(0x59, 0xc008u);
    api->bk_write(0x3f, FSK_RX_SYNC | FSK_RX_FIFO | FSK_RX_DONE);
    api->bk_write(0x59, 0x1008u);
}

/* Both protocols send bounded single frames and restore the radio afterwards.
 * All calls take place in a modal overlay, with no resident FSK owner active. */
static inline bool olafi_fsk_tx(const app_api_t *api, const uint8_t *frame,
                                uint8_t length, bool sms)
{
    if (!api->tx_frequency_allowed(api->tx_freq()))
        return false;
    olafi_fsk_stop(api);
    api->tx_set_params();
    uint16_t deviation = api->bk_read(0x40);
    uint16_t filter = api->bk_read(0x2b);
    uint16_t tone = api->bk_read(0x51);
    api->bk_write(0x40, (deviation & 0xf000u) | 850u);
    api->bk_write(0x2b, 5);
    api->bk_write(0x51, 0);
    api->bk_write(0x58, 0x3c03u);
    api->bk_write(0x70, 0x00e0u);
    api->bk_write(0x72, 0x3065u);
    api->bk_write(0x5a, sms ? 0x7240u : 0);
    api->bk_write(0x5b, sms ? 0x99a7u : 0);
    api->bk_write(0x5c, 0x5625u);
    api->bk_write(0x5d, (uint16_t)(sms ? length : length - 1u) << 8);
    const uint16_t mode = sms ? 0x00f8u : 0x0038u;
    api->bk_write(0x59, 0xc000u | mode);
    api->bk_write(0x59, mode);
    for (unsigned i = 0; i < length; i += 2)
        api->bk_write(0x5f, frame[i] | (uint16_t)frame[i + 1] << 8);
    api->bk_write(0x3f, FSK_TX_DONE);
    api->tx_mute(false);
    api->bk_write(0x59, 0x0800u | mode);
    bool sent = false;
    for (unsigned i = 0; i < 160u && !sent; ++i) {
        api->delay_ms(5);
        sent = (olafi_irq(api) & FSK_TX_DONE) != 0;
    }
    api->tx_carrier(false);
    olafi_fsk_stop(api);
    api->bk_write(0x40, deviation);
    api->bk_write(0x2b, filter);
    api->bk_write(0x51, tone);
    api->tx_end();
    olafi_fsk_rx(api, sms);
    return sent;
}

static inline bool olafi_available(const app_api_t *api)
{
    if (api->api_size >= APP_API_SIZE_OLAFI && api->tx_frequency_allowed)
        return true;
    api->display_clear();
    api->print_normal("Requires Olafi", 0, 127, 2);
    api->blit_full();
    api->delay_ms(1200);
    return false;
}

#endif
