// paraSustain v1.1 board: RP2040 pin map (matches the schematic) and board constants.
#pragma once

// audio (the PCM1808 is the I2S clock master; SDOUT/SCLK/LRCK must be consecutive for the PIO programs)
#define PIN_I2S_SDOUT  2    // PCM1808 DOUT -> RP2040
#define PIN_I2S_SCLK   3    // PCM1808 BCK (64 fs): also the amp's BCLK
#define PIN_I2S_LRCK   4    // PCM1808 LRCK (fs): also the amp's LRCLK
#define PIN_AMP_DIN    12   // MAX98357A DIN
#define PIN_AMP_SD     16   // MAX98357A SD_MODE: high = on, left slot; low = shutdown

// controls on J4 (through 330 R arrays; switches close to GND)
#define PIN_SW_ON      22   // on/off toggle, low = on
#define PIN_MODE_A     23   // 3-way switch, low = fundamental
#define PIN_MODE_B     24   // 3-way switch, low = harmonic (neither = mix)
#define PIN_LED_G      25   // bi-colour LED green anode (PWM4 B)
#define PIN_POT        26   // intensity pot wiper (ADC0)
#define PIN_LED_R      27   // bi-colour LED red anode (PWM5 B)
#define PIN_POT_HI     28   // intensity pot high end: driven high only while the sustainer runs
#define PIN_VBAT       29   // battery sense, 100k/33k divider after the reverse diode (ADC3)

#define ADC_IN_POT     0
#define ADC_IN_VBAT    3
#define VBAT_DIV_NUM   133  // (100k + 33k) / 33k
#define VBAT_DIV_DEN   33
#define ADC_VREF_MV    3300

#define SYS_KHZ_RUN    125000   // sustaining: DSP on core 1
#define SYS_KHZ_IDLE   64000    // switched off: PIO still needs >= ~8 clocks per SCLK period (3.072 MHz)
