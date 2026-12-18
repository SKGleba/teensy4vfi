// by skgleba, use as you wish
#ifndef __RPC88_H__
#define __RPC88_H__

/*
RPC88 UART:
each packet is a 1byte head followed by 7 bytes of data
 - all rpc88 packets have bit7 set
 - bits 0-6 in the head byte indicate whether the corresponding data byte has bit7 set
*/
#define UPDECODE_88(dB, mB) (dB&~0x80)|(mB<<7);mB>>=1
#define UPENCODE_88(dB, mB) ((mB<<1)|!!(dB&0x80))|0x80;dB|=0x80
#define ENCODE_88(pA)                                 \
    do {                                              \
        for (int nB = 7; nB > 0; nB--) {              \
            pA[0] = (pA[0] << 1) | !!(pA[nB] & 0x80); \
            pA[nB] |= 0x80;                           \
        }                                             \
        pA[0] |= 0x80;                                \
    } while (0)

#define DECODE_88(pA)                                 \
    do {                                              \
        for (int nB = 1; nB < 8; nB++) {              \
            pA[nB] = (pA[nB] & ~0x80) | (pA[0] << 7); \
            pA[0] >>= 1;                              \
        }                                             \
    } while (0)

#define RPC88_CMD_PING 0
#define RPC88_ERR_NOH 1 // no rpc handler present
#define RPC88_ERR_UNH 2 // unhandled cmd
#define RPC88_EOP 0xE0

struct _rpc88_cmd_s {
    union {
        uint8_t raw[8];
        struct {
            uint8_t dcd;
            uint8_t idx;
            uint16_t arg16;
            uint32_t arg32;
        };
        struct {
            uint8_t rdcd;
            uint8_t ret8;
            uint16_t ret32_l;
            uint16_t ret32_h;
            uint8_t reop;
            uint8_t ridx;
        };
    };
};
typedef struct _rpc88_cmd_s rpc88_cmd_t;
_Static_assert(sizeof(rpc88_cmd_t) == 8, "sizeof(rpc88_cmd_t) != 8");

struct _rpc88_buf_s {
    int postx;
    int posrx;
    uint8_t tx[8];
    uint8_t rx[8];
};
typedef struct _rpc88_buf_s rpc88_buf_t;
static inline void rpc88_handle(volatile rpc88_buf_t *rpc88_buf, uint8_t (*rpc88_chan)(uint8_t cmd, uint32_t argl, uint16_t args, uint32_t *ret)) {
    if (rpc88_buf->posrx || rpc88_buf->postx != 8)
        return;
    rpc88_buf->posrx = 0;
    memset((void *)rpc88_buf->rx, 0, 8);

    static rpc88_cmd_t cmd;
    memcpy(&cmd, (const void *)rpc88_buf->tx, 8);
    rpc88_buf->postx = 0;
    DECODE_88(cmd.raw);

    uint32_t ret32 = cmd.arg32;
    uint8_t ret8 = rpc88_chan ? rpc88_chan(cmd.idx, cmd.arg32, cmd.arg16, &ret32) : (uint8_t)-RPC88_ERR_NOH;
    cmd.ridx = cmd.idx;
    cmd.reop = RPC88_EOP;
    cmd.ret32_h = (uint16_t)(ret32 >> 16);
    cmd.ret32_l = (uint16_t)ret32;
    cmd.ret8 = ret8;
    cmd.rdcd = 0;

    ENCODE_88(cmd.raw);
    memcpy((void*)rpc88_buf->rx, &cmd, 8);
    rpc88_buf->posrx = 8;
    return;
}

#endif // __RPC88_H__