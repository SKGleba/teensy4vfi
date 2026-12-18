// SPDX-License-Identifier: MIT
/*
 * Copyright (c) 2024 Thomas Grech <thomas@grechtech.co.uk>
 */

/// Config
#define UART_RX_CORE 0
#define UART_TX_CORE 1
#define RPC88_CORE 0 // best on same core as rx for reconf
#define GPULLDOWN_FIRST 8
#define GPULLDOWN_LAST 10
#define GPULLUP_FIRST 12
#define GPULLUP_LAST 14
// End Config

#include "pico/stdlib.h"
#include "pico/multicore.h"
#include "tusb.h"
#define CDC_N 2

#include "hardware/uart.h"
#define UART_DEF_BAUD 115200
struct huart_cfg_s {
    uart_inst_t *instx[2];
    struct {
        uart_inst_t *inst;
        int pin;
        int sidx;
    } rx, tx;
};
volatile struct huart_cfg_s huart_cfg;

#include "hardware/pio.h"
#include "uart_rx.pio.h"
#include "uart_tx.pio.h"
struct upio_cfg_s {
    PIO pio;
    struct {
        uint sm;
        uint offset;
        int sidx;
    } rx, tx;
};
volatile struct upio_cfg_s upio_cfg;


#include "rpc88.h"
enum RPC_CMDS {
    RPC_CMD_PING = RPC88_CMD_PING,
    RPC_CMD_LOGIC = 1, // padctl(pad=args&0xFF, cmd=args>>8, argl)
    RPC_CMD_SERIAL // serctl(cfg=args, baud=argl)
};

enum RPC_ERRS {
    RPC_ERR_NOH = RPC88_ERR_NOH,
    RPC_ERR_UNH = RPC88_ERR_UNH,
    RPC_ERR_LOGUNK = 3, // unknown logic command
    RPC_ERR_SERHPBAD_RX, // bad serial hw uart pad (rx)
    RPC_ERR_SERHPBAD_TX, // bad serial hw uart pad (tx)
};

enum RPC_LOGIC_CMDS {
    RPC_LOGIC_CMD_CLEAR = 0,
    RPC_LOGIC_CMD_SET,
    RPC_LOGIC_CMD_TOGGLE,
    RPC_LOGIC_CMD_MODE,
    RPC_LOGIC_CMD_READ,
    RPC_LOGIC_CMD_FLICKX, // set -> clear
    RPC_LOGIC_CMD_FLICKY, // input -> output
    RPC_LOGIC_CMD_PULL
};

#define RPC_SERCTL_CDCN(cfg) ((cfg) & 0b11)
#define RPC_SERCTL_RX_TYPE(cfg) (((cfg) >> 2) & 0b11)
#define RPC_SERCTL_RX_PAD(cfg) (((cfg) >> 4) & 0x1F)
#define RPC_SERCTL_TX_TYPE(cfg) (((cfg) >> 9) & 0b11)
#define RPC_SERCTL_TX_PAD(cfg) (((cfg) >> 11) & 0x1F)

volatile rpc88_buf_t rpc_buf;
volatile int rpc_sidx[2]; // rx,tx

