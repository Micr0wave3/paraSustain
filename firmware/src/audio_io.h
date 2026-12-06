// I2S audio in and out through two PIO state machines slaved to the PCM1808's clocks.
#pragma once
#include <stdint.h>

// Called on core 1 once per frame (n = 1): in_l is NULL (the aux slot is not captured in v1), in_r is the bridge
// pickup word (Q31), *out receives the word for the amp.  Runs from RAM; must finish well inside 20.8 us.
typedef void (*audio_cb_t)(const int32_t *in_l, const int32_t *in_r, int32_t *out, int n);

// Starts both state machines and launches core 1 running the callback, frame by frame.  There is no DMA block:
// a sustainer is a feedback loop, and each block of buffering is phase lag at the string (see the build guide).
void audio_io_start(audio_cb_t cb);
