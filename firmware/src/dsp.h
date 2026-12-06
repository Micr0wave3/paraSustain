// Sustainer DSP: band-limit, mode shaping, AGC, noise gate, phase lead and soft limiter at 48 kHz.
// Fixed point (no FPU on the RP2040): samples are Q27 inside (I2S words arrive as Q31 with 24-bit data),
// one-pole coefficients are Q31, gains Q24, intensity Q16.  test/dsp_model.py is an operation-for-operation
// Python copy of this file; keep the two in step.
#pragma once
#include <stdint.h>
#include "params.h"

#define DSP_FS            48000
#define DSP_Q27_FULL      ((1 << 27) - 1)
#define DSP_Q24_ONE       (1 << 24)
#define DSP_DC_HZ         10      // DC blocker ahead of the high-pass
#define DSP_IN_RELEASE_MS 50      // input envelope release: how fast the gate notices a muted string
#define DSP_GATE_MS       10      // gate fade
#define DSP_GATE_HYST_DB  3
#define DSP_GAIN_UP_MS    30      // AGC gain rises gently (no thump at note onset) ...
#define DSP_GAIN_DOWN_MS  1       // ... and falls fast (no overshoot when the string gets louder)
#define DSP_GAIN_EVERY    16      // samples between gain-target updates (one 64-bit divide each)
#define DSP_LEAD_RATIO    4       // phase-lead pole sits at 4 x its zero

enum { DSP_MODE_FUND = 0, DSP_MODE_MIX = 1, DSP_MODE_HARM = 2 };

typedef struct {
    int32_t k_dc, k_hp, k_lp, k_harm, k_att, k_rel, k_in_rel, k_gate, k_up, k_down, k_lead;  // Q31
    int32_t lead_q16;                 // lead high-frequency boost (ratio - 1), Q16; 0 = no lead
    int32_t gate_open, gate_close;    // input envelope thresholds, Q27
    int32_t target_max;               // AGC target at full intensity, Q27
    int32_t gain_max_q24;
    int32_t limit, knee;              // soft limiter, Q27
    int32_t mode;
    int32_t polarity;                 // +1 / -1
} dsp_coefs_t;

typedef struct {
    dsp_coefs_t c;
    int32_t dc, hp, lp1, lp2, harm, lead;   // filter states, Q27
    int32_t in_env, env;                    // input and AGC envelopes, Q27
    int32_t gain, gain_want, gate_g;        // Q24
    int32_t gate_on;
    int32_t n;                              // samples since the last gain-target update
    volatile int32_t intensity_q16;         // 0..65536, written by core 0 (pot)
    volatile int32_t on;                    // 0 = silent; the gains restart from zero
} dsp_state_t;

void dsp_coefs(dsp_coefs_t *c, const sus_params_t *p, int mode);
void dsp_init(dsp_state_t *s, const dsp_coefs_t *c);
// in_l is the aux input (unused in v1, may be NULL), in_r the bridge pickup; out gets Q31 words for the amp.
void dsp_process(dsp_state_t *s, const int32_t *in_l, const int32_t *in_r, int32_t *out, int n);
