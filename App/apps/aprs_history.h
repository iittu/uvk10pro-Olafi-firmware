/* Copyright 2026 Armel F4HWN, adapted for Olafi
 * SPDX-License-Identifier: Apache-2.0
 * The RX and navigation overlays share this launcher-owned RAM layout. */
#pragma once
#include "geonav_handoff.h"
#include <string.h>
struct aprs_session;
unsigned aprs_push(void *,unsigned,const uint8_t *,uint16_t);
bool APP_AprsReady(bool edit);
void APP_OpenTeam(struct aprs_session *);

#define HISTORY     5u
#define HISTORY_BYTES 768u

typedef struct {
    uint16_t len;
    int16_t rssi;
    uint8_t buf[];
} frame_t;

struct station {
    geonav_handoff_t msg;
    uint32_t received;
    uint8_t index; /* HISTORY once the raw packet is no longer in the log */
};

struct tracks {
    struct station list[HISTORY];
    unsigned count, selected;
};

struct aprs_session {
    frame_t *history[HISTORY];
    uint8_t arena[HISTORY_BYTES];
    uint8_t count, cur;
    uint16_t top, nOk;
    uint32_t received[HISTORY]; /* ms, newest first. Prefix compatible with RX 1.5. */
    uint8_t source, open_geo, tracking;
    struct tracks team;
    bool (*decode)(geonav_handoff_t *, const frame_t *);
};
_Static_assert(sizeof(struct aprs_session)<=APP_RX_SESSION_BYTES,"RX session overflow");

/* Session-only reference choice. Never change the beacon's saved profile. */
static inline unsigned team_home(const app_api_t *api,unsigned mode,char *point)
{
    unsigned source=api->aprs_read(point,mode!=1);
    return mode==2 && source!=2 ? 0 : source;
}
