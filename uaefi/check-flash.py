#!/usr/bin/env python3
"""
Verify the uAEFI's SD card is in the state the firmware requires to persist
long-term fuel trim (LTFT).

Context
=======
rusEFI stores LTFT as the file ``ltft.bin`` on the root of the SD-card
FAT filesystem (see ``firmware/controllers/storage_sd.cpp``). Writes only
happen when ``sdCardGetCurrentMode() == SD_MODE_ECU``. With the uAEFI's USB
cable plugged into a PC, the firmware defaults to PC/MSD mode (card exposed
as mass storage, ECU cannot write) - so to prove the write path works while
the board is on the bench, we have to force ECU mode and watch the firmware's
MLG logger grow a file on the card. LTFT writes go through the same FS lock
so a growing MLG proves the ltft.bin write path works too.

This script drives these firmware console commands over the TunerStudio
binary protocol on the USB CDC port:

    sdinfo        # prints enabled/status/mode, pinout, logger filename+size
    sdmode ecu    # force ECU/logging mode (writes LTFT & MLG)

Then calls sdinfo twice separated by a wait, parses the 'filename=re_*.mlg
size=N' line, and verifies that N increased. That proves the firmware is
actually writing to the card right now. (The older rusEFI builds expose a
'sd_test_write1mb' console command; this script does NOT rely on it because
the flashed uAEFI Lua build on this board does not have it.)

Finally it reads the local tune file and warns if LTFT is not actually
enabled (behind ``ltft_enabled`` + ``ltft_correctionEnabled``, both 0 in the
shipped tune - the card can be perfect and ltft.bin still never written).

The firmware prints via ``efiPrintf`` which queues to the text-log; the
TS_EXECUTE response only says "ok" / "fail". So after each command the script
polls the text queue (TS_GET_TEXT) for a short window and collects everything
printed, then parses the collected lines.
"""

import argparse
import json
import os
import re
import struct
import sys
import time
import zlib

import serial

TS_EXECUTE = ord('E')
TS_GET_TEXT = ord('G')
TS_RESPONSE_OK = 0

# Default tune location. Try several common spots so the script works whether
# you launch it from your shell or from a root terminal (~/efi expands to
# /root/efi under sudo and the file isn't there).
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEFAULT_TUNE_CANDIDATES = [
    os.path.abspath(os.path.join(_SCRIPT_DIR, "..", "tune", "cherokee-tune.json")),
    "/home/psheer/efi/jeep-cherokee-1996-XJ/tune/cherokee-tune.json",
    os.path.expanduser("~/efi/jeep-cherokee-1996-XJ/tune/cherokee-tune.json"),
]
DEFAULT_TUNE = next(
    (p for p in DEFAULT_TUNE_CANDIDATES if os.path.isfile(p)),
    DEFAULT_TUNE_CANDIDATES[0],
)

# Status strings printed by sdStatusName() in firmware/hw_layer/mmc_card.cpp.
SD_STATUS_OK = "MOUNTED"
SD_STATUS_BAD = {
    "INIT":               "SD driver never finished init - card not responding or SPI/SDIO not wired",
    "MOUNT_FAILED":       "SD driver initialised but FAT mount failed (bad partition / unformatted?)",
    "OPEN_FAILED":        "FAT filesystem open failed during logging",
    "SEEK_FAILED":        "FAT seek failed during logging",
    "NOT_INSERTED":       "no card detected",
    "CONNECTING":         "SD still initialising - give it another second",
    "MSD":                "card is in USB mass-storage mode (ECU cannot write)",
    "MMC_CONNECT_FAILED": "low-level MMC/SD connect handshake failed",
}

# Mode string printed by sdModeName(); ECU mode is the one that writes.
SD_MODE_OK = "ECU/logging"

