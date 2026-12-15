/* Compact binary32 arithmetic for the Cortex-M0+ satellite interpreter.
 * The soft-float ABI passes IEEE words in r0/r1. Keep three rounding bits
 * until pack() so normal and subnormal results both round to nearest, ties even.
 */
#include <stdint.h>

#define SIGN 0x80000000u
#define INF  0x7f800000u
#define QNAN 0x7fc00000u
#define HIDDEN 0x800000u

static uint32_t shift_sticky(uint32_t x, unsigned n)
{
    if (!n) return x;
    if (n >= 32) return x != 0;
    return (x >> n) | ((x << (32 - n)) != 0);
}

/* Unpack a finite nonzero magnitude and normalize even subnormal operands. */
static int unpack(uint32_t x, uint32_t *mantissa)
{
    int exponent = x >> 23;
    uint32_t m = x & (HIDDEN - 1);
    if (exponent) m |= HIDDEN;
    else {
        exponent = 1;
        while (m < HIDDEN) { m <<= 1; --exponent; }
    }
    *mantissa = m;
    return exponent;
}

static uint32_t pack(uint32_t sign, int exp, uint32_t m)
{
    if (exp < 1) {
        m = shift_sticky(m, 1 - exp);
        exp = 1;
    }
    /* 011 + the retained low bit implements round-to-nearest-even. */
    m = (m + 3 + ((m >> 3) & 1)) >> 3;
    if (exp >= 255) return sign | INF;
    return sign | (((uint32_t)(exp - 1) << 23) + m);
}

uint32_t __aeabi_fadd(uint32_t a, uint32_t b)
{
    if ((a & ~SIGN) < (b & ~SIGN)) { uint32_t swap = a; a = b; b = swap; }
    uint32_t sign = a & SIGN, opposite = (a ^ b) & SIGN;
    a &= ~SIGN;
    b &= ~SIGN;
    if (a >= INF)
        return a > INF || (opposite && b == INF) ? QNAN : sign | INF;
    if (!b) return a || !opposite ? sign | a : 0;
    uint32_t x, y;
    int exp = unpack(a, &x);
    int diff = exp - unpack(b, &y);
    x <<= 3;
    y = shift_sticky(y << 3, diff);
    if (opposite) {
        x -= y;
        if (!x) return 0;
        while (x < (HIDDEN << 3)) { x <<= 1; --exp; }
    } else {
        x += y;
        if (x >= (HIDDEN << 4)) { x = shift_sticky(x, 1); ++exp; }
    }
    return pack(sign, exp, x);
}

uint32_t __aeabi_fsub(uint32_t a, uint32_t b)
{
    return __aeabi_fadd(a, b ^ SIGN);
}

uint32_t __aeabi_fmul(uint32_t a, uint32_t b)
{
    uint32_t sign = (a ^ b) & SIGN;
    a &= ~SIGN;
    b &= ~SIGN;
    if (a > INF || b > INF || (!a && b == INF) || (!b && a == INF)) return QNAN;
    if (a == INF || b == INF) return sign | INF;
    if (!a || !b) return sign;
    uint32_t x, y;
    int exp = unpack(a, &x) + unpack(b, &y) - 127;
    uint64_t product = (uint64_t)x * y;
    if (product & (1ull << 47)) ++exp;
    else product <<= 1;
    return pack(sign, exp, (uint32_t)(product >> 21) | ((product & 0x1fffffu) != 0));
}

uint32_t __aeabi_fdiv(uint32_t a, uint32_t b)
{
    uint32_t sign = (a ^ b) & SIGN;
    a &= ~SIGN;
    b &= ~SIGN;
    if (a > INF || b > INF || (a == INF && b == INF) || (!a && !b)) return QNAN;
    if (a == INF || !b) return sign | INF;
    if (!a || b == INF) return sign;
    uint32_t x, y;
    int exp = unpack(a, &x) - unpack(b, &y) + 127;
    if (x < y) { x <<= 1; --exp; }
    uint32_t quotient = 0;
    for (unsigned bit = 0; bit < 27; ++bit) {
        quotient <<= 1;
        if (x >= y) { x -= y; ++quotient; }
        x <<= 1;
    }
    return pack(sign, exp, quotient | (x != 0));
}

/* Share a single ordered comparison across the five ARM soft-float predicates.
 * Return a mask so unordered operands make all five predicates false.
 * For like signs, binary32 magnitudes sort lexicographically. */
enum { LESS = 1, EQUAL = 2, GREATER = 4 };
static unsigned compare(uint32_t a, uint32_t b)
{
    const uint32_t x = a & ~SIGN, y = b & ~SIGN;
    if (x > INF || y > INF) return 0;
    if (a == b || !(x | y)) return EQUAL;
    if ((a ^ b) & SIGN) return a & SIGN ? LESS : GREATER;
    return ((x < y) ^ (a >> 31)) ? LESS : GREATER;
}

int __aeabi_fcmpeq(uint32_t a, uint32_t b) { return compare(a,b) == EQUAL; }
int __aeabi_fcmplt(uint32_t a, uint32_t b) { return compare(a,b) == LESS; }
int __aeabi_fcmple(uint32_t a, uint32_t b) { return (compare(a,b) & (LESS | EQUAL)) != 0; }
int __aeabi_fcmpgt(uint32_t a, uint32_t b) { return compare(a,b) == GREATER; }
int __aeabi_fcmpge(uint32_t a, uint32_t b) { return (compare(a,b) & (GREATER | EQUAL)) != 0; }
