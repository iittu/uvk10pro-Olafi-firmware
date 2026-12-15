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

/* Shared by the monitor and the addressed pager. The caller supplies the
 * per-app state g and the acceptPage/closePage policies. */
/* number of 1 bits */
static unsigned ones(uint32_t v){
    unsigned n=0;
    for(;v;v&=v-1u) n++;
    return n;
}

/* Remainder of the 31 upper bits by the generator: 0 for a valid codeword. */
static uint32_t syndrome(uint32_t cw){
    uint32_t r=cw>>1;
    for(unsigned i=30;i>=10u;i--) if(r&(1u<<i)) r^=GEN<<(i-10u);
    return r;
}

/* The codeword with one wrong bit corrected; false when more are wrong. The
 * syndrome of a single wrong bit i (1..31) is x^(i-1) modulo the generator:
 * the powers of x are walked until one matches. The parity then tells a second
 * wrong bit or, with a null syndrome, that the parity bit itself is wrong. */
static unsigned fix(uint32_t *pcw){   /* 0 = bad, 1 = it was right, 2 = one bit corrected */
    uint32_t cw=*pcw, s=syndrome(cw);
    unsigned q=1;
    if(s){
        uint32_t t=1;
        unsigned i=1;
        while(t!=s){
            t<<=1;
            if(t&0x400u) t^=GEN;
            if(++i>31u) return 0;
        }
        cw^=1u<<i;
        q=2;
    }
    if(ones(cw)&1u){
        if(s) return 0;
        cw^=1u;
        q=2;
    }
    *pcw=cw;
    return q;
}

/* numeric pages: 4 bits per character */
static const char NUMERIC[16]={'0','1','2','3','4','5','6','7','8','9','*','U',' ','-',')','('};

/* a character of the page being read */
static void addc(sl_t *m,unsigned ch){
    if(m->len<MSG_MAX) m->text[m->len++]=(char)ch;
}

#if POCSAG_MONITOR
static void adda(sl_t *m,unsigned ch){
    if(m->alen<MSG_MAX) m->atext[m->alen++]=(char)ch;
}
#endif

/* ---- one codeword of a batch: an address opens a page, the message words
 * that follow fill it (7-bit characters, or 4-bit ones for a numeric page,
 * least significant bit first, running across the 20-bit fields), an idle
 * word or another address closes it. ---- */
static void codeword(sl_t *m,uint32_t cw){
    /* A word with 3 wrong bits or more "corrects" into another codeword once
     * in 60: a slicer that just read a bad word is reading garbage, and only
     * its error-free codewords are taken for a while. */
    unsigned good=fix(&cw);
    if(!good) m->dirty=DIRTY_WORDS;
    else if(m->dirty){
        m->dirty--;
        if(good==2u) good=0;
    }
    unsigned n=m->func==FUNC_NUMERIC?4u:7u;
    /* The all-zero and all-one words are valid codewords (address 0, and a
     * message of 20 ones): they are what a slicer reads on a steady level, in
     * one polarity or the other, so they are refused as bad ones. */
    if(!good || cw+1u<2u){
        /* A bad word inside a page: most likely one of its message words. Its
         * 20 bits are skipped and the characters they held are marked (GAP),
         * so what follows stays in place; another slicer may have read them.
         * Three in a row: the page is over. */
        if(!m->has) return;
        if(++m->badrun>=BAD_RUN){ closePage(m); return; }
        unsigned left=m->na+20u;
        for(;left>=n;left-=n) addc(m,GAP);
        m->na=(uint8_t)left;
        m->acc=0;
        m->taint=left!=0u;
#if POCSAG_MONITOR
        if(m->func==FUNC_NUMERIC){
            left=m->ana+20u;
            for(;left>=7u;left-=7u) adda(m,GAP);
            m->ana=(uint8_t)left;
            m->aacc=0;
            m->ataint=left!=0u;
        }
#endif
        return;
    }
#if POCSAG_MONITOR
    m->ok++;
#endif
    m->live=1;
    if(cw==IDLE){ closePage(m); return; }
    if(cw>>31){
        if(!m->has) return;
        m->badrun=0;
        for(unsigned i=30;i>10u;i--){
            unsigned bit=(cw>>i)&1u;
            m->acc|=(uint8_t)(bit<<m->na);
            if(++m->na==n){
                unsigned ch=m->acc;
                if(n==4u) ch=(uint8_t)NUMERIC[ch];
                if(m->taint) addc(m,GAP);
#if !POCSAG_MONITOR
                // SO and SI switch character sets in mixed Chinese pages.
                else if(m->func==3 && (ch==14 || ch==15)) addc(m,ch);
#endif
                else if(ch-32u<95u) addc(m,ch);
                m->taint=0;
                m->acc=m->na=0;
            }
#if POCSAG_MONITOR
            if(m->func==FUNC_NUMERIC){
                m->aacc|=(uint8_t)(bit<<m->ana);
                if(++m->ana==7u){
                    unsigned ch=m->aacc;
                    if(m->ataint) adda(m,GAP);
                    else if(ch-32u<95u) adda(m,ch);
                    else if(m->actrl<255u) m->actrl++;
                    m->ataint=0;
                    m->aacc=m->ana=0;
                }
            }
#endif
        }
        return;
    }
    closePage(m);
    /* the 3 low bits of the address are the frame the word came in */
    m->ric=(((cw>>13)&0x3FFFFu)<<3)|(m->word>>1);
    m->func=(uint8_t)((cw>>11)&3u);
    m->at=g.n;
    m->has=acceptPage(m->ric);
    m->acc=m->na=m->len=m->taint=m->badrun=m->alpha=0;
    m->alen=m->aacc=m->ana=m->ataint=m->actrl=0;
}