# Check IDs (shown in the summary) and human labels.
CHECKS = [
    ("usb",        "USB CDC link to ECU"),
    ("sd_enabled", "SD interface enabled in firmware (isSdCardEnabled)"),
    ("sd_mount",   "SD card mounted (status=MOUNTED)"),
    ("sd_mode",    "SD in ECU mode (writes LTFT + MLG)"),
    ("sd_write",   "SD write proof (MLG logger file grows)"),
    ("tune_sd",    "Tune: isSdCardEnabled = 1"),
    ("tune_ltft",  "Tune: ltft_enabled = 1 (LTFT learning)"),
    ("tune_corr",  "Tune: ltft_correctionEnabled = 1 (LTFT applied to fuel)"),
    ("tune_clamp", "Tune: ltft_maxAdd/ltft_maxRemove > 0 (adjustment allowed)"),
    ("tune_tau",   "Tune: at least one ltft_timeConstant[1..4] > 0 (will learn)"),
]

RESULTS: dict[str, tuple[str, str]] = {}  # id -> ("PASS"|"FAIL"|"WARN"|"SKIP", detail)


# ------- TunerStudio binary framing (identical to bench-pulse.py) -----------


def ts_packet(command: bytes) -> bytes:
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
    length = struct.unpack(">H", read_exact(ser, 2))[0]
    body = read_exact(ser, length)
    crc = struct.unpack(">I", read_exact(ser, 4))[0]
    if (zlib.crc32(body) & 0xFFFFFFFF) != crc:
        raise ValueError("CRC mismatch in response")
    return body[0], body[1:]


def send_execute(ser: serial.Serial, command: str) -> None:
    ser.write(ts_packet(bytes([TS_EXECUTE]) + command.encode()))
    ser.flush()
    code, _ = read_response(ser)
    if code != TS_RESPONSE_OK:
        raise RuntimeError(f"execute '{command}' rejected (response {code})")


def drain_text(ser: serial.Serial) -> list[str]:
    ser.write(ts_packet(bytes([TS_GET_TEXT])))
    ser.flush()
    code, payload = read_response(ser)
    if code != TS_RESPONSE_OK:
        raise RuntimeError(f"get-text rejected (response {code})")
    text = payload.decode("utf-8", errors="replace")
    # efiPrintf uses backtick as line separator in the queued stream.
    return [tok for tok in text.split("`") if tok.strip()]


def run_command(ser: serial.Serial, command: str,
                wait_s: float, poll_s: float = 0.2) -> list[str]:
    """Send a console command, then poll the text queue for wait_s seconds
    and return everything the firmware printed."""
    # Flush any stale text first so our parse only sees this command's output.
    try:
        drain_text(ser)
    except Exception:
        pass

    send_execute(ser, command)
    out: list[str] = []
    deadline = time.monotonic() + wait_s
    while time.monotonic() < deadline:
        try:
            lines = drain_text(ser)
        except Exception as e:
            print(f"  (warning draining text: {e})", file=sys.stderr)
            lines = []
        out.extend(lines)
        time.sleep(poll_s)
    return out


# ------- parsers for the firmware's efiPrintf output -----------------------

# "SD enabled=yes status=MOUNTED target mode=ECU/logging auto"
#                                              ^^^^^^^^^^^   ^^^^^^^^^^^^^^^^
RE_SDINFO = re.compile(
    r"SD\s+enabled=(\S+)\s+status=(\S+)\s+target\s+mode=(\S+(?:/\S+)?)"
)

# "filename=re_xxxxxxxx.mlg size=1024" from sdStatistics() when the MLG logger
# is active. Used as live proof that the firmware is writing to the SD card.
RE_LOGFILE = re.compile(r"filename=(\S+)\s+size=(\d+)")


def parse_sdinfo(lines: list[str]) -> tuple[str, str, str] | None:
    """Return (enabled, status, target_mode) from an sdinfo text dump, or None."""
    for line in lines:
        m = RE_SDINFO.search(line)
        if m:
            return m.group(1), m.group(2), m.group(3)
    return None


# ------- individual checks --------------------------------------------------


def set_result(cid: str, verdict: str, detail: str = "") -> None:
    RESULTS[cid] = (verdict, detail)


