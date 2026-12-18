# bare-bones rpc client implementation for teensy4vfi

import sys, struct, time
import serial
from enum import Enum

DEFAULT_PORT = 'COM4'                   # teensy
DEFAULT_BAUD = 115200                   # default teensy debug uart baud
RPC_TIMEOOUT = 1                        # rpc command timeout
MAX_WAIT_RPC = 0                        # max wait timeout count for rpc commands, set to 0 for infinite

DEFAULT_DRIVER_PAD = 22                 # aka mosfet pad for VFI
DEFAULT_LL_TRIGGER_PAD = 23             # logic-level trigger pad
DEFAULT_UART_TRIGGER_N = 1              # uart trigger teensy uartn
DEFAULT_UART_TRIGGER_EXP_BYTE = b'\xD9' # uart trigger byte
DEFAULT_ARG_DICT = {                    # our glitch_add vars with default preset, translated into glitch_prep_* args
    "offset" : [1, "how many ~cycles from trigger to glitch"],
    "offset_mult" : [1, "how many times to repeat the offset loop"],
    "width" : [1, "how many ~cycles the glitch is held"],
    "trigger" : [DEFAULT_LL_TRIGGER_PAD, "trigger pad or uartn"],
    "trigger_combo" : [0, "consecutive pads to be used as triggers (bitfield:13)"],
    "trigger_state" : [1, "trigger logic state or uart byte"],
    "driver" : [DEFAULT_DRIVER_PAD, "(mosfet) glitch driver pad"],
    "driver_combo" : [0, "consecutive pads to be used as drivers (bitfield:13)"],
    "queue" : [0, "should this glitch be added to the chain?"],
    "no_trigger" : [0, "skip the glitch trigger"],
    "no_driver" : [0, "skip the glitch driver"],

    "uart_mode" : [0, "set this glitch to use an uart trigger"],

    "override" : [0, "set this to enable default config overrides (O)"],
    "clockspeed" : [0, "(O) glitch clockspeed / core frequency"],
    "driver_mask" : [0, "(O) glitch driver start/stop pattern"],
    "driver_set_drive" : [0, "(O) glitch driver start register addr"],
    "driver_set_stop" : [0, "(O) glitch driver stop register addr"],
    "trigger_mask" : [0, "(O) trigger data pattern mask"], # MUST SET trigger_exp TOO
    "trigger_exp" : [0, "(O) trigger expected data pattern"],
    "trigger_get" : [0, "(O) trigger data pattern register addr"],

    "driver_reconfigure" : [0, "(O) set this to reconfigure the driver pad (D)"],
    "driver_ode" : [0, "(O) (D) enable open-drain mode"],
    "driver_dse" : [7, "(O) (D) driver impedance divider, from 400ohms, max div 7"],

    "trigger_reconfigure" : [0, "(O) set this to reconfigure the trigger pad (T)"],
    "trigger_pke" : [0, "(O) (T) enable pull/keep"],
    "trigger_pue" : [0, "(O) (T) set p/k mode (0|1 - keep|pull)"], # requires pke
    "trigger_pus" : [0, "(O) (T) set pull type (0|1|2|3 - 100k down|47k up|100k up|22k up)"], # requires pue
    "trigger_hys" : [0, "(O) (T) enable hysteresis"],
}

# bitfield enums for glitch_prep args
class PULL_TYPE(Enum):
    PULL_DOWN_100K = 0
    PULL_UP_47K = 1
    PULL_UP_100K = 2
    PULL_UP_22K = 3

class CFG_TYPES(Enum):
    LOGIC_LEVEL = 0
    UART = 1
    FLAG_CHAIN = 4
    FLAG_NODRIVER = 5
    FLAG_NOTRIGGER = 6

class CFG_XPAD_CTL(Enum):
    TEENSY_PAD = 0
    IGNORE = 6
    RECONFIGURE = 7

class CFG_IPAD_CTL(Enum):
    TEENSY_UARTN = 0
    UART_MODE = 8
    PKE = 9
    PUE = 10
    PUS = 11
    HYS = 13
    TRIG_STATE = 16
    TRIG_UART_WM = 16

