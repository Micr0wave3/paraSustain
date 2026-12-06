// Guitar controls on J4 (on/off toggle, 3-way mode switch, intensity pot, bi-colour LED) and the battery monitor.
#pragma once
#include <stdbool.h>
#include <stdint.h>

typedef struct {
    bool on;                // on/off toggle (debounced)
    int mode;               // DSP_MODE_* from the 3-way switch (debounced)
    int32_t intensity_q16;  // pot with a squared (audio-taper-like) curve, 0..65536; 0 while switched off
    int32_t vbat_mv;        // battery voltage after the reverse-polarity diode
    bool batt_ok;           // >= 6.0 V (back on at 6.3 V): the 5 V buck can feed the amp
    bool batt_low;          // < 7.0 V (clears at 7.3 V): the LED blinks
} controls_t;

void controls_init(controls_t *c);                // reads everything once, so nothing waits for the debounce
void controls_poll(controls_t *c);                // call once per millisecond
// LED: off when switched off; green = fundamental, red = harmonic, amber = mix; blinking = battery low;
// a short red flash each second = switched on but not driving (no battery, or no audio clocks).
void controls_led(const controls_t *c, int mode, bool running, int led_pct, uint32_t now_ms);
