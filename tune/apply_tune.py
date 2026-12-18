#!/usr/bin/env python3
"""
Apply a complete Jeep 4.0L (1996 XJ, AW4) base tune to a LibreTune rusEFI tune JSON.

Writes BOTH the raw page bytes (authoritative: cherokee-tune.json carries complete
page images) AND the typed `constants` map (for display/offline reads), so the
changes survive LibreTune's materialize path regardless of which wins.

Encoding (matches libretune-core / constant_update.rs):
  raw_to_display = (raw + translate) * scale
  display_to_raw = display / scale - translate      (integers rounded)
  scalars/arrays: little-endian, at constant.offset
  bits: read-modify-write at offset + bit_pos/8, width bit_size, value = option index
"""
import json, struct, shutil, sys, datetime, os

TUNE_PATH = "/home/psheer/efi/cherokee-tune.json"
INI_CONST_PATH = "/tmp/ini_constants.json"
INI_PATH = "/root/LibreTuneProjects/cherokee/projectCfg/definition.ini"

# ---------------------------------------------------------------- loaders ---
def load_defines(ini_path):
    """Parse #define NAME="a","b",... lines into {name: [labels]}."""
    defines = {}
    for line in open(ini_path, encoding="utf-8", errors="replace"):
        s = line.strip()
        if not s.startswith("#define "):
            continue
        body = s[len("#define "):]
        if "=" not in body:
            continue
        name, _, rest = body.partition("=")
        name = name.strip()
        labels = split_top(rest.strip())
        defines[name] = [l.strip('"') for l in labels]
    return defines

def split_top(s):
    """Split a comma-separated list, respecting double quotes and {} braces."""
    out, cur, in_q, depth = [], "", False, 0
    for ch in s:
        if ch == '"':
            in_q = not in_q
            cur += ch
        elif ch == '{' and not in_q:
            depth += 1; cur += ch
        elif ch == '}' and not in_q:
            depth -= 1; cur += ch
        elif ch == ',' and not in_q and depth == 0:
            out.append(cur.strip()); cur = ""
        else:
            cur += ch
    if cur.strip():
        out.append(cur.strip())
    return out

# ------------------------------------------------------------- bit options ---
def bit_options(defines, defstr):
    """Return the option label list for a `bits` definition string."""
    parts = split_top(defstr)
    # parts[0]=class, 1=type, 2=offset, 3=[bitspec], 4..=options
    raw_opts = parts[4:] if len(parts) > 4 else []
    expanded = []
    for p in raw_opts:
        p = p.strip()
        if not p or p.startswith('{'):
            continue
        core = p.strip('"')
        if core.startswith('$'):
            items = defines.get(core[1:].strip(), [])
            expanded.extend(items)
        else:
            expanded.append(p)
    # Detect indexed form ("N=label")
    has_indexed = any("=" in o and o.split("=", 1)[0].strip().isdigit()
                      for o in expanded)
    if not has_indexed:
        return [o.strip('"') for o in expanded]
    options = []
    nxt = 0
    for o in expanded:
        o = o.strip()
        if "=" in o and o.split("=", 1)[0].strip().isdigit():
            idx, _, lab = o.partition("=")
            idx = int(idx.strip()); lab = lab.strip().strip('"')
        else:
            idx = nxt; lab = o.strip('"')
        nxt = idx + 1
        while len(options) <= idx:
            options.append("INVALID")
        options[idx] = lab
    return options

def bit_pos_size(defstr):
    """Return (bit_position, bit_size) for a `bits` def string."""
    parts = split_top(defstr)
    spec = parts[3] if len(parts) > 3 else ""
    spec = spec.strip().strip('[').strip(']')
    if ":" not in spec:
        return (int(spec), 1) if spec.isdigit() else (0, 1)
    a, _, b = spec.partition(":")
    a = int(a)
    b = b.split('+')[0].split('-')[0] if b else str(a)
    b = int(b)
    start = a; size = (b - a) + 1 if b >= a else 1
    return (start, size)

