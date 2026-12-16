/* SPDX-License-Identifier: Apache-2.0 */
#include "../app_api.h"
#include "../aprs_log.h"
#include "../aprs_station.h"
#include <string.h>

static const app_api_t *a;
static struct aprs_log *logstate;
static struct log_page p;
static bool english;
#define T(en,zh) (english ? (en) : (zh))

static void line(unsigned y,const char *s)
{
    a->ui_text_at(s,1,0,y*11,6);
}
static void number(unsigned y,unsigned x,uint32_t n)
{
    char buf[12];
    *a->append_u32(buf,n)=0;
    a->ui_text_at(buf,x,0,y*11,6);
}
static void show(void)
{
    a->blit_status();
    a->blit_full();
}

static int read_page(unsigned ring, uint32_t seq)
{
    a->sys_storage_read(log_address(ring,seq),&p,sizeof p);
    const uint8_t *b=(const uint8_t *)&p;
    if (p.tag!=LOG_TAG) {
        for(unsigned i=0;i<256;i++) if (b[i]!=255) return -1;
        return 0;
    }
    if (p.ring!=ring || p.size<17 || p.size>sizeof p.data ||
        p.sequence%LOG_SLOTS!=seq%LOG_SLOTS || p.sequence>=0xf0000000u)
        return -1;
    uint32_t crc=~0u;
    for(unsigned i=0;i<252;i++) {
        crc^=b[i];
        for(unsigned j=0;j<8;j++) crc=(crc>>1)^(0xedb88320u & (0u-(crc&1)));
    }
    return ~crc==p.crc ? 1 : -1;
}

/* A completely erased oldest sector is allowed after loss of power. Any
 * ambiguous page, missing recent entry or old foreign owner stops writes. */
static bool inspect(void)
{
    bool clean=true;
    for(unsigned r=0;r<3;r++) {
        uint32_t top=0, seen[LOG_SLOTS];
        for(unsigned i=0;i<LOG_SLOTS;i++) {
            int v=read_page(r,i);
            seen[i]=v==1 ? p.sequence+1 : 0;
            if(v<0) clean=false;
            if(seen[i]>top) top=seen[i];
        }
        for(unsigned j=0;j<LOG_KEEP && j<top;j++)
            if(seen[(top-1-j)%LOG_SLOTS]!=top-j) clean=false;
        logstate->next[r]=top;
    }
    return clean;
}
static void home(void)
{
    line(0,"APRS Log    RX");
    number(0,89,logstate->received);
    line(1,T("1 Home RX kHz","1 后台接收 kHz"));
    if(logstate->frequency) number(1,87,logstate->frequency/100);
    else a->ui_text_at("OFF",92,0,11,6);
    line(2,T("2 BLE relay","2 蓝牙转发"));
    a->ui_text_at(logstate->ble?"ON":"OFF",92,0,22,6);
    line(3,T("3 Save history","3 写入历史"));
    a->ui_text_at(logstate->fault?"LOCK":logstate->store?"ON":"OFF",92,0,33,6);
    line(4,T("4 RX  5 Inbox  6 TX","4 收包 5 收信 6 发出"));
}
/* Only a direct, complete numbered message for this station is eligible.
 * The F key prepares a draft. It cannot send or enable a timer. */
