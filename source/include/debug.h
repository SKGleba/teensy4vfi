#ifndef __DEBUG_H__
#define __DEBUG_H__

#include "types.h"
#include "defs.h"
#include "teensy.h"

#ifdef SILENT

#define print(str)
#define printf(...)
#define printn(str, n)
#define printx(x)
#define printp(x)
#define _hexdump(addr, length)
#define _hexdump_addr(addr, length, show_addr)
#define _hexdump_full(addr, length, show_addr, delim)

#else

#define print(_str) teensy_uart_print(g_debug_uartn, (char *)(_str))
#define printn(_str, _n) teensy_uart_printn(g_debug_uartn, (char *)(_str), _n)
#define printf(...) debug_printFormat(__VA_ARGS__)
#define printfl(_str, ...) printf("%s:%d: " _str, __FUNCTION__, __LINE__, __VA_ARGS__)
#define printx(_x) printf("0x%08X\n", (uint32_t)(_x))
#define printp(_x) printf("0x%08X: %08X\n", (uint32_t)(_x), vp (_x))
#define _hexdump(addr, length) debug_printRange((uint32_t)addr, length, 1, ' ')
#define _hexdump_addr(addr, length, show_addr) debug_printRange((uint32_t)addr, length, show_addr, ' ')
#define _hexdump_full(addr, length, show_addr, delim) debug_printRange((uint32_t)addr, length, show_addr, delim)

// get a "\r\n" terminated string from debug uart
#define scans(string_buf, max_len) teensy_uart_scanns(g_debug_uartn, (char*)string_buf, max_len, 0)
#define scans_timeout(string_buf, max_len, timeout) teensy_uart_scanns(g_debug_uartn, (char*)string_buf, max_len, timeout)

// get [count] bytes from debug uart
#define scanb(bytes_buf, count) teensy_uart_scann(g_debug_uartn, (uint8_t*)bytes_buf, count, 0)
#define scanb_timeout(bytes_buf, count, timeout) teensy_uart_scann(g_debug_uartn, (uint8_t*)bytes_buf, count, timeout)

// get [count] hex bytes from debug uart
#define scanh(bytes_buf, count, terminated) teensy_uart_scannh(g_debug_uartn, (uint8_t*)bytes_buf, count, 0, terminated)
#define scanh_timeout(bytes_buf, count, timeout, terminated) teensy_uart_scannh(g_debug_uartn, (uint8_t*)bytes_buf, count, timeout, terminated)

#define rxflush() teensy_uart_rxfifo_flush(g_debug_uartn)

#endif

#define hexdump(...) FUN_VAR4(__VA_ARGS__, _hexdump_full, _hexdump_addr, _hexdump)(__VA_ARGS__)

extern volatile int g_debug_uartn;
void debug_printU32(uint32_t value, int add_nl);
void debug_printFormat(char* base, ...);
void debug_printRange(uint32_t addr, uint32_t size, bool show_addr, char delim);

#endif