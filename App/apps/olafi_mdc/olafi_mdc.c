/* UV-K10 Pro MDC1200 signalling overlay. SPDX-License-Identifier: Apache-2.0 */
#include "../olafi_fsk.h"
#include "mdc_codec.h"
#include "../../ui/olafi_resources.h"

static void hex16(uint16_t v, char out[5])
{
    static const char hex[] = "0123456789ABCDEF";
    for (unsigned i = 0; i < 4u; ++i)
        out[i] = hex[(v >> (12u - i * 4u)) & 15u];
    out[4] = 0;
}

static void contact(const app_api_t *api, uint16_t id, char out[15])
{
    out[0] = 0;
    for (unsigned i = 0; i < 21u; ++i) {
        uint8_t row[16];
        if (api->asset_read(i * sizeof(row), row, sizeof(row)) != sizeof(row)) break;
        if (((uint16_t)row[0] << 8 | row[1]) != id) continue;
        for (unsigned j = 0; j < 14u; ++j) out[j] = (char)row[j + 2u];
        out[14] = 0;
        return;
    }
}

__attribute__((section(".text.entry")))
void app_main(const app_api_t *api)
{
    if (!olafi_available(api)) return;
    uint8_t cfg[3];
    api->cfg_load(cfg, sizeof(cfg));
    uint16_t own = 0;
    if (cfg[0] != 0x4du && api->sys_storage_read) {
        api->sys_storage_read(OLAFI_MDC_ID_ADDR, &own, sizeof(own));
        if (own == UINT16_MAX) own = 0;
        cfg[0] = 0x4du;
        cfg[1] = (uint8_t)(own >> 8);
        cfg[2] = (uint8_t)own;
    }
    if (cfg[0] == 0x4du) own = (uint16_t)cfg[1] << 8 | cfg[2];
    uint16_t heard = 0u;
    uint8_t op = 0, arg = 0, last_key = APP_KEY_INVALID, pos = 0;
    uint8_t rx[MDC_DATA], received = 0;
    bool edit = false, dirty = true, heard_valid = false;
    uint32_t rx_time = 0;
    const char *status = "";
    api->audio_path(false);
    olafi_fsk_rx(api, false);

    for (;;) {
        const uint32_t now = api->ticks_ms();
        const uint16_t irq = olafi_irq(api);
        if (irq & FSK_RX_SYNC) received = 0;
        if (irq & (FSK_RX_FIFO | FSK_RX_DONE)) {
            unsigned words = irq & FSK_RX_DONE ? sizeof(rx) / 2u : 1u;
            while (words-- && received < sizeof(rx)) {
                const uint16_t word = api->bk_read(0x5f);
                rx[received++] = (uint8_t)word;
                rx[received++] = (uint8_t)(word >> 8);
            }
            rx_time = now;
        }
        if (received == MDC_DATA && mdc_decode(rx, &op, &arg, &heard)) {
            heard_valid = true;
            dirty = true;
        }
        if ((irq & FSK_RX_DONE) || received >= sizeof(rx) || (received && now - rx_time > 150u)) {
            received = 0;
            olafi_fsk_rx(api, false);
        }

        const uint8_t key = api->get_key();
        if (key != last_key && key < APP_KEY_INVALID) {
            if (key == APP_KEY_EXIT) {
                if (!edit) break;
                edit = false;
                own = cfg[0] == 0x4du ? ((uint16_t)cfg[1] << 8 | cfg[2]) : 0;
            } else if (key == APP_KEY_MENU) {
                if (edit) {
                    cfg[0] = 0x4du;
                    cfg[1] = (uint8_t)(own >> 8);
                    cfg[2] = (uint8_t)own;
                    api->cfg_save(cfg, sizeof(cfg));
                }
                pos = 0;
                edit = !edit;
            } else if (edit) {
                const unsigned shift = 12u - pos * 4u;
                if (key == APP_KEY_F) pos = (pos + 1u) & 3u;
                else if (key <= APP_KEY_9 || api->nav_dir(key)) {
                    const unsigned digit = key <= APP_KEY_9 ? key :
                        ((own >> shift) + api->nav_dir(key)) & 15u;
                    own = (own & ~(15u << shift)) | (digit << shift);
                    if (key <= APP_KEY_9) pos = (pos + 1u) & 3u;
                }
            } else if (key == APP_KEY_PTT || key == APP_KEY_STAR) {
                if (!own) status = "Set your MDC ID";
                else {
                    uint8_t packet[MDC_FRAME];
                    mdc_encode(packet, 1u, key == APP_KEY_PTT ? 0x80u : 0u, own);
                    status = olafi_fsk_tx(api, packet, sizeof(packet), false) ? "ID sent" : "TX blocked/timeout";
                    received = 0;
                }
            }
            dirty = true;
        }
        last_key = key;
        if (dirty) {
            dirty = false;
            api->display_clear();
            char id[5], rx_id[5], opcode[5];
            hex16(own, id);
            hex16(heard, rx_id);
            hex16((uint16_t)op << 8 | arg, opcode);
            api->print_normal("MDC1200", 2, 0, 0);
            api->print_normal(edit ? "Edit ID" : "My ID", 2, 0, 2);
            api->print_normal(id, 63, 0, 2);
            if (edit) {
                api->print_normal("^", 63u + 7u * pos, 0, 3);
                api->print_normal("F cursor  M save", 2, 0, 5);
            } else if (heard_valid) {
                char name[15];
                contact(api, heard, name);
                if (name[0] && api->ui_text_at)
                    api->ui_text_at(name, 2, 127, 32, 7);
                api->print_normal(rx_id, 2, 0, 3);
                api->print_normal(opcode, 63, 0, 3);
            } else {
                api->print_normal("PTT begin  * end", 2, 0, 5);
            }
            api->print_normal(status, 2, 0, 6);
            api->blit_full();
        }
        api->backlight_update();
        api->delay_ms(5);
    }
    olafi_fsk_stop(api);
    api->tx_end();
}
