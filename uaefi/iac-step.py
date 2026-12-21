#!/usr/bin/env python3
"""
Control and monitor the IAC stepper on the rusEFI uAEFI board.

Normal mode  uses the firmware's own stepper via 'set cranking_iac PERCENT' and
reads idleStepperTargetPosition (OCH offset 141) to confirm the target changed.

--simulate   bypasses the firmware's idle controller and drives the two TLE9201
H-bridge control pins directly with bench_setpin / bench_clearpin, replicating
the exact phase table the firmware uses.

H-bridge wiring (mega-uaefi.cpp setupTLE9201IncludingStepper):
  Motor A  stepperDcIo[0]:  SEN = PC9  (PWM5)    DIR = PB15 (SPI2_MOSI)
  Motor B  stepperDcIo[1]:  SEN = PC7  (PWM3)    DIR = PC8  (PWM4)

Full-step phase table with stepperDcInvertedPins = yes applied
(TwoPinDcMotor: set(+1) → DIR = 0,  set(-1) → DIR = 1):

  phase  DIR_A  DIR_B   coil state
    0      0      1     A fwd, B rev
    1      0      0     A fwd, B fwd
    2      1      0     A rev, B fwd
    3      1      1     A rev, B rev  ← firmware rest (sleep) state

Forward (open)  = increment phase: 3 → 0 → 1 → 2 → 3 → …
Backward (close)= decrement phase: 3 → 2 → 1 → 0 → 3 → …

Usage examples
--------------
  python3 iac-step.py --simulate --direction backward --steps 50
  python3 iac-step.py --simulate --direction forward  --steps 50
  python3 iac-step.py --simulate --direction both     --steps 20 --step-ms 80
  python3 iac-step.py --direction backward            # firmware mode (needs cranking_iac working)
"""

import argparse
import struct
import sys
import time
import zlib

import serial

TS_EXECUTE        = ord('E')
TS_GET_TEXT       = ord('G')
TS_OUTPUT_COMMAND = ord('O')
TS_RESPONSE_OK    = 0

# H-bridge control pins (parseBrainPin format: P<port><pin>)
SEN_A = "PC9"    # Motor A SEN (enable)
DIR_A = "PB15"   # Motor A DIR
SEN_B = "PC7"    # Motor B SEN (enable)
DIR_B = "PC8"    # Motor B DIR

# Phase table with stepperDcInvertedPins=no (correct for XJ/uAEFI).
# Derived from phaseA=[+1,+1,-1,-1], phaseB=[-1,+1,+1,-1] without inversion:
#   set(+1) → DIR = 1,  set(-1) → DIR = 0
# Phase 3 is the firmware sleep/rest state (DIR_A=0, DIR_B=0).
PHASES = [
    (1, 0),   # 0
    (1, 1),   # 1
    (0, 1),   # 2
    (0, 0),   # 3  ← firmware rest (no inversion)
]
REST_PHASE = 3

# OCH: idleStepperTargetPosition = scalar, U08, offset 141
OCH_STEPPER_OFFSET = 141
TOTAL_STEPS  = 200   # idleStepperTotalSteps
MS_PER_STEP  = 3     # idleStepperReactionTime


def ts_packet(payload: bytes) -> bytes:
    crc = zlib.crc32(payload) & 0xFFFFFFFF
    return struct.pack(">H", len(payload)) + payload + struct.pack(">I", crc)


def read_exact(ser: serial.Serial, n: int) -> bytes:
    buf = b""
    while len(buf) < n:
        chunk = ser.read(n - len(buf))
        if not chunk:
            raise TimeoutError(f"serial timeout after {len(buf)}/{n} bytes")
        buf += chunk
    return buf


def read_response(ser: serial.Serial) -> tuple[int, bytes]:
    length = struct.unpack(">H", read_exact(ser, 2))[0]
    body   = read_exact(ser, length)
    crc    = struct.unpack(">I", read_exact(ser, 4))[0]
    if (zlib.crc32(body) & 0xFFFFFFFF) != crc:
        raise ValueError("CRC mismatch")
    return body[0], body[1:]


