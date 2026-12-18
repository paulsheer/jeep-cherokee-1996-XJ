# 1996 Jeep Cherokee XJ 4.0L — rusEFI uAEFI Base Tune

**Target file:** `/home/psheer/efi/cherokee-tune`
**Apply script:** `/root/git/deepseek-workspace/cherokee-workspace/tune/apply_tune.py`
**Firmware signature:** `rusEFI master.2026.07.01.uaefi_pro.1786732785`
**Engine:** AMC 242 4.0L inline-6, 98.4 mm bore, 8.8:1 compression, distributor single-coil ignition, AW4 auto (own TCM).

Re-run at any time with `python3 apply_tune.py`. It writes **both** the raw page images (authoritative — the tune carries a complete page 0) **and** the typed `constants` map (display path), so changes survive regardless of which LibreTune materializes from. A backup is written to `cherokee-tune.bak` before each run.

---

## 1. Values set by this script (with justification)

### Engine identity
| Setting | Value | Why |
|---|---|---|
| `engineType` | `DEFAULT_FRANKENSO` | Generic rusEFI preset; all specifics set manually below. |
| `cylindersCount` | 6 | Inline-6. |
| `firingOrder` | `1-5-3-6-2-4` | AMC 242 firing order. |
| `displacement` | 3.965 L | 3965 cc. |
| `cylinderBore` | 98.4 mm | 3.875 in. |
| `compressionRatio` | 8.8:1 | Factory low-compression 4.0L (pre-2000). |
| `vinNumber` | `1J4FJ68S6TL297286` | 1996 XJ VIN (17 chars, fills the 17-byte field). |

### Trigger
| Setting | Value | Why |
|---|---|---|
| `trigger_type` | `Jeep 18-2-2-2` | 4.0L flexplate = 3 groups of 4 notches (12 pulses/rev), groups 120° apart, 20° notch spacing → nominal 18-tooth wheel with 2+2+2 missing teeth. Dedicated rusEFI decoder (`initJeep18_2_2_2`). It is `FOUR_STROKE_CAM_SENSOR` mode and syncs on the cam (CMP) rising edge, so the distributor cam sensor is **required** to sync. The decoder treats the **cam as primary** (`triggerInputPins1`) and the **crank as secondary** (`triggerInputPins2`). |
| `camInputs2` | `NONE` | Only one cam sensor (distributor pickup), on the primary trigger input (`triggerInputPins1`). |

### Injection
| Setting | Value | Why |
|---|---|---|
| `injector_flow` | 253 cc/min | Bosch 0280155703 EV6: 238 cc/min @ 3 bar → 253 cc/min @ 3.39 bar (49.2 psi rail pressure). |
| `injectorCompensationMode` | `None` | Return-style manifold-referenced FPR keeps a constant 339 kPa differential across the injector, so no manifold-pressure compensation is needed. |
| `fuelReferencePressure` | 339 kPa | Documented reference (49.2 psi) for the above. |

### Sensors
| Setting | Value | Why |
|---|---|---|
| `map_sensor_type` | `Custom` | Chrysler 1-bar MAP. |
| `mapLowValueVoltage` / `map_sensor_lowValue` | 0.31 V / 10 kPa | Standard Chrysler 1-bar low calibration point. |
| `mapHighValueVoltage` / `map_sensor_highValue` | 4.75 V / 105 kPa | Standard Chrysler 1-bar high calibration point. Cross-checked against FSM (4–5 V engine-off/≈100 kPa; 1.5–2.1 V hot idle ≈35 kPa). |
| `clt_*` / `iat_*` (3-point) | see below | Same NTC thermistor for both (FSM resistance chart). |
| `clt/iat tempC` | −20 / 25 / 120 °C | Curve anchor temperatures. |
| `clt/iat resistance` | 97120 / 10000 / 390 Ω | FSM nominal resistance at each anchor temp. |
| `tpsMin` / `tpsMax` | 0.5 / 4.5 V | Closed-throttle ≈0.5 V, WOT ≈4.5 V; the ECU auto-calibrates these further on first key-on. |
| `enableAemXSeries` | `yes` | Master **"Enable CAN Wideband"** switch (label "AEM X-Series *or* rusEFI Wideband"). It does **not** select the protocol — it just turns the CAN-wideband receiver on. |
| `canWbo1_type` | `RusEFI` | Protocol for the on-board wideband controller. `RusEFI` is correct — the internal LSU 4.9 controller reports in the rusEFI CAN format. |
| `canWbo2_type` | `Disabled/Analog` | No second wideband is fitted, so WBO2 is disabled (it would otherwise listen for a non-existent controller on CAN ID 0x192/193). |

