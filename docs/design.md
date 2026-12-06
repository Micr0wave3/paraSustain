# paraSustain: DIY guitar sustainer (design)

Date: 2026-12-05

## Intent

Build a sustainer, a Sustainiac/Fernandes-style infinite-sustain system, for a humbucker guitar (LP/SG/HH)
from scratch instead of buying one. The deliverables are a KiCad schematic, a PCB ready for factory
assembly, the firmware, and build plans for the driver coil and the guitar wiring. The schematic must be
readable: every connection is a drawn wire, with no net labels and no power-port symbols.

## Decisions made with the owner

| Topic | Decision |
|---|---|
| Guitar | Humbucker guitar. The driver replaces the neck humbucker. |
| Neck position when off | Driver only, with no neck pickup. With the sustainer off you play the bridge pickup. |
| Guitar output | Passive. The board only listens to the bridge pickup through a high-impedance buffer, so a dead battery never silences the guitar. |
| Assembly | Factory assembly (JLCPCB/PCBWay): fine-pitch QFN parts are fine. |
| Power | 9 V battery, switched by a stereo (TRS) output jack. |
| Controls | On/off mini toggle, 3-way mode switch (fundamental / mix / harmonic), intensity pot, bi-color LED. |
| Architecture | RP2040 + PCM1808 24-bit ADC + MAX98357A I2S class-D amp. |

## Goals / non-goals / anti-goals

- **Goals:** strong, controllable sustain on all strings; fundamental, harmonic and mix modes; low cost (about $10 in
  parts per board); about 10 h on a 9 V alkaline; firmware is updatable over USB-C (drag-and-drop UF2); parameters
  can be tuned over USB serial without recompiling.
- **Non-goals (v1):** active guitar output, neck pickup emulation, polyphonic pitch tracking, Bluetooth/app control.
- **Anti-goals:** anything that degrades the guitar when the sustainer is off or the battery is dead; audible hiss or
  switching whine in the guitar output; a schematic that has to be read through net labels.

## Approaches considered

1. **RP2040 + PCM1808 ADC + MAX98357A I2S class-D (chosen).** An all-digital chain. Both audio chips are configured by
   pins, so there is no I2C register setup. One 12.288 MHz oscillator clocks all the audio parts at exactly 48 kHz.
   This option has the best battery life. Risk: class-D switching near the pickups. Mitigation: ferrite+cap output
   filter, a shielded twisted-pair driver cable, and the coil's own inductance (the ripple current is about 1 mA).
2. RP2040 + SGTL5000 codec + class-AB amp. No switching on the driver wires, but about 30% shorter battery life and an
   I2C codec init.
3. xcore.ai. Far more DSP than needed (the sustainer DSP uses under 10% of one RP2040 core), with a costlier chip and
   harder power and layout.

## System block diagram

```
 bridge pickup hot ──► buffer A (TLV9062, 2.2 MΩ in) ──► 4.99k/33k ×0.81 ─1µF─► PCM1808 VINR ┐
 aux input (option) ──► buffer B                      ──► 4.99k/33k ×0.81 ─1µF─► PCM1808 VINL ┤ I2S (PCM1808 = master)
                                                                                              ▼
 12.288 MHz XO ──► PCM1808 SCKI         BCK 3.072 MHz / LRCK 48 kHz ──► RP2040 PIO + MAX98357A BCLK/LRCLK
                                        DOUT ──► RP2040 ──► DIN ──► MAX98357A ──► FB+C filter ──► driver coil (≈6-8 Ω)
 pots / switches / LED ◄──► RP2040 GPIO/ADC          USB-C ◄──► RP2040 (UF2 flashing, serial tuning)
 9 V ─► Schottky ─► AP63205 buck 5 V ─► (amp, op-amp, ADC analog) ─► BAT54C OR (USB VBUS) ─► AP2112 3.3 V
                                                                     ─► RP2040, flash, ADC digital, XO
```

## Circuit details

**Power**
- J1 battery (+9 V, GND). The guitar's stereo jack ring switches the battery negative, as in standard active-pickup
  wiring.
