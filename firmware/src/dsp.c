// Sustainer DSP (see dsp.h).  Mirrored by test/dsp_model.py: change both together.
//
// Chain per sample:  bridge pickup -> DC block + high-pass (hpf_hz) -> 2nd-order low-pass (lpf_hz)
//   -> mode shaping (fundamental: as is; harmonic: inverted, high-passed at harm_hz, +6 dB; mix: band plus its
//      high-passed part) -> AGC (gain = target / envelope, capped, gated) -> phase lead (zero lead_hz, pole
//      4 x lead_hz: cancels the coil's L/R lag) -> soft limiter -> polarity -> amp.
//
// Ranges (worst case, full-scale input): x <= 2^27, band clamped to 2^28, mode signal m <= 2^30, every
// one-pole difference <= 2^30, products <= 2^62 in int64; the limiter output is < 2^27, so the Q31 output
// word cannot overflow.
#include <math.h>
#include <stdint.h>
#include "pico.h"
#include "dsp.h"

#define DSP_PI 3.14159265358979323846

static int32_t q31(double v) {
    if (v <= 0.0) return 0;
    double s = v * 2147483648.0 + 0.5;
    return s >= 2147483647.0 ? INT32_MAX : (int32_t)s;
}

static int32_t k_hz(double hz) { return q31(1.0 - exp(-2.0 * DSP_PI * hz / DSP_FS)); }

static int32_t k_ms(double ms) { return q31(1.0 - exp(-1000.0 / (ms * DSP_FS))); }

static int32_t amp_q27(double db) {
    double s = pow(10.0, db / 20.0) * DSP_Q27_FULL + 0.5;
    return s >= DSP_Q27_FULL ? DSP_Q27_FULL : (int32_t)s;
}

void dsp_coefs(dsp_coefs_t *c, const sus_params_t *p, int mode) {
    c->k_dc = k_hz(DSP_DC_HZ);
    c->k_hp = k_hz(p->hpf_hz);
    c->k_lp = k_hz(p->lpf_hz);
    c->k_harm = k_hz(p->harm_hz);
    c->k_att = k_ms(p->attack_ms);
    c->k_rel = k_ms(p->release_ms);
    c->k_in_rel = k_ms(DSP_IN_RELEASE_MS);
    c->k_gate = k_ms(DSP_GATE_MS);
    c->k_up = k_ms(DSP_GAIN_UP_MS);
    c->k_down = k_ms(DSP_GAIN_DOWN_MS);
    if (p->lead_hz > 0) {
        c->k_lead = k_hz((double)DSP_LEAD_RATIO * p->lead_hz);
        c->lead_q16 = (DSP_LEAD_RATIO - 1) << 16;
    } else {
        c->k_lead = 0;
        c->lead_q16 = 0;
    }
    c->gate_open = amp_q27(p->gate_db + DSP_GATE_HYST_DB);
    c->gate_close = amp_q27(p->gate_db - DSP_GATE_HYST_DB);
    c->target_max = amp_q27(p->target_db);
    double g = pow(10.0, p->gain_max_db / 20.0) * DSP_Q24_ONE + 0.5;
    c->gain_max_q24 = g >= 2147483647.0 ? INT32_MAX : (int32_t)g;
    c->limit = amp_q27(p->limit_db);
    c->knee = c->limit / 2;
    c->mode = mode;
    c->polarity = p->polarity < 0 ? -1 : 1;
}

void dsp_init(dsp_state_t *s, const dsp_coefs_t *c) {
    s->c = *c;
    s->dc = s->hp = s->lp1 = s->lp2 = s->harm = s->lead = 0;
    s->in_env = s->env = 0;
    s->gain = s->gain_want = s->gate_g = 0;
    s->gate_on = 0;
    s->n = 0;
    s->intensity_q16 = 0;
    s->on = 0;
}

// one-pole step: (a * k) >> 31 with k in Q31 (arithmetic shift, i.e. floor, as in the Python model)
static inline int32_t mul31(int32_t a, int32_t k) { return (int32_t)(((int64_t)a * k) >> 31); }

