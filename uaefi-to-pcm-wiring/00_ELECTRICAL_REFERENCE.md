# 1996 Jeep Cherokee XJ (4.0L I-6, AW4) — Electrical Reference

Source: `96_Jeep_Cherokee_SM_with_Supplement.pdf` (1996 FSM). Decoded from the 8W wiring-diagram raster images via vision sub-agents. Wire color codes use Chrysler convention (BK=black, WT=white, RD=red, OR=orange, YL=yellow, TN=tan, DB=dark blue, DG=dark green, GY=gray, BR=brown, LG=light green, LB=light blue, PK=pink, VT=violet). "18DG/YL" = 18-gauge dark-green/yellow. Circuit letter prefix: A=direct battery, F=fused ignition, K=engine-control (PCM), T=starting/trans, Z=ground, G=sensor, D=diagnostic bus.

> Always confirm against the vehicle's own PDC lid label. Some wire gauges have minor print ambiguity (noted inline).

---

## 1. Power Distribution Center (PDC) — under-hood box

### Relays (socket function)
| Function | Notes |
|---|---|
| Engine Starter Motor Relay | feeds starter solenoid |
| Fuel Pump relay | feeds fuel pump |
| Auto Shut Down (ASD) relay | feeds coil, injectors, O2 heaters, gen field |
| A/C Compressor Clutch relay | |
| Radiator Fan relay | |
| ABS Main relay | |
| ABS Pump Motor relay | |

Physical arrangement (8W-11-3 face / 8W-11-5 chart): starter + fuel pump in one row; ASD + radiator fan + A/C clutch + ABS main in the next row; ABS pump motor (large) near top. **Top-left large socket = unlabeled/unused.** Verify each socket against the molded cavity numbers before installing.

### Fuses
| Fuse | Amp | Circuit (gauge/color) | Function |
|---|---|---|---|
| 1 | 125A | A0 6RD | Generator↔battery bridge (M2→M1) |
| 2 | 20A | L9 18BK/WT | Stop lamps / flasher |
| 3 | 40A | A4 14BK/RD→12BK/RD | **Starter relay contact feed** + JB |
| 4 | 40A | A7 14RD/BK→12RD/YL | JB CB16, fuses 13/11 |
| 5 | 40A | A10 12RD/DG | ABS pump motor relay |
| 6 | 30A | A14 14RD | **PCM/TCM keep-alive B+**, fuel-pump relay contact |
| 8 | 60A | A1 10RD→12RD | **Ignition switch feed** |
| 10 | 30A | A17 14RD/BK | A/C clutch relay |
| 13 | 40A | A3 12RD/WT | Headlamp switch / DRL |
| 14 | 30A | A20 14RD/DG | ABS main relay |
| 15 | 30A | F141 14LG/RD | Radiator fan relay |
| 17 | 15A | F39 18PK/LG | High beam / park / data link |
| 18 | 15A | F12 18DB/WT | Fused ignition RUN/START |
| 19 | 20A | A6 18RD/BK | Underhood lamp / headlamp switch |
| 20 | 30A | A18 14RD/BK | **ASD relay contact feed** |
| 21 | 10A | T17 18YL (4.0L) | TCM / TCC solenoid |

Unused/spare PDC fuse positions: 7, 9, 11, 12.

## 2. Junction Block (interior fuse panel, conn C201)

| No | Amp | Function |
|---|---|---|
| 1 | 25 | Rear wiper/washer |
| 2 | 15 | Radio, LCD illum, cigar lighter |
| 3 | 10 | Extended idle (police) |
| 4 | 15 | Headlamp dimmer |
| 5 | 30 | A/C-heater control |
| 6 | 30 CB | LF door power lock/window |
| 7 | 2 | ABS controller/main relay |
| 8 | — | not used |
| 9 | 10 | Dome/courtesy/glove/visor lamps |
| 10 | 20 | Combination flasher |
| 11 | 25 | Headlamp delay, horn relay |
| 12 | — | not used |
| 13 | 20 | Power door lock/unlock relays |
| 14 | — | not used |
| 15 | 15 | Headlamp switch, buzzer |
| 16 | 30 CB | Left power seat |
| 17 | 7.5 | Cluster, headlamp delay, buzzer, shift interlock, RKE |
| 18 | 25 | Rear defogger relay |
| 19 | 5 | Panel illumination |

