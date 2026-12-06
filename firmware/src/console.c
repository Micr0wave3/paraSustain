// Line-based console over USB CDC: get/set/save parameters, status, the polarity test, and BOOTSEL reboot.
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "pico/bootrom.h"
#include "pico/stdlib.h"
#include "console.h"

#define LINE_LEN 80

// polarity test: pick a note twice, once per polarity, and keep the one whose note decays slower
#define PT_QUIET_DB    -45.0f   // the strings must be muted below this before each pick ...
#define PT_PICK_DB     -35.0f   // ... and the pick must reach this
#define PT_SETTLE_MS   300      // skip the pick transient
#define PT_MEASURE_MS  1500     // decay measured between the first and the last 100 ms of this window
#define PT_AVG_MS      100
#define PT_TIMEOUT_MS  20000
#define PT_MIN_DIFF    2.0f     // dB/s between the two trials needed for a verdict

enum { PT_IDLE, PT_QUIET, PT_PICK, PT_SETTLE, PT_MEASURE };

static const console_host_t *H;
static char s_line[LINE_LEN];
static int s_len;
static uint32_t s_last_ms;

static struct {
    int state, trial;
    uint32_t t0;
    int32_t saved_polarity, saved_override;
    float first, last;      // envelope sums over the first and the last PT_AVG_MS of the measurement
    float slope[2];         // dB/s for polarity +1, -1
} pt;

static float env_db(void) {
    int32_t e = H->input_env();
    return e > 0 ? 20.0f * log10f((float)e / (float)(1 << 27)) : -200.0f;
}

static void print_param(sus_params_t *p, const param_desc_t *d) {
    printf("  %-14s %6ld %-4s (%ld..%ld)  %s\n", d->name, (long)*params_slot(p, d), d->unit, (long)d->min,
           (long)d->max, d->help);
}

static void cmd_help(void) {
    printf("commands:\n"
           "  get [name]        show one or all parameters\n"
           "  set name value    change a parameter now (save keeps it after power-off)\n"
           "  save              write the parameters to flash\n"
           "  load              go back to the saved parameters\n"
           "  defaults          factory parameters (not kept until save)\n"
           "  status            switches, battery, pickup level, AGC gain, DSP load\n"
           "  polarity          show the drive polarity\n"
           "  polarity test     find the polarity: pick a note twice, the sustainer keeps the right one\n"
           "  bootsel           reboot into the USB bootloader (drag a new .uf2 onto RPI-RP2)\n");
}

static void cmd_get(const char *name) {
    int n;
    const param_desc_t *t = params_table(&n);
    if (name == NULL) {
        for (int i = 0; i < n; i++) print_param(H->params, &t[i]);
        return;
    }
    const param_desc_t *d = params_find(name);
    if (d == NULL) {
        printf("no parameter '%s' (get lists them)\n", name);
        return;
    }
    print_param(H->params, d);
}

static void cmd_set(const char *name, const char *value) {
    const param_desc_t *d = name ? params_find(name) : NULL;
    if (d == NULL || value == NULL) {
        printf("usage: set name value (get lists the names)\n");
        return;
    }
    char *end;
    long v = strtol(value, &end, 10);
    if (*end != '\0' || v < d->min || v > d->max) {
        printf("%s takes a whole number from %ld to %ld\n", d->name, (long)d->min, (long)d->max);
        return;
    }
    if (!params_valid(d, v)) {                  // in range but not allowed: polarity 0
        printf("%s: %s\n", d->name, d->help);
        return;
    }
    *params_slot(H->params, d) = (int32_t)v;
    H->changed();
    print_param(H->params, d);
}

static void pt_stop(void) {
    H->params->mode_override = pt.saved_override;
    H->changed();
    pt.state = PT_IDLE;
}

static void pt_abort(const char *why) {
    H->params->polarity = pt.saved_polarity;
    pt_stop();
    printf("polarity test stopped: %s; polarity stays %+ld\n", why, (long)H->params->polarity);
}

static void pt_trial(int trial, uint32_t now) {
    pt.trial = trial;
    H->params->polarity = trial == 0 ? 1 : -1;
    H->changed();
    pt.state = PT_QUIET;
    pt.t0 = now;
    printf("trial %d of 2 (polarity %+d): mute the strings, then pick the open low E hard and let it ring\n",
           trial + 1, trial == 0 ? 1 : -1);
}

static void pt_start(uint32_t now) {
    if (!H->running()) {
        printf("switch the sustainer on and turn the intensity up first\n");
        return;
    }
    pt.saved_polarity = H->params->polarity;
    pt.saved_override = H->params->mode_override;
    H->params->mode_override = 0;               // fundamental: the harmonic mode damps the fundamental on purpose
    pt_trial(0, now);
}