def check_sd_state(lines: list[str]) -> None:
    info = parse_sdinfo(lines)
    if info is None:
        set_result("sd_enabled", "FAIL", "sdinfo output did not contain the expected line")
        set_result("sd_mount",   "SKIP", "no sdinfo line")
        set_result("sd_mode",    "SKIP", "no sdinfo line")
        return

    enabled, status, mode = info

    if enabled.lower() in ("yes", "true", "1"):
        set_result("sd_enabled", "PASS", f"enabled={enabled}")
    else:
        set_result("sd_enabled", "FAIL",
                   f"enabled={enabled} - set isSdCardEnabled=1 in the tune and reflash")

    if status == SD_STATUS_OK:
        set_result("sd_mount", "PASS", f"status={status}")
    else:
        hint = SD_STATUS_BAD.get(status, "see firmware mmc_card.cpp for this status")
        set_result("sd_mount", "FAIL", f"status={status} - {hint}")

    if mode == SD_MODE_OK:
        set_result("sd_mode", "PASS", f"target mode={mode}")
    else:
        set_result("sd_mode", "FAIL",
                   f"target mode={mode} - LTFT writes need {SD_MODE_OK}")


def parse_logfile(lines: list[str]) -> tuple[str, int] | None:
    """Return (filename, size) from an sdinfo text dump, or None if no
    MLG logger is active (sdStatistics() only emits the line when
    sdLoggerIsReady() is true)."""
    for line in lines:
        m = RE_LOGFILE.search(line)
        if m:
            try:
                return m.group(1), int(m.group(2))
            except ValueError:
                return None
    return None


def check_write_growth(before: tuple[str, int] | None,
                       after: tuple[str, int] | None,
                       wait_s: float) -> None:
    if before is None and after is None:
        set_result("sd_write", "FAIL",
                   "sdinfo never showed an MLG logger file. Logger did not start - "
                   "card may be in PC/MSD mode, or enable 'Always start in Logging mode' "
                   "(alwaysWriteSdCard=1) and reboot the ECU")
        return
    if before is None:
        # Logger wasn't ready at the first poll but is ready now - still proof it works.
        name, sz = after  # type: ignore[misc]
        set_result("sd_write", "PASS",
                   f"logger started during the test window; {name} is now {sz} bytes")
        return
    if after is None:
        name0, sz0 = before
        set_result("sd_write", "FAIL",
                   f"logger file {name0} ({sz0} B) was present but gone on second poll - "
                   "card unmounted mid-test (maybe switched to PC mode or FS error)")
        return

    name0, sz0 = before
    name1, sz1 = after

    if name0 != name1:
        # Log file rolled over - that itself proves writes are happening.
        set_result("sd_write", "PASS",
                   f"log file rolled: {name0} -> {name1} ({sz1} B) during {wait_s:g}s")
        return
    if sz1 > sz0:
        delta = sz1 - sz0
        rate = delta / wait_s
        set_result("sd_write", "PASS",
                   f"{name1} grew {sz0} -> {sz1} B (+{delta} B in {wait_s:g}s, {rate:.0f} B/s)")
        return
    set_result("sd_write", "FAIL",
               f"{name1} size stuck at {sz0} B across a {wait_s:g}s window - "
               "logger is open but not writing. Check sdCardLogFrequency != 0 and "
               "sdCardConditionalLogging gating (RPM/TPS/MAP thresholds).")


