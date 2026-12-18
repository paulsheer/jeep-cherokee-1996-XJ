# 1996 Jeep Cherokee XJ — Cruise Control Wiring (uAEFI retrofit)

**Scope:** Cruise control is implemented as a **rusEFI Lua script** (`tune/cruise.lua`, loaded via `luaScript`) driving the stock vacuum servo. The stock JTEC PCM (which was the sole controller *and* power source for cruise) has been removed. This doc records the physical wiring from the stock PCM connector C165 (connector "C") to the uAEFI, plus the electrical items that were resolved before the firmware step.

**Sources:** FSM 8W-33 (Vehicle Speed Control description), 8W-80 (connector pin-outs).

---

## 1. Stock cruise circuit — how the PCM did it

The stock PCM was both the brain and the power source:

| PCM pin (C165) | Circuit (gauge/color) | Function |
|---|---|---|
| C4 | V36 20TN/RD | Speed control **vacuum** solenoid control |
| C5 | V35 20LG/RD | Speed control **vent** solenoid control |
| C11 | V32 20YL/RD | **12V supply** (feeds LED, switches, and servo) |
| C24 | K29 18WT/PK | Stop-lamp switch sense (**brake cancel**) |
| C32 | V33 20WT/LG | Speed control **switch sense** (resistive ladder) |

Operation (from 8W-33):

- **V32** (from PCM C11) supplies 12V to the speed-control indicator LED and the steering-wheel switches. It also connects through the stop-lamp switch to **V30**, which powers the servo. Brake pressed → stop-lamp switch opens → servo loses power (hardware cancel).
- **V35 / V36** are the PCM's solenoid drivers. The servo solenoids are low-side driven: V30 = 12V on one side, PCM grounds V35 (vent) / V36 (vacuum) to energize.
- **V33** is the switch-sense line. The steering-wheel switches are wired in parallel, each with its own resistor; the voltage on V33 encodes which switch is pressed. With no button pressed ("ON/OFF open"), V33 sits at ~5.0V — the **PCM provided the 5V pull-up internally**.
- **K29** is switch-to-ground: brake *released* → grounded (Z1), brake *pressed* → open.
- **K4** (PCM C100 A4, sensor ground) grounds the switch ladder.

---

## 2. Connection map (stock → uAEFI)

| Function | Stock PCM pin | Circuit | uAEFI pin | State |
|---|---|---|---|---|
| Vacuum solenoid | C165 C4 | V36 | B10 (IGN6) — BTS3028SDLATMA1 | wired |
| Vent solenoid | C165 C5 | V35 | B11 (IGN4) — BTS3028SDLATMA1 | wired |
| Switch sense | C165 C32 | V33 | C3 (AUX2) + external 2.2 kΩ pull-up to +5V | wired (see §3.3) |
| Brake cancel | C165 C24 | K29 | D5 (move from D2) | see §3.2 |
| 12V supply | C165 C11 | V32 | relay coil on B12 (IGN3) — BTS3028SDLATMA1 | **to wire** (see §3.4) |
| VSS signal | C101 B27 | G7 | C7 | already wired (`vssToothCount = 8`) |
| VSS 5V | C101 B31 | K7 | D3 (5V out) | **to wire** — Hall VSS needs a 5V feed |

Sensor ground (K4) for the switch ladder is shared with the rest of the sensor-ground wiring and must be tied to the uAEFI sensor ground (C11/C12/C13/C16, D11/D12).

---

## 3. Open items — resolve before the firmware step

### 3.1 Solenoid drive (B10/B11) — logic outputs, BTS3028SDLATMA1 low-side switch
The "Smart Ignition Coil" outputs (B10–B15) are **5 V logic-level outputs** in the as-shipped (smart-coil) configuration — the on-board ignition pads (Q7–Q12) are **TO-252 footprints, unpopulated** (DNP). Each aux channel is driven by a **BTS3028SDLATMA1** smart low-side switch (Infineon HITFET) — also **TO-252**, so it **solders directly onto the Q-pad footprint** — its input fed through the board's pre-populated ~22 Ω resistor:
- input ← B10/B11 logic (via the 22 Ω),
- output ← solenoid − side,
- source ← ground (board pad).

The BTS3028SDL takes a logic-level input and has an **integrated active clamp** for inductive loads, so **no external flyback diode** is needed across the solenoid. The solenoid's + side ties to V30 (servo power, §3.4). The spare ignition channel is driven as a static GPIO in the firmware. (The ignition **coil**, IGN1/B15, is separate — an external **TO-220** ISL9V5036P3-F085 IGBT wired to the Q7 pads with hookup wires, not soldered onto the TO-252 footprint.)

