#!/usr/bin/env python3
"""
Step the Idle Air Control (IAC) motor open or closed for diagnostics.

The IAC motor is a stepper on the throttle body controlled by the ECU via console
commands. This script opens or closes the IAC for a configurable duration to verify
motor operation and mechanical response.
"""

import argparse
import struct
import sys
import time
import zlib

import serial

TS_EXECUTE = ord('E')   # run a text console command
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
    length = struct.unpack(">H", read_exact(ser, 2))[0]
    body = read_exact(ser, length)
    crc = struct.unpack(">I", read_exact(ser, 4))[0]
    if (zlib.crc32(body) & 0xFFFFFFFF) != crc:
        raise ValueError("CRC mismatch in response")
    return body[0], body[1:]

def send_console_command(ser: serial.Serial, command: str) -> None:
    """Send a console command and check response."""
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

def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--port", default="/dev/ttyACM0",
                   help="serial device (default: /dev/ttyACM0)")
    p.add_argument("--direction", choices=["open", "close"], default="open",
                   help="direction to step IAC (default: open)")
    p.add_argument("--duration", type=float, default=1.5,
                   help="seconds to hold IAC in stepped position (default: 1.5)")
    p.add_argument("--debug", action="store_true",
                   help="print raw response text for debugging")
    args = p.parse_args()

    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass

    try:
        ser = serial.Serial(args.port, 115200, timeout=1.0)
    except serial.SerialException as e:
        print(f"error: cannot open {args.port}: {e}", file=sys.stderr)
        return 1

    # Clear any boot-time backlog in the ECU text log
    try:
        ser.write(ts_packet(bytes([TS_GET_TEXT])))
        ser.flush()
        read_response(ser)
    except Exception:
        pass

    try:
        cmd = f"iac {args.direction}"
        print(f"stepping IAC {args.direction} for {args.duration}s on {args.port}...")

        try:
            send_console_command(ser, cmd)
            text = fetch_text(ser)
            if args.debug and text.strip():
                print(f"  [response: {repr(text[:200])}]", file=sys.stderr)
            print(f"  IAC {args.direction} command sent")
        except (TimeoutError, ValueError, RuntimeError, serial.SerialException) as e:
            print(f"  error: {e}", file=sys.stderr)
            ser.close()
            return 1

        time.sleep(args.duration)

        try:
            send_console_command(ser, "iac reset")
            text = fetch_text(ser)
            if args.debug and text.strip():
                print(f"  [response: {repr(text[:200])}]", file=sys.stderr)
            print(f"  IAC reset to normal position")
        except (TimeoutError, ValueError, RuntimeError, serial.SerialException) as e:
            print(f"  error resetting IAC: {e}", file=sys.stderr)
            ser.close()
            return 1

        print("done")
        return 0

    except KeyboardInterrupt:
        print("\ninterrupted")
        try:
            send_console_command(ser, "iac reset")
            fetch_text(ser)
        except Exception:
            pass
        return 1
    finally:
        ser.close()

if __name__ == "__main__":
    raise SystemExit(main())
