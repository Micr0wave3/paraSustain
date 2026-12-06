"""Tests of src/i2s.pio and audio_io.c's core-1 loop on the cycle-level PIO model in pio_sim.py.

   python firmware/test/test_i2s_pio.py [test_name ...]
"""
import os
import random
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pio_sim  # noqa: E402

PIO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "i2s.pio")
FS = 48000.0
START_US = 7.3          # the state machines start mid-frame: bus frame = (t + START_US) / frame


def words(n, seed):
    rnd = random.Random(seed)
    return [rnd.getrandbits(32) for _ in range(n)]


def at_frame(f):
    """Simulation time at which the bus reaches frame f."""
    return f / FS - START_US * 1e-6


def test_programs_fit_their_pio():
    for name, p in pio_sim.assemble(PIO).items():
        assert len(p["code"]) <= 32, (name, len(p["code"]))


def test_labels_are_not_pioasm_keywords():
    # pioasm (SDK 2.x) lexes `left` / `right` / `auto` ... as keywords: such a label stops the firmware build
    for name, p in pio_sim.assemble(PIO).items():
        clash = sorted(l for l in p["labels"] if l.lower() in pio_sim.PIOASM_KEYWORDS)
        assert not clash, (name, clash)


def test_rx_takes_each_frames_right_word_at_the_next_frame_start():
    for hz in (125e6, 64e6):
        L, R = words(12, 1), words(12, 2)
        pushed, amp = pio_sim.run(hz, L, R, start_us=START_US)
        frames = [f for f, w in pushed]
        assert frames == list(range(frames[0], frames[0] + len(frames))), (hz, frames)    # one word per frame
        assert frames[0] <= 2 and len(frames) >= 9, (hz, frames)
        for f, w in pushed:
            assert w == R[f - 1], (hz, f, hex(w), hex(R[f - 1]))


def test_tx_plays_each_word_in_both_slots_two_frames_later():
    # word k is complete at the start of frame k + 1, which the TX machine has already started: it goes out in
    # frame k + 2 (1.5 frames = 31 us from the middle of its capture to the middle of its playback)
    for hz in (125e6, 64e6):
        L, R = words(12, 3), words(12, 4)
        pushed, amp = pio_sim.run(hz, L, R, start_us=START_US)
        for k in range(1, 12 - 3):
            assert amp.L[k + 2] == R[k] and amp.R[k + 2] == R[k], (hz, k, hex(amp.L[k + 2]), hex(R[k]))
        assert amp.min_setup > 50e-9, (hz, amp.min_setup)                 # DIN is steady well before each edge


def test_tx_is_silent_while_the_core_is_paused_and_the_delay_recovers():
    # a flash write pauses core 1: the RX FIFO fills and stalls, the TX FIFO runs dry.  Afterwards the loop must
    # catch up to the newest word, not keep the backlog as extra delay.
    n = 40
    L, R = words(n, 5), words(n, 6)
    pushed, amp = pio_sim.run(125e6, L, R, start_us=START_US, pause=(at_frame(10.5), 20 / FS))
    for k in range(12, 30):
        assert amp.L[k] == 0 and amp.R[k] == 0, (k, hex(amp.L[k]))
    for k in range(34, n - 3):
        assert amp.L[k + 2] == R[k] and amp.R[k + 2] == R[k], (k, hex(amp.L[k + 2]), hex(R[k]))


def test_rx_and_tx_resync_after_an_sclk_glitch():
    n = 16
    L, R = words(n, 7), words(n, 8)
    pushed, amp = pio_sim.run(125e6, L, R, start_us=START_US, glitch_at=at_frame(6.3))
    bad = [f for f, w in pushed if w != R[f - 1]]
    assert bad and max(bad) <= 7, bad                     # the glitch did corrupt a word, and only around it
    for k in range(8, n - 3):
        assert amp.L[k + 2] == R[k] and amp.R[k + 2] == R[k], (k, hex(amp.L[k + 2]), hex(R[k]))


def test_the_model_breaks_when_the_pio_clock_is_too_slow():
    # 12 MHz (clk_sys on the reference clock while the PLL is being changed): too few cycles per SCLK bit.
    # If this passed, the tests above could not catch a timing problem.
    L, R = words(12, 9), words(12, 10)
    pushed, amp = pio_sim.run(12e6, L, R, start_us=START_US)
    assert not all(w == R[f - 1] for f, w in pushed) or len(pushed) < 9


if __name__ == "__main__":
    fails = 0
    only = sys.argv[1:]
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn) and (not only or name in only):
            try:
                fn()
                print("PASS", name)
            except Exception:
                fails += 1
                print("FAIL", name)
                traceback.print_exc()
    print("%d failed" % fails)
    sys.exit(1 if fails else 0)
