/* SPDX-License-Identifier: Apache-2.0
 * The subscriber chooses, independently, what may leave RAM. No implicit
 * opt-in from the programming link, a stored profile or a previous boot. */
#pragma once
#include <stdint.h>
#include <stdbool.h>
#define LOG_BASE 0x160000u
#define LOG_SLOTS 80u
#define LOG_KEEP 64u
#define LOG_TAG 0x31474c4fu /* OLG1 */
struct aprs_log {
    uint32_t frequency, next[3], received;
    bool ble, store, fault;
    char to[10], ack[9]; /* user-staged receipt, consumed by the normal editor */
};
struct log_page {
    uint32_t tag, sequence, utc;
    uint8_t size, ring, clipped, reserved;
    uint8_t data[236]; /* validated AX.25 body, excluding FCS */
    uint32_t crc;
};
_Static_assert(sizeof(struct log_page)==256,"NOR page");
static inline uint32_t log_address(unsigned ring, uint32_t seq)
{
    return LOG_BASE + (ring*LOG_SLOTS + seq%LOG_SLOTS)*256u;
}
extern struct aprs_log aprs_log;
void APRS_Record(const uint8_t *f, unsigned n, bool tx);
