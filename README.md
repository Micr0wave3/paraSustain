# paraSustain

A DIY sustainer for humbucker guitars (Les Paul, SG, HH). It listens to the bridge pickup, and a driver coil in the
neck position pushes the strings magnetically in step with their own vibration, so notes ring for as long as you
want. It has three modes: fundamental, harmonic and mix.

![paraSustain board, top side](hardware/fab/paraSustain-3d-top.png)

```
 string ──► bridge pickup ──► buffer ──► ADC ──► RP2040 (DSP) ──► class-D amp ──► driver coil ──┐
   ▲                                                                                              │
   └──────────────────────────────── magnetic force on the string ◄─────────────────────────────┘
```

- **Board:** 67 × 40 mm, 4 layers, four M3 mounting holes, built for factory assembly at JLCPCB. About $10 in parts.
- **Main parts:**
  - RP2040 microcontroller
  - PCM1808 24-bit ADC
  - MAX98357A I2S class-D amplifier
  - TLV9062 high-impedance pickup buffer
- **Power:** a 9 V battery, switched on by plugging a cable into a stereo (TRS) output jack. That's about 8–10 hours
  of sustaining (an estimate).
- **Passive guitar output:** the board only listens to the pickup, so a dead battery never silences the guitar.
- **Controls:** on/off, a 3-way mode switch, an intensity pot and a bi-colour status LED. All of them can reuse the
  guitar's existing toggle and pots.
- **Firmware:** C on the Pico SDK. An automatic gain control holds the string at a set loudness, and a phase-lead
  filter makes up for the coil's lag. Updates are drag-and-drop over USB-C. Every DSP parameter can be changed live
  from a USB serial console and saved in flash.

## Status

The design is complete, but nothing has been built yet.
- The firmware compiles with no warnings (Pico SDK 2.3.1, arm-none-eabi-gcc 16.1).
- Its DSP and I2S code pass Python model tests.
- It has not yet run on a real board.
- The DSP defaults were worked out on paper and need tuning on the guitar.

## Documentation

| Document | What it covers |
|---|---|
| [docs/paraSustain-guide.pdf](docs/paraSustain-guide.pdf) | Illustrated build and user guide: how it works, wiring, power, flashing, and how to make the driver coil |
| [docs/build-guide.md](docs/build-guide.md) | Ordering the boards, building the firmware, the coil, the guitar wiring, mounting, tuning |
| [docs/how-it-works.md](docs/how-it-works.md) | The circuit block by block, the coil's numbers worked out, every connector and button, why 4 layers |
| [docs/design.md](docs/design.md) | The design decisions, approaches considered, risks |

## Repository layout

| Path | Contents |
|---|---|
| `hardware/` | KiCad schematic and PCB, symbol library, 3D models |
| `hardware/fab/` | Ready-to-order JLCPCB files: Gerbers, BOM with LCSC part numbers, pick-and-place, schematic PDF, renders |
| `firmware/` | RP2040 firmware (`src/`) and the Python models that test the DSP and the I2S PIO programs (`test/`) |
| `tools/` | Python scripts that generate the schematic, PCB, fab files, 3D models and the PDF guide |
| `docs/` | The documents above |

## Build the firmware

You need the Pico SDK 2.x, an `arm-none-eabi` GCC toolchain, CMake, Ninja and picotool. On Windows the easiest way
to get them is the Raspberry Pi Pico extension for VS Code, or MSYS2. Section 2 of the build guide has the details for
each. Then run:

```
cmake -S firmware -B firmware/build -G Ninja -DPICO_SDK_PATH=/path/to/pico-sdk
cmake --build firmware/build
```

The result is `firmware/build/parasustain.uf2`. To flash it, hold **BOOT**, plug in USB-C and copy the file onto the
`RPI-RP2` drive that appears. After that, typing `bootsel` in the serial console does the same without the button.

The model tests need only Python:

```
python firmware/test/test_dsp_model.py
python firmware/test/test_i2s_pio.py
```