- Reverse protection: 1N5819WS Schottky. Input 10 µF/25 V.
- 5 V: AP63205WU buck (1.1 MHz, PFM at light load), 4.7 µH (4×4 mm), 2× 22 µF out, 100 nF bootstrap, EN tied to
  VIN, FB to VOUT (fixed-output part). It feeds the MAX98357A, the op-amp and the ADC's analog side.
- 3.3 V: AP2112K-3.3 LDO fed from 5 V **or** USB VBUS through a BAT54C dual diode. With only USB plugged in, the
  digital side runs (flashing and tuning); audio needs the battery. Nothing back-feeds the buck.
- The PCM1808's analog supply (VCC, 4.5-5.5 V) comes off the 5 V buck through a ferrite bead (FB1), with
  10 µF + 0.1 µF at the pin. Its digital side (VDD) runs on 3.3 V.
- Battery voltage sense: 100k/33k divider into RP2040 ADC3, for a low-battery warning on the LED.

**Input (two identical channels)**
- Pickup, then 100 nF AC coupling, then 470 kΩ, then the op-amp non-inverting input, biased to 2.5 V (VREF = 5 V/2,
  10 µF) through 2.2 MΩ. The pickup sees about 2.7 MΩ, so its tone is unaffected.
- The 470 kΩ is there for the unpowered case: with the battery dead or removed, the op-amp's input clamps at about
  ±0.5 V. Through 470 kΩ a 2 V pickup peak pushes only about 3 µA into them, roughly a volume pot's load. The
  original 1 kΩ would have passed 1.5 mA and clipped the passive output. (Changed in the final review.)
- TLV9062 rail-to-rail op-amp on 5 V, unity-gain buffer, so a ±2.4 V swing is available.
- ADC input network: 4.99 kΩ series, 33 kΩ to GND, 1 µF series into VINx, 180 pF C0G at the pin. With the
  PCM1808's own 60 kΩ input behind the 1 µF this gives ×0.81, so its full scale (0.6 × VCC = 3.0 Vpp at the pin)
  equals ±1.85 V at the op-amp output, the same as the CS5343 it replaced (which was ÷2 into 1.85 Vpp). That covers
  hot humbucker peaks, and the firmware's levels are unchanged.
- The bridge pickup is tapped at its hot lead, before the volume pot, so the sustainer doesn't follow the volume
  knob. The aux channel is optional (for example the bridge coil split, or a future second pickup).

**ADC: PCM1808 (TSSOP-14)**
- It replaces the Cirrus CS5343 of the first revision: in December 2026 LCSC listed the CS5343 (C323607) as not
  available, and every CS5343/CS5344 variant as out of stock or discontinued. The TI PCM1808PWR (C55513, about 42,000 in stock) is the nearest part that
  keeps the design as it was: set up entirely by pins (no I2C), I2S clock master from a 256 × fs master clock,
  24-bit I2S out with a 64 × fs bit clock. The firmware and its PIO programs are unchanged. What differs: a 5 V
  analog supply, a larger package, and 60 kΩ inputs with a 3 Vpp full scale (hence the 33 kΩ, above). The symbol is
  in the project library `hardware/paraSustain.kicad_sym` (KiCad ships none).
- Supplies per the datasheet's layout guidelines: VCC = 5 V analog through FB1, 10 µF + 0.1 µF; VDD = 3.3 V,
  1 µF + 0.1 µF next to the plane's bulk capacitance; VREF (0.5 × VCC) 10 µF + 0.1 µF. AGND and DGND both go
  straight to the ground plane under the chip.
- Mode pins: MD0 = MD1 = 3.3 V selects master mode with SCKI = 256 × fs; FMT = GND selects I2S. 12.288 MHz gives
  fs = 48.000 kHz, BCK = 64 × fs. The datasheet wants the mode pins set before power-up, which hard ties are.
  There is no supply-sequencing rule: its power-on reset watches VDD only.
- SCKI comes from a 12.288 MHz 3.3 V CMOS oscillator (3.2×2.5 mm) through a 33 Ω series resistor. Its EN pin is
  tied to 3.3 V, so the oscillator and the ADC keep running while the sustainer is switched off (a few mA more
  standby current, see the power budget) in exchange for a simpler, more readable schematic.

