# How paraSustain works

This document explains the driver coil you wind yourself (with the numbers worked out), how the circuit works block
by block, and what every connector and button on the board is for. Ordering, wiring and tuning steps are in
[build-guide.md](build-guide.md). The design decisions are in [design.md](design.md).

---

## 1. The idea in one paragraph

A guitar string keeps ringing only while something puts back the energy it loses. paraSustain listens to the string
through the **bridge pickup** and turns that signal into a magnetic push from the **driver coil** in the neck position.
The push has the same frequency as the string, so every cycle adds a little energy. This is the same thing that
happens when a loud amp makes a note feed back, but without the amp:

```
 string ──► bridge pickup ──► buffer ──► ADC ──► RP2040 (DSP) ──► class-D amp ──► driver coil ──┐
   ▲                                                                                              │
   └──────────────────────────────── magnetic force on the string ◄─────────────────────────────┘
```

Two things make it controllable rather than a howl:
- An **automatic gain control** (AGC) holds the string at a set loudness instead of letting the loop grow until it
  clips. The intensity knob sets that loudness.
- **Phase control** sets which vibration gets fed:
  - In phase, the fundamental sustains.
  - Inverted, the fundamental is damped. A harmonic whose motion is reversed between the bridge pickup and the neck
    driver (it has a node between them) is then pushed in step, so it blooms. That is the harmonic mode.

---

## 2. The driver coil

### What to build

| Part | Specification |
|---|---|
| Core | Mild-steel blade, 52 × 3 × 10 mm (length × thickness × height): a 52 mm piece of 10 × 3 mm flat bar. It reaches through both bobbin flanges. |
| Bias magnet | Two neodymium bars, 20 × 5 × 2 mm, N35 or stronger, magnetised through the 2 mm, glued under the blade with the **same pole up** |
| Bobbin | Tube around the blade with a 0.5 mm wall (hole 52.2 × 3.2 mm), two flanges 70 × 12 × 1 mm, 8 mm of winding height between them |
| Wire | 0.28 mm enamelled copper ("magnet wire", 29 AWG) |
| Turns | **200**: 25 turns per layer, 8 layers, about 2.5 mm deep per side |
| Wire used | ≈24.5 m (mean turn ≈123 mm). Buy at least 30 m: a 50 g reel of 0.28 mm holds about 90 m. The winding weighs about 14 g. |
| DC resistance | **6.8 Ω** at 20 °C, 7.4 Ω warm (40 °C). Accept 6.5–7.3 Ω. |
| Inductance (estimate) | **1.7–2.6 mH** with the steel blade. Measure it if you can. |
| Finished size | ≈58 × 9 mm winding on the 70 × 12 mm bobbin; about 13.5 mm tall with the magnets and a 1.5 mm base plate |
| Lead | Shielded twisted pair to the control cavity, shield connected at the board end only (J4 pin 1) |

Count the turns as you wind. You cannot check the resistance while winding, because the wire still on the reel is
part of what the meter measures. Once the coil is cut from the reel, its resistance tells you the turn count if you
lost it: about 0.034 Ω per turn.

Drawings and step-by-step instructions are in `docs/paraSustain-guide.pdf`, section 6.

### How these numbers were worked out

**1. Force comes from ampere-turns.**
- The force on a steel string is proportional to the coil current I times the number of turns N.
- For a fixed power P, more turns of thinner wire raise the resistance, so the current drops by the same factor.
  Worked through:

  N × I = √(P × k × A / (ρ × ℓ))

  where A is the winding window, k the copper fill (about 0.5 for neat hand winding), ρ copper's resistivity and
  ℓ the mean length of one turn. **The wire gauge drops out.** Only a bigger window buys more force per watt.
- So the gauge is chosen to suit the amplifier, not the force. The MAX98357A runs from 5 V, so it is
  voltage-limited: a lower resistance takes more power from the same voltage. Its minimum load is 4 Ω. 6–8 Ω is the
  balance between drive and battery life. With this window, 0.28 mm wire lands at 6.8 Ω.

