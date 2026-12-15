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

#pragma once

/* ---- sampling: the PA4 capture and the 48 MHz cycle clock are resident
 * (API level 3); the capture holds PA4 at mid-scale (ADC code 2048). ---- */
#define BIAS_CODE      2048u
#define FS             9600u
#define CYC_PER_SAMPLE (48000000u / FS)            /* 5000 */
#define HOUSE_EVERY    480u    /* samples between key/screen slots (50 ms)       */
#define BUSY_MAX       19200u  /* serve a due slot anyway after 2 s of samples
                                  inside batches                                */
#define LED_STEP       960u    /* samples per step of the LED blink (100 ms)     */
#define LED_STEPS      4u      /* a new page: on, off, on, off                   */
#define SYNC_SLOT      8u      /* a due slot is served while the slicers have read
                                  less than 8 bits of a sync codeword: 20 ms left
                                  at 1200 bauds, 47 ms at 512, no page bit lost  */
#define REFRESH_SLOTS  100u    /* 100 housekeeping slots = 5 s (battery, age)    */
#define REDRAW_ON      1u      /* g.redraw: a key or the periodic refresh        */
#define REDRAW_FRAME   2u      /* g.redraw: a page, also wakes the backlight     */

/* ---- BK4829 RAW receive (EPIRB 406) ---- */
#define REG_2B      0x2B   /* <10:8> = 1: RX HPF300, LPF3K, de-emphasis off  */
#define REG_73      0x73   /* <4> = 1: AFC off (it would follow the bits)    */

/* ---- demodulator (test/model_rx.py, classes Demod, Lane, Slicer, RateFinder).
 * Two lanes side by side, one per baud rate, each with its box filter (about
 * half a bit), its DPLL step and three slicers: the sync codeword tells which
 * one a transmission is at. ---- */
#define NLANE       2      /* lane 0: 1200 bauds, lane 1: 512 bauds          */
#define NSL         3      /* slicers per lane: thresholds at 2/8, 3/8, 4/8 of the peak */
#define STEP_1200   8192u  /* DPLL step, 65536 per bit: 8 samples per bit    */
#define STEP_512    3495u  /* 65536 x 512 / 9600: 18.75 samples per bit      */
#define DUP_1200    128u   /* address codewords this close (half a codeword,  */
#define DUP_512     300u   /* in samples) are the same page, from another slicer */
#define BOX_512     8u     /* box samples at 512 bauds (4 at 1200: half a bit) */
#define PLL_SHIFT   3      /* 1/8 of the error per transition               */
/* The rate of a preamble (1 0 1 0 ... for 576 bits or more): the samples
 * between two flips of the first 1200-baud slicer, classed; PRE_RUNS flips in
 * a row in the same class are a preamble at that rate. */
#define PRE_RUNS    32u
_Static_assert((BOX_512 & (BOX_512 - 1u)) == 0u && BOX_512 >= 4u,
               "the 512-baud box shares the 4-sample box's index: a power of two");
#define DIRTY_WORDS 8u     /* codewords a slicer is not trusted to correct
                              after a bad one                               */

/* ---- POCSAG (test/pocsag.py) ---- */
#define SYNC        0x7CD215D8u
#define IDLE        0x7A89C197u
#define GEN         0x769u /* BCH (31,21): x^10 + x^9 + x^8 + x^6 + x^5 + x^3 + 1 */
#define SYNC_ERR    2u     /* wrong bits tolerated in a sync codeword       */
#define BATCH_WORDS 16u
#define HUNT        0xFFu  /* sl_t.word: looking for the sync codeword      */
#define FUNC_NUMERIC 0u    /* by usage: function 0 numeric, the others text */
#define AUTO_MIN_ALPHA 6u  /* func 0: enough alpha text before overriding it */
#define AUTO_MIN_LETTERS 4u
#define AUTO_MARGIN    9   /* alpha score must beat the numeric interpretation */
#define MSG_MAX     80u    /* characters kept per page (DAPNET: 80)         */
#define GAP         0x7Fu  /* a character lost with a bad codeword: shown as
                              '?', filled from another slicer's copy        */
#define BAD_RUN     3u     /* bad codewords in a row that end a page        */
#define HISTORY     10u    /* pages kept: 100 B of app_main's stack each (a
                              page_t and its pointer); two digits in the
                              "2/10" capsule at most */

typedef struct {
    uint32_t ric;                      /* 21-bit address                          */
    uint32_t t;                        /* ticks_ms when received                  */
    uint32_t at;                       /* sample its address codeword came at     */
    int16_t  rssi;
    uint8_t  func, len, alpha;
    char     text[MSG_MAX];                /* text[0] while len = 0: 1 = characters
                                              came but none was read ("Text Lost"),
                                              0 = an address alone ("Tone Only") */
} page_t;

/* one slicer: its decision, DPLL, batch decoder, the page being read */
typedef struct {
    int32_t  amp;                      /* peak of |y|                             */
    int32_t  rprev, phase;             /* last level (+1 / -1), DPLL phase (65536/bit) */
    uint32_t sr;                       /* the last 32 bits, the newest in bit 0   */
    uint32_t inv;                      /* polarity found at the sync codeword     */
    uint32_t ric;
    uint32_t at;                       /* sample the address of the page came at  */
    uint8_t  num;                      /* thresholds at +/- num/8 of the peak     */
    uint8_t  dirty;                    /* codewords left before a correction is
                                          trusted again                           */
    uint8_t  nb;                       /* bits of the codeword being read         */
    uint8_t  word;                     /* codeword of the batch, 16 = the next sync,
                                          HUNT = no batch                         */
    uint8_t  has;                      /* an address was read: a page is open     */
    uint8_t  func, len, alpha;
    uint8_t  alen, aacc, ana, ataint, actrl; /* alternate 7-bit view of func 0 */
    uint8_t  acc, na;                  /* character being assembled, its bits     */
    uint8_t  taint;                    /* that character lost bits with a bad word */
    uint8_t  badrun;                   /* bad codewords in a row inside the page  */
    uint8_t  excuse;                   /* samples were skipped during this sync
                                          codeword: it is taken as found          */
    uint16_t ok;                       /* good codewords (key 3: per lane)        */
    uint16_t step;                     /* DPLL step of its lane (65536 per bit)    */
    uint16_t dup;                      /* half a codeword of its lane, in samples  */
    uint8_t  lane;                     /* 0: 1200 bauds, 1: 512 bauds             */
    uint8_t  live;                     /* a good codeword came in this batch      */
    char     text[MSG_MAX];
#if POCSAG_MONITOR
    char     atext[MSG_MAX];              /* kept only until closePage chooses */
#endif
} sl_t;