**Amplifier: MAX98357A (TQFN-16)**
- VDD = 5 V with 10 µF + 0.1 µF. BCLK/LRCLK are shared with the PCM1808 outputs; DIN comes from the RP2040.
- SD_MODE is driven directly by a RP2040 GPIO: high selects the left channel (the firmware sends mono on both slots),
  low shuts the amp down. The internal 100 kΩ pull-down keeps the amp off during reset.
- GAIN_SLOT is left unconnected: 9 dB, which already reaches full output on 5 V from a full-scale I2S signal.
- Output: each leg gets a ferrite bead (0603) plus 1 nF to GND, for EMI. J3 (2-pin) carries DRV+ and DRV−; the
  driver cable's shield goes to J4 pin 1 (GND), so it is grounded at the board end only.

**RP2040 core** (per Raspberry Pi "Hardware design with RP2040")
- W25Q16JV 2 MB QSPI flash (SOIC-8 150 mil, W25Q16JVSNIQ); 12 MHz crystal (3.2×2.5 mm), 15 pF load caps, 1 kΩ on XOUT.
- A 100 nF capacitor on every IOVDD/DVDD pin, 1 µF on VREG_VIN and VREG_VOUT, 10 µF bulk.
- USB-C (HRO TYPE-C-31-M-12): 5.1 kΩ on CC1/CC2, 27 Ω series on D+/D−, USBLC6-2SC6 ESD protection.
- BOOTSEL button (QSPI_SS to GND through 1 kΩ), RESET button (RUN to GND, 10 kΩ pull-up), 3-pin SWD footprint
  (not fitted). There is no on-board status LED: the guitar's bi-color LED does that job.

**Controls connector J4 (JST-PH 9-pin):** 1 GND, 2 SW_ON, 3 MODE_A, 4 MODE_B, 5 LED_G, 6 key (no wire),
7 POT wiper, 8 LED_R, 9 POT high end. Every switch, LED and wiper line has a 330 Ω series resistor (two resistor arrays, 4× and
2×): it protects the GPIOs from ESD on the guitar wiring and is the current limit for the LED. The switch inputs
use the RP2040 internal pull-ups and switch to GND. The pot's high end is fed from GPIO28 (driven high while
running), its low end goes to GND; the firmware averages the ADC reading, so there is no RC filter. The common
returns (switch commons, pot low end, LED common cathode) all go to J4 pin 1.

**RP2040 pin map:** GPIO2 ADC DOUT, GPIO3 BCK, GPIO4 LRCK (inputs: the PCM1808 is the clock master), GPIO12 amp
DIN, GPIO16 amp SD_MODE, GPIO22 SW_ON, GPIO23 MODE_A, GPIO24 MODE_B, GPIO25 LED_G (PWM4 B), GPIO26/ADC0 POT,
GPIO27 LED_R (PWM5 B), GPIO28 POT high end, GPIO29/ADC3 battery sense. The pins were picked so that each block
lines up with its GPIOs on the schematic.

**Connectors:** J1 battery (PH-2: +9 V, GND), J2 pickups (PH-4: GND, bridge hot, aux hot, GND), J3 driver (PH-2),
J4 controls (PH-9), J5 SWD (1.27 mm 3-pin footprint, not fitted), USB-C.

## Power budget (estimate)

3.3 V side ≈ 40 mA (RP2040 at 125 MHz about 25 mA, PCM1808 digital about 6 mA, XO about 3 mA, flash about 3 mA);
the PCM1808's analog side adds about 9 mA on 5 V. Amp average about 0.15 W into the driver while sustaining. Total
from 9 V ≈ 55-65 mA sustaining, which is about 8-10 h on a 550 mAh alkaline. With the sustainer switched off but the
guitar plugged in (amp off, RP2040 slowed down, XO and ADC still running) it draws about 16 mA from the battery;
unplugging the jack switches everything off.

## PCB

