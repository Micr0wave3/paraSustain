// I2S through PIO (see i2s.pio).  RX on PIO0, TX on PIO1 (each program needs most of one PIO's 32 instructions).
// Core 1 runs a frame-by-frame loop: wait for the bridge word, run the callback, queue the drive word.  A right-slot
// word is complete at a frame start, just after the TX machine has taken that frame's word, so it plays in the
// frame after: the RP2040 adds 1.5 frames (31 us, centre to centre) to the loop.  test/test_i2s_pio.py runs these
// programs and this loop on a cycle-level PIO model.
#include <stddef.h>
#include "hardware/gpio.h"
#include "hardware/pio.h"
#include "pico/flash.h"
#include "pico/multicore.h"
#include "audio_io.h"
#include "board.h"
#include "i2s.pio.h"

#define RX_PIO pio0
#define TX_PIO pio1

static audio_cb_t s_cb;
static uint s_rx_sm, s_tx_sm;

static void __not_in_flash_func(audio_core1)(void) {
    flash_safe_execute_core_init();     // lets core 0 pause this core while it writes the parameter sector
    for (;;) {
        int32_t in_r = (int32_t)pio_sm_get_blocking(RX_PIO, s_rx_sm);
        while (!pio_sm_is_rx_fifo_empty(RX_PIO, s_rx_sm)) {     // behind (after a pause): jump to the newest word
            in_r = (int32_t)pio_sm_get(RX_PIO, s_rx_sm);
        }
        int32_t out = 0;
        s_cb(NULL, &in_r, &out, 1);
        // Queue at most one word: a backlog in the TX FIFO would stay there as permanent loop delay.  In steady
        // state the FIFO is empty here (the TX machine took the last word at this frame's start).  With the drain
        // above this is a second guard: either one alone keeps the delay at 1.5 frames after a pause.
        if (pio_sm_is_tx_fifo_empty(TX_PIO, s_tx_sm)) pio_sm_put(TX_PIO, s_tx_sm, (uint32_t)out);
    }
}

void audio_io_start(audio_cb_t cb) {
    s_cb = cb;
    for (uint p = PIN_I2S_SDOUT; p <= PIN_I2S_LRCK; p++) {      // inputs only, no pulls: the PCM1808 drives all three
        gpio_init(p);
        gpio_disable_pulls(p);
    }

    uint off = (uint)pio_add_program(RX_PIO, &i2s_rx_slave_program);
    s_rx_sm = (uint)pio_claim_unused_sm(RX_PIO, true);
    pio_sm_config c = i2s_rx_slave_program_get_default_config(off);
    sm_config_set_in_pins(&c, PIN_I2S_SDOUT);           // pin 0 SDOUT, 1 SCLK, 2 LRCK
    sm_config_set_jmp_pin(&c, PIN_I2S_LRCK);
    sm_config_set_in_shift(&c, false, true, 32);        // MSB first, autopush each 32 bits
    sm_config_set_fifo_join(&c, PIO_FIFO_JOIN_RX);
    sm_config_set_clkdiv(&c, 1.0f);
    pio_sm_init(RX_PIO, s_rx_sm, off + i2s_rx_slave_offset_entry, &c);

    off = (uint)pio_add_program(TX_PIO, &i2s_tx_slave_program);
    s_tx_sm = (uint)pio_claim_unused_sm(TX_PIO, true);
    c = i2s_tx_slave_program_get_default_config(off);
    sm_config_set_in_pins(&c, PIN_I2S_SCLK);            // pin 0 SCLK, 1 LRCK
    sm_config_set_jmp_pin(&c, PIN_I2S_LRCK);
    sm_config_set_out_pins(&c, PIN_AMP_DIN, 1);
    sm_config_set_out_shift(&c, false, false, 32);      // MSB first, explicit pulls
    sm_config_set_fifo_join(&c, PIO_FIFO_JOIN_TX);
    sm_config_set_clkdiv(&c, 1.0f);
    pio_gpio_init(TX_PIO, PIN_AMP_DIN);
    pio_sm_set_consecutive_pindirs(TX_PIO, s_tx_sm, PIN_AMP_DIN, 1, true);
    pio_sm_init(TX_PIO, s_tx_sm, off + i2s_tx_slave_offset_entry, &c);

    multicore_launch_core1(audio_core1);
    pio_sm_set_enabled(RX_PIO, s_rx_sm, true);
    pio_sm_set_enabled(TX_PIO, s_tx_sm, true);
}
