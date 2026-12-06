# paraSustain build guide

This guide covers ordering the board, building the firmware, winding the driver coil, wiring the guitar, and tuning
on the instrument. The design reasoning is in [design.md](design.md). How the circuit works, the driver coil's
numbers and what each connector is for are in [how-it-works.md](how-it-works.md).

## What is in this folder

| Path | What it is |
|---|---|
| `hardware/paraSustain.kicad_sch`, `.kicad_pcb`, `.kicad_pro` | KiCad 10 schematic and the routed 4-layer board (67 × 40 mm, four M3 holes) |
| `hardware/fab/paraSustain-gerbers.zip` | Gerbers and drill files for the board order |
| `hardware/fab/paraSustain-bom.csv` | Bill of materials (Comment, Designator, Footprint, LCSC Part #, MPN, Quantity) for assembly |
| `hardware/fab/paraSustain-cpl.csv` | Pick-and-place file (Designator, Mid X, Mid Y, Layer, Rotation) |
| `hardware/fab/paraSustain-schematic.pdf` | Schematic, printable |
| `hardware/fab/paraSustain-3d-top.png` / `-bottom.png` | Renders, to compare with the factory's preview |
| `firmware/` | Pico SDK firmware (C) plus its Python test models (`firmware/test/`) |
| `tools/` | The scripts that generated all of the above (`build_schematic.py`, `build_pcb.py`, `export_fab.py`) |

---

## 1. Order the boards (JLCPCB)

The same files work at PCBWay. Only the menu names differ.

**PCB options:**
- Upload `paraSustain-gerbers.zip`. The viewer should show a 67 × 40 mm, 4-layer board with four 3.2 mm
  holes near the corners.
- Layers 4. FR-4, 1.6 mm, outer copper 1 oz. Use JLC's default stackup: no impedance control is needed.
- Surface finish: ENIG is flatter for the RP2040's 0.4 mm-pitch QFN. LeadFree HASL also works.
- Via covering: tented (the default).
- Via-in-pad filling: optional. The exposed pads of U6 (RP2040, 9 vias) and U5 (MAX98357A, 1 via) have open thermal
  vias to ground. Left open, a little solder wicks into them, which is normal for thermal vias. If JLC's engineer
  asks, answer "thermal vias, open is OK". Epoxy fill-and-cap removes the wicking at extra cost.

**Assembly (PCBA) options:**
- Top side.
- Tooling holes: added by JLCPCB.
- Confirm parts placement: **yes**.

**BOM step:**
- Upload `paraSustain-bom.csv` and `paraSustain-cpl.csv`.
- JLC matches parts by the **LCSC Part #** column (the MPN column is there for reference). Check every line for
  stock, especially:
  - RP2040 (U6), PCM1808PWR (U4), MAX98357AETE+T (U5)
  - AP63205WU-7 (U1), AP2112K-3.3TRG1 (U2), TLV9062IDGKR (U3)
  - USBLC6-2SC6 (U8), W25Q16JVSNIQ (U7), SX3M12.288B10F20TNN (Y2)
- Every LCSC number was in stock on lcsc.com when checked (December 2026). The first ADC, the Cirrus CS5343-CZZR
  (C323607), was not available at all, so U4 is now a TI PCM1808PWR (C55513); design.md has the details. The
  thinnest stock was USBLC6-2SC6 (C7519, about 1,700) and the Y2 oscillator (C7431335, about 3,000). JLC's BOM
  step shows the stock on the day you order.
- Y2 is an SCTF SX3M12.288B10F20TNN (C7431335), chosen because the Abracon ASE-12.288MHZ-LC-T was out of stock.
  Any 3.2 × 2.5 mm, 4-pad, 3.3 V CMOS 12.288 MHz oscillator with the pinout 1 = enable, 2 = GND, 3 = out,
  4 = VDD fits the same footprint.
- C1 and C7/C16/C30 appear on two lines with the same MPN (10 µF 25 V). That is harmless.
- J1–J4 are through-hole JST-PH headers. Either keep them (THT assembly, extra cost) or deselect them and solder them
  yourself: 2 mm pitch through-hole is easy.
- J5 (SWD) is marked do-not-fit and is not in the BOM.

**Placement preview (do not skip):**
- The CPL uses KiCad's rotations, with no per-package corrections applied. JLC's library sometimes draws a package
  rotated 90° or 180° from KiCad's.
- In the preview, check that the pin-1 dot of each of these parts sits on the silkscreen pin-1 mark:
  - U6 (RP2040), U4 (PCM1808), U5 (MAX98357A), U7 (flash)
  - U1 and U2 (the regulators), U3 (the op-amp), U8 (USBLC6)
  - D1 (cathode band) and D2 (BAT54C)
  - Y2 (the 12.288 MHz oscillator)
  - J6, the USB-C connector (its pads must sit on its footprint)
- Rotate any part that is wrong in the preview tool. Then compare the preview with `paraSustain-3d-top.png`.

Order at least 5 boards (the minimum quantity) and assemble 2. A spare assembled board makes debugging far easier.

---

## 2. Build and flash the firmware

The firmware compiles with no warnings (Pico SDK 2.3.1, arm-none-eabi-gcc 16.1, December 2026), but it has not
yet run on a real board. Two parts were also tested in Python models, which run on the PC:
- the DSP (`firmware/test/test_dsp_model.py`)
- the I2S PIO programs, through a cycle-level PIO simulator (`firmware/test/test_i2s_pio.py`)

**Option A, the Raspberry Pi Pico VS Code extension (easiest on Windows):**
1. Install VS Code, then the "Raspberry Pi Pico" extension. On first use it downloads the Pico SDK, the ARM GCC
   toolchain, CMake, Ninja, picotool and pioasm, about 1 GB. Whether and when to download is up to you.
2. Pico panel → **Import Project** → pick the `firmware` folder. Choose SDK **2.3.1** (the version it was built with) or newer 2.x, and board
   **pico**. This board has the Pico's flash and crystal.
3. Run **Compile Project**. The result is `firmware/build/parasustain.uf2`.

**Option B, the command line (with an SDK and an `arm-none-eabi` toolchain already installed):**

```powershell
cmake -S firmware -B firmware/build -G Ninja -DPICO_SDK_PATH=C:/path/to/pico-sdk
```

```powershell
cmake --build firmware/build
```

`-DPICO_SDK_FETCH_FROM_GIT=ON` instead of `PICO_SDK_PATH` downloads SDK 2.3.1 into the build folder.

Option B also needs the two helper programs the SDK runs on the PC itself: `pioasm` and `picotool`. Either put
prebuilt ones on the PATH (Raspberry Pi's `pico-sdk-tools` releases have Windows builds), or install a native C++
compiler for the PC, such as Visual Studio Build Tools, and the SDK builds them. To build `picotool` it first
downloads its source from GitHub. Option A sets all of this up for you.

**Option C, MSYS2 (how the firmware was actually built):** in an MSYS2 UCRT64 shell, install the ARM toolchain,
Ninja, picotool and a native compiler (the SDK uses it to build `pioasm`):

```
pacman -S mingw-w64-ucrt-x86_64-arm-none-eabi-toolchain mingw-w64-ucrt-x86_64-ninja mingw-w64-ucrt-x86_64-picotool mingw-w64-ucrt-x86_64-gcc
```

Then put `C:\msys64\ucrt64\bin` first on the PATH and run the two Option B commands. Make sure
`arm-none-eabi-binutils` is **2.47-2 or newer**: 2.47-1 has a Windows bug that stops every Pico program linking, with
"linker script file ... appears multiple times".

**Flashing:**
- **First time:** hold the **BOOT** button on the board, plug in USB-C (or hold BOOT and tap **RESET**), then
  release. A drive called `RPI-RP2` appears. Copy `parasustain.uf2` onto it. The board reboots into the firmware.
- **Later:** type `bootsel` in the console (section 6) and the drive appears without opening the guitar.

**Re-running the model tests after you change the DSP:**

```powershell
python firmware/test/test_dsp_model.py
```

```powershell
python firmware/test/test_i2s_pio.py
```

---

## 3. Make the driver coil

The driver replaces the neck humbucker. It is an electromagnet that pushes the strings at their own frequency, so it
needs three parts:

1. **A steel blade core**: mild steel, 52 × 3 × 10 mm (length × thickness × height): a 52 mm piece of 10 × 3 mm flat
   bar. It spans all six strings and reaches through both bobbin flanges. Not stainless: most stainless is barely
   magnetic.
2. **A bias magnet**: two neodymium bar magnets, 20 × 5 × 2 mm, N35 or stronger, magnetised through the 2 mm and
   glued under the blade with the **same pole up**. **This is mandatory.** Without a bias field the force follows
   the *square* of the current, so the string is driven at twice its frequency and nothing sustains. Which pole
   faces up does not matter (the firmware's polarity setting absorbs it), but both magnets must face the same way,
   or they cancel.
3. **The winding**: 200 turns of 0.28 mm enamelled copper (29 AWG), 25 turns per layer × 8 layers, about 24.5 m.
   That gives about 6.8 Ω and an estimated 1.7–2.6 mH.

Drawings with every dimension, and the full winding steps, are in `docs/paraSustain-guide.pdf`, section 6.

### Why 200 turns of 0.28 mm

The force on the string is proportional to the coil's **ampere-turns** (N × I). Wire gauge alone does not change
that for a given amount of power:
- The window area A that the winding fills is fixed by the bobbin.
- Thinner wire gives more turns N, but each turn has more resistance, so the same power drives less current.
- Working it through: N × I = √(P × k × A / (ρ × ℓ)), where P is the power, k the copper fill factor, ρ copper's
  resistivity and ℓ the mean turn length. **The gauge drops out.**

The table shows this for this bobbin: a window 8 mm tall with 3 mm of winding per side, so A = 24 mm² and the mean
turn ℓ is 124 mm. The turn counts are for a completely full window with typical hand-wound packing; the
recommended 200 turns of 0.28 mm, wound in neat layers, take about 2.5 mm of it.

| Wire Ø | Turns that fit | DC resistance | Ampere-turns at 1 W | Voltage for 1 W |
|---|---|---|---|---|
| 0.20 mm | 372 | 25.3 Ω | 74.0 | 5.0 V rms |
| 0.25 mm | 246 | 10.7 Ω | 75.2 | 3.3 V rms |
| **0.28 mm** | **198** | **6.9 Ω** | **75.5** | **2.6 V rms** |
| 0.32 mm | 154 | 4.1 Ω | 76.1 | 2.0 V rms |

So:
- **A bigger window is what buys more force per watt.** It grows as √A: twice the window gives about 1.4× the
  ampere-turns for the same battery drain.
- **Choose the gauge for the amplifier.** The MAX98357A runs on 5 V and is voltage-limited, so lower resistance means
  more available power. Below about 6 Ω the battery drain climbs and you approach the amp's 4 Ω minimum. 6–8 Ω is
  the balance.
- **For a different bobbin**, scale the turns: keep the resistance around 6–8 Ω, and the ampere-turns follow from
  the window.

### Building it

1. Make a bobbin around the blade: a tube with a 0.5 mm wall around a 52.2 × 3.2 mm hole, and two flanges
   70 × 12 × 1 mm, 8 mm apart. Use 1 mm FR-4, ABS or 3D-printed PETG (not PLA, which softens in hot wax). The blade's
   top and bottom sit flush with the flanges. An old humbucker bobbin with its blade also works.
2. Wind 200 turns in neat layers: 25 side by side across the 8 mm, then 25 back over them, 8 layers in all. Count
   the turns: you cannot measure the resistance while winding, because the wire on the reel is in the circuit. Once
   it is cut from the reel, 200 turns of 0.28 mm read 6.5–7.3 Ω (0.25 mm: about 8.5 Ω), about 0.034 Ω per turn.
   The winding must read open to the blade.
3. Pot the coil in paraffin wax or thin epoxy so it cannot vibrate or buzz.
4. Glue the two magnets under the blade (same pole up) and the bobbin to a 70 × 38 × 1.5 mm base plate.
5. Mount it in the neck humbucker ring with the top of the blade about 2 mm (treble side) to 2.5 mm (bass side) below
   the strings, held down at the last fret.
6. Leads: use a shielded twisted pair (2 cores plus shield) all the way to the control cavity. The shield connects at
   the board end **only** (J4 pin 1); leave it unconnected at the coil.

If you have an LCR meter, measure the coil's inductance L at 1 kHz and note R and L for tuning
(`lead_hz` = R / (2π L)). For example, 6.8 Ω and 2 mH give about 540 Hz.

---

## 4. Wire the guitar

The guitar output stays **passive**. The board only *listens* to the bridge pickup through a high-impedance buffer
(about 2.7 MΩ). With the battery dead or removed, the unpowered buffer still sits behind a 470 kΩ resistor, so loud
peaks lose at most a few µA, about what a volume pot draws. Your tone stays as it is.

```
OUTPUT JACK (stereo / TRS, replaces the mono jack)
  tip    ─── guitar signal, from the bridge volume pot as before
  sleeve ─── guitar ground ─────────────────────────────── J1 pin 2 (GND)
  ring   ─── 9 V battery −     (a mono plug shorts ring to sleeve: the board is on only while a cable is plugged in)
9 V battery + ─────────────────────────────────────────── J1 pin 1 (+9 V)

BRIDGE PICKUP
  hot ──┬── existing wiring (bridge volume pot input lug)
        └── J2 pin 2 (BR)          tap BEFORE the volume pot, so the sustainer ignores the volume knob
  ground ── guitar ground ─────── J2 pin 1 (GND)          (J2 pin 3 AUX = optional second input, J2 pin 4 = GND)

DRIVER COIL ── shielded twisted pair ── J3 pins 1, 2      shield ── J4 pin 1 only

J4 CONTROLS (JST-PH 9-pin)
  1 GND ──── on/off common, selector common, pot low end, LED cathode, coil-cable shield
  2 SW_ON ── on/off switch, closed = on
  3 MODE_A ─ selector contact A   (A alone closed = FUNDAMENTAL)
  4 MODE_B ─ selector contact B   (B alone closed = HARMONIC;  both or neither closed = MIX)
  5 LED_G ── bi-colour LED, green anode
  6 (key, no wire)
  7 POT ──── intensity pot wiper
  8 LED_R ── bi-colour LED, red anode
  9 POT_HI ─ intensity pot high end (full-intensity lug)
```

### Suggested use of the existing Les Paul / SG controls

- **3-way pickup toggle → mode switch.** With no neck pickup the toggle has nothing to select, so wire the bridge
  volume pot's output straight to the jack tip and reuse the toggle:
  - its common → J4 pin 1
  - its rhythm contact → J4 pin 3 (MODE_A)
  - its treble contact → J4 pin 4 (MODE_B)

  The positions then mean: rhythm = fundamental, middle = mix (the toggle closes both contacts), treble = harmonic.
  An on-off-on mini toggle works too (centre = mix).
- **Neck volume pot → intensity.** Replace it with a **10–50 kΩ linear (B) pot**. The firmware applies its own curve
  and expects a linear pot. A stock 500 kΩ audio pot reads poorly on the RP2040's ADC.
- **Neck tone pot → on/off switch.** Either a push-pull pot in that position, or a mini toggle.
- **LED:** a 3-lead common-cathode red/green LED (3 mm or 5 mm). The 330 Ω current-limit resistors are on the board.
  Common places for it are next to the toggle or in the control-cavity cover.

The battery's return current flows J1 → jack sleeve → ring → battery, not through the pickup ground wiring.

---

## 5. Mount the board

- The board is 67 × 40 mm. Check it against your control cavity with the pots in place before you drill.
- **Screw it down** through the four M3 holes (3.2 mm, centres 60 × 33 mm apart, 3.5 mm in from each edge):
  - Use **nylon standoffs at least 5 mm tall** (M3, or spacers with #4 wood screws into the cavity floor). The
    through-hole pins of J1–J4 stick out about 2 mm under the board and must not touch the cavity.
  - Nylon screws or washers on top are best. The holes are not plated and have no copper around them, so metal
    screws are also safe; keep washers no larger than 6.5 mm across.
  - Mark the holes by holding the bare board in place, then pilot-drill (2 mm for #4 wood screws).
- **Insulate the bottom side** with Kapton tape or a heat-shrink sleeve. It carries traces, and control cavities
  usually have conductive shielding paint or foil.
- Keep the board and the coil cable away from the output jack wiring where you can. The coil cable carries the class-D
  drive.
- The USB-C port is only needed for tuning and updates, which you do with the cavity cover off.

---

## 6. First power-up and tuning

### Serial console

Connect USB-C and open the board's COM port in any serial terminal: PuTTY (Serial, the COM port shown in Device
Manager), the VS Code Serial Monitor, or Arduino's Serial Monitor. Any baud rate works (USB CDC) except **1200**:
opening the port at 1200 baud reboots the board into the USB bootloader, the same as `bootsel`. Type `help`.

| Command | What it does |
|---|---|
| `help` | List the commands |
| `get` / `get name` | Show all parameters, or one, with its range and meaning |
| `set name value` | Change a parameter live (whole numbers) |
| `save` | Keep the parameters in flash. The drive stops for a moment while it writes. |
| `load` | Go back to the saved parameters |
| `defaults` | Factory parameters (not kept until `save`) |
| `status` | Switch, mode, intensity, battery, audio clocks, pickup level, gate, AGC gain, worst-case DSP time |
| `polarity` | Show the drive polarity |
| `polarity test` | Find the right drive polarity by plucking twice |
| `bootsel` | Reboot into the USB bootloader for a firmware update |

| Parameter | Default | Range | Meaning |
|---|---|---|---|
| `polarity` | 1 | 1 or −1 | Drive polarity. Use `polarity test` to find it. |
| `mode_override` | −1 | −1..2 | −1 follows the switch; 0 fundamental, 1 mix, 2 harmonic |
| `hpf_hz` | 70 | 20..300 | Band-limit high-pass |
| `lpf_hz` | 2500 | 800..8000 | Band-limit low-pass. Lower it if the guitar squeals. |
| `harm_hz` | 300 | 100..2000 | High-pass corner that the harmonic and mix modes emphasise |
| `lead_hz` | 560 | 0..2000 | Phase-lead zero = coil R / (2π L); 0 turns the lead off |
| `attack_ms` | 3 | 1..50 | AGC envelope attack |
| `release_ms` | 300 | 20..3000 | AGC envelope release |
| `gate_db` | −60 | −90..−20 | Noise-gate threshold at the pickup (dBFS) |
| `target_db` | −12 | −40..0 | Drive level at full intensity (dBFS) |
| `gain_max_db` | 40 | 0..42 | AGC gain ceiling |
| `limit_db` | −1 | −20..0 | Soft-limiter ceiling (dBFS) |
| `led_pct` | 40 | 0..100 | LED brightness |

### LED meanings

| LED | Meaning |
|---|---|
| Off | Switched off |
| Green | Fundamental mode |
| Amber | Mix mode |
| Red | Harmonic mode |
| Blinking | Battery below 7.0 V |
| Short red flash each second | Switched on but **not driving**: battery under 6.0 V, USB power only, or no audio clocks (or the wrong sample rate). `status` says which. |

### Bench check (before it goes in the guitar)

1. **USB only.** Plug in USB-C. The console greets you with `paraSustain v1.1`.
   - `status` shows a battery reading near 0 mV, and should show `audio clocks ok at 48.0 kHz`: the PCM1808's
     clock side runs on 3.3 V. The datasheet does not say whether it clocks while its 5 V analog side is off, so if
     it reads `MISSING` here, judge the clocks in step 2 with the battery in. `WRONG RATE` (24 or 32 kHz) means U4's
     MD0 or MD1 pin (10, 11) is not soldered (its internal pull-down then reads low), or Y2 is not 12.288 MHz.
   - On USB alone the input buffers and the ADC's analog side have no 5 V, so the pickup level means nothing yet;
     check it in step 2. The AGC gain reads `-` until the drive runs.
   - Switched on, the LED gives the short red flash: there is no 5 V for the amp without the battery.
2. **9 V battery.** Use a fresh battery or a 9 V bench supply limited to 150 mA, with a meter in series.
   - Expect roughly **16 mA switched off** and **55–65 mA while sustaining**. These are design estimates.
   - Far more than that means stop and look for a solder fault.
   - `status` should show the battery at about 8.5–9.5 V.
3. **Driver.** Connect the coil and a pickup (any guitar into J2 via a jack lead works for a bench test). Switch on,
   turn the intensity up and play. `status` shows the pickup level and the AGC gain moving. Hard picking should read
   about −25 to −10 dBFS.

### In the guitar

1. **Polarity.** Switch on, intensity about 3/4, then type `polarity test`. When asked, mute the strings, pick the open
   low E hard, and let it ring, twice.
   - The test drives with +1 and then −1, measures how fast the note decays each time, and keeps the slower one.
   - It prints both decay rates and the winner. Type `save` to keep it.
   - If it reports no clear difference: raise the intensity, check the coil connection, and repeat.
2. **Phase lead.** If you measured the coil's L, `set lead_hz` to R / (2π L). Otherwise keep 560.
3. **Squeal or howl** that does not depend on the strings means the driver is feeding straight into the bridge pickup:
   - `set lpf_hz 1800`, then lower in steps
   - lower `target_db`
   - check that the coil cable is twisted, shielded and grounded at the board only
4. **Weak sustain on the high strings:** *lower* `lead_hz` in steps of 50–100, down to about 360, or use mix mode.
   The lead filter gives its most phase at twice `lead_hz`, so a lower setting adds lead to notes up to about 1 kHz.
   For example, with a 560 Hz coil, the lag at 660 Hz drops from 19° (at 560) to 14° (at 360). Above about 1 kHz the
   setting makes little difference.
   Raising `lead_hz` makes it worse.
5. **Notes bloom too slowly or too fast:** `gain_max_db` and `release_ms`.
   **Hiss or hum gets driven between notes:** raise `gate_db`, for example to −50.
6. **Harmonic mode:** it drives the high-passed signal inverted, so the fundamental is damped and an upper partial
   takes over. `harm_hz` sets where "upper" starts.
7. When it feels right, `save`.

---

## 7. Known risks

**Loop delay (phase).** A sustainer is a feedback loop: the push has to arrive in step with the string's motion. Each
piece of delay in the chain shifts the phase by 360° × f × delay:
- the ADC's digital filter
- the RP2040: one sample at a time, 1.5 frames = 31 µs
- the amp's digital filter
- the coil's L/R lag, which `lead_hz` compensates

| Total delay | at 200 Hz | at 500 Hz | at 1 kHz |
|---|---|---|---|
| 0.2 ms | 14° | 36° | 72° |
| 0.4 ms | 29° | 72° | 144° |
| 0.6 ms | 43° | 108° | 216° |

The converters' digital filters are probably the largest part. The PCM1808's delay is 17.4 samples, 0.36 ms at
48 kHz (TI datasheet SLES177, "Digital filter performance": delay time 17.4/fS), which alone is about 26° at 200 Hz
and 65° at 500 Hz. I could not confirm the amp's figure; look up the "group delay" rows in the MAX98357A datasheet,
"DAC digital filters": <https://www.analog.com/en/products/max98357a.html>.

Above the frequency where the total phase approaches 90°, the drive stops adding energy, and high notes sustain less.
`lead_hz` (lower it for more lead on the high strings; see section 6) and the `lpf_hz` band limit are the knobs for
this. Harmonic mode helps there too.

**Other risks:**
- **Class-D interference into the guitar signal.** Mitigations: ferrite beads and caps at the amp output, the
  shielded twisted coil cable, and the coil's own inductance. If you hear a whine, re-route the coil cable away from
  the jack wiring first.
- **Firmware not yet run on hardware.** It compiles cleanly, and the DSP and PIO logic are model-tested, but no
  board has run it yet. Expect to adjust the DSP defaults on the guitar (section 6).
- **Low battery.** Below 6.0 V the drive switches off (it comes back at 6.3 V), so a dying battery cannot brown out
  the board while sustaining. Below 7.0 V the LED blinks.