def console_cmd(ser: serial.Serial, cmd: str) -> str:
    ser.write(ts_packet(bytes([TS_EXECUTE]) + cmd.encode()))
    ser.flush()
    code, _ = read_response(ser)
    if code != TS_RESPONSE_OK:
        raise RuntimeError(f"execute '{cmd}' rejected (code {code})")
    ser.write(ts_packet(bytes([TS_GET_TEXT])))
    ser.flush()
    code2, payload = read_response(ser)
    if code2 != TS_RESPONSE_OK:
        raise RuntimeError(f"get-text rejected (code {code2})")
    return payload.decode("utf-8", errors="replace").strip()


def read_stepper_target(ser: serial.Serial) -> int | None:
    try:
        ser.write(ts_packet(bytes([TS_OUTPUT_COMMAND])))
        ser.flush()
        code, payload = read_response(ser)
        if code == TS_RESPONSE_OK and len(payload) > OCH_STEPPER_OFFSET:
            return payload[OCH_STEPPER_OFFSET]
    except Exception:
        pass
    return None


# ------------------------------------------------------------------ simulate --

def bench_pin(ser: serial.Serial, pin: str, high: bool) -> None:
    cmd = "bench_setpin" if high else "bench_clearpin"
    console_cmd(ser, f"{cmd} {pin}")


def simulate_run(ser: serial.Serial, n_steps: int, forward: bool,
                 step_ms: float, verbose: bool,
                 swap_a: bool = False, swap_b: bool = False) -> None:
    """
    Drive the stepper directly by cycling the H-bridge DIR pins through the
    correct phase sequence.  SEN pins are held HIGH throughout to keep both
    TLE9201 bridges enabled.

    One call to simulate_run steps the motor n_steps electrical phases in the
    chosen direction.  Four consecutive phases complete one full electrical
    cycle; the firmware also uses one phase = one step, so n_steps here matches
    the firmware's step count.

    The firmware's stepper thread resets the DIR pins to the rest state (phase 3)
    every 3 ms.  Each bench_setpin round-trip takes ~5 ms, so the motor sees
    the commanded phase for ~3 ms before the firmware overrides it — which is
    exactly the firmware's idleStepperReactionTime.  The motor reliably steps at
    roughly one phase per (step_ms + 10) ms.
    """
    step_s = step_ms / 1000.0
    inc    = +1 if forward else -1
    label  = "forward (open)" if forward else "backward (close)"

    # Enable both H-bridges permanently for the duration of the test.
    print("  enabling H-bridges (SEN high)…")
    bench_pin(ser, SEN_A, True)
    bench_pin(ser, SEN_B, True)

    def phase_pins(p):
        a, b = PHASES[p % 4]
        return (a ^ swap_a, b ^ swap_b)

    if swap_a or swap_b:
        swapped = " ".join(filter(None, ["DIR_A" if swap_a else "", "DIR_B" if swap_b else ""]))
        print(f"  polarity swapped: {swapped}")

    # Synchronise to the firmware rest phase (DIR_A=1, DIR_B=1).
    phase = REST_PHASE
    da, db = phase_pins(phase)
    bench_pin(ser, DIR_A, bool(da))
    bench_pin(ser, DIR_B, bool(db))
    time.sleep(step_s)

    print(f"  stepping {label}: {n_steps} steps at {step_ms:.0f} ms/step")
    for i in range(n_steps):
        old_a, old_b = phase_pins(phase)
        phase = (phase + inc) % 4
        new_a, new_b = phase_pins(phase)

        if new_a != old_a:
            bench_pin(ser, DIR_A, bool(new_a))
            if verbose:
                print(f"    step {i+1}: phase {phase}  DIR_A={new_a} DIR_B={new_b}")
        if new_b != old_b:
            bench_pin(ser, DIR_B, bool(new_b))
        time.sleep(step_s)

        if (i + 1) % 4 == 0 and not verbose:
            print(f"    {i + 1} steps")

    # Disable both H-bridges (SEN low → TLE9201 freewheels).
    bench_pin(ser, SEN_A, False)
    bench_pin(ser, SEN_B, False)
    print("  H-bridges disabled — power-cycle ECU to restore firmware stepper")


