// USB serial console (any terminal, 115200 8N1 or whatever it offers: USB CDC ignores the baud rate).
#pragma once
#include <stdbool.h>
#include <stdint.h>
#include "params.h"

typedef struct {
    sus_params_t *params;           // live parameters, owned by core 0
    void (*changed)(void);          // the parameters changed: rebuild the DSP coefficients
    bool (*save)(void);             // write the parameters to flash (the drive stops meanwhile)
    int32_t (*input_env)(void);     // pickup envelope, Q27
    bool (*running)(void);          // switched on and driving the coil
    void (*print_status)(void);
} console_host_t;

void console_init(const console_host_t *host);
void console_poll(uint32_t now_ms);    // non-blocking; call from the main loop