## 3. Starting system (starter relay in PDC)

ISO relay terminals (connector C151):
| Term | Cavity | Circuit | Goes to |
|---|---|---|---|
| 30 (common) | C6 | A4 14BK/RD | PDC Fuse 3 (40A), hot at all times |
| 86 (coil+) | C8 | A41 14YL | Ignition switch C224 pin 1 (START) |
| 85 (coil−) | C10 | T41 18BR/YL | Park/Neutral switch C133 pin B → Z1 18BK → G105 |
| 87 (NO) | C7 | T40 14BR→14LG/BK | Starter solenoid (C150 pin 2) |

Relay coil resistance (85–86): **75 ± 5 Ω**.

Starter motor (Mitsubishi, planetary, perm-magnet):
- B+ stud: A0 6RD battery cable (C150 pin 1)
- Solenoid trigger: T40 14LG/BK (C150 pin 2)
- Case = ground only.
- Torque: battery-lead nut 10 N·m (90 in-lb); solenoid-lead nut 6 N·m (55 in-lb); upper mount bolt 55 N·m (40 ft-lb); lower 41 N·m (30 ft-lb).

## 4. Charging system (generator, conn C149)

Stock, the PCM regulated the alternator through the field: A142 feeds one field terminal, K20 (PCM C101 B10) drives the other. With the PCM removed, regulation is handled by an external **Mopar P4529794** solid-state regulator — a direct replacement for the PCM's internal regulator, since the '96 XJ alternator is the two-field/isolated-field type that regulator is built for.

| Pin | Circuit | Function |
|---|---|---|
| 1 | K20 18DG | Field — stock to PCM C101 B10; **now to P4529794 FLD terminal** (C101 B10 left unconnected) |
| 2 | A142 18DG/OR | Field supply (+12V, ASD output) — unchanged |
| 4 | Z0 8BK | Generator ground → G103 (4.0L) |
B+ output stud: A11 8BK/WT → PDC Fuse 1 (125A) → A0 6RD → battery +.

### External regulator (Mopar P4529794) wiring

| Connection | Wire |
|---|---|
| Generator pin 2 | A142 — leave as-is (field +12V) |
| Regulator IGN terminal | switched 12V — tap A142 (at the generator) or fused ignition A21 |
| Regulator FLD terminal | generator pin 1 (K20, rerouted from PCM C101 B10) |
| Regulator case | clean engine-block / battery ground |

Notes:
- The regulator case must be bolted to clean bare metal (same ground as battery negative) — a rusty or painted mount is the classic cause of intermittent/no charging with these.
- A142 is hot only when the ASD/main relay is closed, so the field is dead with the engine off (correct failsafe — no field drain when parked).
- Leave C101 B10 unconnected, but the K20 wire from generator pin 1 must reach the regulator FLD terminal — a floating field terminal means no charge.

## 5. ASD relay (in PDC) — the master "engine runs" relay

| Term | Circuit | Goes to |
|---|---|---|
| Contact feed | A18 14RD/BK | PDC Fuse 20 (30A) |
| Contact output | A142 14DG/OR | injectors (common feed), coil (+), O2 heaters, generator field, PCM C165 C12 sense |
| Coil feed | A21 12DB | ignition RUN/START |
| Coil control | K51 20DB/YL | PCM C165 C3 |

## 6. Fuel pump relay (in PDC, C151)

| Term | Circuit | Goes to |
|---|---|---|
| 30 contact feed (C16) | A14 14RD | PDC Fuse 6 (30A) |
| 87 contact out (C17) | A141 14DG/WT → A241 14DG/TN → A241 14DG/RD | fuel pump module C307 pin 1 |
| coil+ (C18) | A21 12DB | ignition RUN/START |
| coil− (C20) | K31 20BR | PCM C165 C19 |