# ----------------------------------------------------------------- encoders ---
class Tuner:
    def __init__(self, tune, ini, manifest, defines):
        self.tune = tune
        self.ini = ini
        self.manifest = {m["name"]: m for m in manifest}
        self.defines = defines
        self.pages = {int(k): v for k, v in tune["pages"].items()}

    def _m(self, name):
        return self.manifest[name]

    def _patch(self, page, offset, data):
        p = self.pages[page]
        for i, b in enumerate(data):
            p[offset + i] = b & 0xFF

    def _set_const(self, name, tvalue):
        self.tune["constants"][name] = tvalue
        # constant_pages already correct; ensure present
        self.tune["constant_pages"][name] = self._m(name)["page"]

    # ---- scalar ----
    def set_scalar(self, name, value):
        m = self._m(name)
        scale = m["scale"]; translate = m.get("translate", 0.0)
        raw = value / scale - translate
        dt = m["data_type"]
        sz = {"U08": 1, "S08": 1, "U16": 2, "S16": 2, "U32": 4, "S32": 4,
              "F32": 4, "F64": 8}[dt]
        if dt == "F32":
            data = struct.pack("<f", float(raw))
        elif dt == "F64":
            data = struct.pack("<d", float(raw))
        elif dt in ("U08", "S08"):
            data = struct.pack("<B", int(round(raw)) & 0xFF)
        elif dt == "U16":
            data = struct.pack("<H", int(round(raw)) & 0xFFFF)
        elif dt == "S16":
            data = struct.pack("<h", int(round(raw)))
        elif dt == "U32":
            data = struct.pack("<I", int(round(raw)) & 0xFFFFFFFF)
        elif dt == "S32":
            data = struct.pack("<i", int(round(raw)))
        else:
            raise ValueError(f"unhandled dtype {dt}")
        self._patch(m["page"], m["offset"], data)
        self._set_const(name, {"Scalar": float(value)})

    # ---- array ----
    def set_array(self, name, values):
        m = self._m(name)
        scale = m["scale"]; translate = m.get("translate", 0.0)
        dt = m["data_type"]
        fmt = {"U08": ("<B", 1), "S08": ("<b", 1), "U16": ("<H", 2),
               "S16": ("<h", 2), "U32": ("<I", 4), "S32": ("<i", 4),
               "F32": ("<f", 4), "F64": ("<d", 8)}[dt]
        data = b""
        for v in values:
            raw = v / scale - translate
            if dt in ("F32", "F64"):
                data += struct.pack(fmt[0], float(raw))
            else:
                data += struct.pack(fmt[0], int(round(raw)))
        self._patch(m["page"], m["offset"], data)
        self._set_const(name, {"Array": [float(v) for v in values]})

    # ---- bits ----
    def set_bits(self, name, label):
        m = self._m(name)
        defstr = self.ini[name]
        pos, size = bit_pos_size(defstr)
        opts = bit_options(self.defines, defstr)
        if label not in opts:
            raise ValueError(f"{name}: label {label!r} not in options {opts[:8]}...")
        value = opts.index(label)
        self._write_bits_raw(name, pos, size, value, label)

    def set_bits_value(self, name, value, label):
        m = self._m(name)
        defstr = self.ini[name]
        pos, size = bit_pos_size(defstr)
        self._write_bits_raw(name, pos, size, value, label)

    def _write_bits_raw(self, name, pos, size, value, label):
        m = self._m(name)
        byte_off = pos // 8
        bit_in_byte = pos % 8
        bits_after = max(0, size - (8 - bit_in_byte))
        nbytes = 1 + ((bits_after + 7) // 8) if bits_after > 0 else 1
        ro = m["offset"] + byte_off
        page = m["page"]
        cur = list(self.pages[page][ro:ro + nbytes])
        if nbytes == 1:
            mask = 0xFF if size >= 8 else ((1 << size) - 1) << bit_in_byte
            cur[0] = (cur[0] & ~mask) | ((value << bit_in_byte) & mask)
        else:
            first_bits = min(8 - bit_in_byte, size)
            m1 = 0xFF if first_bits >= 8 else ((1 << first_bits) - 1) << bit_in_byte
            cur[0] = (cur[0] & ~m1) | ((value << bit_in_byte) & m1)
            written = first_bits
            for i in range(1, nbytes):
                rem = size - written
                if rem <= 0:
                    break
                bits_here = min(rem, 8)
                mask = 0xFF if bits_here >= 8 else (1 << bits_here) - 1
                cur[i] = (cur[i] & ~mask) | ((value >> written) & mask)
                written += bits_here
        self._patch(page, ro, cur)
        # Bits stored as the label string in the tune constants map.
        self._set_const(name, {"String": label})

    # ---- write 2D table as [load(y) rows][rpm(x) cols] flattened row-major --
    def set_table(self, name, grid):
        """grid: list of rows, each row = list of cols; row=load(y), col=rpm(x)."""
        flat = [v for row in grid for v in row]
        self.set_array(name, flat)

    # ---- string (ASCII, fixed-length, null-padded) ----
    def set_string(self, name, value):
        m = self._m(name)
        parts = split_top(self.ini[name])
        length = int(parts[3].strip())          # "string, ASCII, offset, length[, width]"
        raw = value.encode("ascii")[:length]
        raw += b"\x00" * (length - len(raw))
        self._patch(m["page"], m["offset"], raw)
        self._set_const(name, {"String": value})


# ------------------------------------------------------------------- values ---
def main():
    tune = json.load(open(TUNE_PATH))
    ini = json.load(open(INI_CONST_PATH))
    manifest = tune["constant_manifest"]
    defines = load_defines(INI_PATH)
    T = Tuner(tune, ini, manifest, defines)

    # ================= ENGINE BASICS =================
    T.set_bits("engineType", "DEFAULT_FRANKENSO")       # generic rusEFI default
    T.set_scalar("cylindersCount", 6.0)
    T.set_bits("firingOrder", "1-5-3-6-2-4")
    T.set_scalar("displacement", 3.965)                  # L (3965 cc)
    T.set_scalar("cylinderBore", 98.4)                   # mm (3.875 in)
    T.set_scalar("compressionRatio", 8.8)
    T.set_string("vinNumber", "1J4FJ68S6TL297286")       # 1996 XJ VIN

    # ================= TRIGGER =================
    T.set_bits("trigger_type", "Jeep 18-2-2-2")          # 3x4-notch flexplate
    # Jeep 18-2-2-2 is FOUR_STROKE_CAM_SENSOR: the decoder treats the CAM as the
    # PRIMARY trigger (T_PRIMARY, long half-cycle pulse) and the CRANK as the
    # SECONDARY (T_SECONDARY, 24-notch pattern). So cam -> triggerInputPins1,
    # crank -> triggerInputPins2, and camInputs1 stays NONE.
    T.set_bits("triggerInputPins1", "C6 CAM 2 / HALL2")  # CMP (cam)   = primary
    T.set_bits("triggerInputPins2", "C5 CAM 1 / HALL1")  # CKP (crank) = secondary
    T.set_bits("camInputs1", "NONE")                     # cam is on the primary trigger input
    T.set_bits("camInputs2", "NONE")                     # single cam sensor only

    # ================= INJECTION =================
    # Mopar 53030778 (23.2 lb/hr @ 49 psi) = 243.6 cc/min, rated at fuelReferencePressure
    T.set_scalar("injector_flow", 243.6)
    # Return-style manifold-referenced FPR: constant 339 kPa differential -> no correction.
    T.set_bits("injectorCompensationMode", "None")
    T.set_scalar("fuelReferencePressure", 339.0)         # kPa, documented reference

    # ================= SENSORS =================
    # MAP: Chrysler 1-bar (FSM: 4-5 V engine-off/100kPa, 1.5-2.1 V hot idle)
    T.set_bits("map_sensor_type", "Custom")
    T.set_scalar("mapLowValueVoltage", 0.31)
    T.set_scalar("mapHighValueVoltage", 4.75)
    T.set_scalar("map_sensor_lowValue", 10.0)            # kPa
    T.set_scalar("map_sensor_highValue", 105.0)          # kPa

    # CLT / IAT: FSM resistance chart (same NTC for both)
    for pfx in ("clt", "iat"):
        T.set_scalar(f"{pfx}_tempC_1", -20.0)
        T.set_scalar(f"{pfx}_tempC_2", 25.0)
        T.set_scalar(f"{pfx}_tempC_3", 120.0)
        T.set_scalar(f"{pfx}_resistance_1", 97120.0)     # -20 C nominal
        T.set_scalar(f"{pfx}_resistance_2", 10000.0)     #  25 C nominal
        T.set_scalar(f"{pfx}_resistance_3", 390.0)       # 120 C nominal

    # TPS: closed ~0.5 V, WOT ~4.5 V (auto-calibrated by ECU)
    T.set_scalar("tpsMin", 0.5)
    T.set_scalar("tpsMax", 4.5)
    # Cable throttle: no accelerator-pedal position sensor. The base tune wires
    # PPS1/PPS2 to D6/C4, which with etbFunctions cleared triggers "A pedal
    # position sensor was configured, but no electronic throttles are configured."
    T.set_bits("throttlePedalPositionAdcChannel", "NONE")
    T.set_bits("throttlePedalPositionSecondAdcChannel", "NONE")

    # Wideband: internal rusEFI LSU 4.9 controller on E1-E6 (CAN-based).
    # enableAemXSeries is the master "Enable CAN Wideband" switch (its label is
    # "AEM X-Series or rusEFI Wideband"); the protocol is chosen separately by
    # canWboN_type. The on-board controller speaks the rusEFI protocol, so
    # WBO1 = RusEFI and the unused WBO2 = Disabled/Analog. afr_hwChannel stays NONE.
    T.set_bits("enableAemXSeries", "yes")
    T.set_bits("canWbo1_type", "RusEFI")
    T.set_bits("canWbo2_type", "Disabled/Analog")

    # ================= CLOSED LOOP (STFT) =================
    # Lambda closed-loop fuel correction: trims fueling to the lambda table.
    # Required for factory-faithful EVAP purge (the wideband compensates the
    # purge vapor). Learning settings stay at firmware defaults (LTFT needs SD).
    T.set_bits("fuelClosedLoopCorrectionEnabled", "enabled")
    T.set_scalar("stft_minClt", 60.0)              # degC: no trim until warm
    T.set_scalar("stft_startupDelay", 15.0)        # sec after start before STFT
    T.set_scalar("noFuelTrimAfterDfcoTime", 0.5)   # sec pause after DFCO re-injection

    # ================= REV LIMITS =================
    # 4.0L redline ~5250; set hard limit 5400, soft start 5100.
    T.set_scalar("rpmHardLimit", 5400.0)

    # ================= DWELL (single coil / distributor) =================
    # Coil dwell 3.5 ms at 14 V; raise at low battery voltage.
    T.set_array("sparkDwellRpmBins", [0, 1000, 2000, 3000, 4000, 5000, 5200, 5400])
    T.set_array("sparkDwellValues", [3.5, 3.5, 3.5, 3.5, 3.5, 3.5, 3.5, 3.5])
    T.set_array("dwellVoltageCorrVoltBins", [8, 9, 10, 11, 12, 13, 14, 15])
    T.set_array("dwellVoltageCorrValues", [1.6, 1.45, 1.3, 1.18, 1.08, 1.0, 0.95, 0.9])

    # ================= IGNITION OUTPUT PINS (single coil) =================
    # Single coil / distributor: coil 1 on B15 fires every cylinder. Coils 2-6
    # are unused, and their base-tune defaults (B14/B12/B11/B13/B10) collide
    # with the Lua cruise outputs on B10-B13 below, so disable them explicitly.
    T.set_bits("ignitionPins1", "B15 Coil 1")
    T.set_bits("ignitionPins2", "NONE")
    T.set_bits("ignitionPins3", "NONE")
    T.set_bits("ignitionPins4", "NONE")
    T.set_bits("ignitionPins5", "NONE")
    T.set_bits("ignitionPins6", "NONE")

    # ================= TABLES =================
    # 1-bar MAP caps load ~105 kPa and the 4.0L redlines ~5250 rpm, so bin both
    # axes to the engine's real range (matches the known-good Naiyim reference)
    # instead of wasting rows/cols on unreachable 260 kPa / 8000 rpm.
    load_bins = [20, 25, 31, 36, 42, 47, 52, 58, 63, 69, 74, 79, 85, 90, 96, 105]
    rpm_bins = [700, 900, 1000, 1130, 1250, 1500, 1760, 2000, 2250, 2500,
                3000, 3500, 4000, 4480, 5000, 5200]

    T.set_array("veLoadBins", load_bins)
    T.set_array("veRpmBins", rpm_bins)
    T.set_array("ignitionLoadBins", load_bins)
    T.set_array("ignitionRpmBins", rpm_bins)

    # --- VE table ----------------------------------------------------------
    # WOT VE curve (breathing of the 4.0L: peak torque ~3000 rpm, VE ~95%)
    wot_ve = [85, 86, 87, 88, 89, 90, 91, 92, 93, 94, 95, 94, 93, 91, 89, 87]
    ve = []
    for li, load in enumerate(load_bins):
        row = []
        for ri, rpm in enumerate(rpm_bins):
            w = wot_ve[ri]
            if load <= 20:
                f = 0.40
            elif load <= 100:
                f = 0.40 + 0.60 * (load - 20) / 80.0
            else:
                f = 1.0                                # no boost: hold WOT VE at/above 100 kPa
            v = w * f
            # idle cell gets a touch more for stability
            if load <= 40 and rpm <= 1000:
                v = max(v, 30.0)
            row.append(round(v, 1))
        ve.append(row)
    T.set_table("veTable", ve)

    # --- AFR (lambda) table ------------------------------------------------
    afr = []
    for li, load in enumerate(load_bins):
        row = []
        for ri, rpm in enumerate(rpm_bins):
            if load <= 40 and rpm <= 1200:
                a = 14.0                                  # slightly rich idle
            elif load <= 80:
                a = 14.7                                  # stoich cruise
            elif load <= 100:
                a = 14.7 - (14.7 - 13.0) * (load - 80) / 20.0
            else:
                a = 13.0                                  # WOT enrichment
            row.append(round(a, 1))
        afr.append(row)
    T.set_table("lambdaTable", afr)
    T.set_array("lambdaLoadBins", load_bins)
    T.set_array("lambdaRpmBins", rpm_bins)

    # --- Ignition table ----------------------------------------------------
    # 8.8:1 low-compression 4.0L. Cruise (low load) carries vacuum advance;
    # WOT (high load) is retarded to avoid knock.
    lo_adv = [15, 18, 20, 23, 25, 28, 30, 32, 34, 36, 38, 38, 38, 38, 38, 38]  # cruise (max 38, matches Naiyim)
    hi_adv = [12, 14, 16, 18, 20, 22, 24, 26, 27, 28, 29, 30, 31, 32, 32, 32]  # WOT (32 max, verify w/ timing light)
    spark = []
    for li, load in enumerate(load_bins):
        row = []
        for ri, rpm in enumerate(rpm_bins):
            if load <= 20:
                a = lo_adv[ri]
            elif load <= 100:
                f = 1.0 - (load - 20) / 80.0
                a = hi_adv[ri] + (lo_adv[ri] - hi_adv[ri]) * f
            else:
                a = hi_adv[ri]
            if load <= 50 and rpm <= 1200:
                a = 12.0                                   # fixed idle advance
            row.append(round(a, 1))
        spark.append(row)
    T.set_table("ignitionTable", spark)

    # ================= CRANKING =================
    T.set_scalar("cranking_rpm", 400.0)                  # below this = cranking
    T.set_bits("crankingInjectionMode", "Simultaneous")  # fire all on crank
    T.set_scalar("crankingTimingAngle", 6.0)             # deg BTDC during crank
    T.set_scalar("ignitionDwellForCrankingMs", 5.0)      # extra dwell while cranking

    # ================= IDLE =================
    # Open-loop idle with CLT target table (stepper IAC wired separately).
    T.set_array("cltIdleRpmBins",
                [-40, -30, -20, -10, 0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100, 120])
    T.set_array("cltIdleRpm",
                [1400, 1400, 1350, 1300, 1250, 1200, 1150, 1100, 1050, 1000,
                 950, 900, 850, 800, 780, 760])
    # IAC stepper: driven by the uAEFI's two onboard H-bridges (A1/A5 = DC1,
    # A2/A6 = DC2), not step/dir pins. RZ7899 drivers invert.
    T.set_bits("useStepperIdle", "yes")
    T.set_bits("useHbridgesToDriveIdleStepper", "yes")
    T.set_bits("stepperDcInvertedPins", "yes")
    # Those same H-bridges double as ETB/DC-motor drivers; the base tune leaves
    # etbFunctions1/2 = "Throttle 1/2", which makes pickEtbOrStepper() refuse to
    # boot ("Cannot use H-bridge for stepper while DC function is selected").
    T.set_bits("etbFunctions1", "None")
    T.set_bits("etbFunctions2", "None")

    # ================= VSS =================
    # XJ Hall VSS on the transfer-case tailshaft (driveshaft): 8 pulses per
    # driveshaft rev; the driveshaft turns 3.55x per wheel rev (axle ratio).
    # rusEFI speed model (vehicle_speed_converter.h):
    #   vssRevPerKm = driveWheelRevPerKm * vssGearRatio
    #   pulsePerKm  = vssRevPerKm * vssToothCount
    T.set_bits("vehicleSpeedSensorInputPin", "C7 HALL3")   # VSS = Hall3
    T.set_scalar("vssToothCount", 8.0)         # pulses per driveshaft rev
    T.set_scalar("vssGearRatio", 3.55)         # axle ratio (sensor on driveshaft)
    # P235/75R15: 733.5 mm dia -> 2.304 m circumference -> 434 revs/km.
    T.set_scalar("driveWheelRevPerKm", 434.0)  # wheel revs per km (tire-size dependent)

    # ================= TACH =================
    # G21 tach on B7 (low-side). Jeep cluster tach reads frequency at
    # 2 pulses/rev (FSM 8E: 66.7 Hz @ 2000 rpm, 166.7 Hz @ 5000 rpm); 50% duty.
    T.set_bits("tachOutputPin", "B7 VVT1 or Low Side output 1 (has flyback D2)")
    T.set_scalar("tachPulsePerRev", 2.0)

    # ================= BRAKE PEDAL =================
    # K29 stop-lamp switch (cruise-cancel side) on D5 (FLEX, PE11). Switch-to-
    # ground: brake released = grounded (LOW), pressed = open (HIGH via D5's
    # hardware 10K pull-up). brakePedalPinMode already defaults to PI_PULLUP.
    T.set_bits("brakePedalPin", "D5 FLEX")

    # ================= AIR CONDITIONING =================
    # C21 (C165 C22) is the A/C request signal: 12V when the A/C-heater control
    # is in A/C or defrost AND the cycling + low-pressure switches are closed
    # (switch-to-12V). It lands on D10, the uAEFI's dedicated 12V-tolerant
    # "A/C Request / BUTTON2" input; the board's 10K pulldown holds it LOW when
    # the switches are open. Low-refrigerant protection stays in hardware: if
    # the low-pressure switch opens, C21 never goes high and the clutch won't
    # engage. C23 (C90 "A/C select") is the upstream pre-pressure-switch signal
    # and is intentionally left unconnected (redundant).
    T.set_bits("acSwitch", "D10 A/C Request / BUTTON2")
    T.set_bits("acSwitchMode", "DEFAULT")               # active-high 12V request
    # Clutch relay (C165 C1 -> B17 low-side) grounds the relay coil; the coil's
    # other side is F12 (fused ignition RUN/START). "default" = active = grounded.
    T.set_bits("acRelayPin", "B17 Low Side output 3 or injector 7 (has flyback D4)")
    T.set_bits("acRelayPinMode", "default")
    # Radiator fan (B8) runs whenever A/C is engaged, matching the stock PCM.
    T.set_bits("enableFan1WithAc", "yes")

    # ================= CRUISE CONTROL =================
    # Button ladder on C3 -> read via getAuxAnalog(0) in the Lua script.
    T.set_bits("auxAnalogInputs1", "C3 AUX2")
    # Vacuum/vent solenoids + servo power relay driven from Lua as PWM outputs.
    T.set_bits("luaOutputPins1", "B10 Coil 6")   # vacuum solenoid
    T.set_bits("luaOutputPins2", "B11 Coil 4")   # vent solenoid
    T.set_bits("luaOutputPins3", "B12 Coil 3")   # servo power relay (V32)
    T.set_bits("luaOutputPins4", "B13 Coil 5")   # EVAP purge solenoid (IGN5)
    # Power steering pressure switch (C100-A12 -> C9 BUTTON3), read in Lua via
    # getAuxDigital(0) for the idle bump.
    T.set_bits("luaDigitalInputPins1", "C9 BUTTON3")
    # Load the cruise script (see tune/cruise.lua).
    lua_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cruise.lua")
    T.set_string("luaScript", open(lua_path, encoding="utf-8").read())

    # ================= SAVE =================
    tune["modified"] = datetime.datetime.now(datetime.timezone.utc).isoformat()

    backup = TUNE_PATH + ".bak"
    shutil.copyfile(TUNE_PATH, backup)
    with open(TUNE_PATH, "w") as f:
        json.dump(tune, f, indent=1)
    print(f"Wrote {TUNE_PATH}")
    print(f"Backup: {backup}")


if __name__ == "__main__":
    main()
