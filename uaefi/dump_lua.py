#!/usr/bin/env python3
"""
Dump the Lua script (the `luaScript` config page) off a rusEFI uAEFI board
and write it to a file, so you can verify what is actually flashed.

Protocol (mirrors LibreTune's rusEFI path, crates/libretune-core/src/protocol):

  msEnvelope_1.0 framing, big-endian envelope, CRC32 over the payload only.

    request frame : len(2 BE) || cmd           || crc32(cmd)   (4 BE)
    response frame: len(2 BE) || [status][data]|| crc32(payload) (4 BE)

  Config page 4 = luaScript: page identifier 0x0400, size 48000 bytes.
  Read command: 'R' + page_id(u16 LE) + offset(u16 LE) + count(u16 LE).

The firmware null-pads luaScript to 48000 bytes, so the script is the
non-null prefix; we stop at the first all-null chunk.

Usage:
  python3 dump_lua.py                     # dump to ./uaefi-lua-dump.lua
  python3 dump_lua.py --source cruise.lua # dump and diff against a local file
"""

import argparse
import hashlib
import struct
import sys
import time
import zlib

import serial

PAGE_ID = 0x0400          # pageIdentifier entry for page 4 (luaScript)
PAGE_SIZE = 48000         # pageSize for page 4
BLOCKING_FACTOR = 1024    # INI blockingFactor
READ_CMD = ord("R")       # pageReadCommand = "R%2i%2o%2c"
STATUS_OK = 0x00
SIGNATURE_CMD = ord("S")  # rusEFI signature query


def crc32(data: bytes) -> int:
    # zlib.crc32 == IEEE 802.3 CRC (same as LibreTune's crc32fast).
    return zlib.crc32(data) & 0xFFFFFFFF


def envelope(payload: bytes) -> bytes:
    return struct.pack(">H", len(payload)) + payload + struct.pack(">I", crc32(payload))


def build_read_command(offset: int, count: int) -> bytes:
    return (
        bytes([READ_CMD])
        + struct.pack("<H", PAGE_ID)
        + struct.pack("<H", offset)
        + struct.pack("<H", count)
    )


def read_exact(port: serial.Serial, n: int, timeout: float = 3.0) -> bytes:
    port.timeout = timeout
    data = port.read(n)
    if len(data) != n:
        raise TimeoutError(f"short read: got {len(data)} of {n} bytes")
    return data


def read_packet(port: serial.Serial) -> bytes:
    """Read one envelope frame and return its payload (status + data)."""
    header = read_exact(port, 2)
    (length,) = struct.unpack(">H", header)
    body = read_exact(port, length + 4)
    payload = body[:length]
    crc_recv = struct.unpack(">I", body[length:])[0]
    crc_calc = crc32(payload)
    if crc_recv != crc_calc:
        raise ValueError(f"CRC mismatch: got {crc_recv:08x}, want {crc_calc:08x}")
    return payload


def read_chunk(port: serial.Serial, offset: int, count: int) -> bytes:
    port.write(envelope(build_read_command(offset, count)))
    port.flush()
    payload = read_packet(port)
    if not payload:
        raise ValueError("empty response payload")
    status = payload[0]
    if status != STATUS_OK:
        raise ValueError(f"ECU returned status 0x{status:02x} for offset {offset}")
    return payload[1:]


def query_signature(port: serial.Serial) -> str:
    port.write(envelope(bytes([SIGNATURE_CMD])))
    port.flush()
    payload = read_packet(port)
    if payload and payload[0] == STATUS_OK:
        return payload[1:].decode("ascii", errors="replace").strip("\x00").strip()
    return payload.decode("ascii", errors="replace").strip("\x00").strip()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", default="/dev/ttyACM0")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--out", default="uaefi-lua-dump.lua")
    ap.add_argument("--source", default=None,
                    help="local .lua file to diff the dump against")
    ap.add_argument("--no-signature", action="store_true",
                    help="skip the board signature query")
    args = ap.parse_args()

    port = serial.Serial()
    port.port = args.port
    port.baudrate = args.baud
    port.bytesize = serial.EIGHTBITS
    port.parity = serial.PARITY_NONE
    port.stopbits = serial.STOPBITS_ONE
    port.timeout = 0.1
    port.write_timeout = 1.0
    port.rtscts = False
    port.dsrdtr = False
    try:
        port.open()
    except serial.SerialException as e:
        print(f"ERROR: cannot open {args.port}: {e}", file=sys.stderr)
        print("Is the uAEFI powered and is LibreTune closed (port not in use)?",
              file=sys.stderr)
        return 2

    # Keep DTR/RTS asserted (matches LibreTune; avoids a bootloader reset on
    # Arduino-style boards and keeps the link stable on CDC ACM).
    try:
        port.dtr = True
        port.rts = True
    except Exception:
        pass

    # Let the board settle after port open, then drop any stale bytes.
    time.sleep(1.0)
    port.reset_input_buffer()
    port.reset_output_buffer()

    try:
        if not args.no_signature:
            try:
                sig = query_signature(port)
                print(f"Board signature: {sig}")
            except Exception as e:
                print(f"WARNING: signature query failed ({e}); continuing anyway",
                      file=sys.stderr)
                port.reset_input_buffer()

        chunks = []
        offset = 0
        while offset < PAGE_SIZE:
            count = min(BLOCKING_FACTOR, PAGE_SIZE - offset)
            chunk = read_chunk(port, offset, count)
            chunks.append(chunk)
            print(f"  read {offset:>6}..{offset + len(chunk):<6} "
                  f"({len(chunk)} bytes)", end="\r")
            offset += count
            if not any(chunk):
                # First all-null chunk: the rest is padding.
                break

        raw = b"".join(chunks)
        print()  # end the progress line

        # luaScript is null-padded; the script is the non-null prefix.
        script = raw.rstrip(b"\x00")

        if not script:
            print("RESULT: luaScript is EMPTY (no script on the board).")
            return 1

        with open(args.out, "wb") as f:
            f.write(script)
        print(f"Wrote {len(script)} bytes of Lua to {args.out}")

        digest = hashlib.sha256(script).hexdigest()
        print(f"sha256: {digest}")

        if args.source:
            try:
                with open(args.source, "rb") as f:
                    src = f.read().rstrip(b"\n")
                if script == src:
                    print(f"MATCH: dump identical to {args.source}")
                    return 0
                if script.rstrip(b"\n") == src.rstrip(b"\n"):
                    print(f"MATCH (ignoring trailing newline): {args.source}")
                    return 0
                print(f"MISMATCH: dump differs from {args.source}")
                print(f"  dump   = {len(script)} bytes")
                print(f"  source = {len(src)} bytes")
                for i, (a, b) in enumerate(zip(script, src)):
                    if a != b:
                        print(f"  first diff at byte {i}: "
                              f"dump=0x{a:02x} source=0x{b:02x}")
                        break
                return 1
            except OSError as e:
                print(f"WARNING: cannot read --source: {e}", file=sys.stderr)
        return 0

    finally:
        port.close()


if __name__ == "__main__":
    sys.exit(main())
