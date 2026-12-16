/* SPDX-License-Identifier: Apache-2.0
 * One manually authorized, receive-only 15 s capture. Preserve the sample
 * timeline across synchronous USB and input service gaps. Decoder runs locally
 * in Studio so there is no second heap or decoder state in the radio. */
#include "../app_api.h"
#define T(en,zh) (*a->ui_english ? (en) : (zh))
#define PERIOD 6000u
#define BLOCK 320u
#define BLOCKS 375u
static struct {
    uint8_t magic[4];
    uint16_t seq, gaps;
    int16_t pcm[BLOCK];
} packet={{'O','F','8','1'},0,0,{0}};
_Static_assert(sizeof packet==648,"OF81");
static const app_api_t *a;

static void page(const char *status)
{
    a->display_clear();
    a->ui_text_at("FT8 Link   8 kHz",1,0,0,6);
    a->ui_text_at(status,1,0,15,6);
    a->ui_text_at(T("MENU Capture 15s","菜单采集15秒"),1,0,29,6);
    a->ui_text_at(T("EXIT Stop","退出停止"),1,0,43,6);
    a->blit_full();
}
static bool capture(uint8_t mode)
{
    a->audio_path(false);
    a->set_af(mode);
    a->af_capture_open();
    uint32_t deadline=a->cycles_48mhz();
    int32_t dc=2048*256;
    bool sent=false;
    for(unsigned j=0;j<BLOCKS;j++) {
        packet.seq=j;
        packet.gaps=0;
        for(unsigned i=0;i<BLOCK;i++) {
            deadline+=PERIOD;
            uint32_t now;
            do { now=a->cycles_48mhz(); } while(app_cycles_before(now,deadline));
            if(now-deadline>=PERIOD) {
                packet.pcm[i]=0;
                packet.gaps++;
                continue;
            }
            int32_t sample=a->af_capture_sample();
            dc+=sample-(dc>>8);
            packet.pcm[i]=(sample-(dc>>8))*8;
        }
        if(a->get_key()==APP_KEY_EXIT || !a->serial_write(APP_SERIAL_USB,&packet,sizeof packet)) goto end;
    }
    sent=true;
end:
    a->af_capture_close();
    a->set_af(APP_AF_MUTE);
    return sent;
}
__attribute__((section(".text.entry")))
void app_main(const app_api_t *api)
{
    a=api;
    if(a->api_size<APP_API_SIZE_OLAFI_LOG || !a->beam_get || !a->serial_ctl ||
       !a->af_capture_open || !a->serial_write) return;
    app_beam_channel_t ch;
    a->beam_get(&ch);
    /* BK4819 AF_BASEBAND2 is the USB audio path. Do not change the VFO. */
    uint8_t mode=ch.modulation==2 ? 5 : ch.modulation==1 ? APP_AF_AM : APP_AF_FM;
    a->status_clear(); a->blit_status();
    unsigned last=a->get_key();
    page(T("Connect Studio USB","连接工作台USB"));
    for(;;) {
        a->delay_ms(20);
        unsigned k=a->get_key();
        if(k==APP_KEY_EXIT) break;
        if(k!=last && k==APP_KEY_MENU) {
            if(!(a->serial_ctl(APP_SERIAL_USB,0)&APP_SERIAL_HOST))
                page(T("Open USB in Studio","请先在网页连接USB"));
            else {
                page(T("Recording...","正在采集..."));
                if(capture(mode)) page(T("Done","已传送"));
                else page(T("Stopped","已停止"));
            }
        }
        last=k;
    }
}
