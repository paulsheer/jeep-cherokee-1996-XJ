#!/usr/bin/env python3
"""
Continuously monitor the Throttle Position Sensor (TPS) on the rusEFI uAEFI board.

The uAEFI wires the TPS signal (Jeep C100-A11 → D15 on the board) through an ADC
input. The ECU calibrates it at startup (tpsMin=0.5V ↔ 0%, tpsMax=4.5V ↔ 100%)
and exposes it as an output channel named 'tps1' via TunerStudio.

This script polls the output channels continuously over the USB CDC serial link
(same as log-console.py) and displays the TPS percentage with a timestamp.
Useful for verifying throttle cable adjustment, idle behavior, and WOT calibration.
"""

import argparse
import datetime
import re
import struct
import sys
import time
import zlib

import serial

TS_EXECUTE = ord('E')   # run a text console command
TS_GET_TEXT = ord('G')  # drain the ECU's text log queue
TS_RESPONSE_OK = 0

# The TPS is read via the 'adc' console command. For uAEFI board rev F,
# pin D13 maps to ADC channel 5 (not 4; ADC_4 is an internal reference).
TPS_ADC_CHANNEL = 5  # D13 → EFI_ADC_5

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
    length = struct.unpack(">H", read_exact(ser, 2))[0]
    body = read_exact(ser, length)
    crc = struct.unpack(">I", read_exact(ser, 4))[0]
    if (zlib.crc32(body) & 0xFFFFFFFF) != crc:
        raise ValueError("CRC mismatch in response")
    return body[0], body[1:]

def send_console_command(ser: serial.Serial, command: str) -> None:
    """Send a console command."""
    ser.write(ts_packet(bytes([TS_EXECUTE]) + command.encode()))
    ser.flush()
    code, _ = read_response(ser)
    if code != TS_RESPONSE_OK:
        raise RuntimeError(f"execute '{command}' rejected (response code {code})")


def fetch_text(ser: serial.Serial) -> str:
    """Drain the text queue and return the response."""
    ser.write(ts_packet(bytes([TS_GET_TEXT])))
    ser.flush()
    code, payload = read_response(ser)
    if code != TS_RESPONSE_OK:
        raise RuntimeError(f"get-text rejected (response code {code})")
    return payload.decode("utf-8", errors="replace")

_ADC_RE = re.compile(r"adc\s+(\d+)\s+input\s+([0-9.]+)V")


def parse_adc_voltage(text: str, channel: int, debug: bool = False) -> float | None:
    """Extract the ADC input voltage from firmware output.

    Looks for "adc <channel> input X.XXXV" in the response.
    """
    if debug and text.strip():
        print(f"  [debug response: {repr(text[:200])}]", file=sys.stderr)

    for m in _ADC_RE.finditer(text):
        if int(m.group(1)) == channel:
            try:
                return float(m.group(2))
            except ValueError:
                pass
    return None


def voltage_to_tps_percent(voltage: float, tps_min: float = 0.5,
                           tps_max: float = 4.5) -> float:
    """Convert TPS ADC voltage to percentage (0-100%).

    The uAEFI tune configures tpsMin and tpsMax; by default 0.5V ↔ 0% and 4.5V ↔ 100%.
    """
    if voltage <= tps_min:
        return 0.0
    if voltage >= tps_max:
        return 100.0
    return 100.0 * (voltage - tps_min) / (tps_max - tps_min)

def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--port", default="/dev/ttyACM0",
                   help="serial device (default: /dev/ttyACM0)")
    p.add_argument("--channel", type=int, default=TPS_ADC_CHANNEL,
                   help=f"ADC channel for TPS (default: {TPS_ADC_CHANNEL})")
    p.add_argument("--interval", type=float, default=0.5,
                   help="seconds between TPS polls (default 0.5)")
    p.add_argument("--tps-min", type=float, default=0.5,
                   help="ADC voltage at 0%% throttle (default 0.5)")
    p.add_argument("--tps-max", type=float, default=4.5,
                   help="ADC voltage at 100%% throttle (default 4.5)")
    p.add_argument("--output", default=None,
                   help="CSV file to append TPS samples to (optional)")
    p.add_argument("--debug", action="store_true",
                   help="print raw response text for debugging")
    p.add_argument("--raw", action="store_true",
                   help="display raw ADC values instead of TPS percentage")
    args = p.parse_args()

    try:
        sys.stdout.reconfigure(write_through=True)
    except (AttributeError, ValueError):
        pass

    try:
        ser = serial.Serial(args.port, 115200, timeout=1.0)
    except serial.SerialException as e:
        print(f"error: cannot open {args.port}: {e}", file=sys.stderr)
        return 1

    out = None
    if args.output:
        try:
            out = open(args.output, "a")
            # Write CSV header if file is empty
            if out.tell() == 0:
                header = "timestamp,voltage\n" if args.raw else "timestamp,voltage,tps_percent\n"
                out.write(header)
                out.flush()
        except OSError as e:
            print(f"error: cannot open output file {args.output}: {e}", file=sys.stderr)
            ser.close()
            return 1

    mode = "raw ADC voltage" if args.raw else "TPS percentage"
    print(f"monitoring TPS on {args.port} channel {args.channel} ({mode}) "
          f"every {args.interval}s (Ctrl-C to stop)")

    # Clear any boot-time backlog in the ECU text log
    try:
        ser.write(ts_packet(bytes([TS_GET_TEXT])))
        ser.flush()
        read_response(ser)
    except Exception:
        pass

    try:
        while True:
            try:
                send_console_command(ser, f"adc {args.channel}")
                text = fetch_text(ser)
            except (TimeoutError, ValueError, RuntimeError, serial.SerialException) as e:
                print(f"  comm error: {e}", file=sys.stderr)
                time.sleep(args.interval)
                continue

            voltage = parse_adc_voltage(text, args.channel, debug=args.debug)

            ts = datetime.datetime.now().isoformat(timespec="milliseconds")
            if voltage is not None:
                if args.raw:
                    line = f"{ts}  {voltage:5.2f}V"
                    print(line)
                    if out:
                        out.write(f"{ts},{voltage:.2f}\n")
                        out.flush()
                else:
                    tps_percent = voltage_to_tps_percent(voltage, args.tps_min, args.tps_max)
                    line = f"{ts}  {voltage:5.2f}V  TPS = {tps_percent:6.1f} %"
                    print(line)
                    if out:
                        out.write(f"{ts},{voltage:.2f},{tps_percent:.1f}\n")
                        out.flush()
            else:
                print(f"{ts}  (ADC value not found in response; got {len(text)} chars)")

            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        ser.close()
        if out:
            out.close()

    return 0

if __name__ == "__main__":
    raise SystemExit(main())