def check_tune(tune_path: str) -> None:
    if not os.path.isfile(tune_path):
        for cid in ("tune_sd", "tune_ltft", "tune_corr", "tune_clamp", "tune_tau"):
            set_result(cid, "SKIP", f"tune file not found: {tune_path}")
        return

    try:
        with open(tune_path, "r") as f:
            tune = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        for cid in ("tune_sd", "tune_ltft", "tune_corr", "tune_clamp", "tune_tau"):
            set_result(cid, "SKIP", f"could not read tune: {e}")
        return

    # Values live in tune["constants"][name] as a typed wrapper:
    #   {"Scalar": 15.0}             - numeric field
    #   {"String": "yes"}            - bit-enum field (label, not raw)
    #   {"Array": [800.0, ...]}      - array field
    # Walk this map directly; don't tree-walk the whole tune (other sections
    # contain the field NAME keyed to type-descriptor dicts whose own leaves
    # are raw numeric defaults - tree-walking picks those up and overwrites
    # the real value with the default, which is why everything was reading 0).
    constants = tune.get("constants", {})

    def unwrap(name):
        """Return (kind, value) for a tune constant, or (None, None)."""
        v = constants.get(name)
        if not isinstance(v, dict) or len(v) != 1:
            return None, None
        (kind, val), = v.items()
        return kind, val

    # Map string-enum labels to a numeric 0/1 for the pass/fail tests. rusEFI
    # bit fields use several equivalent label pairs.
    TRUE_LABELS = {"yes", "enabled", "enable", "true", "on", "1"}

    def as_bool(name):
        kind, val = unwrap(name)
        if kind == "String":
            return str(val).strip().lower() in TRUE_LABELS
        if kind == "Scalar":
            try:
                return float(val) != 0
            except (TypeError, ValueError):
                return None
        return None

    def as_scalar(name):
        kind, val = unwrap(name)
        if kind == "Scalar":
            try:
                return float(val)
            except (TypeError, ValueError):
                return None
        if kind == "String":
            try:
                return float(val)
            except (TypeError, ValueError):
                return None
        return None

    def as_array(name):
        kind, val = unwrap(name)
        if kind == "Array" and isinstance(val, list):
            return val
        return None

    def raw(name):
        """For display: the typed wrapper (or '<missing>')."""
        v = constants.get(name)
        return "<missing>" if v is None else str(v)

    if as_bool("isSdCardEnabled"):
        set_result("tune_sd", "PASS", f"isSdCardEnabled={raw('isSdCardEnabled')}")
    else:
        # uAEFI board_configuration.cpp defaults it to true at factory reset,
        # so the ECU may currently have SD on even though the tune on disk says
        # off. But a tune UPLOAD overrides board defaults - so if the user
        # flashes this tune as-is, the next boot turns SD off.
        set_result("tune_sd", "FAIL",
                   f"isSdCardEnabled={raw('isSdCardEnabled')} in the tune. The ECU currently "
                   "has SD on (board-config default) but uploading this tune will turn it off "
                   "at next boot. Set to 1 (\"enabled\") in the tune and re-upload.")

    if as_bool("ltft_enabled"):
        set_result("tune_ltft", "PASS", f"ltft_enabled={raw('ltft_enabled')}")
    else:
        set_result("tune_ltft", "WARN",
                   f"ltft_enabled={raw('ltft_enabled')} - LTFT will not learn so ltft.bin will never be written")

    if as_bool("ltft_correctionEnabled"):
        set_result("tune_corr", "PASS", f"ltft_correctionEnabled={raw('ltft_correctionEnabled')}")
    else:
        set_result("tune_corr", "WARN",
                   f"ltft_correctionEnabled={raw('ltft_correctionEnabled')} - learned trims won't affect fuel delivery")

    max_add = as_scalar("ltft_maxAdd") or 0
    max_rem = as_scalar("ltft_maxRemove") or 0
    if max_add > 0 or max_rem > 0:
        set_result("tune_clamp", "PASS",
                   f"maxAdd={max_add:g}% maxRemove={max_rem:g}%")
    else:
        set_result("tune_clamp", "WARN",
                   "both ltft_maxAdd and ltft_maxRemove are 0 - correction clamped to zero")

    taus = [as_scalar(f"ltft_timeConstant{i}") for i in (1, 2, 3, 4)]
    if any((t or 0) > 0 for t in taus):
        set_result("tune_tau", "PASS",
                   "tau=" + "/".join("-" if t is None else f"{t:g}" for t in taus) + " sec")
    else:
        set_result("tune_tau", "WARN",
                   "all ltft_timeConstant[1..4]=0 - learning rate is zero in every region")


# ------- summary printing ---------------------------------------------------

COLOR = {
    "PASS": "\033[32mPASS\033[0m",
    "FAIL": "\033[31mFAIL\033[0m",
    "WARN": "\033[33mWARN\033[0m",
    "SKIP": "\033[90mSKIP\033[0m",
}


def print_summary(use_color: bool) -> int:
    print()
    print("=" * 72)
    print("  Check                                                     Verdict")
    print("-" * 72)
    exit_code = 0
    for cid, label in CHECKS:
        verdict, detail = RESULTS.get(cid, ("SKIP", "not run"))
        shown = COLOR[verdict] if use_color else verdict
        print(f"  {label:<55s} {shown}")
        if detail:
            print(f"      {detail}")
        if verdict == "FAIL":
            exit_code = 1
    print("=" * 72)
    return exit_code