class CFG_OPAD_CTL(Enum):
    ODE = 8
    DSE = 9

class CFG_GLITCH_DFL(Enum):
    QUEUE = 0
    NODRIVER = 1
    NOTRIGGER = 2

RPC_MAGIC = b'@'                        # byte indicating we are talking to teensy
RPC_WATERMARK = b'!PC_'                 # prefix indicating teensy is replying to us
RPC_SENDMORE = RPC_WATERMARK + b'G1'    # teensy wants more data
RPC_READYNEXT = RPC_WATERMARK + b'G0'   # teensy is ready for the next command
RPC_COMMANDS = {                        # supported RPC commands & short descriptions
    "ping" : [0x0, "get rpc server firmware build timestamp", ""],
    "read32" : [0x1, "read 32bits from a memory address", "[address]"],
    "write32" : [0x2, "write 32bits to a memory address", "[address] [data]"],
    "memset" : [0x3, "fill a memory range (8bit)", "[start] [fill] [size]"],
    "memcpy" : [0x4, "copy a memory range to another address", "[dst] [src] [size]"],
    "delay" : [0x5, "set rpc server reply delay", "[delay]"],
    "stop" : [0x6, "stop the rpc server", ""],
    "hexdump" : [0x7, "print a memory range (hex)", "[address] [size] <print line addr?>"],
    "memset32" : [0x8, "fill a memory range (32bit)", "[start] [fill] [size]"],
    "glitch_prep_ll" : [0x9, "prepare a default logic level -triggered glitch", "<offset> <offset_mult> <width> <add to chain?> <trigger pad> <trigger state> <driver pad>"],
    "glitch_arm" : [0xa, "execute the glitch chain", "<fake rpc reply to free the client?>"],
    "glitch_prep_custom" : [0xb, "prepare a custom glitch", "[glitch_config]"],
    "glitch_prep_uart" : [0xc, "prepare a default uart -triggered glitch", "<offset> <offset_mult> <width> <add to chain?> <trigger pad> <trigger char> <driver pad>"],
    "set_clk" : [0xd, "set core freq", "[freq] <clkf>"],
    "glitch_prep_custom_chain" : [0xe, "prepare a custom glitch (add to chain)", "[glitch_config]"],
    "glitch_prep_none" : [0xf, "prepare a default glitch (no trigger)", "<offset> <offset_mult> <width> <add to chain?> <driver pad>"],
    "custom" : [0x10, "run the custom_main func", "[arg0] [arg1] [arg2] <data>"],
    "uart_init" : [0x11, "init a teensy uartn", "[uartn] [baud] [flags] <wait?>"], #TODO: wrap
    "pad_configure" : [0x12, "set pad_ctl and mux_ctl for a teensy pad", "[pad] [pad_ctl] [mux_ctl]"], #TODO: wrap
    "pad_ctrl_logic" : [0x13, "control pad state (logic level mode)", "[func] [pad] <wait?>"],
    "glitch_set_chain_max" : [0x14, "set glitch varray/chain location and max elements", "<max glitches> <in heap?>"],
    "get_sp" : [0x15, "get the current stack pointer", ""],
    "glitch_arm_loop" : [0x16, "execute the glitch chain in an infinite loop", ""]
}

LOGIC_COMMANDS = { # cmd : [func, desc, opt_args]
    "clear" : [0, "set pad low", "None"],
    "set" : [1, "set pad high", "None"],
    "toggle" : [2, "toggle pad state", "None"],
    "mode" : [3, "set pad mode", "[in|out]"],
    "read" : [4, "read pad state", "None"],
    "tight" : [5, "use tight-coupled gpio controller for pad", "[0|1]"],
    "info" : [6, "get pad info", "None"]
}

