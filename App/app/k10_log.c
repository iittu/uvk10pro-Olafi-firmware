/* SPDX-License-Identifier: Apache-2.0
 * A fifth sector rotates behind each 64-record window. An interrupted write
 * cannot publish a partial page, or erase the four newest sectors. Do not
 * borrow the config cache: an app may be executing in it. */
#ifdef ENABLE_OLAFI
#include <string.h>
#include "apps/aprs_log.h"
#include "app/uart.h"
#include "app/k10_clock.h"
#include "driver/py25q16.h"
#include "driver/mb_flash.h"

#if defined(ENABLE_VOICE) || defined(ENABLE_FEAT_F4HWN_MULTIBOOT)
#error Reassign the OLG1 journal before enabling external voice samples or multiboot
#endif
struct aprs_log aprs_log;

static uint32_t digest(const struct log_page *p)
{
    return MB_Crc32Bytes((const uint8_t *)p,252);
}

static bool append(unsigned ring,const uint8_t *f,unsigned n)
{
    struct log_page p;
    uint32_t seq=aprs_log.next[ring];
    uint32_t addr=log_address(ring,seq);
    if (seq>=0xf0000000u) return false;
    PY25Q16_ReadBufferPhysical(addr,&p,sizeof p);
    if (!(addr&4095u) && seq>=LOG_SLOTS && p.tag==LOG_TAG) {
        /* Never erase a foreign sector, even after a stale cursor or
         * partial erase. A failed verification leaves the ring read-only. */
        for(unsigned j=0;j<16;j++) {
            PY25Q16_ReadBufferPhysical(addr+256*j,&p,sizeof p);
            if (p.tag!=LOG_TAG || p.sequence!=seq-LOG_SLOTS+j ||
                p.ring!=ring || p.crc!=digest(&p)) return false;
        }
        PY25Q16_SectorErase(addr);
    }
    /* Verify the entire recycled sector, including after a reset during erase. */
    unsigned pages=(!(addr&4095u) && seq>=LOG_SLOTS) ? 16 : 1;
    for (unsigned j=0;j<pages;j++) {
        if (pages>1) PY25Q16_ReadBufferPhysical(addr+256*j,&p,sizeof p);
        for (unsigned i=0;i<sizeof p;i++)
            if (((uint8_t *)&p)[i]!=255) return false;
    }
    p.tag=LOG_TAG;
    p.sequence=seq;
    p.utc=K10_Clock_Utc();
    p.ring=ring;
    p.clipped=n>sizeof p.data;
    p.size=p.clipped ? sizeof p.data : n;
    memcpy(p.data,f,p.size);
    p.crc=digest(&p);
    uint32_t expected=p.crc;
    PY25Q16_ProgramLogPage(addr,(const uint8_t *)&p);
    PY25Q16_ReadBufferPhysical(addr,&p,sizeof p);
    if (p.crc!=expected || digest(&p)!=expected) return false;
    aprs_log.next[ring]++;
    return true;
}

void APRS_Record(const uint8_t *f,unsigned n,bool tx)
{
    if (n<19) return;
    n-=2; /* All callers have checked the AX.25 FCS. K8 does not send it. */
    if (!tx) {
        aprs_log.received++;
        if (aprs_log.ble) UART_K10_ForwardAprs(f,n);
    }
    if (!aprs_log.store) return;
    unsigned i=13;
    while (i<n && !(f[i]&1u)) i+=7;
    unsigned ring=tx ? 2u : (i+3<n && f[i+3]==':');
    if (!append(ring,f,n)) {
        aprs_log.store=false;
        aprs_log.fault=true;
    }
}
#endif
