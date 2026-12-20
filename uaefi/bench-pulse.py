#!/usr/bin/env python3
"""
Continuously pulse one rusEFI uAEFI injector, ignition coil, or Lua output
over USB.

The uAEFI's USB CDC port (ttyACM0) speaks the rusEFI TunerStudio binary
protocol, not a plain-text console. This script drives the firmware's bench
test by sending the console command::

    fuelbench2 <index> <on_ms> <off_ms> <count>   # injector
    sparkbench2 <index> <on_ms> <off_ms> <count>  # coil (ignition output)

as a TS "execute" packet (same framing as log-battery-adc.py). Each command
pulses the output ON for ``on_ms`` then OFF for ``off_ms``, ``count`` times.

To get *continuous* 2 s on / 2 s off pulsing with logging that tracks the pin,
this script sends one cycle (count = 1) at a time and prints ON / OFF at each
transition. The firmware clamps per-pulse on/off time to at most 10 s and runs
the bench on its own thread, so a single count-1 cycle always self-terminates
(the output can never be left stuck on after Ctrl-C).

For ``--type lua`` the script does NOT use ``luabench2``. The running Lua script
(cruise.lua) has already claimed the Lua output pins with ``startPwm``, and its
software-PWM timer re-asserts each pin's state every period, so ``luabench2``'s
plain GPIO toggle is overridden. Instead this script drives the pins through the
script's own PWM path using the interactive console command::

    lua setPwmDuty(<index-1>,1)   # ON  (100% duty -> held high)
    lua setPwmDuty(<index-1>,0)   # OFF (0%   duty -> held low)

which runs in the running script's Lua VM and shares its ``pwms[]``. This only
works for channels the script has already ``startPwm``'d (cruise.lua starts
channels 0-3). A channel the script re-asserts every tick (channel 3, EVAP
purge) is overwritten immediately, so test vacuum/vent/relay (channels 0-2)
this way. On/off timing is done host-side by sleeping between the two commands;
on Ctrl-C an OFF command is sent before exit so the pin is never left held high.
"""

import argparse
import datetime
import struct
import sys
import time
import zlib

import serial

TS_EXECUTE = ord('E')   # run a text console command on the ECU
TS_GET_TEXT = ord('G')  # drain the ECU's text log queue
TS_RESPONSE_OK = 0

# human-readable label + max index, keyed by --type
OUTPUTS = {
    "injector": ("injector", 6),
    "coil": ("coil", 6),
    "lua": ("lua output", 8),
}

# bench console command per non-lua type; lua is driven via the interactive
# ``lua`` command below instead of a bench command
BENCH_CMD = {
    "injector": "fuelbench2",
    "coil": "sparkbench2",
}


def ts_packet(command: bytes) -> bytes:
    """Frame a host->ECU packet: [len_hi len_lo][command...][crc32_be]."""
    crc = zlib.crc32(command) & 0xFFFFFFFF
    return struct.pack(">H", len(command)) + command + struct.pack(">I", crc)


def read_exact(ser: serial.Serial, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = ser.read(n - len(buf))
        if not chunk:
            raise TimeoutError(f"timed out after {len(buf)}/{n} bytes")
        buf += chunk
    return buf


def read_response(ser: serial.Serial) -> tuple[int, bytes]:
    """Read one ECU->host packet, return (response_code, payload)."""
    length = struct.unpack(">H", read_exact(ser, 2))[0]  # code + payload bytes
    body = read_exact(ser, length)
    crc = struct.unpack(">I", read_exact(ser, 4))[0]
    if (zlib.crc32(body) & 0xFFFFFFFF) != crc:
        raise ValueError("CRC mismatch in response")
    return body[0], body[1:]


def send_console_command(ser: serial.Serial, command: str) -> None:
    ser.write(ts_packet(bytes([TS_EXECUTE]) + command.encode()))
    ser.flush()
    code, _ = read_response(ser)
    if code != TS_RESPONSE_OK:
        raise RuntimeError(f"execute command rejected (response code {code})")


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--type", required=True, choices=sorted(OUTPUTS),
                   help="what to pulse: injector, coil, or lua")
    p.add_argument("--number", type=int, required=True, metavar="N",
                   help="output index (1-6 for injector/coil, 1-8 for lua)")
    p.add_argument("--port", default="/dev/ttyACM0",
                   help="serial device (default: /dev/ttyACM0)")
    p.add_argument("--on-time", type=float, default=2.0, metavar="SECONDS",
                   help="seconds the output stays on each pulse (default 2.0)")
    p.add_argument("--off-time", type=float, default=2.0, metavar="SECONDS",
                   help="seconds the output stays off between pulses (default 2.0)")
    args = p.parse_args()

    label, max_index = OUTPUTS[args.type]

    if not 1 <= args.number <= max_index:
        print(f"error: --number must be 1..{max_index} for --type {args.type}",
              file=sys.stderr)
        return 2
    if not 0.001 <= args.on_time <= 10.0 or not 0.001 <= args.off_time <= 10.0:
        print("error: --on-time/--off-time must be within 0.001..10.0 s",
              file=sys.stderr)
        return 2
    on_ms = int(round(args.on_time * 1000))
    off_ms = int(round(args.off_time * 1000))

    if args.type == "lua":
        channel = args.number - 1
        # No spaces: the console tokenizes on whitespace and the string action
        # takes only the first token, so "setPwmDuty(0, 1)" would truncate to
        # "setPwmDuty(0," and fail to parse.
        on_cmd = f"lua setPwmDuty({channel},1)"
        off_cmd = f"lua setPwmDuty({channel},0)"
    else:
        on_cmd = f"{BENCH_CMD[args.type]} {args.number} {on_ms} {off_ms} 1"
        off_cmd = None

    # Keep stdout line-buffered so a pipe/tee sees transitions as they happen.
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass

    try:
        ser = serial.Serial(args.port, 115200, timeout=1.0)
    except serial.SerialException as e:
        print(f"error: cannot open {args.port}: {e}", file=sys.stderr)
        return 1

    print(f"pulsing {label} #{args.number} on {args.port}: "
          f"{on_ms} ms on / {off_ms} ms off (Ctrl-C to stop)")

    # Clear any boot-time backlog so it can't interfere with the first command.
    try:
        ser.write(ts_packet(bytes([TS_GET_TEXT])))
        ser.flush()
        read_response(ser)
    except Exception:
        pass

    cycle = 0
    try:
        while True:
            try:
                send_console_command(ser, on_cmd)
            except (TimeoutError, ValueError, RuntimeError, serial.SerialException) as e:
                print(f"  comm error: {e}", file=sys.stderr)
                time.sleep(1.0)
                continue

            cycle += 1
            now = datetime.datetime.now().isoformat(timespec="milliseconds")
            print(f"{now}  {label} #{args.number}  ON   (cycle {cycle})")
            time.sleep(args.on_time)

            if off_cmd is not None:
                try:
                    send_console_command(ser, off_cmd)
                except (TimeoutError, ValueError, RuntimeError, serial.SerialException) as e:
                    print(f"  comm error (off): {e}", file=sys.stderr)

            now = datetime.datetime.now().isoformat(timespec="milliseconds")
            print(f"{now}  {label} #{args.number}  OFF  (cycle {cycle})")
            time.sleep(args.off_time)
    except KeyboardInterrupt:
        print("\nstopped")
        if off_cmd is not None:
            try:
                send_console_command(ser, off_cmd)
            except (TimeoutError, ValueError, RuntimeError, serial.SerialException):
                pass
    finally:
        ser.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
