# bare-bones rpc client implementation for teensy4vfi

import sys, struct, time
import serial
from enum import Enum

DEFAULT_PORT = 'COM3'                   # pico
DEFAULT_BAUD = 115200                   # default teensy debug uart baud
RPC_TIMEOOUT = 1                        # rpc command timeout
MAX_WAIT_RPC = 0                        # max wait timeout count for rpc commands, set to 0 for infinite

RPZ_UTX = 1 # rpz->teensy uart pio num
RPZ_URX = 2 # rpz<-teensy uart pio num
RPZ_GRX = 7 # rpz<-teensy gpio num
RPZ_GTX = 15 # rpz->teensy gpio num
TEENSY_GRX = 19 # teensy<-rpz pad
TEENSY_GTX = 9 # teensy->rpz pad
RPZ_ONOF = 13 # rpz gpio num connected to teensy's on/off pad
RPZ_COMMANDS = {
    "ping" : [0, "ping the server", ""],
    "padctl" : [1, "perform a logic operation", "[CMD8|PAD8] <arg>"],
    "serctl" : [2, "perform a serial operation", "[CFG] [BAUD]"]
}

# logic [cmd] [pad] <intArg>
RPZ_LOGIC_COMMANDS = {
    "clear" : [0, "set pad low", ""],
    "set" : [1, "set pad high", ""],
    "toggle" : [2, "toggle pad", ""],
    "mode" : [3, "set pad mode", "[INPUT|OUTPUT]"],
    "read" : [4, "read pad", ""],
    "flickx" : [5, "flick between low/high", "[sleep_us]"],
    "flicky" : [6, "flick between input/output", "[sleep_us]"],
    "pull" : [7, "set pad pull-up/down", "[HIZ|DOWN|UP|BK]"]
}

def send_rpz_cmd(id, arg16, arg32, uart_port=DEFAULT_PORT, baudrate=DEFAULT_BAUD, uart_timeout=RPC_TIMEOOUT, wait_for_resp=True):
    data = bytearray(8)
    resp = 0
    data[0] = 0x0
    data[1] = RPZ_COMMANDS[id][0]
    struct.pack_into('<H', data, 2, arg16)
    struct.pack_into('<I', data, 4, arg32)
    for i in range(7, 0, -1):
        data[0] = (data[0] << 1) | (1 if (data[i] & 0x80) else 0)
        data[i] = data[i] | 0x80
    print(f"RPZ_TX: {RPZ_COMMANDS[id][0]}({arg16:04X}, {arg32:08X}) [{data[0]:02X}]")
    data[0] = data[0] | 0x80
    # print(f"RPZ_TXR: {data}")
    uart = serial.Serial(uart_port, baudrate, timeout=uart_timeout)
    uart.reset_output_buffer()
    uart.reset_input_buffer()
    uart.write(data)
    if wait_for_resp:
        resp_ba = uart.read_until(b'\xE0' + data[1].to_bytes(1, 'little'))
        # print(f"RPZ_RXR: {resp_ba}")
        if resp_ba:
            resp_ba = bytearray(resp_ba)[-8:]
            for i in range(1, 8):
                resp_ba[i] = (resp_ba[i] & 0x7F) | (resp_ba[0] << 7).to_bytes(4, 'little')[0]
                resp_ba[0] = resp_ba[0] >> 1
            resp = int.from_bytes(resp_ba[2:6], 'little')
            ret = int.from_bytes(resp_ba[1:2], 'little')
            print(f"RPZ_RX: {ret}({resp:08X} | {resp})")
            if ret > 0x80:
                print(f"RPZ_E: ERR{ret:02X}")
                resp = -2
        else:
            print("RPZ_E: No response from rpc88")
            resp = -1
    uart.close()
    return resp