**2. Fitting the window.**
- The window is 8 mm high and 3 mm deep. Enamelled 0.28 mm wire is about 0.31 mm across, so a layer holds
  8 / 0.31 = 25 turns.
- 8 layers give 200 turns and 2.5 mm of depth, leaving 0.5 mm spare for neat winding and insulation.

**3. Wire length and resistance.**
- The tube around the blade is 53.2 × 4.2 mm (blade, 0.1 mm clearance and 0.5 mm wall each side). A turn's length
  grows from about 116 mm (first layer) to 129 mm (last layer), 123 mm on average.
- 200 turns × 123 mm = 24.5 m.
- Copper area: π × 0.28² / 4 = 0.0616 mm².
- R = 0.0172 Ω·mm²/m × 24.5 m / 0.0616 mm² = **6.8 Ω**. Copper gains 0.39 % per °C, so it reads about 7.4 Ω warm.

**4. Inductance (an estimate, not a measurement).**
- Air-core part: the mean turn is a 55.7 × 6.7 mm rectangle with rounded corners. Grover's formula for a
  rectangular loop, with the winding's cross-section as the conductor, gives 20 nH per turn², so
  200² × 20 nH ≈ **0.8 mH** without the core.
- The steel blade raises this, but not by its full permeability. It is short along the coil's axis (10 mm)
  compared with its 52 mm length, so it acts with an effective permeability of only 4–7. It also fills about 40 %
  of the coil's area. Together: L ≈ **1.7–2.6 mH**.
- The bias magnets saturate the steel slightly, which pulls the real value toward the low end.

**5. What the inductance does, and how the firmware handles it.**
- Above the corner frequency R / (2πL), about 420–640 Hz, the coil's reactance starts to dominate. The current then
  lags the drive voltage and falls with frequency. With R = 6.8 Ω and L = 2 mH:

  | Note | Frequency | Coil impedance | Current lag | Current at 1 V rms |
  |---|---|---|---|---|
  | Low E | 82 Hz | 6.9 Ω | 9° | 144 mA |
  | G string | 196 Hz | 7.3 Ω | 20° | 137 mA |
  | High E | 330 Hz | 8.0 Ω | 31° | 125 mA |
  | High E, 12th fret | 659 Hz | 10.7 Ω | 50° | 93 mA |
  | 1 kHz | 1000 Hz | 14.3 Ω | 61° | 70 mA |

- The firmware's **phase-lead filter** (`lead_hz`) cancels most of that lag. Its zero sits at R / (2πL).
- The default 560 Hz matches about 6.8 Ω and 1.9 mH. If you measure your coil, set
  `lead_hz` = R / (2π × L), for example 6.8 / (2π × 0.002) ≈ 540 Hz.

**6. Current, force and battery drain.**
- Typical sustaining needs only about 0.05–0.15 W in the coil. That is 85–148 mA rms, or 17–30 ampere-turns.
- Before clipping, the amp can deliver about 3 V rms into the coil: roughly 90 ampere-turns on the low strings and
  55 at 660 Hz. That is plenty of headroom.
- Each 0.1 W in the coil costs about 15 mA from the 9 V battery, after the buck converter's and the class-D amp's
  losses.

**7. The bias magnet is not optional.**
- The force on steel goes with the square of the field. With the coil alone, a current of frequency f pulls on the
  string twice per cycle: the string gets pushed at 2f and does not sustain.
- With a steady magnet field B₀ under the alternating coil field b, the force goes as (B₀ + b)² = B₀² + 2B₀b + b².
  The 2B₀b term follows the current at the string's own frequency.
- Which pole faces up does not matter. Flipping it (or the coil wires) only flips the drive phase, and the
  `polarity test` command finds the right setting. But with two magnets, **both must have the same pole up**, or
  their fields cancel. Placed side by side, two magnets with the same face up push each other apart.