### 3.2 Brake-cancel input (D5, not D2) — resolved
K29 is switch-to-ground: brake **released** = grounded (0 V), brake **pressed** = open. **D2 (BUTTON1) has a 10K pull-down**, so both states read LOW — no signal change. Use a pull-**up** input: **D5** (Digital Input / flex-fuel, 10K pull-up) reads **LOW released / HIGH pressed** — the clean brake signal. (C5/C6/C7 HALL inputs are already taken by crank/cam/VSS, so D5 is the only free pull-up input.) **Move the cancel from D2 to D5.**

This is a **stock tunable, not a firmware change**: set `brakePedalPin = D5 FLEX` (already in the base tune — see `BASE_TUNE.md` §1 "Brake pedal"). `brakePedalPinMode` stays at the default `PULLUP`, which pairs with D5's built-in 10K pull-up. The result is exposed as `brakePedalState`, readable in Lua via `getOutput("brakePedalState")` for the cruise-cancel branch. D5 is otherwise free (no flex-fuel sensor).

### 3.3 Switch-sense pull-up (C3/AUX2) — 2.2 kΩ installed
V33 is a 5 V-referenced resistor ladder; the stock PCM supplied the 5 V pull-up internally, and it's gone. **A 2.2 kΩ (2200 Ω) pull-up is now soldered between V33 (C3/AUX2) and +5 V** (available on C1/C2/D3/D4).

The actual circuit is `+5 V → 2200 Ω → V33 → (R_switch ∥ 9400 Ω ∥ 500 kΩ) → GND`. Two things pull V33 toward ground alongside the switch ladder:
- **C3's own analog divider — the hellen 4.7 kΩ + 4.7 kΩ (2:1) network = 9.4 kΩ to ground.** This is the dominant load. It is confirmed by the firmware default `analogInputDividerCoefficient = 2.0`, which decodes that 2:1 divider on `EFI_ADC_1` (C3 is the O2S2/AUX2 analog channel).
- C3's **500 kΩ pull-down** ("Auxiliary analog input 2 PullDown 500K") — negligible against 9.4 kΩ.

Because of the 9.4 kΩ divider load, these voltages are **lower than the FSM factory windows** — the stock PCM's input was high-impedance, so its "no switch" sat at a full 5.0 V, whereas the uAEFI divider holds it near 4.0 V. Firmware thresholds are free, so this is fine; just **don't reuse the FSM 5.0/1.51/3.8/4.4 V values.**

`V = 5 · R_p / (2200 + R_p)`, where `R_p = R_switch ∥ 9400 ∥ 500000`. ADC: 12-bit, 3.3 V ref, 2:1 divider → **`count = V × 620.45`** (full scale 6.6 V).

| Switch | R_switch (FSM 8H) | V33 | ADC count |
|---|---|---|---|
| none (open) | ∞ | **4.04 V** | **2505** |
| ON/OFF | 909 Ω | **1.37 V** | **848** |
| SET/COAST | 6650 Ω | **3.19 V** | **1977** |
| RESUME/ACCEL | 15400 Ω | **3.62 V** | **2246** |

**Decode windows for the firmware** — worst-case bands (switch ±1 %, pull-up ±1 %, +5 V ±2 %, divider ±2 %) and the decision threshold at each gap midpoint:

| State | V33 range | ADC range |
|---|---|---|
| ON/OFF | 1.32–1.42 V | 818–878 |
| SET/COAST | 3.10–3.28 V | 1920–2034 |
| RESUME/ACCEL | 3.52–3.72 V | 2185–2307 |
| none (open) | 3.93–4.14 V | 2441–2570 |

| Between | Threshold | Count |
|---|---|---|
| ON/OFF ↔ SET/COAST | 2.26 V | **1400** |
| SET/COAST ↔ RESUME/ACCEL | 3.40 V | **2110** |
| RESUME/ACCEL ↔ none | 3.83 V | **2375** |

Decode in firmware as: `< 1400` = ON/OFF, `1400–2110` = SET/COAST, `2110–2375` = RESUME/ACCEL, `> 2375` = no button. The tightest worst-case gap (RESUME ↔ none) is still ~130 counts, so the thresholds have comfortable margin. **Sanity-check at first key-on:** with no button pressed, V33 should read ~4.0 V (not 5.0 V) — if it reads 5.0 V, the 9.4 kΩ divider is not on this pin and the numbers above shift.

