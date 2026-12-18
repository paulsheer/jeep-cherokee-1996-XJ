#!/usr/bin/env python3
"""
Log the rusEFI uAEFI battery-voltage ADC reading continuously over USB.

The uAEFI's USB CDC port (ttyACM0) speaks the rusEFI TunerStudio binary
protocol, not a plain-text console. This script sends the console command
``adc <channel>`` as a TS "execute" packet, then fetches the resulting text
log line with the TS "get text" packet, and parses the voltage out of it.

The ``adc`` console command reports the *scaled* input voltage:
    input_V = raw_pin_V * analogInputDividerCoefficient
For a hellen/uAEFI board that divider coefficient is 2.0, and the battery
divider (A7 -> PA5) is (33k + 6.8k) / 6.8k = 5.853. This script also derives
the raw 12-bit ADC count and the real battery voltage from those constants,
which you can override on the command line if your tune differs.
"""

import argparse
import csv
import datetime
import re
import struct
import sys
import time
import zlib

import serial

TS_EXECUTE = ord('E')   # run a text console command on the ECU
TS_GET_TEXT = ord('G')  # drain the ECU's text log queue
TS_RESPONSE_OK = 0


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


def fetch_text(ser: serial.Serial) -> str:
    ser.write(ts_packet(bytes([TS_GET_TEXT])))
    ser.flush()
    code, payload = read_response(ser)
    if code != TS_RESPONSE_OK:
        raise RuntimeError(f"get-text rejected (response code {code})")
    return payload.decode("utf-8", errors="replace")


_ADC_RE = re.compile(r"adc\s+(\d+)\s+input\s+([0-9.]+)V(?:\s+(valid|INVALID))?")


def parse_adc_line(text: str, channel: int) -> tuple[float, bool | None] | None:
    """Return the last ``adc <channel> input X.XXXV`` reading in the text.

    The log payload is delimited with ``msg` `` markers rather than newlines,
    and older firmware omits the trailing valid/INVALID word, so scan the whole
    payload and take the last match for the requested channel.
    """
    result = None
    for m in _ADC_RE.finditer(text):
        if int(m.group(1)) == channel:
            flag = m.group(3)
            valid = None if flag is None else (flag == "valid")
            result = (float(m.group(2)), valid)
    return result


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", default="/dev/ttyACM0",
                   help="serial device (default: /dev/ttyACM0)")
    p.add_argument("--channel", type=int, default=6,
                   help="ADC enum value to query; 6 == EFI_ADC_5 == PA5 == battery input")
    p.add_argument("--interval", type=float, default=0.5,
                   help="seconds between samples (default 0.5)")
    p.add_argument("--output", default=None,
                   help="CSV file to append to (default: stdout only)")
    p.add_argument("--analog-divider", type=float, default=2.0,
                   help="analogInputDividerCoefficient (hellen default 2.0)")
    p.add_argument("--vbatt-divider", type=float, default=5.853,
                   help="vbattDividerCoeff (hellen default 5.853)")
    p.add_argument("--adc-vcc", type=float, default=3.3,
                   help="ADC reference voltage (default 3.3)")
    args = p.parse_args()

    # Keep stdout line-buffered so a pipe/tee sees samples as they arrive.
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass

    try:
        ser = serial.Serial(args.port, 115200, timeout=1.0)
    except serial.SerialException as e:
        print(f"error: cannot open {args.port}: {e}", file=sys.stderr)
        return 1

    csv_file = None
    writer = None
    if args.output:
        csv_file = open(args.output, "a", newline="")
        writer = csv.writer(csv_file)
        if csv_file.tell() == 0:
            writer.writerow(["timestamp", "unix", "input_v", "raw_12bit",
                             "battery_v", "valid"])

    header = (f"logging ADC enum {args.channel} (EFI_ADC_{args.channel - 1}) "
              f"from {args.port}")
    print(header)

    # Clear any boot-time backlog in the ECU text log (e.g. repeated config
    # errors) so the first logged sample isn't swamped by it.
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

            result = parse_adc_line(text, args.channel)
            now = datetime.datetime.now()
            ts = now.isoformat(timespec="milliseconds")
            if result is None:
                print(f"{ts}  (no adc line; got {len(text)} chars)")
                continue

            input_v, valid = result
            raw_pin_v = input_v / args.analog_divider
            raw_12bit = round(raw_pin_v / args.adc_vcc * 4095)
            battery_v = raw_pin_v * args.vbatt_divider
            flag = "valid" if valid else ("INVALID" if valid is False else "?")

            print(f"{ts}  input={input_v:.3f}V  raw={raw_12bit}  "
                  f"battery={battery_v:.2f}V  {flag}")
            if writer:
                valid_col = "1" if valid else ("0" if valid is False else "")
                writer.writerow([ts, now.timestamp(), f"{input_v:.3f}",
                                 raw_12bit, f"{battery_v:.3f}", valid_col])
                csv_file.flush()

            time.sleep(args.interval)
    except KeyboardInterrupt:
        print("\nstopped")
    finally:
        ser.close()
        if csv_file:
            csv_file.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