# ------- main ---------------------------------------------------------------


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--port", default="/dev/ttyACM0",
                   help="serial device (default: /dev/ttyACM0)")
    p.add_argument("--tune", default=DEFAULT_TUNE,
                   help=f"tune file to inspect (default: {DEFAULT_TUNE})")
    p.add_argument("--mount-wait", type=float, default=4.0,
                   help="seconds to wait after 'sdmode ecu' for the card to remount (default 4)")
    p.add_argument("--growth-window", type=float, default=10.0,
                   help="seconds between the two sdinfo polls used to prove the MLG "
                        "log file is growing (default 10)")
    p.add_argument("--no-force-ecu", action="store_true",
                   help="do not send 'sdmode ecu' (useful if you want to observe current auto state)")
    p.add_argument("--no-color", action="store_true", help="disable ANSI colour in the summary")
    args = p.parse_args()

    use_color = (not args.no_color) and sys.stdout.isatty()

    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass

    try:
        ser = serial.Serial(args.port, 115200, timeout=1.0)
    except serial.SerialException as e:
        print(f"error: cannot open {args.port}: {e}", file=sys.stderr)
        set_result("usb", "FAIL", f"open failed: {e}")
        for cid, _ in CHECKS:
            RESULTS.setdefault(cid, ("SKIP", "USB not open"))
        return print_summary(use_color) or 1

    print(f"connected to {args.port}")
    set_result("usb", "PASS", args.port)

    try:
        # Flush any boot-time backlog so later parses are clean.
        try:
            drain_text(ser)
        except Exception:
            pass

        # 1) Initial sdinfo so we know the auto-selected state.
        print("[1/4] sdinfo (initial)")
        initial = run_command(ser, "sdinfo", wait_s=1.0)
        for line in initial:
            print(f"      | {line}")

        if not args.no_force_ecu:
            # 2) Force ECU mode (the mode LTFT and MLG logging actually write in).
            # On a USB-connected bench this is the only mode that will persist LTFT.
            print(f"[2/5] sdmode ecu  (waiting {args.mount_wait:g}s for mount)")
            try:
                send_execute(ser, "sdmode ecu")
            except (TimeoutError, ValueError, RuntimeError) as e:
                print(f"      sdmode ecu rejected: {e}", file=sys.stderr)
            time.sleep(args.mount_wait)

            # 3) Re-read sdinfo so verdicts reflect post-mode-switch state.
            print("[3/5] sdinfo (after sdmode ecu)")
            after = run_command(ser, "sdinfo", wait_s=1.0)
            for line in after:
                print(f"      | {line}")
            check_sd_state(after)
            first_snap = parse_logfile(after)
        else:
            print("[2/5] (skipped sdmode ecu per --no-force-ecu)")
            check_sd_state(initial)
            first_snap = parse_logfile(initial)

        if first_snap is not None:
            name, sz = first_snap
            print(f"      logger file at t0: {name} = {sz} B")
        else:
            print("      logger file at t0: (not yet active)")

        # 4) Wait, then re-poll sdinfo and compare log-file size. Writes to the
        # MLG file go through the same FS lock as writes to ltft.bin, so a
        # growing MLG proves the LTFT write path works too. No reliance on
        # sd_test_write1mb (older/stripped firmware builds omit it).
        print(f"[4/5] waiting {args.growth_window:g}s for MLG logger to accrue bytes")
        time.sleep(args.growth_window)

        print("[5/5] sdinfo (second snapshot)")
        second = run_command(ser, "sdinfo", wait_s=1.0)
        for line in second:
            print(f"      | {line}")
        second_snap = parse_logfile(second)
        if second_snap is not None:
            name, sz = second_snap
            print(f"      logger file at t1: {name} = {sz} B")
        else:
            print("      logger file at t1: (not active)")

        check_write_growth(first_snap, second_snap, args.growth_window)

    finally:
        ser.close()

    # Tune checks (pure file inspection; no USB involvement).
    print(f"\nchecking tune: {args.tune}")
    check_tune(args.tune)

    return print_summary(use_color)


if __name__ == "__main__":
    raise SystemExit(main())