uint8_t rpc_handler(uint8_t cmd, uint32_t argl, uint16_t args, uint32_t *ret) {
    uint8_t status = 0;
    switch (cmd) {
        case RPC_CMD_PING:
            break;
        case RPC_CMD_LOGIC:
            uint8_t pad = args & 0xFF;
            switch (args >> 8) {
                case RPC_LOGIC_CMD_CLEAR:
                    gpio_put(pad, 0);
                    break;
                case RPC_LOGIC_CMD_SET:
                    gpio_put(pad, 1);
                    break;
                case RPC_LOGIC_CMD_TOGGLE:
                    gpio_put(pad, !gpio_get(pad));
                    break;
                case RPC_LOGIC_CMD_MODE:
                    gpio_init(pad);
                    gpio_set_dir(pad, argl & 1);
                    break;
                case RPC_LOGIC_CMD_READ:
                    *ret = gpio_get(pad);
                    break;
                case RPC_LOGIC_CMD_FLICKX:
                    gpio_put(pad, !gpio_get(pad));
                    if (argl)
                        sleep_us(argl);
                    gpio_put(pad, !gpio_get(pad));
                    break;
                case RPC_LOGIC_CMD_FLICKY:
                    gpio_set_dir(pad, !gpio_get_dir(pad));
                    if (argl)
                        sleep_us(argl);
                    gpio_set_dir(pad, !gpio_get_dir(pad));
                    break;
                case RPC_LOGIC_CMD_PULL:
                    if (argl) {
                        if (argl & 1)
                            gpio_pull_down(pad);
                        if (argl & 2)
                            gpio_pull_up(pad);
                    } else
                        gpio_disable_pulls(pad);
                    break;
                default:
                    status = (uint8_t)-RPC_ERR_LOGUNK;
                    break;
            }
            break;
        case RPC_CMD_SERIAL:
            switch (RPC_SERCTL_RX_TYPE(args)) {
                case 0: // disable
                    if (upio_cfg.rx.sidx == RPC_SERCTL_CDCN(args)) {
                        upio_cfg.rx.sidx = CDC_N;
                        pio_sm_set_enabled(upio_cfg.pio, upio_cfg.rx.sm, false);
                    } else if (huart_cfg.rx.sidx == RPC_SERCTL_CDCN(args)) {
                        huart_cfg.rx.sidx = CDC_N;
                        if (huart_cfg.rx.pin < 0x20)
                            gpio_set_function(huart_cfg.rx.pin, GPIO_FUNC_NULL);
                        if (huart_cfg.rx.inst) {
                            while (uart_is_readable(huart_cfg.rx.inst))
                                uart_getc(huart_cfg.rx.inst);
                        }
                        huart_cfg.rx.pin = 0x20;
                        huart_cfg.rx.inst = NULL;
                    }
                    break;
                case 1: // rpc88
                    rpc_sidx[0] = RPC_SERCTL_CDCN(args);
                    break;
                case 2: // pio
                    upio_cfg.rx.sidx = CDC_N;
                    pio_sm_set_enabled(upio_cfg.pio, upio_cfg.rx.sm, false);
                    uart_rx_program_init(upio_cfg.pio, upio_cfg.rx.sm, upio_cfg.rx.offset, RPC_SERCTL_RX_PAD(args), argl);
                    upio_cfg.rx.sidx = RPC_SERCTL_CDCN(args);
                    break;
                case 3: // hw uart
                    huart_cfg.rx.sidx = CDC_N;
                    if (huart_cfg.rx.pin < 0x20)
                        gpio_set_function(huart_cfg.rx.pin, GPIO_FUNC_NULL);
                    if (huart_cfg.rx.inst) {
                        while (uart_is_readable(huart_cfg.rx.inst))
                            uart_getc(huart_cfg.rx.inst);
                    }
                    huart_cfg.rx.pin = RPC_SERCTL_RX_PAD(args);
                    switch (huart_cfg.rx.pin) {
                        case 1:
                        case 13:
                        case 17:
                            huart_cfg.rx.inst = huart_cfg.instx[0];
                            break;
                        case 5:
                        case 9:
                        case 21:
                            huart_cfg.rx.inst = huart_cfg.instx[1];
                            break;
                        default:
                            huart_cfg.rx.pin = 0x20;
                            huart_cfg.rx.inst = NULL;
                            return (uint8_t)-RPC_ERR_SERHPBAD_RX;
                    }
                    uart_set_baudrate(huart_cfg.rx.inst, argl);
                    gpio_set_function(huart_cfg.rx.pin, GPIO_FUNC_UART);
                    huart_cfg.rx.sidx = RPC_SERCTL_CDCN(args);
                    break;
            }
            switch (RPC_SERCTL_TX_TYPE(args)) {
                case 0: // disable
                    if (upio_cfg.tx.sidx == RPC_SERCTL_CDCN(args)) {
                        upio_cfg.tx.sidx = CDC_N;
                        pio_sm_set_enabled(upio_cfg.pio, upio_cfg.tx.sm, false);
                    } else if (huart_cfg.tx.sidx == RPC_SERCTL_CDCN(args)) {
                        huart_cfg.tx.sidx = CDC_N;
                        if (huart_cfg.tx.pin < 0x20)
                            gpio_set_function(huart_cfg.tx.pin, GPIO_FUNC_NULL);
                        if (huart_cfg.tx.inst)
                            uart_tx_wait_blocking(huart_cfg.tx.inst);
                        huart_cfg.tx.pin = 0x20;
                        huart_cfg.tx.inst = NULL;
                    }
                    break;
                case 1: // rpc88
                    rpc_sidx[1] = RPC_SERCTL_CDCN(args);
                    break;
                case 2: // pio
                    upio_cfg.tx.sidx = CDC_N;
                    pio_sm_set_enabled(upio_cfg.pio, upio_cfg.tx.sm, false);
                    uart_tx_program_init(upio_cfg.pio, upio_cfg.tx.sm, upio_cfg.tx.offset, RPC_SERCTL_TX_PAD(args), argl);
                    upio_cfg.tx.sidx = RPC_SERCTL_CDCN(args);
                    break;
                case 3: // hw uart
                    huart_cfg.tx.sidx = CDC_N;
                    if (huart_cfg.tx.pin < 0x20)
                        gpio_set_function(huart_cfg.tx.pin, GPIO_FUNC_NULL);
                    if (huart_cfg.tx.inst)
                        uart_tx_wait_blocking(huart_cfg.tx.inst);
                    huart_cfg.tx.pin = RPC_SERCTL_TX_PAD(args);
                    switch (huart_cfg.tx.pin) {
                        case 0:
                        case 12:
                        case 16:
                            huart_cfg.tx.inst = huart_cfg.instx[0];
                            break;
                        case 4:
                        case 8:
                        case 20:
                            huart_cfg.tx.inst = huart_cfg.instx[1];
                            break;
                        default:
                            huart_cfg.tx.pin = 0x20;
                            huart_cfg.tx.inst = NULL;
                            return (uint8_t)-RPC_ERR_SERHPBAD_TX;
                    }
                    uart_set_baudrate(huart_cfg.tx.inst, argl);
                    gpio_set_function(huart_cfg.tx.pin, GPIO_FUNC_UART);
                    huart_cfg.tx.sidx = RPC_SERCTL_CDCN(args);
                    break;
            }
            break;
        default:
            status = (uint8_t)-RPC_ERR_UNH;
            break;
    }
    return status;
}


