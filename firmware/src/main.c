// paraSustain firmware: RP2040 + PCM1808 ADC (I2S clock master) + MAX98357A class-D driving the sustainer coil.
// Core 1 runs the DSP frame by frame (audio_io.c); core 0 runs the controls, the LED, the console and the flash.
#include <math.h>
#include <stdio.h>
#include "hardware/clocks.h"
#include "hardware/gpio.h"
#include "hardware/structs/systick.h"
#include "hardware/sync.h"
#include "pico/stdio_usb.h"
#include "pico/stdlib.h"
#include "audio_io.h"
#include "board.h"
#include "console.h"
#include "controls.h"
#include "dsp.h"
#include "params.h"

#define AUDIO_CHECK_MS   100
#define AUDIO_MIN_HZ     40000   // frames core 1 processed per second: the PCM1808 is clocking and core 1 keeps up
#define AUDIO_MAX_HZ     56000   // more: the ADC is not at 48 kHz (MD0/MD1 straps, Y2) and every filter would be off

static sus_params_t s_params;
static dsp_state_t s_dsp;
static controls_t s_ctl;
static int s_mode = -1;                 // effective DSP mode (switch, or mode_override)
static bool s_dirty;                    // parameters changed: coefficients to rebuild
static bool s_running;                  // amp enabled and DSP on
static bool s_audio_ok;
static uint32_t s_audio_hz;             // frame rate over the last check window
static uint32_t s_check_ms, s_check_frames;

// core 0 -> core 1 coefficient handoff: core 0 fills s_next only while s_next_ready is false
static dsp_coefs_t s_next;
static volatile bool s_next_ready;
static volatile uint32_t s_frames;          // frames processed by core 1
static volatile uint32_t s_dsp_max_cycles;  // worst callback time since the last status, core 1 cycles

static void __not_in_flash_func(on_frame)(const int32_t *in_l, const int32_t *in_r, int32_t *out, int n) {
    if (!(systick_hw->csr & 1u)) {          // core 1's own SysTick, free-running at the core clock
        systick_hw->rvr = 0xffffffu;
        systick_hw->cvr = 0;
        systick_hw->csr = 0x5u;
    }
    uint32_t t0 = systick_hw->cvr;
    if (s_next_ready) {
        __dmb();                            // read s_next only after seeing the flag
        s_dsp.c = s_next;
        __dmb();
        s_next_ready = false;
    }
    dsp_process(&s_dsp, in_l, in_r, out, n);
    uint32_t cycles = (t0 - systick_hw->cvr) & 0xffffffu;
    if (cycles > s_dsp_max_cycles) s_dsp_max_cycles = cycles;
    s_frames = s_frames + 1;
}

static void set_running(bool run) {
    if (run == s_running) return;
    if (run) {
        set_sys_clock_khz(SYS_KHZ_RUN, true);   // the PIO may slip a frame while the clock moves: it resyncs
        s_dsp.on = 1;                           // gains start from zero: no thump
        gpio_put(PIN_AMP_SD, 1);
    } else {
        gpio_put(PIN_AMP_SD, 0);
        s_dsp.on = 0;
        set_sys_clock_khz(SYS_KHZ_IDLE, true);
    }
    s_running = run;
}

static void audio_check_restart(void) {
    s_check_ms = to_ms_since_boot(get_absolute_time());
    s_check_frames = s_frames;
}

// --- console host -------------------------------------------------------------------------------------------------
static void host_changed(void) { s_dirty = true; }

static bool host_save(void) {
    set_running(false);                     // core 1 pauses during the write: stop the drive first
    bool ok = params_save(&s_params);
    audio_check_restart();                  // the main loop turns the drive back on
    return ok;
}

static int32_t host_env(void) { return s_dsp.in_env; }

static bool host_running(void) { return s_running; }

static float db_of(int32_t v, int32_t full) { return v > 0 ? 20.0f * log10f((float)v / (float)full) : -200.0f; }