# ---------------------------------------------------------------- normal mode --

def firmware_move(ser: serial.Serial, pct: float, label: str) -> None:
    before = read_stepper_target(ser)
    reply  = console_cmd(ser, f"set cranking_iac {pct:.0f}")
    if reply:
        print(f"  ECU: {reply}")
    time.sleep(0.05)
    after = read_stepper_target(ser)
    expected = int(round(pct / 100.0 * TOTAL_STEPS))
    print(f"  target: {before} → {after} steps  (expected ~{expected})")
    if before is not None and after is not None and before == after:
        print(f"  ⚠  target unchanged — motor may already be at {after} steps, "
              "or use --simulate to drive pins directly")
    travel = abs(after - before) if (before is not None and after is not None) else TOTAL_STEPS
    wait_s = max(0.5, travel * MS_PER_STEP / 1000.0 + 0.3)
    print(f"  waiting {wait_s:.1f} s…")
    time.sleep(wait_s)
    print(f"  {label} done")


# ----------------------------------------------------------------------- main --

def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--port",      default="/dev/ttyACM0")
    p.add_argument("--direction", choices=["forward", "backward", "both"],
                   default="both",
                   help="forward=open, backward=close, both=close-then-open")
    p.add_argument("--steps",     type=int,   default=20,
                   help="electrical steps per direction in --simulate (default 20)")
    p.add_argument("--steps-ms",  type=float, default=50.0,
                   help="ms to hold each phase in --simulate (default 50)")
    p.add_argument("--swap-a",    action="store_true",
                   help="invert DIR polarity of motor A coil pair")
    p.add_argument("--swap-b",    action="store_true",
                   help="invert DIR polarity of motor B coil pair")
    p.add_argument("--pct",       type=float, default=100.0,
                   help="target open %% for forward in normal mode (default 100)")
    p.add_argument("--simulate",  action="store_true",
                   help="drive H-bridge pins directly — bypasses firmware idle "
                        "controller; works even when cranking_iac has no effect")
    p.add_argument("--verbose",   action="store_true")
    args = p.parse_args()

    try:
        sys.stdout.reconfigure(write_through=True)
    except (AttributeError, ValueError):
        pass

    try:
        ser = serial.Serial(args.port, 115200, timeout=2.0)
    except serial.SerialException as e:
        print(f"error: cannot open {args.port}: {e}", file=sys.stderr)
        return 1

    try:
        ser.write(ts_packet(bytes([TS_GET_TEXT])))
        ser.flush()
        read_response(ser)
    except Exception:
        pass

    try:
        if args.simulate:
            print(f"simulate mode — direct H-bridge control")
            if args.direction in ("backward", "both"):
                print("→ backward (close):")
                simulate_run(ser, args.steps, False, args.steps_ms, args.verbose,
                             args.swap_a, args.swap_b)
                print()
            if args.direction in ("forward", "both"):
                print("→ forward (open):")
                simulate_run(ser, args.steps, True, args.steps_ms, args.verbose,
                             args.swap_a, args.swap_b)
                print()
        else:
            current = read_stepper_target(ser)
            print(f"idleStepperTargetPosition: {current} steps")
            print()
            if args.direction in ("backward", "both"):
                print("→ closing IAC (0 %)…")
                firmware_move(ser, 0, "close")
                print()
            if args.direction in ("forward", "both"):
                print(f"→ opening IAC ({args.pct:.0f} %)…")
                firmware_move(ser, args.pct, "open")
                print()
            final = read_stepper_target(ser)
            print(f"idleStepperTargetPosition: {final} steps")

    except KeyboardInterrupt:
        print("\ninterrupted")
        if args.simulate:
            try:
                bench_pin(ser, SEN_A, False)
                bench_pin(ser, SEN_B, False)
            except Exception:
                pass
    except (TimeoutError, ValueError, RuntimeError, serial.SerialException) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        ser.close()

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
