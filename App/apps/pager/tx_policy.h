/* Pager TX only, in 10 Hz units. This allow-list is a hardware/UI limit,
 * not an allocation or a licence. Never infer permission from wide RX.
 * Keep a guard at the aviation edge, exclude marine/weather, 406 MHz
 * distress beacons and the 400/450 MHz railway allocations. */
#pragma once
#include <stdint.h>

enum { PAGER_NORMAL, PAGER_CONFIRM, PAGER_PROTECTED, PAGER_DENIED };

static inline uint8_t pager_band(uint32_t f)
{
    if ((f >= 14400000u && f < 14800000u) ||
        (f >= 43000000u && f < 44000000u)) return PAGER_NORMAL;
    if ((f >= 13702500u && f <= 15597500u) ||
        (f >= 16350000u && f <= 17397500u) ||
        (f >= 44000000u && f <= 44997500u)) return PAGER_CONFIRM;
    return PAGER_PROTECTED;
}
