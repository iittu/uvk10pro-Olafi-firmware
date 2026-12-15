#pragma once
#include "geonav_handoff.h"

/* Decode Mic-E into hundredths of minutes. Only trailing K/L/Z blanks
 * in the minutes are ambiguity. Centre both axes in the same cell. */
static unsigned mice_point(const app_api_t *api,const uint8_t *f,const uint8_t *info,int32_t *lat,int32_t *lon)
{
    unsigned a=0, deg=0, cell=1;
    for (unsigned i=0;i<6;i++) {
        unsigned c=f[i]>>1;
        if (i==2) { deg=a; a=0; }
        if (i>=2 && (c=='L' || c=='Z' || (i==2 && c=='K'))) {
            cell*=10;
            c=0;
        } else {
            c-=c>='P' ? 'P' : c>='A' && i<3 ? 'A' : '0';
            if (cell!=1 || c>9 || (i==2 && c>5)) return 0;
        }
        a=a*10+c;
    }
    unsigned d=info[1]-28u,m=info[2]-28u,h=info[3]-28u;
    if (d>99 || m>99 || h>99) return 0;
    if (f[4]>='P'*2) d+=100;
    if (d>=180) d-=d<190 ? 80 : 190;
    if (m>=60) m-=60;
    if (cell==10000) cell=6000;
    a+=deg*6000+cell/2;
    if (a>540000) return 0;
    unsigned b=d*6000+(unsigned)api->uidivmod(m*100+h,cell)*cell+cell/2;
    *lat=a*(f[3]>='P'*2 ? 60 : -60);
    *lon=b*(f[5]>='P'*2 ? -60 : 60);
    return cell==1 ? GEONAV_HAS_POS : GEONAV_HAS_POS|GEONAV_APPROX;
}