### 3.4 V32 power feed (C165 C11) — via firmware-controlled relay
V32 must be powered for cruise to work. Feed it through a **relay the firmware controls**, so cruise power is switched on/off under software control. The +12 V source for **both** the coil and the contact is **uAEFI A8** — the "+12 V from main relay" (post-ASD) rail, hot only while the engine is running (ASD relay closed), so the servo can't be powered with the engine off.

**Relay: Omron G5NB-1A DC12** (SPST-NO, 12 V coil / 720 Ω / 16.7 mA, contact rated 3 A DC). Pinout (bottom view): `1 2 3` across the top, `4` below pin 1. **Coil = pins 1–4** (no polarity); **contact (NO) = pins 2–3**.

```
                                       Relay
                               G5NB-1A DC12 (SPST-NO)
                                     +-------+
                                     |       |
  C165 11 (V32) ---[3 amp fuse]---  2|       |3 --- uAEFI A8 (post-ASD +12V)
    |                                |       |
    +--> cruise loads (LED + servo)  |       |
                     uAEFI IGN3 --- 1|--~~~--|4 --- uAEFI A8 (post-ASD +12V)
                                     |       |
                                     +-------+
```

- **Relay coil (pins 1 & 4)**: `A8` (+12 V post-ASD) → coil → **IGN3/B12** (BTS3028SDLATMA1 low-side switch sinks the other end to ground). The part's integrated active clamp handles the coil flyback — no external diode needed. Do **not** tie pin 4 to GNDA: with both coil ends at ground the coil can never energize.
- **Relay contact (pins 2 & 3)**: `A8` (+12 V post-ASD) → contact → **3 A fuse** → **V32 (C165 pin 11)**. The fuse sits on the V32 side, **outside the PCM enclosure** for serviceability.
- The Lua script drives **B12** via `luaOutputPins3` as a PWM output (100% duty = relay energized = cruise powered).
- **Failsafe:** relay de-energized (default/off) = cruise OFF, and A8 is dead with the engine off, so the servo is unpowered both when the engine isn't running and if the firmware crashes.

V32 then feeds the LED directly, and the servo solenoids through the existing stop-lamp-switch → V30 path (which preserves the hardware brake-cancel). The switch *sense* ladder (V33) is +5 V-referenced via the 2.2 kΩ pull-up (§3.3), so buttons read independently of V32 — the relay can stay off until cruise is engaged.

### 3.5 EVAP purge solenoid (C165 C20) — BTS3028SDLATMA1
The charcoal-canister purge solenoid is the same class of load as the two cruise solenoids: a low-side-driven solenoid the stock PCM grounded (circuit **K52**). It's driven by **IGN5/B13** through a **BTS3028SDLATMA1** soldered onto the Q-pad, exactly like vacuum/vent (§3.1). Its +12 V side is **F12** (fused ignition RUN/START), already hot at the solenoid — so only the control side needed wiring: **C165 pin 20 (K52) → IGN5/B13**.

Unlike the cruise solenoids (on/off), the purge solenoid is **duty-cycle metered**: the Lua script drives it as a PWM output (channel index 3 = `luaOutputPins4`), scheduling duty against MAP and gating it to warm + closed loop + off-idle + off-WOT + not-DFCO — the same window the stock PCM used. **No external flyback diode** — the BTS3028SDL's integrated active clamp handles the solenoid, same as the relay coil and the cruise solenoids. Tunables and thresholds are in `BASE_TUNE.md` §1 "EVAP purge".

---

## 4. Notes

- **Do-not-connect:** C165 pin 11 (V32) is a live 12V supply line — it is *not* a neutral spare and must never be wired to a uAEFI GPIO/signal pin (analog, digital, or logic output). Its only valid connection is the relay-switched 12V feed from A8 in §3.4.
- **Ignition-channel budget:** the spare "Smart Ignition Coil" outputs are 5 V logic, not power outputs. In use: IGN6 (B10) = vacuum, IGN4 (B11) = vent, IGN3 (B12) = relay, IGN5 (B13) = EVAP purge (§3.5). IGN2 (B14) remains spare. Each is driven by a **BTS3028SDLATMA1** smart low-side switch soldered directly onto its **TO-252** Q-pad (§3.1). The ignition **coil** (IGN1/B15) alone uses the external **TO-220** ISL9V5036P3-F085 (hookup wires to the Q7 pads).
- The servo is a dumb vacuum actuator; all control logic (switch decode, set/resume/coast/accel, brake cancel, speed regulation) must live in the uAEFI firmware.
- VSS is read directly by the uAEFI on C7; the AW4 TCM reads the same sensor independently.