## TODO

### 1. Order and assemble the boards
- [ ] Check LCSC stock for every BOM line on the day you order. The parts were last checked in December 2026; the
      thinnest stock was USBLC6-2SC6 (U8) and the 12.288 MHz oscillator (Y2).
- [ ] Order from JLCPCB with assembly: `hardware/fab/paraSustain-gerbers.zip`, `paraSustain-bom.csv` and
      `paraSustain-cpl.csv`. Use 4 layers and 1.6 mm; ENIG is the better finish (build guide section 1).
- [ ] In JLC's placement preview, check the pin-1 rotation of the ICs, D1/D2, Y2 and the USB-C connector against
      `paraSustain-3d-top.png`.
- [ ] Order at least 5 boards and assemble 2, so there is a spare for debugging.

### 2. Make the driver coil (build guide section 3, PDF section 6)
- [ ] Cut the blade: 52 × 3 × 10 mm, from 10 × 3 mm mild-steel flat bar (not stainless).
- [ ] Make the bobbin. The hole is 52.2 × 3.2 mm, and the two flanges are 70 × 12 × 1 mm, 8 mm apart. Use FR-4, ABS
      or PETG, not PLA.
- [ ] Wind 200 turns of 0.28 mm enamelled wire, 25 turns × 8 layers, about 24.5 m.
- [ ] After cutting it from the reel, check that it reads 6.5–7.3 Ω, and open circuit to the blade.
- [ ] Pot the winding.
- [ ] Glue two 20 × 5 × 2 mm neodymium magnets under the blade with the **same pole up**, and fix the coil to the
      base plate.
- [ ] Optional: measure the coil's inductance (expected about 1.7–2.6 mH) for the `lead_hz` setting.

### 3. Bring up the board on the bench (build guide section 6)
- [ ] Flash `parasustain.uf2` and check that the USB console greets you with `paraSustain v1.1`.
- [ ] With USB only, `status` should show `audio clocks ok at 48.0 kHz`.
- [ ] On the 9 V battery with a meter in series, expect about 16 mA switched off and 55–65 mA while sustaining.
      These are estimates, so write down what you measure.
- [ ] Connect the coil and a pickup. Check that the pickup level and the AGC gain move in `status` as you play.

### 4. Fit it to the guitar (build guide sections 4–5)
- [ ] Change the output jack to a stereo (TRS) jack, so the plug switches the battery.
- [ ] Tap the bridge pickup's hot lead before the volume pot (J2), and wire the controls to J4.
- [ ] Run the coil cable as a shielded twisted pair, with the shield grounded at the board end only (J4 pin 1).
- [ ] Mount the board on nylon standoffs at least 5 mm tall, and insulate its bottom side.
- [ ] Set the driver's blade 2 mm (treble side) to 2.5 mm (bass side) below the strings, with the strings held at the
      last fret.

### 5. Tune it on the guitar (build guide section 6)
- [ ] Run `polarity test` and `save`.
- [ ] Set `lead_hz` from the measured coil, or keep the default of 560.
- [ ] Deal with any squeal, weak high strings, or gate and AGC feel using `lpf_hz`, `target_db`, `lead_hz`,
      `gain_max_db`, `release_ms` and `gate_db`.
- [ ] Measure the real loop delay and check it against the phase budget in build guide section 7. The MAX98357A's
      filter delay is still unconfirmed.
- [ ] Listen for class-D whine in the guitar output and for driver-to-pickup bleed. Note what fixed them.
- [ ] Put the tuned values back into the firmware defaults (`firmware/src/params.c`).

### 6. Repository
- [ ] Publish `parasustain.uf2` as a GitHub Release, so people can flash it without compiling.
- [ ] Add photos of the built board, the coil and the installation.
- [ ] Update the docs with measured values: current draw, the coil's L and R, and the tuned parameters.

## License

MIT, see [LICENSE](LICENSE).