Fuel pump module (C307): 1=A241 14DG/RD (+), 2=K4 18BK/LB (sensor gnd), 3=G4 20DB (level signal), 5=G4 18DB/WT (low fuel), 6=Z1 14BK (pump gnd → S307 → G301).

## 7. Ignition coil (C148)
- pin 1: K19 18GY → PCM C100 A7 (coil driver)
- pin 2: A142 16DG/OR (ASD feed)
- case ground.

## 8. Fuel injectors (C123–C128) — common feed A142 16DG/OR (pin 1)
| Cyl | Conn | Trigger wire | PCM pin |
|---|---|---|---|
| 1 | C123 | K11 18WT/DB | C101 B4 |
| 2 | C124 | K12 18TN | C101 B15 |
| 3 | C125 | K13 18YL/WT | C101 B5 |
| 4 | C126 | K14 18LB/BR | C101 B16 |
| 5 | C127 | K38 18GY | C101 B6 |
| 6 | C128 | K58 18BR/DB | C101 B12 |

## 9. PCM key pins (C100=A, C101=B, C165=C)
| Conn/pin | Circuit | Function |
|---|---|---|
| C100 A2 | A21 12DB | Fused ignition (RUN/START) |
| C100 A4 | K4 18BK/LB | Sensor ground |
| C100 A6 | (unprinted) | P/N switch sense |
| C100 A7 | K19 18GY | Ignition coil driver |
| C100 A8 | K24 18GY/BK | CKP signal |
| C100 A10 | K60 18YL/BK | IAC stepper DC1+ → uAEFI A5 |
| C100 A11 | K40 18BR/WT | IAC stepper DC1− → uAEFI A1 |
| C100 A15 | K21 16BK/RD | IAT |
| C100 A17 | K6 20VT/WT | 5V supply (CKP/CMP/MAP/TPS) |
| C100 A18 | K44 18TN/YL | CMP signal |
| C100 A19 | K39 18GY/RD | IAC stepper DC2− → uAEFI A2 |
| C100 A20 | K59 18VT/BK | IAC stepper DC2+ → uAEFI A6 |
| C100 A22 | A14 14RD | Fused B+ (keep-alive) |
| C100 A23 | K22 18OR/DB | TPS |
| C100 A24 | K41 18BK/DG | Upstream O2 |
| C100 A25 | K341 18TN/WT | Downstream O2 |
| C100 A27 | K1 20DG/RD | MAP |
| C100 A31/A32 | Z12 | **PCM grounds → G107** |
| C101 B10 | K20 18DG | Generator field driver — **unused** (external P4529794 regulator, see §4) |
| C101 B27 | G7 18WT/OR | VSS signal (Hall) |
| C101 B31 | K7 18OR | VSS 5V supply — tie to uAEFI D3 5V supply |
| C165 C3 | K51 20DB/YL | ASD relay control |
| C165 C12 | A142 16DG/OR | ASD output sense |
| C165 C15 | K118 18PK/YL | Battery temp |
| C165 C19 | K31 20BR | Fuel pump relay control |
| C165 C30/C28 | D1/D2 | CCD bus |
| C165 C29/C27 | D20/D21 | SCI |

## 10. Grounds (locations from 8W-15; exact fastener = 8W-90)
| Ground | Location | Key circuits |
|---|---|---|
| G101 | battery neg cable | Z0 6BK (4.0L) |
| G102 | battery neg cable | Z0 8BK |
| G103 | generator case | Z0 8BK (4.0L) |
| G104 | front end | lamps, wiper, washer, rad fan |
| G105 | engine/trans harness | TCM D7, P/N switch gnd, horn, etc. |
| G106 | instrument panel | cluster, overhead console, ABS |
| G107 | **engine comp (right rear of engine gang ground)** | **PCM A31/A32 (Z12)** — loss = no start |
| G108 | O2/DLC | O2 heaters, DLC pin 5 |
| G201 | behind I/P | many interior |
| G301 | rear body | **fuel pump ground (S307)** |

Battery negative → G101 (6BK) + G102 (8BK); generator case G103 (8BK). No battery-neg-to-body strap shown in 8W-15 (verify in 8W-90 / physically).