def teensy_join(uart_port=DEFAULT_PORT, uart_baud=DEFAULT_BAUD, uart_timeout=RPC_TIMEOOUT, prep=None, fprep=False, only_ll=False, maxl=0, token=None):
    larr = []
    lc = 0
    if uart_timeout == 0:
        uart_timeout = None # infini
    tu = serial.Serial(uart_port, uart_baud, timeout=uart_timeout)
    if fprep == True:
        tu.flush() # req?
        tu.reset_input_buffer()
        tu.reset_output_buffer()
    if prep is not None:
        if all(32 <= b <= 126 for b in prep):
            pstr = prep.decode('ascii')
        else:
            pstr = "h:" + prep.hex().upper()
        print("T<", pstr)
        tu.write(prep)
        if fprep:
            tu.flush()
    while True:
        line = tu.readline()
        if not line:
            break
        try:
            dl = line.decode('ascii').rstrip()
            print("T>", dl)
            if not token or (dl.startswith(token)):
                larr.append(dl)
                if maxl > 0:
                    lc += 1
                    if lc >= maxl:
                        break
        except Exception as e:
            continue
    tu.close()
    if only_ll:
        return larr[-1] if larr else None
    return larr

def send_rpc_cmd(id, argv, max_wait=MAX_WAIT_RPC, uart_port=DEFAULT_PORT, uart_baud=DEFAULT_BAUD, uart_timeout=RPC_TIMEOOUT, bin_body=False):
    jtout = uart_timeout
    data = bytearray()
    for arg in argv:
        data.extend(struct.pack('<I', arg))
    headr = bytearray([int.from_bytes(RPC_MAGIC, "little"), RPC_COMMANDS[id][0], len(data), (RPC_COMMANDS[id][0] + len(data))])
    if not bin_body:
        headr = headr.hex().upper().encode('ascii')
    if data is not None and len(data) > 0:
        if not bin_body:
            data = data.hex().upper().encode('ascii')
    else:
        jtout *= max_wait
    cont = teensy_join(uart_port=uart_port, uart_baud=uart_baud, uart_timeout=jtout, prep=headr, fprep=True, only_ll=True, maxl=1, token=RPC_WATERMARK.decode('ascii'))
    if cont is None or not cont.startswith(RPC_WATERMARK.decode('ascii')):
        print("E: timeout1")
        return -1
    if len(data) > 0 and (cont.startswith(RPC_SENDMORE.decode('ascii'))):
        jtout *= max_wait
        cont = teensy_join(uart_port=uart_port, uart_baud=uart_baud, uart_timeout=jtout, prep=data, fprep=True, only_ll=True, maxl=1, token=RPC_WATERMARK.decode('ascii'))
        if cont is None or not cont.startswith(RPC_WATERMARK.decode('ascii')):
            print("E: timeout2")
            return -2
    cont = cont.removeprefix(RPC_WATERMARK.decode('ascii'))
    print(cont + " <done")
    try:
        ret = int(cont[2:], 16)
    except:
        ret = 0xDEFA
    return ret

def glitch_add_dfl(argd, max_wait=MAX_WAIT_RPC, uport=DEFAULT_PORT, bin_body=False):
    #print(argd)
    cmd = "glitch_prep_ll"
    if argd["uart_mode"] == 1:
        cmd = "glitch_prep_uart"
    flags = argd["queue"] | (argd["no_driver"] << CFG_GLITCH_DFL.NODRIVER.value) | (argd["no_trigger"] << CFG_GLITCH_DFL.NOTRIGGER.value)
    combos = (argd["trigger_combo"] << 1) | (argd["driver_combo"] << 17)
    argv = [argd["offset"], argd["offset_mult"], argd["width"], flags, argd["trigger"], argd["trigger_state"], argd["driver"], combos]
    #print(argv)
    return send_rpc_cmd(cmd, argv, max_wait, uart_port=uport, bin_body=bin_body)

