/* SPDX-License-Identifier: Apache-2.0
 * Receive only. Restore the selected VFO's LNA while the BK1080 plays.
 * No CTCSS/DCS bypass: require plain carrier squelch on the monitored VFO. */
#include "../app_api.h"

static const app_api_t *a;
static bool english;
#define T(en,zh) (english ? (en) : (zh))
static void broadcast(uint16_t freq,uint8_t band)
{
    a->audio_path(false);
    a->set_af(APP_AF_MUTE);
    a->fm_enter(freq,band);
    a->rx_filter(a->rx_freq());
}
static void draw(uint16_t f,unsigned state)
{
    a->display_clear();
    a->ui_text_at("FM Watch",1,0,0,6);
    char buf[20];
    char *q=a->append_u32(buf,f/10);
    *q++='.'; *q++='0'+f%10; *q=0;
    a->ui_text_at(buf,85,0,0,6);
    a->ui_text_at(state==0 ? T("Broadcast","广播中 对讲优先") :
                  state==1 ? T("Channel active","对讲接收中") :
                             T("Resume in 5s","静默五秒恢复广播"),1,0,15,6);
    *a->append_u32(buf,a->rx_freq()/100)=0;
    a->ui_text_at("RX",1,0,29,6);
    a->ui_text_at(buf,21,0,29,6);
    a->ui_text_at("kHz",71,0,29,6);
    a->ui_text_at(T("UP/DN Tune  EXIT","方向键调频 退出"),1,0,43,6);
    a->blit_full();
}
__attribute__((section(".text.entry")))
void app_main(const app_api_t *api)
{
    a=api;
    a->display_clear(); a->status_clear(); a->blit_status();
    if(a->api_size<APP_API_SIZE_OLAFI_LOG || !a->rx_filter || !a->beam_get || !a->fm_enter) {
        a->print_normal("Olafi 1.3+ needed",0,0,2);
        a->blit_full(); a->delay_ms(1500); return;
    }
    english=*a->ui_english;
    app_beam_channel_t ch;
    a->beam_get(&ch);
    if(ch.modulation || ch.rx_codetype || ch.frequency_reverse || ch.rx_frequency!=a->rx_freq()) {
        a->ui_text_at(T("Select FM, no tone","请选择无亚音FM"),1,0,16,6);
        a->blit_full(); a->delay_ms(1800); return;
    }
    app_fm_state_t st;
    a->fm_state(&st,false);
    uint8_t band=st.band<=3 ? st.band : 0;
    uint16_t lo=a->fm_lo(band),hi=a->fm_hi(band),f=st.freq_playing;
    if(f<lo || f>hi) f=lo;
    unsigned state=0,stable=0,last=a->get_key();
    uint32_t quiet=0;
    bool redraw=true;
    broadcast(f,band);
    for(;;) {
        if(redraw) { draw(f,state); redraw=false; }
        a->delay_ms(10); a->backlight_update();
        uint8_t k=a->get_key();
        if(k==APP_KEY_EXIT || k==APP_KEY_PTT) break;
        if(k==APP_KEY_WAKE) redraw=true;
        if(k!=last && !state && (k==APP_KEY_UP || k==APP_KEY_DOWN)) {
            f+=a->nav_dir(k);
            if(f>hi) f=lo;
            if(f<lo) f=hi;
            a->fm_set_freq(f,band); redraw=true;
        }
        last=k;
        uint16_t status=a->bk_read(0x0c);
        if(status!=0xffff && (status&2)) {
            if(stable<3) ++stable;
            if(stable==3 && state!=1) {
                if(!state) a->fm_exit();
                a->set_af(APP_AF_FM);
                a->audio_path(true);
                state=1; redraw=true;
            }
        } else {
            stable=0;
            if(state==1) {
                a->audio_path(false);
                state=2; quiet=a->ticks_ms(); redraw=true;
            }
            if(state==2 && a->ticks_ms()-quiet>=5000) {
                broadcast(f,band);
                state=0; redraw=true;
            }
        }
    }
    if(!state) a->fm_exit();
    a->audio_path(false);
    a->set_af(APP_AF_MUTE);
}
