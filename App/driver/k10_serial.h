/* SPDX-License-Identifier: Apache-2.0
 * Both K10 ports use a 256-byte circular RX, 8N1 and oversampling by 16.
 * APB is derived from HCLK after clock setup, including a boot clock restore. */
#pragma once
static inline uint16_t K10_Brr(uint32_t baud)
{
    uint32_t hz=__LL_RCC_CALC_PCLK1_FREQ(SystemCoreClock, LL_RCC_GetAPB1Prescaler());
    return (hz+baud/2)/baud;
}
static inline void K10_SerialInit(USART_TypeDef *port,uint32_t baud)
{
    /* Hardware reset immediately precedes this call. */
    LL_USART_SetTransferDirection(port,LL_USART_DIRECTION_TX_RX);
    port->BRR=K10_Brr(baud);
}
static inline void K10_RxDma(uint32_t channel,USART_TypeDef *port,
                             uint8_t *buffer,uint32_t priority)
{
    LL_DMA_ConfigTransfer(DMA1,channel,LL_DMA_DIRECTION_PERIPH_TO_MEMORY |
        LL_DMA_MODE_CIRCULAR | LL_DMA_MEMORY_INCREMENT | priority);
    LL_DMA_ConfigAddresses(DMA1,channel,LL_USART_DMA_GetRegAddr(port),
        (uint32_t)buffer,LL_DMA_DIRECTION_PERIPH_TO_MEMORY);
    LL_DMA_SetDataLength(DMA1,channel,256);
}