### Adapting to another bobbin

If you rewind an old humbucker bobbin or make a different size:
1. Measure the window: its height h, its depth per side b, and the mean turn length ℓ around the core.
2. Pick the wire so that a full window lands at **6–8 Ω**. Use turns N ≈ 0.8 × h × b / d², where d is the enamelled
   diameter, and R = 0.0172 × N × ℓ(m) / (π d_bare² / 4).
3. Never go below about 5 Ω cold. The amp's limit is 4 Ω, and the battery drain rises.
4. A bigger window always helps: twice the area gives about 1.4 × the push for the same battery drain.

### Building tips

- Wind in neat, tight layers, with a thin layer of tape between every two layers. A loose coil buzzes. Count the
  turns; measure the resistance only after cutting the wire from the reel.
- Pot the finished coil in paraffin wax or thin epoxy.
- Mount it in the neck humbucker ring with the top of the blade about 2 mm (treble side) to 2.5 mm (bass side)
  below the strings, held down at the last fret. The push falls off quickly with distance, but the strings must
  never touch it. If sustained low notes warble, lower it a little: the bias magnets pull on the strings too.
- Twist the two leads, run them in a shielded cable, and connect the shield only at the board (J4 pin 1).

---

## 3. The circuit, block by block

The schematic (`hardware/fab/paraSustain-schematic.pdf`) is laid out in the same blocks.

### Power

```
J1 +9 V ─► D1 ─► VIN ─► U1 buck ─► 5 V ─┬─► U5 amp, U3 op-amp, 2.5 V reference
                  │                     ├─► FB1 ─► U4 VCC (ADC analog)
                  │                     └─► D2 ┐
                  └─► R1/R2 ─► GPIO29       USB VBUS ─► D2 ┴─► U2 LDO ─► 3.3 V ─► RP2040, flash, crystal, Y2,
                     (battery sense)                                              U4 VDD (ADC digital)
```

- **D1 (1N5819WS)** blocks a battery connected backwards. A Schottky diode loses only about 0.3 V.
- **U1 (AP63205, 5 V buck)**: a 1.1 MHz switching regulator. It turns 9 V into 5 V at about 90 % efficiency, where a
  linear regulator would waste 45 % as heat. L1 (4.7 µH) and C4/C5 (2 × 22 µF) smooth its output; C3 is its
  bootstrap capacitor; C1/C2 decouple its input. EN is tied to VIN, so it runs whenever the battery is connected. At
  light load it switches to pulse-skipping to save power.
- **D2 (BAT54C)**: two diodes with a common cathode. They feed the 3.3 V regulator from **either** the 5 V rail or
  USB VBUS, whichever is higher, and stop either one feeding back into the other. This is how the digital side
  runs from USB alone for flashing and tuning.
- **U2 (AP2112K-3.3)**: a low-noise linear regulator for the 3.3 V rail. Every digital part runs from it.
- **FB1 (ferrite bead)** with C24/C25 gives the ADC's analog supply (VCC, 5 V) its own filtered branch off the buck,
  so switching and digital noise stay out of it.
- **R1/R2 (100 k / 33 k) and C8**: the battery-voltage divider into the RP2040's ADC (GPIO29). 9 V reads as 2.23 V.
  The firmware blinks the LED below 7.0 V and stops driving below 6.0 V.

The battery only connects while a cable is in the output jack (the stereo jack's ring switches the battery's
negative), exactly as on guitars with active pickups.

### Pickup input buffer (U3, TLV9062)

```
J2 pin 2 (bridge hot) ─► C10 100 nF ─► R10 470 k ─► U3A (+)   U3A out ─► R12 4.99 k ─┬─► C11 1 µF ─► PCM1808 VINR
                                         R11 2.2 M ─► 2.5 V                           R13 33 k          C12 180 pF
                                                                                       ▼ GND              ▼ GND
```