static inline int32_t clamp(int64_t v, int32_t lim) {
    return v > lim ? lim : (v < -lim ? -lim : (int32_t)v);
}

void __not_in_flash_func(dsp_process)(dsp_state_t *s, const int32_t *in_l, const int32_t *in_r, int32_t *out,
                                      int n) {
    (void)in_l;
    const dsp_coefs_t *c = &s->c;
    for (int i = 0; i < n; i++) {
        int32_t x = in_r[i] >> 4;                       // Q31 I2S word -> Q27

        // band limit: DC block, first-order high-pass, second-order low-pass
        s->dc += mul31(x - s->dc, c->k_dc);
        int32_t h = x - s->dc;
        s->hp += mul31(h - s->hp, c->k_hp);
        h -= s->hp;
        s->lp1 += mul31(h - s->lp1, c->k_lp);
        s->lp2 += mul31(s->lp1 - s->lp2, c->k_lp);
        int32_t band = clamp(s->lp2, 1 << 28);

        // input envelope and noise gate (with hysteresis)
        int32_t a = band < 0 ? -band : band;
        s->in_env += mul31(a - s->in_env, a > s->in_env ? c->k_att : c->k_in_rel);
        if (s->in_env > c->gate_open) {
            s->gate_on = 1;
        } else if (s->in_env < c->gate_close) {
            s->gate_on = 0;
        }

        // drive off: the band limit, the input envelope and the gate keep running (status reads them, and the
        // filters are settled when the drive comes on); the drive itself is silent and restarts from zero gain
        if (!s->on) {
            s->gain = s->gain_want = s->gate_g = 0;
            out[i] = 0;
            continue;
        }

        // mode shaping
        s->harm += mul31(band - s->harm, c->k_harm);
        int32_t hb = band - s->harm;                    // band, high-passed at harm_hz
        int32_t m;
        if (c->mode == DSP_MODE_HARM) {
            m = -2 * hb;
        } else if (c->mode == DSP_MODE_MIX) {
            m = band + hb;
        } else {
            m = band;
        }

        // AGC: gain = target / envelope, capped; toward zero while the gate is shut
        int32_t am = m < 0 ? -m : m;
        s->env += mul31(am - s->env, am > s->env ? c->k_att : c->k_rel);
        if (++s->n >= DSP_GAIN_EVERY) {
            s->n = 0;
            int32_t want = 0;
            if (s->gate_on) {
                int32_t target = (int32_t)(((int64_t)c->target_max * s->intensity_q16) >> 16);
                int64_t g = ((int64_t)target << 24) / (s->env > 0 ? s->env : 1);
                want = g > c->gain_max_q24 ? c->gain_max_q24 : (int32_t)g;
            }
            s->gain_want = want;
        }
        s->gain += mul31(s->gain_want - s->gain, (s->gain_want < s->gain && s->gate_on) ? c->k_down : c->k_up);
        s->gate_g += mul31((s->gate_on ? DSP_Q24_ONE : 0) - s->gate_g, c->k_gate);
        int64_t y = ((int64_t)m * s->gain) >> 24;
        y = (y * s->gate_g) >> 24;
        int32_t v = clamp(y, 1 << 29);

        // phase lead: v + (ratio - 1) * high-pass(v) at the pole frequency.  Once the drive is fully off the
        // state is zeroed: a floor-shift one-pole would otherwise park a few LSB below zero (a DC trickle).
        if (s->gain == 0 || s->gate_g == 0) {
            s->lead = 0;
        }
        s->lead += mul31(v - s->lead, c->k_lead);
        int32_t z = clamp((int64_t)v + ((((int64_t)(v - s->lead)) * c->lead_q16) >> 16), 1 << 30);

        // soft limiter: linear to the knee, then approaches the ceiling
        int32_t az = z < 0 ? -z : z;
        if (az > c->knee) {
            int32_t d = az - c->knee;
            int32_t hr = c->limit - c->knee;
            az = c->knee + (int32_t)(((int64_t)hr * d) / ((int64_t)hr + d));
        }
        z = z < 0 ? -az : az;
        out[i] = z * c->polarity * 16;                  // Q27 -> Q31
    }
}
