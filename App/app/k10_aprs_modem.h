#pragma once
#include <stdbool.h>
#include <stdint.h>

#define APRS_FRAME_MAX 330
struct aprs_packet {
    char sender[10], text[81];
};
bool aprs_call_char(char c);
unsigned aprs_message_frame(uint8_t *frame, const char *call, const char *to, const char *text);
unsigned aprs_position_frame(uint8_t *frame, const char *call, const char *lat, const char *lon);
bool aprs_point(const char *q, int32_t *lat, int32_t *lon);
bool aprs_sender(char *sender, const uint8_t *frame);
bool aprs_unpack(struct aprs_packet *packet, const uint8_t *frame, unsigned n);
struct aprs_modulator {
    const uint8_t *data;
    uint8_t length, cursor, bit, ones, flags, stage;
    bool space;
};
void aprs_modulator_start(struct aprs_modulator *tx, const uint8_t *data, unsigned length,
                          uint16_t delay_ms);
uint16_t aprs_modulator_step(struct aprs_modulator *tx);
struct aprs_demodulator {
    uint8_t frame[APRS_FRAME_MAX];
    int16_t history[7];
    uint16_t length;
    uint8_t sample, phase, window, count, ones, byte, bits;
    bool active, tone, previous;
};
unsigned aprs_receive_sample(struct aprs_demodulator *rx, int16_t sample, struct aprs_packet *packet);