static void pt_verdict(void) {
    float a = pt.slope[0], b = pt.slope[1];
    printf("decay: polarity +1 %.1f dB/s, polarity -1 %.1f dB/s\n", (double)a, (double)b);
    if (fabsf(a - b) < PT_MIN_DIFF) {
        pt_abort("no clear difference (more intensity, a harder pick, or check the coil wiring)");
        return;
    }
    H->params->polarity = a > b ? 1 : -1;
    pt_stop();
    printf("polarity %+ld sustains: type save to keep it\n", (long)H->params->polarity);
}

static void pt_tick(uint32_t now) {        // once per millisecond
    if (pt.state == PT_IDLE) return;
    if (!H->running()) {
        pt_abort("the sustainer was switched off");
        return;
    }
    uint32_t t = now - pt.t0;
    float db = env_db();
    switch (pt.state) {
    case PT_QUIET:
    case PT_PICK:
        if (t > PT_TIMEOUT_MS) {
            pt_abort(pt.state == PT_QUIET ? "the strings never went quiet" : "no pick heard");
        } else if (pt.state == PT_QUIET && db < PT_QUIET_DB) {
            pt.state = PT_PICK;
        } else if (pt.state == PT_PICK && db > PT_PICK_DB) {
            pt.state = PT_SETTLE;
            pt.t0 = now;
        }
        break;
    case PT_SETTLE:
        if (t >= PT_SETTLE_MS) {
            pt.state = PT_MEASURE;
            pt.t0 = now;
            pt.first = pt.last = 0.0f;
        }
        break;
    case PT_MEASURE: {
        float e = (float)H->input_env();
        if (t < PT_AVG_MS) pt.first += e;
        if (t >= PT_MEASURE_MS - PT_AVG_MS) pt.last += e;
        if (t + 1 >= PT_MEASURE_MS) {
            float secs = (PT_MEASURE_MS - PT_AVG_MS) / 1000.0f;
            pt.slope[pt.trial] = pt.first > 0.0f && pt.last > 0.0f ? 20.0f * log10f(pt.last / pt.first) / secs
                                                                    : -200.0f;
            printf("  %.1f dB/s\n", (double)pt.slope[pt.trial]);
            if (pt.trial == 0) {
                pt_trial(1, now);
            } else {
                pt_verdict();
            }
        }
        break;
    }
    }
}

static void run(char *line, uint32_t now) {
    char *cmd = strtok(line, " \t");
    char *a1 = strtok(NULL, " \t");
    char *a2 = strtok(NULL, " \t");
    if (cmd == NULL) return;
    if (pt.state != PT_IDLE && strcmp(cmd, "status") != 0) {
        pt_abort("interrupted by a command");
    }
    if (!strcmp(cmd, "help") || !strcmp(cmd, "?")) {
        cmd_help();
    } else if (!strcmp(cmd, "get")) {
        cmd_get(a1);
    } else if (!strcmp(cmd, "set")) {
        cmd_set(a1, a2);
    } else if (!strcmp(cmd, "save")) {
        printf("%s\n", H->save() ? "saved" : "save failed");
    } else if (!strcmp(cmd, "load")) {
        printf("%s\n", params_load(H->params) ? "loaded" : "nothing saved: defaults");
        H->changed();
    } else if (!strcmp(cmd, "defaults")) {
        params_defaults(H->params);
        H->changed();
        printf("defaults (type save to keep them)\n");
    } else if (!strcmp(cmd, "status")) {
        H->print_status();
    } else if (!strcmp(cmd, "polarity")) {
        if (a1 != NULL && !strcmp(a1, "test")) {
            pt_start(now);
        } else {
            printf("polarity %+ld (polarity test finds it; set polarity -1 flips it)\n",
                   (long)H->params->polarity);
        }
    } else if (!strcmp(cmd, "bootsel")) {
        printf("rebooting into the USB bootloader\n");
        sleep_ms(100);
        reset_usb_boot(0, 0);
    } else {
        printf("unknown command '%s' (help lists them)\n", cmd);
    }
}

void console_init(const console_host_t *host) {
    H = host;
    pt.state = PT_IDLE;
}

void console_poll(uint32_t now_ms) {
    if (now_ms != s_last_ms) {
        s_last_ms = now_ms;
        pt_tick(now_ms);
    }
    for (int ch = getchar_timeout_us(0); ch != PICO_ERROR_TIMEOUT; ch = getchar_timeout_us(0)) {
        if (ch == '\r' || ch == '\n') {
            if (s_len > 0) {
                putchar('\n');
                s_line[s_len] = '\0';
                s_len = 0;
                run(s_line, now_ms);
                printf("> ");
            }
        } else if (ch == 8 || ch == 127) {      // backspace
            if (s_len > 0) {
                s_len--;
                printf("\b \b");
            }
        } else if (ch >= ' ' && ch < 127 && s_len < LINE_LEN - 1) {
            s_line[s_len++] = (char)ch;
            putchar(ch);                        // echo: most terminals do not echo locally
        }
    }
}
