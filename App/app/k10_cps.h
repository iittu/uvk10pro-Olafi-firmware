#pragma once
#include <stdint.h>
#include <stdbool.h>

/* Virtual stock-format channel records, only during user-selected BLE programming. */
extern bool gK10ChannelProgramming;
bool K10_CPS_Read(uint32_t addr, uint8_t *dst, unsigned n);
bool K10_CPS_Write(uint32_t addr, const uint8_t *src, unsigned n, bool advance);
void K10_CPS_ImportStock(void);
#ifdef ENABLE_OLAFI
extern uint16_t gCpsDelete; // one-based channel, zero when idle
enum { CPS_WAIT_DISPLAY, CPS_VISIBLE, CPS_PRESSED };
extern uint8_t gCpsPhase;
void K10_CPS_Cancel(void);
bool K10_CPS_Confirm(void);
#endif
