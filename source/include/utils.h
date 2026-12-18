#ifndef __UTILS_H__
#define __UTILS_H__

// atrocious, but i love it
#define p8 *(uint8_t*)
#define p16 *(uint16_t*)
#define p32 *(uint32_t*)
#define p64 *(uint64_t*)
#define v8p *(volatile uint8_t*)
#define v16p *(volatile uint16_t*)
#define v32p *(volatile uint32_t*)
#define v64p *(volatile uint64_t*)

// le typicals
#define dmb() asm volatile("dmb\n\t" ::: "memory")
#define dsb() asm volatile("dsb\n\t" ::: "memory")
#define wfe() asm volatile("wfe\n\t")
#define wfi() asm volatile("wfi\n\t")
#define sev() asm volatile("sev\n\t") // not a multicore system so ig doesnt apply?

#define BITF(n) (~(-1 << (n)))
#define BITFL(n) (BITF((n) + 1))
#define BITN(n) (1 << (n))
#define BITNVAL(n, val) ((val) << (n))
#define BITNVALM(n, val, mask) (((val) & (mask)) << (n))
#define XBITN(v, n) (((v) >> (n)) & 1)
#define XBITNVALM(v, n, mask) (((v) >> (n)) & (mask))

#define xorswap(_a, _b, _it, _ot) { _a = _ot (_it _a ^ _it _b); _b = _ot (_it _b ^ _it _a); _a = _ot (_it _a ^ _it _b); } // heh

// function selector based on argc
#define FUN_VAR4(_1, _2, _3, _4, _fun, ...) _fun

// funcs
void delay(unsigned int n);

// 3 instructions, 64bits total, consistent bp curve on real delay values, ignore the exp w
#define delay_abs(delay_val_reg) asm("1:\nsubs %0, #1\nbne 1b\n" : : "r"(delay_val_reg))

// get compile timestamp
__attribute__((noinline)) uint32_t get_build_timestamp(void);

#endif