### Closed loop (STFT)
Lambda closed-loop fuel correction is **enabled** — the wideband trims fueling toward the `lambdaTable`. This is also the compensation that makes EVAP purge vapor safe (see [EVAP purge](#evap-purge)).

| Setting | Value | Why |
|---|---|---|
| `fuelClosedLoopCorrectionEnabled` | `enabled` | Master switch for lambda closed-loop feedback. |
| `stft_minClt` | 60 °C | No trim until the engine is warm. |
| `stft_startupDelay` | 15 s | Delay after start before STFT engages. |
| `noFuelTrimAfterDfcoTime` | 0.5 s | Pause after DFCO re-injection so trim doesn't fight the transient. |

Learning (LTFT) settings stay at firmware defaults — long-term trim learning needs an SD card and is out of scope.

### Limits & dwell
| Setting | Value | Why |
|---|---|---|
| `rpmHardLimit` | 5400 rpm | 4.0L redline ~5250; hard cut above. |
| `sparkDwellRpmBins` | 0–7000 rpm | Flat dwell across the range. |
| `sparkDwellValues` | 3.5 ms | Single-coil (distributor) dwell at 14 V. |
| `dwellVoltageCorrVoltBins` | 8–15 V | Battery-voltage dwell compensation axis. |
| `dwellVoltageCorrValues` | 1.6 → 0.9 | Longer dwell at low battery voltage, shorter at high. |

### Load / RPM axes (shared by VE, AFR, spark)
```
load (kPa):  20  30  40  50  60  70  80  90  100 110 120 140 160 180 220 260
rpm:         700 1000 1500 2000 2500 3000 3500 4000 4500 5000 5500 6000 6500 7000 7500 8000
```

### VE table (`veTable`, 16×16)
Computed from the 4.0L's breathing curve (peak torque ~3000 rpm, peak VE ~87%), scaled by load fraction, with a +15 % baro/ram overshoot above 100 kPa and an idle floor of 30 % at low load/rpm. Values are percent cylinder fill. The WOT column follows the torque curve: 72 → 87 → 50 % across the rev range.

### AFR table (`lambdaTable`, 16×16, displayed as AFR)
- Idle (≤40 kPa, ≤1200 rpm): **14.0** (slightly rich for stability)
- Cruise (≤80 kPa): **14.7** (stoich)
- Transition (80→100 kPa): linear ramp 14.7 → 12.5
- WOT (≥100 kPa): **12.5** (power enrichment)

### Ignition table (`ignitionTable`, 16×16, °BTDC)
Low-compression 8.8:1 engine. Two advance curves blended by load:
- **Cruise (low load)** advance: 15 → 40° by 3000 rpm (vacuum advance)
- **WOT (high load)** advance: 12 → 32° by 5000 rpm (knock-limited)
- **Idle** (≤50 kPa, ≤1200 rpm): fixed **12°**

WOT row: `[12, 14, 18, 22, 26, 28, 29, 30, 31, 32, 32, 32, 32, 32, 32, 32]` — conservative for an iron-head engine on pump fuel.

### Cranking
| Setting | Value | Why |
|---|---|---|
| `cranking_rpm` | 400 rpm | Below this the ECU runs the cranking routine. |
| `crankingInjectionMode` | `Simultaneous` | Fire all injectors each revolution while cranking. |
| `crankingTimingAngle` | 6° BTDC | Fixed timing during crank. |
| `ignitionDwellForCrankingMs` | 5 ms | Extra dwell while cranking at reduced battery voltage. |

### Idle
| Setting | Value | Why |
|---|---|---|
| `cltIdleRpmBins` | −40 … 120 °C | Idle-target-vs-coolant axis. |
| `cltIdleRpm` | 1400 → 760 rpm | Cold fast-idle tapering to warm idle. |

### Vehicle speed
| Setting | Value | Why |
|---|---|---|
| `vehicleSpeedSensorInputPin` | `C7 HALL3` | VSS Hall input (G7 signal, transfer-case tailshaft). |
| `vssToothCount` | 8 | XJ Hall VSS emits 8 pulses per revolution of the transmission output shaft. |
| `vssGearRatio` | 3.55 | Sensor is on the transmission output, so this is the axle/differential ratio (confirmed 3.55). |
| `driveWheelRevPerKm` | 434 | P235/75R15 tire: 733.5 mm dia → 2.304 m circumference → 434 wheel revs/km. Default (1000) would under-report speed ~2.3×. |

Speed model (vehicle_speed_converter.h): `vssRevPerKm = driveWheelRevPerKm × vssGearRatio`; `pulsePerKm = vssRevPerKm × vssToothCount`. So 434 × 3.55 × 8 = 12,326 pulses/km.

### Tachometer
| Setting | Value | Why |
|---|---|---|
| `tachOutputPin` | `B7 VVT1 or Low Side output 1 (has flyback D2)` | G21 tach signal; B7 is a low-side driver that pulls the cluster tach line to ground against its internal pull-up — the same scheme the stock PCM used. |
| `tachPulsePerRev` | 2 | Jeep cluster tach reads frequency at 2 pulses/rev (FSM 8E: 66.7 Hz @ 2000 rpm, 166.7 Hz @ 5000 rpm). |

Duty cycle is left at the firmware default 50 % (`tachPulseDurationAsDutyCycle = Duty cycle`, `tachPulseDuractionMs = 0.5`); the tach reads frequency, so duty is irrelevant.

### Brake pedal
| Setting | Value | Why |
|---|---|---|
| `brakePedalPin` | `D5 FLEX` | K29 stop-lamp switch (cruise-cancel side) on D5 (PE11). Switch-to-ground: brake released = grounded (LOW), pressed = open (HIGH via D5's hardware 10K pull-up). |
| `brakePedalPinMode` | `PULLUP` | Firmware default (PI_PULLUP), left unchanged — pairs with D5's built-in 10K pull-up. |

`brakePedalState` is exposed to Lua as `getOutput("brakePedalState")` for cruise cancel; reading the switch is a stock tunable, no firmware change.

### Cruise control
Lua-based full-PID cruise using the stock vacuum servo. Script lives in `tune/cruise.lua` and is written into `luaScript`.

| Setting | Value | Why |
|---|---|---|
| `auxAnalogInputs1` | `C3 AUX2` | Maps the button resistor ladder (C3) to `getAuxAnalog(0)`. |
| `luaOutputPins1` | `B10 Coil 6` | Vacuum solenoid (pull throttle). |
| `luaOutputPins2` | `B11 Coil 4` | Vent solenoid (release throttle). |
| `luaOutputPins3` | `B12 Coil 3` | Servo power relay (V32); de-energized = cruise off (failsafe). |
| `luaScript` | (cruise.lua) | PID on speed error, split to vacuum/vent; brake + speed-range cancel. |

PID gains and button thresholds are tunable constants at the top of `cruise.lua` and need on-road tuning (see `01_CRUISE_CONTROL_WIRING.md` §3).

### Power steering idle bump
The stock PS pressure switch (K10, C100-A12) raises idle when steering loads the pump. Handled in `cruise.lua` via the Lua idle adder (`setIdleAdd`), independent of cruise state.

| Setting | Value | Why |
|---|---|---|
| `luaDigitalInputPins1` | `C9 BUTTON3` | Maps the PS switch to `getAuxDigital(0)` in Lua. |

**Wiring (polarity):** `C9 BUTTON3` is pull-down and reads active at **+12 V**, but the PS switch is **switch-to-ground**. Add a **1 kΩ pull-up from C9 to +12 V** and leave the switch switch-to-ground: no load = switch open = +12 V = `true`; load = switch closed = GND = `false`. `PS_LOAD_STATE = false` in `cruise.lua` encodes this.

**Lua tunables** (`cruise.lua`): `PS_IDLE_ADD = 20.0` (percent adder to the running idle position), `PS_DEBOUNCE = 3` (ticks). `setIdleAdd` is set once per state change; it persists until a Lua reload/config change clears it.

### EVAP purge
Factory-style duty-cycle purge of the charcoal canister, driven from Lua on `luaOutputPins4` (B13 Coil 5 = IGN5). Duty is scheduled against MAP (the stock PCM's load-based schedule) and gated to the same window the factory used: warm + closed loop + off-idle + off-WOT + not in decel fuel cut.

| Setting | Value | Why |
|---|---|---|
| `luaOutputPins4` | `B13 Coil 5` | EVAP purge solenoid (IGN5), driven as PWM channel index 3. |

**Lua tunables** (`cruise.lua`): `PURGE_FREQ = 10` (Hz), `PURGE_MIN_CLT = 70` (°C), `PURGE_MIN_RPM = 1400`, `PURGE_MIN_MAP = 35` / `PURGE_MAX_MAP = 85` (kPa), `PURGE_MIN_DUTY = 0.15` / `PURGE_MAX_DUTY = 0.60`. Duty ramps linearly 0.15→0.60 across 35→85 kPa. Compensation gate is `getOutput("lambdaCurrentlyGood")`; DFCO is excluded via `getOutput("dfcoActive")`. Duty caps at 0.60 (no 100 %) because the '96 has no canister-load sensor to justify it. Wiring in `01_CRUISE_CONTROL_WIRING.md` §3.5.

---

## 2. Already correct — uAEFI board + firmware defaults (verified, left unchanged)

These are baked into the tune's complete page 0. They are correct for this engine and were **not** overridden:

| Setting | Value | Why it's correct |
|---|---|---|
| `ignitionMode` | `Single Coil` | Distributor drives one coil. |
| `ignitionPins1` | `B15 Coil 1` | uAEFI coil output. |
| `injectionMode` | `Sequential` | Full sequential with cam sync from distributor CMP. |
| `injectionPins1…6` | `B6…B1 injector output 1…6` | uAEFI injector drivers. |
| `triggerInputPins1` | `C6 CAM 2 / HALL2` | Distributor CMP Hall sensor — **cam is the primary trigger** (T_PRIMARY). |
| `triggerInputPins2` | `C5 CAM 1 / HALL1` | CKP flexplate Hall sensor — **crank is the secondary** (T_SECONDARY). |
| `camInputs1` | `NONE` | Cam is on the primary trigger input, not a cam input. |
| `map_sensor_hwChannel` | `D9 MAP` | MAP ADC input. |
| `clt_adcChannel` | `D16 CLT Coolant` | Coolant temp ADC. |
| `iat_adcChannel` | `D15 IAT` | Intake air temp ADC. |
| `tps1_1AdcChannel` | `D13 TPS1` | Throttle position ADC. |
| `fuelPumpPin` | `B16 … Fuel Pump Relay` | Low-side fuel-pump relay driver (flyback D5). |
| `vehicleSpeedSensorInputPin` | `C7 HALL3` | VSS Hall input. |
| `vvtMode1` / `vvtMode2` | `Inactive` | No VVT on the 4.0L. |
| `twoStroke` | `Four Stroke` | — |
| `fuelAlgorithm` | `Speed Density` | MAP-based load (correct for NA + MAP). |
| `fuelClosedLoopCorrectionEnabled` | `disabled` | Open-loop for first start; enable closed-loop once the VE table is dialed in. |
| `afr_hwChannel` | `NONE` | Internal wideband is CAN-based, not an analog channel — `NONE` is correct alongside `enableAemXSeries`. |
| `widebandOnSecondBus` | `CAN1` | On-board rusEFI wideband controller talks on CAN1 (bus 0, pins D0/D1). `CAN1` = bit 0 = `getWidebandBus()` bus 0, which is the firmware default — `hellenWbo()` leaves it unchanged. `CAN2` would point at the second bus (B12/B13) and never see the controller. |
| `baroSensor_hwChannel` | `NONE` | MAP is sampled at key-on as baro. |
| `idleMode` | `Open Loop` | Open-loop idle target (IAC stepper wired separately). |
| `veOverrideMode` / `afrOverrideMode` / `ignOverrideMode` | `None` | Tables use their own axes. |
| `isInjectionEnabled` / `isIgnitionEnabled` | `enabled` | — |
| `crankingFuelCoef` | 2.8 → 1.0 (CLT) | Firmware cold-crank enrichment curve. |
| `primeValues` / `primeBins` | firmware curve | Key-on prime pulse. |
| `injector_battLagCorrTable` | ~0.96 ms @ 14 V | Firmware Bosch EV6 dead-time curve (battery + pressure). |
| `useRunningMathForCranking` | `Fixed` | Fixed cranking fuel model. |
| `globalTriggerAngleOffset` | 0° | Confirmed correct default. The `initJeep18_2_2_2` decoder hardcodes `tdcPosition = 581°`, so TDC #1 is already encoded in the trigger reference — 0° is right for a factory flexplate + correctly-indexed distributor. Quick timing-light confirm at first start (§3.1). |

---

## 3. VERIFY before / at first start (on-car, in this order)

These **cannot** be set correctly from a spec sheet — they need the physical vehicle.

1. **Trigger angle — confirm 0° (quick timing-light check).** The decoder encodes `tdcPosition = 581°`, so keep `globalTriggerAngleOffset = 0°`. At first start, set fixed timing to a known value (e.g. 10° BTDC), disable fuel, crank, and confirm the timing light reads the same. If it matches, done — stays at 0°. If it is off by a consistent amount, the cause is almost always distributor/CMP indexing (re-index the distributor rather than dialing in a correction). Correct base timing is the single most important guard against a no-start or a hot/knock start.
2. **Injector dead time.** The firmware EV6 curve is close; if idle AFR is off at low pulse widths, measure the real dead time (flow bench or the "lower battery voltage at idle" method) and update `injector_battLagCorrTable`.
3. **VSS — set (no road test needed).** `vehicleSpeedSensorInputPin = C7 HALL3` is the input; `vssToothCount = 8` (pulses per output-shaft rev), `vssGearRatio = 3.55` (axle ratio), and `driveWheelRevPerKm = 434` (P235/75R15) are already written to the tune. The ECU uses speed for idle/gear/load comps only; the AW4 TCM reads the same signal independently.
4. **IAC stepper wiring.** The 4.0L idle air control is a 4-wire bipolar stepper. The uAEFI drives it with its **two onboard H-bridges** on connector A (A1/A5 = H-bridge 1, A2/A6 = H-bridge 2) — **not** step/direction pins. `idleMode = Open Loop` targets the `cltIdleRpm` curve, but the H-bridges must be assigned to "Idle Valve" and the IAC motor wired to A1/A2/A5/A6 (see §5). Without it the engine idles off the fixed throttle stop (may idle low when cold).
5. **CMP / CKP polarity.** If sync is intermittent, toggle `invertPrimaryTriggerSignal` (currently `Rising`) — Hall sensors are usually fine on the default edge.
6. **Cam sensor is mandatory — no crank-only fallback.** This decoder is `FOUR_STROKE_CAM_SENSOR`: the 3×4 flexplate pattern is phase-ambiguous on its own, so without the distributor CMP wired and reading cleanly the ECU cannot sync at all. Cam is on `triggerInputPins1 = C6`, crank on `triggerInputPins2 = C5` — verify both before cranking; changing `injectionMode` will not help if sync is missing.

---

## 4. Calculation methods used (fuel model)

- **Injector flow** corrected from the 3-bar rating to the measured 3.39-bar rail pressure by the square-root law: `flow₂ = flow₁ × √(P₂/P₁)` = 238 × √(3.39/3.0) = 253 cc/min.
- **Base pulse width** = `(air mass / AFR_target) / injector_flow`, where air mass comes from the speed-density model (MAP × VE × displacement / R / intake-air-temp). rusEFI derives this from `veTable` + `fuelAlgorithm = Speed Density`.
- **VE table** anchored to the 4.0L's volumetric-efficiency curve (peak ~87 % near peak torque 3000 rpm), scaled by manifold load, with a WOT/overshoot allowance and an idle floor.
- **AFR targets** follow standard gasoline practice: stoich at cruise, ~12.5:1 at WOT for a naturally-aspirated iron-head engine, slightly rich at cold idle.
- **Ignition** uses the classic vacuum-advance / mechanical-advance split: high advance at light load (cruise), reduced advance at high load (knock limit), fixed idle timing. Values are conservative for an 8.8:1 engine on pump fuel.
- **Injector compensation = None** because the return-style manifold-referenced regulator holds a constant pressure differential, eliminating the manifold-pressure correction term.
- **Sensor calibrations** taken directly from the FSM (MAP voltage test, CLT/IAT resistance chart) rather than assumed.

---

## 5. IAC stepper (idle air control) — wiring & H-bridge config

The 4.0L idle air control is a 4-wire **bipolar stepper** (GM/Delphi type). rusEFI does **not** drive it with step/direction pins — it uses the uAEFI's two onboard H-bridges, which appear on connector A as DC1 and DC2:

| uAEFI pin | H-bridge | Role |
|---|---|---|
| A1 | DC1− | H-bridge 1, leg − |
| A5 | DC1+ | H-bridge 1, leg + |
| A2 | DC2− | H-bridge 2, leg − |
| A6 | DC2+ | H-bridge 2, leg + |

Each H-bridge drives one of the two stepper windings (one coil); the polarity across the pair sets step direction.

### rusEFI settings (to configure — firmware default is stepper idle OFF)

| Setting | Value | Notes |
|---|---|---|
| `useStepperIdle` | `yes` | Enable stepper idle control. |
| `useHbridgesToDriveIdleStepper` | `yes` | Route the stepper to the two onboard H-bridges (DC1/DC2) instead of step/dir pins. This firmware has **no separate "function" setting** for the stepper H-bridges — this flag alone is the switch. (The `stepperDcIo1/2` driver pins are already at the correct uAEFI board defaults: PC9/PB15/PA10 and PC7/PC8/PB14.) |
| `stepperDcInvertedPins` | `yes` | The uAEFI's RZ7899 H-bridge drivers invert. If the motor steps the wrong way, toggle this (or swap one winding's pair). |
| `idle_stepperStepPin` / `idle_stepperDirectionPin` | `NONE` (unchanged) | Not used in H-bridge mode. |

### Wiring — uAEFI H-bridges → Jeep IAC circuits → Jeep PCM cavities

The IAC motor connector is **C120** (black, on the throttle body). The stock harness runs the four driver circuits straight from the PCM to C120. With the PCM removed, connect the uAEFI H-bridge pins to the same four circuits — either at C120, or at the old PCM connector C100 cavities:

| uAEFI pin | Jeep circuit (gauge/color) | IAC driver | Jeep PCM cavity (C100) | C120 pin |
|---|---|---|---|---|
| A1 (HB1−) | K39 18GY/RD | No. 1 | A19 | D / 4 |
| A5 (HB1+) | K60 18YL/BK | No. 2 | A10 | C / 3 |
| A2 (HB2−) | K40 18BR/WT | No. 3 | A11 | B / 2 |
| A6 (HB2+) | K59 18VT/BK | No. 4 | A20 | A / 1 |

Coil grouping: **H-bridge 1 = coil 1 = No.1 (K39) + No.2 (K60)**; **H-bridge 2 = coil 2 = No.3 (K40) + No.4 (K59)**.

### Before wiring — confirm the windings with an ohmmeter

The FSM does not label which two of the four IAC wires share a winding. With the motor connector unplugged, measure resistance across the four pins: each winding reads a low resistance (typically ~40–80 Ω for a GM-type stepper) across its two ends and open circuit to the other winding. Wire the two low-resistance pairs as coil 1 and coil 2 above. Polarity *within* a winding only affects step direction — if the motor runs backwards, swap that winding's two wires or set `stepperDcInvertedPins`.

---

## 6. First USB plug-in — console log & status bar

On first USB connect (bench or in-car), do **both** of these *before* assuming the
board is dead or reaching for the soldering iron. The common failure mode is a
boot-time **config error** that silently blocks the ECU — main relay never
energises, ignition voltage never seen — and it only shows in the text console,
not in the gauges.

### 6.1 Watch the console log first

Run the log dumper in `/home/psheer/efi`:

    python3 log-console.py

With the ECU powered over USB, this prints every console line the firmware
emits — startup banner, warnings, and any `CRITICAL` / `firmwareError` line,
e.g.:

    Cannot use H-bridge for stepper while DC function is selected

A clean boot ends in normal running chatter with **no** CRITICAL line. If a
config error appears, fix the tune (`apply_tune.py`) and re-flash before
continuing. Add `--port` if the device is not `/dev/ttyACM0`; `--output log.txt`
appends to a file.

### 6.2 Add main-relay / ignition-voltage to the status bar

Two output channels tell you at a glance whether the ECU has come up:

| Channel | Meaning | Value after a clean boot + key/12 V |
|---|---|---|
| `mainRelayState` | Main relay energised | **1.0** |
| `hasIgnitionVoltage` | ECU sees ignition-switched 12 V | **1.0** |

Both should read **1.0** once the ECU boots cleanly and key/12 V is applied. Add
them to the status bar:

1. In LibreTune, open **Settings** (menu bar → Settings).
2. In the **Status Bar** section, under **Status Bar Channels**, search the
   **Available Channels** list for `mainRelayState` and `hasIgnitionVoltage`.
3. Click **+** next to each to add it (up to 8 channels; drag to reorder).
4. Close Settings — the choice is saved to `settings.json` (`status_bar_channels`).

If these two stay at **0.0** after connecting, the ECU has not finished coming up
— check the console log from §6.1 for the blocking error.
