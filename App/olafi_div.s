/* ARM EABI unsigned division. r0 = quotient, r1 = remainder.
 * Align divisor to the dividend, then consume one quotient bit per pass.
 * No stack, multiplication, or access to the radio peripherals. */
.syntax unified
.cpu cortex-m0plus
.thumb
.section .text.olafi_div,"ax",%progbits
.global __aeabi_uidiv, __aeabi_uidivmod, __udivsi3
.thumb_func
__aeabi_uidivmod:
    movs r2, #0
    cmp r1, #0
    beq 4f
    movs r3, #1
1:  cmp r1, r0
    bhs 2f
    cmp r1, #0
    bmi 2f
    lsls r1, #1
    lsls r3, #1
    b 1b
2:  cmp r0, r1
    blo 3f
    subs r0, r1
    orrs r2, r3
3:  lsrs r1, #1
    lsrs r3, #1
    bne 2b
4:  mov r1, r0
    mov r0, r2
    bx lr
.thumb_set __aeabi_uidiv, __aeabi_uidivmod
.thumb_set __udivsi3, __aeabi_uidivmod