def glitch_add_custom(argd, max_wait=MAX_WAIT_RPC, uport=DEFAULT_PORT, bin_body=False):
    #print(argd)
    cmd = "glitch_prep_custom"
    if argd["queue"] == 1:
        cmd = "glitch_prep_custom_chain"
    #TODO: maybe handle it in a nice dictionary/array where idx = bit shift?
    trigger_ctl = argd["trigger"] | (argd["no_trigger"] << CFG_XPAD_CTL.IGNORE.value) | (argd["uart_mode"] << CFG_IPAD_CTL.UART_MODE.value) | (argd["trigger_state"] << CFG_IPAD_CTL.TRIG_STATE.value)
    if argd["trigger_reconfigure"] == 1:
        trigger_ctl = trigger_ctl | (1 << CFG_XPAD_CTL.RECONFIGURE.value) | (argd["trigger_pke"] << CFG_IPAD_CTL.PKE.value) | (argd["trigger_pue"] << CFG_IPAD_CTL.PUE.value) | (argd["trigger_pus"] << CFG_IPAD_CTL.PUS.value) | (argd["trigger_hys"] << CFG_IPAD_CTL.HYS.value)
    driver_ctl = argd["driver"] | (argd["no_driver"] << CFG_XPAD_CTL.IGNORE.value)
    if argd["driver_reconfigure"] == 1:
        driver_ctl = driver_ctl | (1 << CFG_XPAD_CTL.RECONFIGURE.value) | (argd["driver_ode"] << CFG_OPAD_CTL.ODE.value) | (argd["driver_dse"] << CFG_OPAD_CTL.DSE.value)
    combos = (argd["trigger_combo"] << 1) | (argd["driver_combo"] << 17)
    argv = [argd["width"], argd["offset"], argd["offset_mult"], trigger_ctl, driver_ctl, argd["clockspeed"], argd["driver_mask"], argd["driver_set_drive"], argd["driver_set_stop"], argd["trigger_mask"], argd["trigger_exp"], argd["trigger_get"], combos]
    #print(argv)
    return send_rpc_cmd(cmd, argv, max_wait, uart_port=uport, bin_body=bin_body)

# "ui design is my passion" xD
def helper(focus):
    match focus:
        case "none":
            print(f"{'CMD':>24}" + " : " + "DESCRIPTION")
            print(f"{'---':>24}" + " : " + "-----------")
            for cmd in RPC_COMMANDS:
                print(f"{cmd:>24}" + " : " + RPC_COMMANDS[cmd][1])
            print(f"{' ':>24}" + " ! " + " ")
            print(f"{'glitch_add':>24}" + " : " + "wrapper for glitch_prep_* funcs")
            print(f"{'manual':>24}" + " : " + "manual trigger for default glitch_prep_uart")
            print(f"{'logic':>24}" + " : " + "control pad logic state")
            print(f"{'help <CMD>':>24}" + " : " + "show me or CMD's expected args")
        case "glitch_add":
            print("\nUsage: " + focus + " param=value par6=val6 par3=val3 ...")
            print("Descr: " + "prepare a glitch with specified params" + "\n")
            print(f"{'PARAM':>20}" + " : " + f"{'DEFAULT':^7}" + " : " + "DESCRIPTION")
            print(f"{'-----':>20}" + " : " + f"{'-------':^7}" + " : " + "-----------")
            for arg in DEFAULT_ARG_DICT:
                print(f"{arg:>20}" + " : " + f"{str(DEFAULT_ARG_DICT[arg][0]):^7}" + " : " + DEFAULT_ARG_DICT[arg][1])
            print("\nNote: trigger/driver _combo pads must be under the same bus as the primary pad:")
            print(" - B1: <0;1>,<14;27>, Teensy 4.1: <38;40>")
            print(" - B2: <6;13>,32, Teensy 4.1: <34;37>")
            print(" - B3: 28,<30;31>, Teensy 4.0: <34;39>, Teensy 4.1: <42;47>")
            print(" - B4: <2;5>,29,33, Teensy 4.1: <48;54>")
        case "logic":
            print("\nUsage: " + focus + " [SUBCMD] [ARG] [PAD] <pad2> ...")
            print("Descr: " + "control pad logic state" + "\n")
            print(f"{'SUBCMD':>8}" + " : " + f"{'ARG':^8}" + " : " + "DESCRIPTION")
            print(f"{'------':>8}" + " : " + f"{'---':^8}" + " : " + "-----------")
            for cmd in LOGIC_COMMANDS:
                print(f"{cmd:>8}" + " : " + f"{LOGIC_COMMANDS[cmd][2]:^8}" + " : " + LOGIC_COMMANDS[cmd][1])
        case _:
            if focus in RPC_COMMANDS:
                print("\nUsage: " + focus + " " + RPC_COMMANDS[focus][2])
                print("Descr: " + RPC_COMMANDS[focus][1] + "\n")
            else:
                print("command not found and/or malformed input")
    return ""