/* ---- batch decoder, one bit (1 = the lower frequency). Hunting: the last 32
 * bits against the sync codeword and its complement (the polarity of the
 * discriminator is not known). Then 16 codewords, and the next sync codeword
 * or the end of the transmission. Not inlined: its m stays in a register. ---- */
__attribute__((noinline))
static void seqBit(sl_t *m,uint32_t b){
    uint32_t sr=(m->sr<<1)|b;
    m->sr=sr;
    if(m->word==HUNT){
        unsigned e=ones(sr^SYNC);
        if(e<=SYNC_ERR || e>=32u-SYNC_ERR){
            m->inv=e>16u?0xFFFFFFFFu:0u;
            m->word=0;
            m->nb=0;
#if POCSAG_MONITOR
            g.nSync[m->lane]++;
#endif
        }
        return;
    }
    if(++m->nb<32u) return;
    m->nb=0;
    uint32_t cw=sr^m->inv;
    if(m->word==BATCH_WORDS){
        /* The keys and the screen are served during a sync codeword, where no
         * page is lost: a sync that could not be read for that reason
         * (excuse, set by listen()) is taken as found, but only after a batch
         * with a good codeword. A false sync in noise reads none: excused at
         * every sync, it held the slicer in a batch for good, and the keys and
         * the screen were served once a batch (0.45 s, 1.06 s at 512 bauds). */
        if(ones(cw^SYNC)<=SYNC_ERR || (m->excuse && m->live)) m->word=0;
        else { closePage(m); m->word=HUNT; }
        m->excuse=m->live=0;
        return;
    }
    codeword(m,cw);
    m->word++;
}

/* ---- slicer, one filtered sample y: the level r flips when y passes
 * +/- num/8 of its peak (fast attack, slow decay) and holds in between,
 * whether y droops or not. The feedback slicers the first builds also ran
 * (baseline put back from the decisions) read nothing on the radio
 * (2026-10-13: "ok 0 0 0 32 32", only the 1/4 and 1/2 hysteresis ones) and
 * were removed; test/model_rx.py still has them ("q"). Then the DPLL: a bit
 * at each phase wrap (mid-bit), changes of level pulled to mid-phase. ---- */
static void slice(sl_t *m,int32_t y){
    int32_t a=y<0?-y:y;
    if(a>m->amp) m->amp+=(a-m->amp)>>2;
    else m->amp-=m->amp>>10;
    int32_t t=(m->amp*m->num)>>3;
    int32_t r=m->rprev;                   /* holds between the thresholds */
    if(y>t) r=1;
    else if(y<-t) r=-1;
    /* changes of level pulled to mid-bit + half a sample: 36864 at 1200 bauds */
    m->phase+=m->step;
    if((r>0)!=(m->rprev>0)) m->phase+=(32768+(m->step>>1)-m->phase)>>PLL_SHIFT;
    m->rprev=r;
    if(m->phase>=65536){
        m->phase-=65536;
        seqBit(m,r<=0);                   /* the lower frequency is a 1 */
    }
}