def handle_rpz(cmd, argv, uport=DEFAULT_PORT, utimeout=RPC_TIMEOOUT, wait_for_resp=True):
    match cmd:
        case "off":
            t_pad = argv[0] if len(argv) > 0 else RPZ_ONOF
            if handle_rpz("logic", ["clear", t_pad], uport=uport, utimeout=utimeout, wait_for_resp=wait_for_resp) < 0:
                return -1
            handle_rpz("logic", ["flicky", t_pad, str(6 * 1000 * 1000)], uport=uport, utimeout=10, wait_for_resp=False)
            time.sleep(6)
            return handle_rpz("ping", [], uport=uport, utimeout=utimeout, wait_for_resp=wait_for_resp)
        case "on":
            t_pad = argv[0] if len(argv) > 0 else RPZ_ONOF
            if handle_rpz("logic", ["clear", t_pad], uport=uport, utimeout=utimeout, wait_for_resp=wait_for_resp) < 0:
                return -1
            handle_rpz("logic", ["flicky", t_pad, str(1 * 1000 * 1000)], uport=uport, utimeout=4, wait_for_resp=False)
            time.sleep(2)
            return handle_rpz("ping", [], uport=uport, utimeout=utimeout, wait_for_resp=wait_for_resp)
        case "reset":
            if handle_rpz("off", argv, uport=uport, utimeout=utimeout, wait_for_resp=wait_for_resp) < 0:
                return -1
            return handle_rpz("on", argv, uport=uport, utimeout=utimeout, wait_for_resp=wait_for_resp)
        case "logic":
            if not argv[0] in RPZ_LOGIC_COMMANDS:
                print(f"RPZ_E: Invalid logic command: {argv[0]}")
                return
            arg16 = (RPZ_LOGIC_COMMANDS[argv[0]][0] << 8) | int(argv[1])
            arg32 = int(argv[2]) if len(argv) > 2 else 0
            return send_rpz_cmd("padctl", arg16, arg32, uart_port=uport, uart_timeout=utimeout, wait_for_resp=wait_for_resp)
        case "serial": # cdcn, baud, rx_pad, tx_pad, rx_type, tx_type
            tx_type = int(argv[5]) if len(argv) > 5 else 2
            rx_type = int(argv[4]) if len(argv) > 4 else 2
            tx_pad = int(argv[3]) if len(argv) > 3 else RPZ_UTX
            rx_pad = int(argv[2]) if len(argv) > 2 else RPZ_URX
            arg32 = int(argv[1]) if len(argv) > 1 else DEFAULT_BAUD
            if arg32 == 0:
                arg32 = DEFAULT_BAUD
            cdcn = int(argv[0]) if len(argv) > 0 else 1
            arg16 = (cdcn & 0b11) | ((rx_type & 0b11) << 2) | ((rx_pad & 0x1F) << 4) | ((tx_type & 0b11) << 9) | ((tx_pad & 0x1F) << 11)
            return send_rpz_cmd("serctl", arg16, arg32, uart_port=uport, uart_timeout=utimeout, wait_for_resp=wait_for_resp)
        case _:
            if not cmd in RPZ_COMMANDS:
                print(f"RPZ_E: Invalid command: {cmd}")
                return
            arg16 = int(argv[0]) if len(argv) > 0 else 0
            if len(argv) > 1:
                if argv[1].startswith("0x"):
                    arg32 = int(argv[1], 16)
                else:
                    arg32 = int(argv[1])
            else:
                arg32 = 0
            return send_rpz_cmd(cmd, arg16, arg32, uart_port=uport, uart_timeout=utimeout, wait_for_resp=wait_for_resp)
    return 0

if __name__ == "__main__":
    uport = DEFAULT_PORT
    max_wait = RPC_TIMEOOUT
    if MAX_WAIT_RPC != 0:
        max_wait *= MAX_WAIT_RPC
    bin_body = False
    if len(sys.argv) > 1:
        if sys.argv[1] == "-p" and len(sys.argv) > 2:
            uport = sys.argv[2]
            sys.argv = sys.argv[:1] + sys.argv[3:]
        if sys.argv[1] == "-t" and len(sys.argv) > 2:
            max_wait = int(sys.argv[2])
            sys.argv = sys.argv[:1] + sys.argv[3:]
        handle_rpz(sys.argv[1], sys.argv[2:], uport=uport, utimeout=max_wait, wait_for_resp=True)
    else:
        print("RPZ_E: No command specified")
