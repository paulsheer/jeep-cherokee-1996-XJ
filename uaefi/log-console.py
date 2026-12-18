#!/usr/bin/env python3
"""
Continuously dump the rusEFI uAEFI text console log over USB.

The uAEFI's USB CDC port (ttyACM0) speaks the rusEFI TunerStudio binary
protocol, not a plain-text console. Everything the firmware prints (startup
banner, config/CRITICAL errors, warnings) is queued on the ECU and drained
with the TS "get text" packet. This script polls that queue and prints each
line.

Each message is framed with a backtick delimiter; the short token before a
message (usually "msg") is its log prefix/severity. Run this on first USB
plug-in to catch config errors that block the ECU but don't show in the gauges.
"""

import argparse
import datetime
import struct
import sys
import time
import zlib

import serial

TS_GET_TEXT = ord('G')   # drain the ECU's text log queue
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


def fetch_text(ser: serial.Serial) -> str:
    ser.write(ts_packet(bytes([TS_GET_TEXT])))
    ser.flush()
    code, payload = read_response(ser)
    if code != TS_RESPONSE_OK:
        raise RuntimeError(f"get-text rejected (response code {code})")
    return payload.decode("utf-8", errors="replace")


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port", default="/dev/ttyACM0",
                   help="serial device (default: /dev/ttyACM0)")
    p.add_argument("--interval", type=float, default=0.2,
                   help="seconds between text-queue polls (default 0.2)")
    p.add_argument("--output", default=None,
                   help="text file to append the log to (default: stdout only)")
    args = p.parse_args()

    # Keep stdout line-buffered so a pipe/tee sees lines as they arrive.
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass

    try:
        ser = serial.Serial(args.port, 115200, timeout=1.0)
    except serial.SerialException as e:
        print(f"error: cannot open {args.port}: {e}", file=sys.stderr)
        return 1

    out = None
    if args.output:
        out = open(args.output, "a")

    print(f"dumping console log from {args.port} (Ctrl-C to stop)")
    try:
        while True:
            try:
                text = fetch_text(ser)
            except (TimeoutError, ValueError, RuntimeError, serial.SerialException) as e:
                print(f"  comm error: {e}", file=sys.stderr)
                time.sleep(args.interval)
                continue

            if not text:
                time.sleep(args.interval)
                continue

            ts = datetime.datetime.now().isoformat(timespec="milliseconds")
            for token in text.split("`"):
                if not token:
                    continue
                line = f"{ts}  {token}"
                print(line)
                if out:
                    out.write(line + "\n")
                    out.flush()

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
