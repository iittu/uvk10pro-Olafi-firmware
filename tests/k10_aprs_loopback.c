/* Build on the host with the production modem and frame CRC. */
#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "app/k10_aprs_modem.h"
#include "driver/k10_ble.h"

#ifdef ENABLE_OLAFI
#include "apps/aprs_station.h"
struct aprs_station profile = {.device="APZK10", .icon="/["};
#endif

static int amplitude = 1400;
static int loopback(uint8_t *frame, size_t size, struct aprs_packet *packet)
{
    struct aprs_modulator tx;
    struct aprs_demodulator rx = {0};
    aprs_modulator_start(&tx, frame, size, 300);
    double phase = 0;
    unsigned accumulator = 0;
    int count = 0;
    for (unsigned word; (word = aprs_modulator_step(&tx));) {
        unsigned hz = word == 12389 ? 1200 : 2200;
        accumulator += 8000;
        while (accumulator >= 1200) {
            phase += 6.283185307179586 * hz / 8000;
            int sample = (int)(amplitude * sin(phase));
            if (aprs_receive_sample(&rx, sample, packet))
                count++;
            accumulator -= 1200;
        }
    }
    return count;
}

int main(void)
{
    uint8_t f[38];
    struct aprs_packet pkt;
    assert(K10_BLE_Crc8408((const uint8_t *)"123456789", 9) == 0x906e);
    aprs_position_frame(f, "N0TEST", "3100.01N", "12100.02E");
    assert(!memcmp(f + 16, "!3100.01N/12100.02E[", 20));
    assert(loopback(f, sizeof(f), &pkt) == 1);
    amplitude = 16;  /* weak audio must survive the correlator input */
    assert(loopback(f, sizeof(f), &pkt) == 1);
    amplitude = 1400;
    assert(!strcmp(pkt.sender, "N0TEST"));
    assert(!strcmp(pkt.text, "!3100.01N/12100.02E["));
    f[13] |= 30; /* maximum SSID */
    uint16_t crc = K10_BLE_Crc8408(f, 36);
    f[36] = crc;
    f[37] = crc >> 8;
    assert(loopback(f, sizeof(f), &pkt) == 1);
    assert(!strcmp(pkt.sender, "N0TEST-15"));
    f[37] ^= 1;
    assert(loopback(f, sizeof(f), &pkt) == 0);
    uint8_t msg[96];
    unsigned len = aprs_message_frame(msg, "N0TEST", "TEST-15", "HELLO");
    assert(len == 34 && loopback(msg, len, &pkt) == 1);
    assert(!strcmp(pkt.text, ":TEST-15  :HELLO"));
    assert(!aprs_message_frame(msg, "N0TEST", "TOO-LONG-99", "HELLO"));
#ifdef ENABLE_OLAFI
    uint8_t pos[APRS_MAX_POSITION+1], body[APRS_MAX_MESSAGE+1];
    const char *paths[] = {"", "WIDE1 1", "WIDE1 1WIDE2 1", "ARISS 0"};
    memcpy(profile.device, "APZK5", 6);
    profile.comment_len = sizeof(profile.comment);
    memset(profile.comment, 'Z', sizeof(profile.comment));
    char text[68];
    memset(text, 'T', 67);
    text[67] = 0;
    for (unsigned path=0; path<4; path++) {
        profile.route = (path << 4) | 15;
        pos[APRS_MAX_POSITION] = body[APRS_MAX_MESSAGE] = 0x5a;
        unsigned plen = aprs_position_frame(pos, "N0TEST", "3100.01N", "12100.02E");
        unsigned mlen = aprs_message_frame(body, "N0TEST", "TARGET-15", text);
        unsigned hops = strlen(paths[path]);
        assert(plen == 127+hops && mlen == 96+hops);
        assert(pos[APRS_MAX_POSITION]==0x5a && body[APRS_MAX_MESSAGE]==0x5a);
        assert(!memcmp(body, pos, 16+hops));
        for (unsigned i=0; i<6; i++) assert((pos[i]>>1)=="APZK5 "[i]);
        for (unsigned i=0; i<hops; i++) assert((pos[i+14]>>1)==paths[path][i]);
        for (unsigned i=6; i<14+hops; i+=7) assert((pos[i]&1)==(i==13+hops));
        assert(!memcmp(pos+36+hops,profile.comment,sizeof(profile.comment)));
        assert(loopback(pos,plen,&pkt)==1 && !strcmp(pkt.sender,"N0TEST-15"));
        assert(loopback(body,mlen,&pkt)==1 && !strncmp(pkt.text,":TARGET-15:",11));
    }
    puts("Olafi all four paths, shared header, maximum message and comment passed");
#endif
    puts("APRS position, FCS, Bell 202 waveform, SSID and corrupt-frame rejection passed");
}
