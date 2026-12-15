#pragma once

/* Import a customized APC7 on first use. Never transmit the factory
 * example or overwrite an existing resident identity, position or timer. */
static void migrate(const app_api_t *api, struct aprs_station *station, uint8_t *p)
{
    if (station->tag == APRS_STATION_TAG) return;
#ifdef F_PROFILE
    api->asset_read(F_PROFILE,p,APRS_PROFILE_LEN);
#else
    api->cfg_load(p,APRS_PROFILE_LEN);
#endif
    uint32_t magic;
    memcpy(&magic,p,4);
    uint32_t hash=0;
    for (unsigned i=0;i<APRS_PROFILE_LEN;++i) hash=hash*31+p[i];
    const unsigned len=p[APRS_PROFILE_CALL_LEN];
    /* Hash of the complete factory APC7 prefix, including padding. */
    if (hash==0xfbfd65acu || magic!=APRS_PROFILE_MAGIC || len>6 ||
        p[APRS_PROFILE_SYMBOL]>=SYM_COUNT || p[APRS_PROFILE_ROUTE]>=64 ||
        p[APRS_PROFILE_COMMENT_LEN]>APRS_COMMENT_MAX) return;
    for (unsigned i=0;i<len;++i) {
        unsigned c=p[APRS_PROFILE_CALL+i];
        if (c-'A'>25 && c-'0'>9) return;
    }
    bool resident = station->call[0];
    if (!resident) {
        memcpy(station->call,p+APRS_PROFILE_CALL,len);
        station->call[len]=0;
    }
    if (!station->lat[0] && p[APRS_PROFILE_HEMI]<=3) {
        static const uint8_t example[]={4,8,5,0,9,0,0,0,2,1,6,2,5};
        bool custom=p[APRS_PROFILE_HEMI]!=0;
        for (unsigned i=0;i<sizeof(example);++i)
            if (p[APRS_PROFILE_POS+i]!=example[i]) custom=true;
        if (custom && aprs_stage_point(api,p)) {
            /* Existing GPS beacons must keep using GPS. */
            if (!resident) station->saved=1;
        }
    }
    station->route=p[APRS_PROFILE_ROUTE];
    station->symbol=p[APRS_PROFILE_SYMBOL];
    api->asset_read(SYM_CODES+2*station->symbol,station->icon,2);
    station->comment_len=p[APRS_PROFILE_COMMENT_LEN];
    memcpy(station->comment,p+APRS_PROFILE_COMMENT,station->comment_len);
    api->aprs_station(true);
}
