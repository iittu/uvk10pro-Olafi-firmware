#pragma once
#include <stdint.h>
#include <stdbool.h>

/* Virtual stock-format channel records, only during user-selected BLE programming. */
extern bool gK10ChannelProgramming;
bool K10_CPS_Read(uint32_t addr, uint8_t *dst, unsigned n);
bool K10_CPS_Write(uint32_t addr, const uint8_t *src, unsigned n, bool advance);
void K10_CPS_ImportStock(void);