- 4 layers: signal, GND, power (5 V / 3.3 V pours), signal. 67 × 40 mm, which fits an LP/SG control cavity.
  The reasons for 4 layers rather than 2 are in [how-it-works.md](how-it-works.md#5-why-the-board-has-4-layers-and-not-2).
- Mounting: four non-plated M3 holes 3.5 mm in from each edge, with a 3.3 mm-radius copper keep-out on every
  layer. No part's courtyard comes within 2 mm of the board edge, except the USB-C socket, which has to be flush
  with the edge for a plug to fit (the owner's call).
  1.6 mm FR4, JLCPCB 4-layer default rules (0.127 mm track/space, 0.3 mm vias).
- Zones: the analog input plus PCM1808 sit at one end, away from the buck and the class-D output; the buck is at the
  opposite end from the pickup inputs; the RP2040 and flash are in the middle.
- All SMD parts on the top side; connectors are through-hole JST-PH. Outputs: Gerbers, drill files, BOM with
  manufacturer and LCSC part numbers, and a pick-and-place (CPL) file.

## Firmware (C, Pico SDK)

- PIO program 1: I2S slave receiver (waits on SCLK edges, frames on LRCK) for SDOUT. PIO program 2: I2S slave
  transmitter clocked by the same SCLK and LRCK into DIN. Both run through DMA ping-pong buffers of 32 samples
  (0.67 ms).
- DSP chain at 48 kHz in fixed point (Q31/Q15):
  input DC-block → band-limit (HPF 70 Hz, LPF about 2.5 kHz to stop direct driver-to-pickup squeal) → mode shaping
  (fundamental: in phase; harmonic: inverted + high-pass emphasis; mix: blend) → envelope-follower AGC (target level
  set by the intensity pot, gain capped, attack/release tuned) → noise gate → phase-lead filter that cancels the
  driver coil's L/R lag → soft limiter → out.
- Controls: on/off switch (amp and XO shut down when off), mode switch, intensity pot, LED colors (green =
  fundamental, red = harmonic, amber = mix, blinking = low battery).
- USB CDC serial console: get/set every DSP parameter, polarity flip, and save to flash.
- First-run helper: a "polarity test" command tries both drive polarities and reports which one grows the string
  amplitude, because the coil wiring polarity can't be known in advance.

## Driver coil (build plan)

- Humbucker-size base (about 70 × 38 mm mounting). The core is a mild-steel blade 52 × 3 × 10 mm (cut from
  10 × 3 mm flat bar, so it reaches through both 1 mm flanges), with two 20 × 5 × 2 mm neodymium bar magnets
  underneath, same pole up, to bias the field. The bias magnet is mandatory: without it the string would be
  driven at twice the frequency.
- Winding: 200 turns of 0.28 mm enamelled copper (29 AWG), 25 per layer × 8 layers, about 24.5 m: 6.8 Ω DC and an
  estimated 1.7–2.6 mH (0.25 mm also works, at about 8.5 Ω). The reasoning (ampere-turns per watt ∝ √(window
  area)) is in the build doc, so the coil can be adapted to the bobbin you have.
- Mount it with the blade top about 2–2.5 mm below the strings (held at the last fret). Use a shielded twisted pair
  to the cavity, with the shield grounded at the board only.

## Left to the builder (my calls, flagged)

- Exact pin-to-GPIO mapping: chosen for a readable schematic (see the RP2040 pin map above); PIO and PWM make any
  pin work for these functions, so the PCB router lives with it.
- LCSC part numbers: looked up for every MPN (December 2026) and written into the BOM; the 12.288 MHz oscillator
  became an SCTF SX3M12.288B10F20TNN (same pinout) because the Abracon part was out of stock. You still
  confirm stock at order time.
- DSP default constants: set from first principles; the final values need tuning on the real guitar over the USB
  console.

## Risks / unverified

- Class-D EMI into the guitar signal path. Mitigations are listed above; the fallback is to reduce the amp gain or
  add an LC filter on the driver leads.
- Driver-to-bridge-pickup magnetic bleed (every sustainer has this). The bridge humbucker's hum-cancelling helps;
  firmware band-limiting helps.
- Firmware has not run on hardware yet. It compiles with no warnings (Pico SDK 2.3.1, arm-none-eabi-gcc 16.1), and
  its DSP and I2S PIO logic pass Python model tests.
