// Switches close to GND through the 330 R arrays (internal pull-ups); the pot sits between POT_HI (GPIO28) and GND
// with its wiper on ADC0; the battery comes in on ADC3 through a 100k/33k divider; the LED anodes are PWM outputs.
#include "hardware/adc.h"
#include "hardware/gpio.h"
#include "hardware/pwm.h"
#include "hardware/timer.h"
#include "board.h"
#include "controls.h"
#include "dsp.h"

#define DEBOUNCE_MS     20
#define PWM_WRAP        1023
#define POT_DEAD        60      // ADC counts ignored at each end of the pot's travel
#define VBAT_OK_MV      6000
#define VBAT_OK_HYST    300
#define VBAT_LOW_MV     7000
#define VBAT_LOW_HYST   300

typedef struct {
    bool state;
    uint8_t count;
} debounce_t;

static debounce_t s_on, s_a, s_b;
static int32_t s_pot_q4, s_vbat_q4;     // ADC averages, counts x 16

static bool debounce(debounce_t *d, bool raw) {
    if (raw == d->state) {
        d->count = 0;
    } else if (++d->count >= DEBOUNCE_MS) {
        d->state = raw;
        d->count = 0;
    }
    return d->state;
}

static int32_t adc_counts(uint input) {
    adc_select_input(input);
    return (int32_t)adc_read();
}

static int mode_of(bool a_low, bool b_low) {
    if (a_low && !b_low) return DSP_MODE_FUND;
    if (b_low && !a_low) return DSP_MODE_HARM;
    return DSP_MODE_MIX;                        // middle position: neither line grounded
}

static int32_t intensity_of(int32_t pot_q4) {
    int32_t span = 4095 - 2 * POT_DEAD;
    int32_t x = ((pot_q4 >> 4) - POT_DEAD) * 65536 / span;
    if (x < 0) x = 0;
    if (x > 65536) x = 65536;
    return (int32_t)(((int64_t)x * x) >> 16);
}

static int32_t mv_of(int32_t vbat_q4) {
    return (int32_t)((int64_t)vbat_q4 * ADC_VREF_MV * VBAT_DIV_NUM / (16 * 4095LL * VBAT_DIV_DEN));
}

static void update(controls_t *c) {
    c->on = s_on.state;
    c->mode = mode_of(s_a.state, s_b.state);
    gpio_put(PIN_POT_HI, c->on);                // the pot draws current only while the sustainer is on
    c->intensity_q16 = c->on ? intensity_of(s_pot_q4) : 0;
    c->vbat_mv = mv_of(s_vbat_q4);
    if (c->vbat_mv < VBAT_OK_MV) c->batt_ok = false;
    if (c->vbat_mv >= VBAT_OK_MV + VBAT_OK_HYST) c->batt_ok = true;
    if (c->vbat_mv < VBAT_LOW_MV) c->batt_low = true;
    if (c->vbat_mv >= VBAT_LOW_MV + VBAT_LOW_HYST) c->batt_low = false;
}

static void led_pwm_init(uint pin) {
    gpio_set_function(pin, GPIO_FUNC_PWM);
    uint slice = pwm_gpio_to_slice_num(pin);
    pwm_config cfg = pwm_get_default_config();
    pwm_config_set_wrap(&cfg, PWM_WRAP);        // 60-120 kHz at the two system clocks: no visible flicker
    pwm_init(slice, &cfg, true);
    pwm_set_gpio_level(pin, 0);
}

void controls_init(controls_t *c) {
    const uint sw[] = {PIN_SW_ON, PIN_MODE_A, PIN_MODE_B};
    for (unsigned i = 0; i < sizeof sw / sizeof sw[0]; i++) {
        gpio_init(sw[i]);
        gpio_pull_up(sw[i]);
    }
    gpio_init(PIN_POT_HI);
    gpio_put(PIN_POT_HI, 0);
    gpio_set_dir(PIN_POT_HI, GPIO_OUT);
    led_pwm_init(PIN_LED_G);
    led_pwm_init(PIN_LED_R);
    adc_init();
    adc_gpio_init(PIN_POT);
    adc_gpio_init(PIN_VBAT);

    busy_wait_us(100);                          // let the pull-ups charge the cable
    s_on.state = !gpio_get(PIN_SW_ON);
    s_a.state = !gpio_get(PIN_MODE_A);
    s_b.state = !gpio_get(PIN_MODE_B);
    gpio_put(PIN_POT_HI, s_on.state);
    busy_wait_us(100);
    s_pot_q4 = adc_counts(ADC_IN_POT) << 4;
    s_vbat_q4 = adc_counts(ADC_IN_VBAT) << 4;
    c->batt_ok = mv_of(s_vbat_q4) >= VBAT_OK_MV;
    c->batt_low = mv_of(s_vbat_q4) < VBAT_LOW_MV;
    update(c);
}

void controls_poll(controls_t *c) {
    debounce(&s_on, !gpio_get(PIN_SW_ON));
    debounce(&s_a, !gpio_get(PIN_MODE_A));
    debounce(&s_b, !gpio_get(PIN_MODE_B));
    if (s_on.state) {
        s_pot_q4 += ((adc_counts(ADC_IN_POT) << 4) - s_pot_q4) >> 3;       // ~8 ms smoothing
    } else {
        s_pot_q4 = 0;                           // unpowered pot; the AGC gain ramps up from zero anyway
    }
    s_vbat_q4 += ((adc_counts(ADC_IN_VBAT) << 4) - s_vbat_q4) >> 6;       // ~64 ms: ignores load steps
    update(c);
}

void controls_led(const controls_t *c, int mode, bool running, int led_pct, uint32_t now_ms) {
    uint16_t level = (uint16_t)(led_pct * led_pct * PWM_WRAP / 10000);    // roughly even perceived steps
    bool g = false, r = false;
    if (c->on && !running) {
        r = now_ms % 1000 < 100;
    } else if (c->on && !(c->batt_low && now_ms % 600 >= 300)) {
        g = mode != DSP_MODE_HARM;
        r = mode != DSP_MODE_FUND;
    }
    pwm_set_gpio_level(PIN_LED_G, g ? level : 0);
    pwm_set_gpio_level(PIN_LED_R, r ? level : 0);
}