def handle_cmd(cmd, argv, uport=DEFAULT_PORT, max_wait=MAX_WAIT_RPC, bin_body=False):
    match cmd:
        case "manual":
            uart = serial.Serial(uport, baudrate=DEFAULT_BAUD, timeout=max_wait)
            return uart.write(DEFAULT_UART_TRIGGER_EXP_BYTE)
        case "glitch_add":
            arg_dict = {param: value[0] for param, value in DEFAULT_ARG_DICT.copy().items()}
            for arg in argv:
                key, val = arg.split('=')
                if val.startswith('0x'):
                    arg_dict[key] = int(val, 16)
                elif val.startswith('0b'):
                    arg_dict[key] = int(val, 2)
                else:
                    arg_dict[key] = int(val)
            if arg_dict["override"] == 1:
                return glitch_add_custom(arg_dict, max_wait=max_wait, uport=uport, bin_body=bin_body)
            else:
                return glitch_add_dfl(arg_dict, max_wait=max_wait, uport=uport, bin_body=bin_body)
        case "logic":
            if not argv[0] in LOGIC_COMMANDS or len(argv) < 2:
                return helper("logic")
            op_argv = [LOGIC_COMMANDS[argv[0]][0], 0, 0]
            if op_argv[0] == 3:
                op_argv.append(1 if argv[1] == "1" or argv[1].startswith("o") else 0)
            elif op_argv[0] == 5:
                op_argv.append(1 if argv[1] == "1" or argv[1].startswith("t") else 0)
            pads_start = 2 if (op_argv[0] == 3 or op_argv[0] == 5) else 1
            if len(argv) <= pads_start:
                return helper("logic")
            op_ret = 0xFFFFDEFA
            for pad in argv[pads_start:]:
                op_argv[1] = int(pad)
                # print(f"Executing pad_ctrl_logic with args: {op_argv}")
                op_ret = send_rpc_cmd("pad_ctrl_logic", op_argv, uart_port=uport, max_wait=max_wait, bin_body=bin_body)
            return op_ret
        case "help":
            if len(argv) > 0:
                return helper(argv[0])
            return helper("none")
        case _:
            if cmd in RPC_COMMANDS:
                rargv = []
                for arg in argv:
                    if arg.startswith('0x'):
                        rargv.append(int(arg, 16))
                    else:
                        rargv.append(int(arg))
                return send_rpc_cmd(cmd, rargv, uart_port=uport, max_wait=max_wait, bin_body=bin_body)
            else:
                print("command not found and/or malformed input")
    return ""

if __name__ == "__main__":
    uport = DEFAULT_PORT
    max_wait = MAX_WAIT_RPC
    bin_body = False
    if len(sys.argv) > 1:
        if sys.argv[1] == "-p" and len(sys.argv) > 2:
            uport = sys.argv[2]
            sys.argv = sys.argv[:1] + sys.argv[3:]
        if sys.argv[1] == "-t" and len(sys.argv) > 2:
            max_wait = int(sys.argv[2])
            sys.argv = sys.argv[:1] + sys.argv[3:]
        if sys.argv[1] == "--bin-body":
            bin_body = True
            sys.argv = sys.argv[:1] + sys.argv[2:]
        handle_cmd(sys.argv[1], sys.argv[2:], uport=uport, max_wait=max_wait, bin_body=bin_body)
    else:
        helper("none")