## 11. Park/Neutral position switch (C133, AW4)
| Pin | Circuit | Function |
|---|---|---|
| A | F12 18DB/WT | Fused ignition RUN/START (from PDC Fuse 18) |
| B | T41 18BR/YL | **Starter relay coil 85** + PCM P/N sense |
| C | Z1 18BK | Ground → G105 |
| H | T506 18LG/BK | 1-2 gear sense → TCM C8 |
| G | T507 18GY/BK | Drive gear sense → TCM C9 |

## 12. Ignition switch (C224)
| Pin | Circuit | Function |
|---|---|---|
| 1 | A41 14YL | START output (starter relay coil) |
| 2 | A21 12DB | RUN/START output (ASD+FP relay coils, PCM A2) |
| 4 | A1 12RD | B+ feed (from PDC Fuse 8) |
| 7 | A1 12RD | B+ feed |
(also A38 12DB = RUN, A48 12VT = ACC)

## 13. Key "hot at all times" (battery-fed, key OFF) feeds — short-test targets
A0 6RD (battery→starter/PDC), PDC Fuse 3→A4 (starter relay 30), Fuse 6→A14 (PCM/TCM keep-alive, FP relay contact), Fuse 20→A18 (ASD contact), Fuse 1→A0/A11 (charge link). Everything off these is live with key OFF.

## 14. Air conditioning (A/C) — uAEFI native control

The uAEFI controls A/C through rusEFI's native A/C controller. Source: FSM 8W-42.

### Stock circuit — how the PCM did it

- A/C-heater control switch in **A/C or defrost** connects circuit **C7** (12V, fuse 5 via A48) to **C90** (A/C *select* → PCM C23).
- C90 feeds the **A/C cycling switch** (evaporator freeze protection) → **low-pressure switch** → **C21** (A/C *request* → PCM C22). Circuit Z1 grounds the cycling switch. So C21 = 12V only when A/C/defrost is selected **and** refrigerant pressure is adequate.
- On request, the PCM grounded **C13** (C1) to energize the A/C clutch relay (coil fed by F12 from PDC fuse 18, RUN/START); contacts connect A17 (fuse 10) → C3 → case-grounded clutch.
- The PCM also grounded **C27** (C2) to run the radiator fan relay (4.0L), connecting F141 (fuse 15) → C25 → fan motor.

### uAEFI connection map

| Function | Stock PCM pin | Circuit | uAEFI pin | Notes |
|---|---|---|---|---|
| A/C request | C165 C22 | C21 14DB/OR | **D10** (A/C Request / BUTTON2) | 12V switch-to-12V; D10 is 12V-tolerant, 10K pulldown holds it LOW when open |
| Clutch relay | C165 C1 | C13 20DB/OR | **B17** (LS3) | low-side grounds relay coil (other side = F12) |
| Radiator fan relay | C165 C2 | C27 20DB/PK | **B8** (LS_HOT2) | already wired as the fan output |
| A/C select | C165 C23 | C90 14LG | — | **left unconnected** (redundant: C21 is the pressure-gated version of C90) |

### Tune (apply_tune.py)

- `acSwitch = D10`, `acSwitchMode = DEFAULT` (active-high 12V request).
- `acRelayPin = B17`, `acRelayPinMode = default` (active = grounded = relay on).
- `enableFan1WithAc = yes` — radiator fan runs whenever A/C is engaged (matches stock).
- Existing safety limits kept: `maxAcRpm = 5000`, `maxAcClt = 100`, `maxAcTps = 75`, `acDelay = 0.5`.
- `acPressure_hwChannel = NONE` — no analog pressure sensor; **the low-pressure switch stays in hardware**, so low refrigerant simply never pulls C21 high and the clutch never engages.

### Notes

- **Hardware failsafe:** low-refrigerant protection is preserved — if the low-pressure switch opens, C21 goes low and the clutch can't engage. No firmware pressure logic needed.
- rusEFI also blocks A/C below 500 rpm (`engineTooSlow`), so no clutch load during cranking.
- The cycling switch opens/closes with evaporator temperature, so C21 (and thus the clutch) cycles normally; the fan follows via `enableFan1WithAc`.
