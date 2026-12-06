// Parameter table, defaults, and storage in the last 4 kB sector of the 2 MB flash.
// test/dsp_model.py reads TABLE below (one entry per line) for its defaults and ranges.
#include <stddef.h>
#include <string.h>
#include "hardware/flash.h"
#include "pico/flash.h"
#include "params.h"

#define PARAMS_FLASH_OFFSET (PICO_FLASH_SIZE_BYTES - FLASH_SECTOR_SIZE)

static const param_desc_t TABLE[] = {
    // name            slot  min    max   default  unit    help
    {"polarity",        0,   -1,     1,      1,    "",     "drive polarity: +1 or -1 (find it with: polarity test)"},
    {"mode_override",   1,   -1,     2,     -1,    "",     "-1 follow the switch, 0 fundamental, 1 mix, 2 harmonic"},
    {"hpf_hz",          2,   20,   300,     70,    "Hz",   "band-limit high-pass corner"},
    {"lpf_hz",          3,  800,  8000,   2500,    "Hz",   "band-limit low-pass corner (lower it if the guitar squeals)"},
    {"harm_hz",         4,  100,  2000,    300,    "Hz",   "high-pass emphasis corner for harmonic and mix modes"},
    {"lead_hz",         5,    0,  2000,    560,    "Hz",   "phase-lead zero = coil R/(2 pi L); 0 = off"},
    {"attack_ms",       6,    1,    50,      3,    "ms",   "AGC envelope attack"},
    {"release_ms",      7,   20,  3000,    300,    "ms",   "AGC envelope release"},
    {"gate_db",         8,  -90,   -20,    -60,    "dBFS", "noise gate threshold at the pickup"},
    {"target_db",       9,  -40,     0,    -12,    "dBFS", "drive level at full intensity"},
    {"gain_max_db",    10,    0,    42,     40,    "dB",   "AGC gain ceiling"},
    {"limit_db",       11,  -20,     0,     -1,    "dBFS", "soft-limiter ceiling"},
    {"led_pct",        12,    0,   100,     40,    "%",    "LED brightness"},
};

#define N_PARAMS ((int)(sizeof TABLE / sizeof TABLE[0]))

_Static_assert(offsetof(sus_params_t, crc) == offsetof(sus_params_t, polarity) + N_PARAMS * sizeof(int32_t),
               "TABLE must have one row per int32 field of sus_params_t");

const param_desc_t *params_table(int *count) {
    *count = N_PARAMS;
    return TABLE;
}

const param_desc_t *params_find(const char *name) {
    for (int i = 0; i < N_PARAMS; i++) {
        if (strcmp(TABLE[i].name, name) == 0) return &TABLE[i];
    }
    return NULL;
}

int32_t *params_slot(sus_params_t *p, const param_desc_t *d) { return &p->polarity + d->index; }

// mirrored by param_valid() in test/dsp_model.py
bool params_valid(const param_desc_t *d, long v) {
    if (v < d->min || v > d->max) return false;
    return !(strcmp(d->name, "polarity") == 0 && v == 0);
}

static uint32_t crc_of(const sus_params_t *p) {        // FNV-1a over everything before the crc field
    const uint8_t *b = (const uint8_t *)p;
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < offsetof(sus_params_t, crc); i++) {
        h = (h ^ b[i]) * 16777619u;
    }
    return h;
}

void params_defaults(sus_params_t *p) {
    memset(p, 0, sizeof *p);
    p->magic = PARAMS_MAGIC;
    p->version = PARAMS_VERSION;
    for (int i = 0; i < N_PARAMS; i++) {
        *params_slot(p, &TABLE[i]) = TABLE[i].def;
    }
    p->crc = crc_of(p);
}

bool params_load(sus_params_t *p) {
    const sus_params_t *f = (const sus_params_t *)(XIP_BASE + PARAMS_FLASH_OFFSET);
    if (f->magic != PARAMS_MAGIC || f->version != PARAMS_VERSION || f->crc != crc_of(f)) {
        params_defaults(p);
        return false;
    }
    *p = *f;
    for (int i = 0; i < N_PARAMS; i++) {                 // a stored value that is not valid falls back to default
        int32_t *v = params_slot(p, &TABLE[i]);
        if (!params_valid(&TABLE[i], *v)) *v = TABLE[i].def;
    }
    return true;
}

static void program_sector(void *page) {
    flash_range_erase(PARAMS_FLASH_OFFSET, FLASH_SECTOR_SIZE);
    flash_range_program(PARAMS_FLASH_OFFSET, (const uint8_t *)page, FLASH_PAGE_SIZE);
}

bool params_save(const sus_params_t *p) {
    static uint8_t page[FLASH_PAGE_SIZE] __attribute__((aligned(4)));
    _Static_assert(sizeof(sus_params_t) <= FLASH_PAGE_SIZE, "params must fit one flash page");
    sus_params_t q = *p;
    q.magic = PARAMS_MAGIC;
    q.version = PARAMS_VERSION;
    q.crc = crc_of(&q);
    memset(page, 0xff, sizeof page);
    memcpy(page, &q, sizeof q);
    // flash_safe_execute pauses core 1 (it called flash_safe_execute_core_init) and runs this with
    // interrupts off on core 0, so nothing executes from flash while it is being erased.
    return flash_safe_execute(program_sector, page, 1000) == PICO_OK;
}