- **The pickup must not notice the board.**
  - U3A is a unity-gain buffer whose input sees about 2.7 MΩ: R10 in series plus R11 to the bias.
  - A volume pot loads the pickup with 250–500 kΩ, so the tone is unchanged.
- **C10** blocks DC. **R11** biases the op-amp input to mid-supply, 2.5 V from R18/R19 and C16, so the signal can
  swing both ways on a single 5 V supply.
- **R10 (470 kΩ) protects the guitar when the board is off.**
  - With no battery, the op-amp's input protection diodes conduct above about ±0.5 V.
  - Through 470 kΩ, a loud 2 V pickup peak pushes only a few µA into them. Your passive output does not clip or dull,
    even with a dead battery.
- **R12/R13**, together with the ADC's own 60 kΩ input, scale the signal by 0.81. The ADC's full scale is 3 V
  peak-to-peak at its pin (0.6 × its 5 V supply), so it clips at ±1.85 V at the op-amp: about a hot humbucker's
  peaks.
  - **C11** couples the signal into the ADC, which sets its own input bias.
  - **C12** (180 pF C0G) and R12 form a small filter right at the pin against high-frequency junk.
- **U3B, C13, R14, R15, R16, R17, C14, C15** are an identical second channel for the AUX input (J2 pin 3) into VINL.
  It is optional: the stock firmware listens to the bridge channel.

### ADC (U4, PCM1808) and the audio clock (Y2)

- **Y2** is a 12.288 MHz oscillator. 12.288 MHz = 256 × 48 kHz, so every audio clock divides down from it exactly.
  R22 (33 Ω) damps ringing on its output; C26 decouples it.
- **U4** is a 24-bit stereo audio ADC (TI PCM1808). It is configured by pins, so there is no software setup:
  - MD0 and MD1 (pins 10, 11) tied to 3.3 V select **master mode** with a 256 × fs master clock. The PCM1808
    generates the bit clock (BCK, 3.072 MHz) and frame clock (LRCK, 48 kHz) itself.
  - FMT (pin 12) tied to ground selects standard I2S.
- Those two clocks go to both the RP2040 (GPIO3, GPIO4) and the amp. The whole audio chain therefore runs on one
  clock, with no sample-rate drift between input and output.
- The samples come out on DOUT to GPIO2.
- It has two supplies: VCC (5 V, analog) through FB1 with C24/C25, and VDD (3.3 V, digital) with C22/C23. C20/C21
  decouple VREF, its internal mid-scale reference (2.5 V).
- It replaced the CS5343 of the first revision, which LCSC no longer stocks (see design.md).
- On USB power alone its analog side, like the op-amps and the amp, has no 5 V, so there is no audio.

### The brain (U6, RP2040) and its support parts

- **U6, RP2040**: a dual-core 133 MHz microcontroller with no internal flash.
  - Its **PIO** blocks act as an I2S receiver and transmitter, slaved to the ADC's clocks.
  - One core runs the DSP; the other runs the controls, LED and USB console.
- **U7 (W25Q16JV)**: 2 MB QSPI flash that holds the firmware and your saved settings.
  - **R42** (10 kΩ) keeps its chip-select inactive during power-up.
- **Y1 (12 MHz crystal)**, with C53/C54 (15 pF load capacitors) and R40 (1 kΩ drive limiter), clocks the RP2040
  and its USB.
- **Decoupling.** C40–C52 are a 100 nF capacitor on every supply pin, plus 1 µF on the internal core regulator's
  input and output.
  - The RP2040 makes its own 1.1 V core voltage (VREG_VOUT).
- **USB-C (J6)** for firmware updates and the tuning console:
  - **R44/R45 (5.1 kΩ on CC1/CC2)** tell any USB-C charger or computer that this is a device, so it turns on 5 V.
    Without them, a USB-C to USB-C cable supplies nothing.
  - **R46/R47 (27 Ω)** are the series resistors that the RP2040's USB pins need.
  - **U8 (USBLC6-2SC6)** clamps ESD on the data lines and VBUS. The USB port sits in the guitar's cavity, where you
    plug things in with your hands.