// RX->USB
void cdc_task_read(void) 
{
    static uint8_t buf_rx[CFG_TUD_CDC_TX_BUFSIZE];
    for (int s = 0; s < 2; s++) {
        uint32_t i = 0;
        if ((s == rpc_sidx[0]) && (rpc_buf.posrx >= 8)) {
            memcpy(buf_rx, (const void *)rpc_buf.rx, 8);
            rpc_buf.posrx = 0;
            i = 8;
        }

        if (s == upio_cfg.rx.sidx) {
            while (!pio_sm_is_rx_fifo_empty(upio_cfg.pio, upio_cfg.rx.sm) && (i < sizeof(buf_rx)))
                buf_rx[i++] = uart_rx_program_getc(upio_cfg.pio, upio_cfg.rx.sm);
        } else if (s == huart_cfg.rx.sidx) {
            while (uart_is_readable(huart_cfg.rx.inst) && (i < sizeof(buf_rx)))
                buf_rx[i++] = uart_getc(huart_cfg.rx.inst);
        }

        if (i && tud_cdc_n_write_available(s)) {
            tud_cdc_n_write(s, buf_rx, i);
            tud_cdc_n_write_flush(s);
        }
    }
}

// USB->TX
void cdc_task_write(void) 
{
    static uint8_t buf_tx[CFG_TUD_CDC_RX_BUFSIZE];
    for (int s = 0; s < 2; s++) {
        if (tud_cdc_n_available(s)) {
            uint32_t count = tud_cdc_n_read(s, buf_tx, sizeof(buf_tx));
            for (uint32_t i = 0; i < count; i++) 
            {
                if ((s == rpc_sidx[1]) && (buf_tx[i] & 0x80)) {
                    if (rpc_buf.postx < 8) {
                        rpc_buf.tx[rpc_buf.postx] = buf_tx[i];
                        rpc_buf.postx++;
                    }
                } else {
                    if (s == upio_cfg.tx.sidx) {
                        while (pio_sm_is_tx_fifo_full(upio_cfg.pio, upio_cfg.tx.sm)) 
                            ;// Wait until there is space available in the FIFO
                        uart_tx_program_putc(upio_cfg.pio, upio_cfg.tx.sm, buf_tx[i]);
                    } else if (s == huart_cfg.tx.sidx) {
                        while (uart_is_writable(huart_cfg.tx.inst) == 0)
                            ; // Wait until UART is writable
                        uart_putc_raw(huart_cfg.tx.inst, buf_tx[i]);
                    }
                }
            }
        }
    }
}

