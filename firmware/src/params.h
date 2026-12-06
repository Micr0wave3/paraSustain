// Tunable sustainer parameters: defaults, limits, console access and flash storage.
#pragma once
#include <stdbool.h>
#include <stdint.h>

#define PARAMS_MAGIC   0x53555350u   // "PSUS"
#define PARAMS_VERSION 1u

// Every field after `version` is an int32 the console can get/set by name (see params.c's table).
typedef struct {
    uint32_t magic;
    uint32_t version;
    int32_t polarity;       // +1 / -1: drive polarity (coil wiring is unknown until tested: "polarity test")
    int32_t mode_override;  // -1 follows the 3-way switch; 0 fundamental, 1 mix, 2 harmonic
    int32_t hpf_hz;         // band-limit high-pass corner
    int32_t lpf_hz;         // band-limit low-pass corner (stops direct driver-to-pickup squeal)
    int32_t harm_hz;        // high-pass emphasis corner used by the harmonic and mix modes
    int32_t lead_hz;        // phase-lead zero = driver coil corner R/(2 pi L); 0 turns the lead off
    int32_t attack_ms;      // AGC envelope attack
    int32_t release_ms;     // AGC envelope release
    int32_t gate_db;        // noise gate threshold, dBFS at the pickup (3 dB hysteresis each side)
    int32_t target_db;      // AGC drive level at full intensity, dBFS
    int32_t gain_max_db;    // AGC gain ceiling
    int32_t limit_db;       // soft-limiter ceiling, dBFS
    int32_t led_pct;        // LED brightness
    uint32_t crc;
} sus_params_t;

typedef struct {
    const char *name;
    int index;              // int32 slot after `version`
    int32_t min, max, def;
    const char *unit;
    const char *help;
} param_desc_t;

const param_desc_t *params_table(int *count);
const param_desc_t *params_find(const char *name);
int32_t *params_slot(sus_params_t *p, const param_desc_t *d);
bool params_valid(const param_desc_t *d, long v);   // in range, and polarity is +1 or -1 (never 0)

void params_defaults(sus_params_t *p);
bool params_load(sus_params_t *p);            // false (and defaults) if flash holds no valid set
bool params_save(const sus_params_t *p);      // pauses core 1 and runs with interrupts off