static bool receipt(void)
{
    unsigned i=13;
    while(i<p.size && !(p.data[i]&1)) i+=7;
    i+=3;
    if(p.clipped || i+13>=p.size || p.data[i]!=':' || p.data[i+10]!=':') return false;
    struct aprs_station *st=a->aprs_station(false);
    if(!st || !st->call[0]) return false;
    char me[11];
    unsigned n=0;
    while(n<6 && st->call[n]) { me[n]=st->call[n]; n++; }
    if(st->route&15) {
        me[n++]='-';
        n=a->append_u32(me+n,st->route&15)-me;
    }
    while(n<9) me[n++]=' ';
    for(n=0;n<9;n++) if(me[n]!=p.data[i+1+n]) return false;
    const uint8_t *b=p.data+i+11;
    if((b[0]=='a' && b[1]=='c' && b[2]=='k') || (b[0]=='r' && b[1]=='e' && b[2]=='j')) return false;
    unsigned last=p.size;
    while(last>i+12 && p.data[last-1]!='{') last--;
    n=p.size-last;
    if(last<=i+12 || !n || n>5) return false;
    for(unsigned j=last;j<p.size;j++) {
        unsigned c=p.data[j];
        if(!((c>='0' && c<='9') || (c>='A' && c<='Z') || (c>='a' && c<='z'))) return false;
    }
    if(!a->aprs_sender(logstate->to,p.data)) return false;
    memcpy(logstate->ack,"ack",3);
    memcpy(logstate->ack+3,p.data+last,n);
    logstate->ack[n+3]=0;
    return true;
}
static bool valid;
static void view(unsigned r,unsigned age,unsigned part)
{
    valid=false;
    uint32_t next=logstate->next[r];
    line(0,r==2 ? "TX" : r==1 ? "Inbox" : "RX");
    if(!next || age>=next) { line(2,T("Empty","暂无记录")); return; }
    uint32_t seq=next-1-age;
    if(read_page(r,seq)!=1 || p.sequence!=seq) {
        line(2,T("Unreadable","记录不可用")); return;
    }
    valid=true;
    char buf[22];
    if (a->aprs_sender(buf,p.data)) a->ui_text_at(buf,38,0,0,6);
    number(0,107,age+1);
    uint32_t now=a->utc_seconds();
    if(p.utc && now>=p.utc) {
        number(1,1,now-p.utc);
        a->ui_text_at("s ago",65,0,11,6);
    }
    if(p.clipped) a->ui_text_at("+",118,0,11,6);
    unsigned i=13;
    while(i<p.size && !(p.data[i]&1)) i+=7;
    i+=3+part*60;
    for(unsigned y=2;y<5 && i<p.size;y++) {
        unsigned j=0;
        while(j<20 && i<p.size) {
            uint8_t c=p.data[i++];
            buf[j++]=c>=32 && c<127 ? c : '.';
        }
        buf[j]=0;
        line(y,buf);
    }
}
__attribute__((section(".text.entry")))
void app_main(const app_api_t *api)
{
    a=api;
    a->status_clear();
    a->display_clear();
    if(a->api_size<APP_API_SIZE_OLAFI_LOG || !a->aprs_log ||
       !a->sys_storage_read || !a->ui_text_at) {
        a->print_normal("Olafi 1.3+ needed",0,0,2);
        show(); a->delay_ms(1500); return;
    }
    english=*a->ui_english;
    logstate=a->aprs_log;
    unsigned mode=0,age=0,part=0,last=a->get_key();
    bool draw=true,scanned=false;
    for(;;) {
        if(draw) {
            a->display_clear();
            if(!mode) home();
            else if(mode<=3) view(mode-1,age,part);
            else {
                line(0,T("Until power off","本次开机有效"));
                line(1,mode==4 ? T("Save frames to NOR?","保存收发内容到闪存?")
                              : T("Share RX over BLE?","向蓝牙设备分享收包?"));
                line(2,mode==4 ? T("Persists on reboot","关机后记录仍保留")
                              : T("Including locations","包含位置和消息"));
                line(4,T("MENU Yes   EXIT No","菜单确认 退出取消"));
            }
            show();
            draw=false;
        }
        a->delay_ms(20);
        unsigned k=a->get_key();
        if(last==k) continue;
        last=k;
        if(k==APP_KEY_INVALID || k==APP_KEY_SAVER) continue;
        draw=true;
        if(k==APP_KEY_EXIT) { if(!mode) return; mode=0; }
        else if(mode>=4) {
            if(k==APP_KEY_MENU) {
                if(mode==4) {
                    logstate->fault=!inspect();
                    logstate->store=!logstate->fault;
                    scanned=true;
                } else logstate->ble=true;
                mode=0;
            }
        } else if(k>=4 && k<=6) {
            if(!scanned) {
                if(!inspect()) { logstate->fault=true; logstate->store=false; }
                scanned=true;
            }
            mode=k-3; age=part=0;
        } else if(mode) {
            if(k==APP_KEY_DOWN && age+1<LOG_KEEP && age+1<logstate->next[mode-1]) {age++;part=0;}
            if(k==APP_KEY_UP && age) {age--;part=0;}
            if(k==APP_KEY_MENU) part=(part+1)%4;
            if(k==APP_KEY_F && mode==2 && valid) {
                logstate->ack[0]=0;
                a->display_clear();
                line(1,receipt() ? T("Draft: APRS key 4","回执草稿 APRS按4") :
                                  T("No receipt due","非本机带编号消息"));
                line(3,logstate->ack);
                show();
                a->delay_ms(1500);
            }
        } else if(k==1) logstate->frequency=logstate->frequency ? 0 : a->rx_freq();
        else if(k==2) { if(logstate->ble) logstate->ble=false; else mode=5; }
        else if(k==3) { if(logstate->store) logstate->store=false; else mode=4; }
    }
}