void core1_entry() 
{
    while (1) 
    {
        #if RPC88_CORE != 1
            tud_task();
        #endif
        #if UART_RX_CORE == 1
            cdc_task_read();
        #endif
        #if UART_TX_CORE == 1
            cdc_task_write();
        #endif
        #if RPC88_CORE == 1
            rpc88_handle(&rpc_buf, rpc_handler);
        #endif
    }
}

int main() 
{
    stdio_init_all();
    tusb_init();

    // reset gpio
    for (uint port = 0; port <= 29; port++) {
        gpio_init(port);
        gpio_set_dir(port, GPIO_IN);
        if (port >= GPULLUP_FIRST && port <= GPULLUP_LAST)
            gpio_pull_up(port);
        else if (port >= GPULLDOWN_FIRST && port <= GPULLDOWN_LAST)
            gpio_pull_down(port);
        else
            gpio_disable_pulls(port);
    }

    // init pio uart
    upio_cfg.pio = pio0;
    upio_cfg.rx.offset = pio_add_program(upio_cfg.pio, &uart_rx_program);
    upio_cfg.tx.offset = pio_add_program(upio_cfg.pio, &uart_tx_program);
    upio_cfg.rx.sm = pio_claim_unused_sm(upio_cfg.pio, true);
    upio_cfg.tx.sm = pio_claim_unused_sm(upio_cfg.pio, true);
    pio_sm_set_enabled(upio_cfg.pio, upio_cfg.rx.sm, false);
    pio_sm_set_enabled(upio_cfg.pio, upio_cfg.tx.sm, false);
    upio_cfg.rx.sidx = CDC_N;
    upio_cfg.tx.sidx = CDC_N;

    // init hw uart
    huart_cfg.instx[0] = uart0;
    huart_cfg.instx[1] = uart1;
    uart_init(huart_cfg.instx[0], UART_DEF_BAUD);
    uart_init(huart_cfg.instx[1], UART_DEF_BAUD);
    uart_set_hw_flow(huart_cfg.instx[0], false, false);
    uart_set_hw_flow(huart_cfg.instx[1], false, false);
    uart_set_format(huart_cfg.instx[0], 8, 1, UART_PARITY_NONE);
    uart_set_format(huart_cfg.instx[1], 8, 1, UART_PARITY_NONE);
    huart_cfg.rx.inst = NULL;
    huart_cfg.tx.inst = NULL;
    huart_cfg.rx.pin = 0x20;
    huart_cfg.tx.pin = 0x20;
    huart_cfg.rx.sidx = CDC_N;
    huart_cfg.tx.sidx = CDC_N;

    // Launch loops
    memset((void *)&rpc_buf, 0, sizeof(rpc_buf));
    multicore_launch_core1(core1_entry);

    while (1) 
    {
        #if RPC88_CORE != 0
            tud_task();
        #endif
        #if UART_RX_CORE == 0
            cdc_task_read();
        #endif
        #if UART_TX_CORE == 0
            cdc_task_write();
        #endif
        #if RPC88_CORE == 0
            rpc88_handle(&rpc_buf, rpc_handler);
        #endif
    }

    return 0;
}
