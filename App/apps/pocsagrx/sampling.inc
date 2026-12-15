/* Copyright 2026 Armel F4HWN
 * https://github.com/armel
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 *     Unless required by applicable law or agreed to in writing, software
 *     distributed under the License is distributed on an "AS IS" BASIS,
 *     WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 *     See the License for the specific language governing permissions and
 *     limitations under the License.
 */

/* ---- the receiver: PA4 at 9.6 kHz, continuously, until EXIT ---- */
__attribute__((noinline))
static void listen(void){
    const app_api_t *A=g.A;
    sl_t sl[NLANE*NSL];
    int32_t box4[4], box8[BOX_512], sum4=0, sum8=0, dc=(int32_t)(BIAS_CODE<<4);
    unsigned bi=0;
    memset(sl,0,sizeof sl);
    memset(box4,0,sizeof box4);
    memset(box8,0,sizeof box8);
    for(unsigned k=0;k<NLANE*NSL;k++){
        sl_t *m=&sl[k];
        m->lane=(uint8_t)(k>=NSL);
        /* 2/8, 3/8, 4/8 in each lane; k - lane*NSL instead of k % NSL, which
         * pulled libgcc's 266-byte unsigned division into the app */
        m->num=(uint8_t)(2u+k-(m->lane?NSL:0u));
        m->word=HUNT;
        m->step=(uint16_t)(m->lane?STEP_512:STEP_1200);
        m->dup=(uint16_t)(m->lane?DUP_512:DUP_1200);
    }

    g.sl=sl;
    /* The two per-sample services, held in registers: their table slots lie
     * past the ldr immediate range. */
    uint32_t (*const clk)(void)=A->cycles_48mhz;
    uint16_t (*const sample)(void)=A->af_capture_sample;
    uint32_t next=clk();             /* the first sample at once */
    uint16_t cnt=0;
    g.redraw=REDRAW_ON;
    while(g.running){
        while((int32_t)(clk()-next)<0){}
        next+=CYC_PER_SAMPLE;
        g.n++;
        /* DC removal, then the sum of the last 4 samples (half a bit at 1200
         * bauds) and of the last 8 (512 bauds: 18.75 samples a bit) */
        int32_t adc=sample();
        dc+=((adc<<4)-dc)>>8;
        int32_t x=adc-(dc>>4);
        sum4+=x-box4[bi&3u];
        box4[bi&3u]=x;
        sum8+=x-box8[bi];
        box8[bi]=x;
        bi=(bi+1u)&(BOX_512-1u);
#if POCSAG_MONITOR
        int32_t before=sl[0].rprev;
#endif
        for(unsigned k=0;k<NSL;k++) slice(&sl[k],sum4);
        for(unsigned k=NSL;k<NLANE*NSL;k++) slice(&sl[k],sum8);
#if POCSAG_MONITOR
        rateFind(sl[0].rprev!=before);
        /* green LED: two blinks for a new page, a step every 100 ms, ending off */
        if(++g.ledCnt>=LED_STEP){
            g.ledCnt=0;
            if(g.led){ g.led--; A->led(g.led&1u); }
        }
#endif
        if(cnt<HOUSE_EVERY){ cnt++; continue; }
        /* A slot (keys, screen: up to ~15 ms) is due. Outside a batch it is
         * served at once. Inside one it waits for the sync codeword that opens
         * the next batch: every slicer in a batch must have read less than
         * SYNC_SLOT bits of it, so the slot fits in what is left and no page
         * bit is lost; the keys are then read twice a second (once at 512
         * bauds, whose batches last 1.06 s). After BUSY_MAX
         * samples of waiting (slicers that disagree) it is served anyway. */
        bool wait=false;
        for(unsigned k=0;k<NLANE*NSL;k++){
            unsigned w=sl[k].word;
            if(w!=HUNT && (w!=BATCH_WORDS || sl[k].nb>=SYNC_SLOT)) wait=true;
        }
        if(wait && ++g.busyFor<BUSY_MAX) continue;
        g.busyFor=0;
        cnt=0;
        /* Speaker amplifier as key 1 left it, not gated by the squelch (as
         * EPIRB 406, the other RAW app): the hiss tells the RAW audio is there
         * and a transmission is heard as it is. */
#if POCSAG_MONITOR
        A->audio_path(g.spk);
#endif
        house();
        /* The samples the slot took were not read: the bit clocks run on over
         * them and the missing bits are read as zeros, so a slicer inside a
         * batch keeps its codeword alignment; one inside a sync codeword is
         * excused for not finding it (model_rx.py, Demod.skip). */
        while((int32_t)(clk()-next)>=0){
            next+=CYC_PER_SAMPLE;
            g.n++;
            for(unsigned k=0;k<NLANE*NSL;k++){
                if(sl[k].word==BATCH_WORDS) sl[k].excuse=1;
                sl[k].phase+=sl[k].step;
                if(sl[k].phase>=65536){ sl[k].phase-=65536; seqBit(&sl[k],0); }
            }
        }
    }
}
