#ifndef APPS_APRS_PROFILE_H
#define APPS_APRS_PROFILE_H

/* Legacy APC7 asset layout. The editor and transmitter import customized
 * profiles once via the asset proxy, then use the resident station. */
#define APRS_PROFILE_MAGIC        0x37435041u /* "APC7": path 3 = ARISS */
#define APRS_PROFILE_LEN          117u
#define APRS_COMMENT_MAX          89u
#define APRS_POS_DIGITS           13u
#define APRS_CALL_MAX             6u

#define APRS_PROFILE_COMMENT_LEN  4u
#define APRS_PROFILE_ROUTE        5u  /* path in bits 5:4, SSID in bits 3:0 */
#define APRS_PROFILE_SYMBOL       6u
#define APRS_PROFILE_HEMI         7u
#define APRS_PROFILE_POS          8u
#define APRS_PROFILE_COMMENT      21u
#define APRS_PROFILE_CALL_LEN     110u
#define APRS_PROFILE_CALL         111u

/* APRS overlay hand-off protocol.  TX asks the editor to return after saving;
 * the station itself stays in the resident firmware. */
#define APRS_TX_APP_NAME          "APRS TX"
#define APRS_EDIT_APP_NAME        "APRS Edit"
#define APRS_HANDOFF_EDIT_RETURN  1u

_Static_assert(APRS_PROFILE_POS + APRS_POS_DIGITS == APRS_PROFILE_COMMENT &&
               APRS_PROFILE_COMMENT + APRS_COMMENT_MAX == APRS_PROFILE_CALL_LEN &&
               APRS_PROFILE_CALL + APRS_CALL_MAX == APRS_PROFILE_LEN,
               "APRS profile layout must match its declared length");

#ifdef APP_K10
/* The resident profile stores exactly the printable APRS strings. APC7
 * stores 13 numeric digits and two hemisphere flags, no rounding needed. */
static inline unsigned aprs_read_point(const app_api_t *api, uint8_t *p, bool live)
{
    char raw[19];
    unsigned source = api->aprs_read(raw, live);
    if (source) {
        p[APRS_PROFILE_HEMI] = (raw[7]=='S') | ((raw[17]=='W') << 1);
        for (unsigned i=0; i<APRS_POS_DIGITS; ++i)
            p[APRS_PROFILE_POS+i] = raw[i+(i>=4)+(i>=6)*2+(i>=11)]-'0';
    }
    return source;
}

static inline bool aprs_stage_point(const app_api_t *api, const uint8_t *p)
{
    char raw[19] = "0000.00N\0" "00000.00E";
    for (unsigned i=0; i<APRS_POS_DIGITS; ++i)
        raw[i+(i>=4)+(i>=6)*2+(i>=11)] = '0'+p[APRS_PROFILE_POS+i];
    if (p[APRS_PROFILE_HEMI]&1) raw[7]='S';
    if (p[APRS_PROFILE_HEMI]&2) raw[17]='W';
    return api->aprs_stage(raw);
}
#endif

#endif
