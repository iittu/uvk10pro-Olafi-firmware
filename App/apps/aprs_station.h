/* Shared Olafi beacon configuration. Bytes 0..35 keep the v3 layout;
 * the resident schedule is never staged by an overlay. */
#pragma once
#include <stdint.h>
#include <stddef.h>

#define APRS_STATION_TAG 0x5341u
#define APRS_MAX_POSITION (38u + 14u + 89u)
#define APRS_MAX_MESSAGE  (96u + 14u)

struct aprs_station {
    uint8_t version, saved;
    char call[7], lat[9], lon[10];
#ifdef APP_K10
    uint8_t reserved_timer[8];
#else
    uint8_t power, bandwidth;
    uint16_t seconds;
    uint32_t frequency;
#endif
#if defined(ENABLE_OLAFI) || defined(APP_K10)
    uint16_t tag;
    uint8_t route, symbol;
    char icon[2], device[7];
    uint8_t comment_len;
    char comment[89];
    uint8_t reserved;
#endif
};

#if defined(ENABLE_OLAFI) || defined(APP_K10)
_Static_assert(offsetof(struct aprs_station, tag)==36 && sizeof(struct aprs_station)==140,
               "Olafi APRS configuration layout");
#else
_Static_assert(sizeof(struct aprs_station)==36, "legacy APRS configuration layout");
#endif