static void host_status(void) {
    static const char *const MODES[] = {"fundamental", "mix", "harmonic"};
    float mhz = (float)clock_get_hz(clk_sys) / 1e6f;
    uint32_t cycles = s_dsp_max_cycles;
    s_dsp_max_cycles = 0;
    printf("switch %s, mode %s%s, intensity %ld%%, LED %ld%%\n", s_ctl.on ? "on" : "off", MODES[s_mode],
           s_params.mode_override >= 0 ? " (mode_override)" : "", (long)(s_ctl.intensity_q16 * 100 / 65536),
           (long)s_params.led_pct);
    printf("battery %ld mV%s%s\n", (long)s_ctl.vbat_mv, s_ctl.batt_ok ? "" : " (too low to drive: amp off)",
           s_ctl.batt_low && s_ctl.batt_ok ? " (low)" : "");
    printf("audio clocks %s at %.1f kHz%s, drive %s, clk_sys %.0f MHz\n",
           s_audio_ok ? "ok" : (s_audio_hz == 0 ? "MISSING" : "WRONG RATE"), (double)s_audio_hz / 1000.0,
           s_audio_ok || s_audio_hz == 0 ? "" : " (want 48)", s_running ? "on" : "off", (double)mhz);
    printf("pickup %.1f dBFS, gate %s, ", (double)db_of(s_dsp.in_env, 1 << 27), s_dsp.gate_on ? "open" : "closed");
    if (s_running) {
        printf("AGC gain %+.1f dB\n", (double)db_of(s_dsp.gain, DSP_Q24_ONE));
    } else {
        printf("AGC gain - (drive off)\n");
    }
    printf("DSP worst case %lu cycles = %.2f us of the 20.83 us frame (since the last status)\n",
           (unsigned long)cycles, (double)(cycles / mhz));
}

static const console_host_t HOST = {
    .params = &s_params,
    .changed = host_changed,
    .save = host_save,
    .input_env = host_env,
    .running = host_running,
    .print_status = host_status,
};

// --- main loop ----------------------------------------------------------------------------------------------------
static void update_mode(void) {
    int mode = s_params.mode_override >= 0 ? (int)s_params.mode_override : s_ctl.mode;
    if (mode != s_mode) {
        s_mode = mode;
        s_dirty = true;
    }
    if (s_dirty && !s_next_ready) {         // core 1 took the previous set
        dsp_coefs(&s_next, &s_params, s_mode);
        __dmb();
        s_next_ready = true;
        s_dirty = false;
    }
}

static void tick(uint32_t now) {
    controls_poll(&s_ctl);
    update_mode();
    uint32_t dt = now - s_check_ms;
    if (dt >= AUDIO_CHECK_MS) {
        uint32_t f = s_frames;
        // per elapsed time: a console write that holds this loop up stretches the window past 100 ms
        s_audio_hz = (uint32_t)((uint64_t)(f - s_check_frames) * 1000u / dt);
        s_audio_ok = s_audio_hz >= AUDIO_MIN_HZ && s_audio_hz <= AUDIO_MAX_HZ;
        s_check_frames = f;
        s_check_ms = now;
    }
    // no battery (USB alone) means no 5 V for the amp; no audio clocks means nothing to drive with
    set_running(s_ctl.on && s_ctl.batt_ok && s_audio_ok);
    s_dsp.intensity_q16 = s_ctl.intensity_q16;
    controls_led(&s_ctl, s_mode, s_running, (int)s_params.led_pct, now);
}

int main(void) {
    // First: SDOUT/SCLK/LRCK are driven by the PCM1808 (its mode is set by its own MD0/MD1/FMT pins), so the
    // RP2040's pulls are only dead weight on them.  Amp off until the audio runs.
    for (uint p = PIN_I2S_SDOUT; p <= PIN_I2S_LRCK; p++) gpio_disable_pulls(p);
    gpio_init(PIN_AMP_SD);
    gpio_put(PIN_AMP_SD, 0);
    gpio_set_dir(PIN_AMP_SD, GPIO_OUT);
    set_sys_clock_khz(SYS_KHZ_IDLE, true);

    stdio_init_all();
    controls_init(&s_ctl);
    bool loaded = params_load(&s_params);
    s_mode = s_params.mode_override >= 0 ? (int)s_params.mode_override : s_ctl.mode;
    dsp_coefs_t c;
    dsp_coefs(&c, &s_params, s_mode);
    dsp_init(&s_dsp, &c);
    audio_io_start(on_frame);
    audio_check_restart();
    console_init(&HOST);

    uint32_t last = to_ms_since_boot(get_absolute_time());
    bool greeted = false;
    for (;;) {
        uint32_t now = to_ms_since_boot(get_absolute_time());
        if (now != last) {
            last = now;
            tick(now);
        }
        if (!greeted && stdio_usb_connected()) {
            greeted = true;
            printf("\nparaSustain v1.1: %s parameters. help lists the commands.\n> ",
                   loaded ? "saved" : "default");
        }
        console_poll(now);
    }
}
