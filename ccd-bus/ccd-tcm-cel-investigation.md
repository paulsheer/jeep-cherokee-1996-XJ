# CCD bus → AW4 TCM fault → check-engine light

Feasibility investigation. Goal: read the AW4 transmission control module's fault
status over the Chrysler vehicle bus and light the check-engine light, so a
transmission problem is not silently ignored now that the stock PCM (which used
to drive the CEL) is gone.

## Bottom line

Possible, but the original premise needs two corrections before any circuit is
designed:

1. **It is not CAN.** The '96 Cherokee has no CAN bus. The proprietary Chrysler
   network is **CCD** (Chrysler Collision Detection).
2. **The bus is bidirectional**, and the TCM already expects a PCM that no
   longer exists. So the transmission is likely already in a limp state caused
   by the swap itself, independent of any real fault.

## 1. It is CCD, not CAN

- **Physical:** two-wire differential twisted pair — `CCD+` (circuit **D1**,
  Violet/Brown) and `CCD−` (circuit **D2**, White/Black). Not single-ended TTL,
  not CAN (different transceiver, voltages, and protocol).
- **Rate:** 7,812.5 baud (non-standard).
- **Idle bias:** ~2.5 V on each wire, ≈0.02 V differential. A module signals by
  pulling the pair ~0.1 V apart.
- **Consequence:** the uAEFI spare UART cannot connect to these wires directly.
  A CCD receiver / differential comparator is needed to convert the ~0.1 V
  differential swing to TTL first. A CAN transceiver will not work.

### Local wiring already documented

From `oem-pins.txt` (C165 is the engine-harness bulkhead connector at the ECU):

| Pin       | Circuit       | Function        | Current state |
|-----------|---------------|-----------------|---------------|
| C165-C28  | CCD (D1/D2)   | CCD data bus    | unused        |
| C165-C30  | CCD (D1/D2)   | CCD data bus    | unused        |
| C165-C27  | SCI (D20/D21) | SCI diag bus    | unused        |
| C165-C29  | SCI (D20/D21) | SCI diag bus    | unused        |

`can-wiring.txt` lists C101 pins 30/20 as "CAN-H"/"CAN-L" — on this truck these
are almost certainly the CCD bus wires (D1/D2) mislabeled as CAN, since there is
no real CAN bus on a '96 XJ. Worth verifying against the wire colors
(Violet/Brown = D1, White/Black = D2) before tapping.

## 2. The bus is bidirectional — the TCM expects a PCM that is gone

The AW4 TCM and the (now-removed) PCM talk both ways over CCD. The TCM receives
engine RPM / load / throttle from the PCM and sends back shift status, torque
request, and a MIL request.

- With the PCM gone and the uAEFI (which does not speak CCD) in its place, the
  TCM sets **P1694 "No CCD message from PCM"** after ~20 s.
- It then enters a limp strategy: no torque-converter lockup, possibly starts in
  2nd/3rd, no 4th.
- So the transmission "problem" this project is trying to detect is likely
  **already happening as a baseline**, caused by the swap, not a genuine fault.
  Confirm on the truck first (check TC lockup and whether it starts in 1st).

## 3. How the TCM actually reports faults

- The specific DTCs live **inside the TCM**; the bus does not continuously
  broadcast them.
- The TCM requests the MIL over CCD (an EATX message). The PCM then sets
  **P0700** and lights the CEL. The actual transmission code stays in the TCM.
- Reading the specific code requires an active DRB-III-style diagnostic query
  (bidirectional request/response), not passive sniffing.
- So there is a bus signal meaning "trans fault → light the CEL", but the
  specific code needs active querying.

## Feasibility: four layers to build

1. **Electrical** — CCD → TTL receiver (differential, high-impedance so it does
   not disturb bus bias/termination).
2. **Bit-level** — 7,812.5 baud is non-standard; CCD framing/arbitration is not
   plain 8N1 UART, so it is usually decoded with a timer/bit-bang or a
   carefully-configured UART. Proven territory: the open-source ChryslerScanner
   does exactly this on a small MCU.
3. **Protocol** — need the AW4 TCM's CCD message map (which byte is the
   MIL-request / fault-status bit).
4. **Optional but likely necessary** — send PCM-emulation messages so the TCM
   stops throwing P1694 and locks up the converter correctly.

## Recommended architecture (three paths, increasing ambition)

1. **Fastest / most robust (recommended):** dedicated small MCU (Arduino Nano /
   STM32) + CCD transceiver, running the existing open-source CCD decode code,
   watching for the TCM's MIL-request, driving the CEL directly. Fully decoupled
   from the uAEFI, reuses proven code, one wire to the lamp.
2. **Integrated:** uAEFI spare UART + CCD receiver + custom rusEFI firmware to
   decode CCD and drive `malfunctionIndicatorPin`. One box, but a real firmware
   effort and the UART-vs-CCD framing mismatch must be handled in rusEFI.
3. **Complete:** add PCM-emulation transmit on top so the TCM behaves correctly
   (lockup, no P1694) plus MIL decode. Most work, but restores correct
   transmission behavior instead of just watching it limp.

## Open decision

Listen-only (surface faults) vs. also emulating the PCM (transmit) to restore
correct shifting/lockup. This choice determines whether transmit is needed,
which is the biggest fork in the design.

## Sources

- [Chrysler PCI Module-to-Module Bus Communication (ATSG)](https://atsg.com/files/tech-library/07-19.pdf)
- [CCD and PCI bus overview (AutoNerdz)](https://www.autonerdz.com/yabbfiles/Attachments/ccdandpci.PDF)
- [ChryslerScanner — open-source CCD/SCI scanner + user guide](https://github.com/laszlodaniel/ChryslerScanner)
- [Jeep XJ P1694 "No CCD message from PCM" (Cherokee Forum)](https://www.cherokeeforum.com/f2/p1694-no-ccd-message-pcm-aisin-transmission-201769/)
- [P0700 on 1996–2001 Cherokee (Go-Parts)](https://www.go-parts.com/garage/obd-p0700-jeep-cherokee-1984-2001)
- [rusEFI uAEFI wiki](https://wiki.rusefi.com/uaEFI/) and [malfunction_indicator.cpp source](https://svn.code.sf.net/p/rusefi/code/trunk/firmware/controllers/actuators/malfunction_indicator.cpp)