### The DSP (firmware)

The chain, per sample at 48 kHz:

1. **Band limit.** DC block, then a high-pass at `hpf_hz` (70 Hz), then a second-order low-pass at `lpf_hz`
   (2.5 kHz). It removes rumble, and stops the driver feeding back into the pickup at high frequencies (squeal).
2. **Mode shaping.**
   - **Fundamental**: the signal as is.
   - **Harmonic**: inverted and high-passed at `harm_hz` (300 Hz), +6 dB.
   - **Mix**: the band plus its high-passed part.
3. **AGC.** Gain = target / string level.
   - The intensity knob sets the target, up to `target_db`.
   - The gain is capped at `gain_max_db`, and it rises and falls at `attack_ms` / `release_ms`.
4. **Noise gate.** Below `gate_db` at the pickup, the drive fades out. A resting string is not amplified into
   hiss, and when you mute the strings the sustain stops.
5. **Phase lead** at `lead_hz`. It cancels the coil's lag (see the coil section).
6. **Soft limiter** at `limit_db`, then **polarity** (+1 or −1), then out to the amp.

All of these can be changed live over the USB console. `save` stores them in flash.

### Driver amplifier (U5, MAX98357A)

- **A class-D amplifier with a digital (I2S) input.** It takes the RP2040's samples on DIN (GPIO12) and the shared
  SCLK/LRCK, and drives the coil in bridge mode directly from the 5 V rail.
  - No DAC or analog volume stage is needed.
  - It is about 85–90 % efficient, which is where most of the battery life comes from.
- **SD_MODE** is driven by GPIO16.
  - High: the amp plays the left channel; the firmware sends the same mono signal on both.
  - Low: the amp shuts down, drawing under 1 µA.
  - Its internal pull-down keeps the amp off while the RP2040 boots.
- **GAIN_SLOT** is left open, which selects 9 dB gain. That is enough to reach full output on 5 V.
- **FB2/FB3 (ferrite beads) and C32/C33 (1 nF)** filter the amp's fast switching edges (hundreds of kHz and their
  harmonics) before they reach the coil cable. Together with the shielded twisted pair, they keep switching hash out
  of the guitar's signal.
  - The coil's own inductance smooths the current: the ripple through it is only about 1 mA.
- C30 (10 µF) and C31 (100 nF) decouple its supply.

### Controls (J4)

- The switches, selector and pot plug into J4 (pinout below).
- Every input and LED line passes through a 330 Ω resistor in **RN1/RN2** (resistor arrays).
  - They protect the RP2040's pins from static on the guitar wiring.
  - They set the LED current: about 4–5 mA, PWM-dimmed by `led_pct`.
- The switch inputs use the RP2040's internal pull-ups, so a closed switch reads low.
- The pot's top end is fed from GPIO28 (J4 pin 9, directly, since it is a supply and not a signal). Its wiper is read
  by the ADC on GPIO26.

---

## 4. Connectors, buttons and "jumpers"

**The board has no jumpers or solder bridges to set.** Every setting that other boards put on a jumper is either
fixed in the schematic or a firmware parameter:

| What | How it is set | Where to change it |
|---|---|---|
| ADC master mode, 48 kHz, I2S | U4's MD0/MD1 tied to 3.3 V, FMT to GND | Fixed |
| Amp gain 9 dB, channel | GAIN_SLOT open, SD_MODE from GPIO16 | Fixed (gain), firmware (on/off) |
| Drive polarity, mode override, filters, AGC, gate, LED brightness | Firmware parameters | USB console: `set`, then `save` |

Everything labelled **J** is a **connector**:

| Ref | Type | Pins | Connects to |
|---|---|---|---|
| **J1** | JST-PH 2-pin | 1 = +9 V, 2 = GND | 9 V battery snap. GND also goes to the output jack's sleeve; the jack's ring switches the battery's minus. |
| **J2** | JST-PH 4-pin | 1 = GND, 2 = BR (bridge pickup hot), 3 = AUX (optional second input), 4 = GND | Bridge pickup hot, tapped **before** the volume pot, plus its ground |
| **J3** | JST-PH 2-pin | 1 = DRV+, 2 = DRV− | The driver coil's two wires. Swapping them only flips the polarity setting. |
| **J4** | JST-PH 9-pin | 1 = GND (commons and coil-cable shield), 2 = on/off switch, 3 = MODE_A, 4 = MODE_B, 5 = LED green, 6 = key (no wire), 7 = intensity pot wiper, 8 = LED red, 9 = pot top end | The controls |
| **J5** | 3 pads, 1.27 mm (not fitted) | 1 = SWCLK, 2 = SWDIO, 3 = GND | Debug port for a hardware debugger (for example a Raspberry Pi Debug Probe). Not needed: the firmware is updated over USB. |
| **J6** | USB-C | — | Firmware updates (drag-and-drop UF2) and the tuning console. Powers the digital side only; the drive needs the battery. |

Mode selector logic on J4:

| MODE_A (pin 3) | MODE_B (pin 4) | Mode | LED |
|---|---|---|---|
| closed | open | Fundamental | green |
| open | closed | Harmonic | red |
| both closed, or both open | | Mix | amber |

**Buttons:**
- **SW2 BOOTSEL**: hold it while pressing SW1 (or while plugging in USB) and the board appears on the computer as a
  USB drive named `RPI-RP2`. Copy a new `parasustain.uf2` onto it to update the firmware. The `bootsel` console
  command does the same without opening the cavity.
- **SW1 RESET**: restarts the RP2040. Your saved settings are kept.

**Mounting holes H1–H4**: four 3.2 mm (M3) holes, 3.5 mm in from each edge (centres 60 × 33 mm apart), with no
copper around them on any layer. See build guide section 5 for how to mount the board.

---

## 5. Why the board has 4 layers and not 2

A 2-layer version would be possible, but worse in the ways that matter for a sustainer:

1. **The RP2040 escape.**
   - The RP2040 is a 7 × 7 mm QFN with 56 pins at 0.4 mm pitch. Only one 0.2 mm track fits between its pads.
   - On 2 layers, every signal and the core supplies (VREG_VOUT 1.1 V and the 3.3 V pins) must also find a way out
     on the same two layers, around the flash and crystal that have to sit within a few mm.
   - With GND and 3.3 V as inner planes, the supply pins just drop a via, and both outer layers are free for signals.
2. **A solid ground under the audio.**
   - The board mixes a 24-bit ADC listening to a guitar pickup (microvolts matter) with a 1.1 MHz buck converter and
     a class-D amp switching amps of current.
   - An unbroken ground plane directly under everything (In1.Cu) gives every return current a short path right
     under its own trace. Switching currents stay in their corner and don't flow under the ADC input.
   - On 2 layers the ground is cut up by traces, and those return currents wander.
3. **A low-impedance 3.3 V supply.** A whole plane for 3.3 V (In2.Cu), closely coupled to the ground plane above it,
   acts as a distributed decoupling capacitor and has almost no inductance. The RP2040 and the ADC get a stiff supply.
4. **USB.** The USB data pair wants a continuous reference plane under it. With ground directly below, the pair
   behaves as a controlled line, even without impedance control.
5. **Size.**
   - The board has to fit into a guitar's control cavity next to the pots.
   - 4 layers let the routing stay at 67 × 40 mm. A comparable 2-layer layout would need to be noticeably larger,
     or move parts to the underside, which costs more at assembly.
6. **Cost.** At JLCPCB a small 4-layer board costs only a few dollars more than a 2-layer one, and assembly costs
   the same. That is a small price for a quieter, more reliable board.
