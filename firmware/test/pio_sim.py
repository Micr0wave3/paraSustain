"""Cycle-level model of the parts of the RP2040 PIO that src/i2s.pio uses, plus the I2S bus around it.

   Assembles the .pio text itself (so the tests run the real programs), executes one instruction per state machine per
   system clock, and sees GPIO inputs through the 2-cycle input synchroniser.  Covers: wait gpio-relative 'pin',
   in pins / out pins (shift left, autopush), jmp (always, x--, pin), set x/y, mov (isr/x <- null, y <- osr,
   osr <- y), pull noblock, .wrap_target / .wrap, labels.  Anything else raises.
"""
import re
from collections import deque

MASK = 0xFFFFFFFF

# Words pioasm's lexer reserves (instructions, operands, and the SDK 2.x `.in/.out/.mov_status` arguments).  A label
# spelled like one of these is a syntax error in pioasm even though this model's assembler would accept it.
PIOASM_KEYWORDS = {
    "jmp", "wait", "in", "out", "push", "pull", "mov", "irq", "set", "nop", "side", "side_set", "opt", "pindirs",
    "pins", "pin", "gpio", "osre", "x", "y", "null", "isr", "osr", "status", "pc", "exec", "block", "noblock",
    "iffull", "ifempty", "clear", "nowait", "rel", "prev", "next", "left", "right", "auto", "manual", "rxfifo",
    "txfifo", "public", "program", "define", "origin", "wrap", "wrap_target", "word", "lang_opt", "clock_div",
    "fifo", "mov_status", "pio_version", "tx", "rx", "txrx", "txput", "txget", "putget",
}


def assemble(path):
    """{program name: {"code": [ops], "labels": {}, "wrap_target": i, "wrap": i}}"""
    progs, cur = {}, None
    for raw in open(path, encoding="utf-8"):
        line = raw.split(";")[0].strip()
        if not line:
            continue
        if line.startswith(".program"):
            cur = {"code": [], "labels": {}, "wrap_target": 0, "wrap": None}
            progs[line.split()[1]] = cur
            continue
        if line == ".wrap_target":
            cur["wrap_target"] = len(cur["code"])
            continue
        if line == ".wrap":
            cur["wrap"] = len(cur["code"]) - 1
            continue
        m = re.match(r"(?:public\s+)?(\w+):$", line)
        if m:
            cur["labels"][m.group(1)] = len(cur["code"])
            continue
        cur["code"].append(parse(line))
    for p in progs.values():
        if p["wrap"] is None:
            p["wrap"] = len(p["code"]) - 1
        for op in p["code"]:
            if op[0] == "jmp" and op[2] not in p["labels"]:
                raise ValueError("unknown label %s" % op[2])
    return progs


def parse(line):
    t = line.replace(",", " ").split()
    k = t[0]
    if k == "wait" and t[2] == "pin":
        return ("wait", int(t[1]), int(t[3]))
    if k in ("in", "out") and t[1] == "pins":
        if int(t[2]) != 1:
            raise ValueError(line)
        return (k,)
    if k == "jmp":
        if len(t) == 2:
            return ("jmp", None, t[1])
        if t[1] in ("x--", "pin"):
            return ("jmp", t[1], t[2])
    if k == "set" and t[1] in ("x", "y"):
        return ("set", t[1], int(t[2]))
    if k == "mov" and (t[1], t[2]) in (("isr", "null"), ("x", "null"), ("y", "osr"), ("osr", "y")):
        return ("mov", t[1], t[2])
    if k == "pull" and t[1:] == ["noblock"]:
        return ("pull",)
    raise ValueError("unsupported instruction: " + line)


class SM:
    def __init__(self, prog, entry, in_base, jmp_pin, out_pin=None, fifo_depth=8):
        self.p, self.pc = prog, prog["labels"][entry]
        self.in_base, self.jmp_pin, self.out_pin = in_base, jmp_pin, out_pin
        self.x = self.y = self.isr = self.osr = 0
        self.isr_n = 0
        self.rx, self.tx, self.depth = deque(), deque(), fifo_depth
        self.out_value = 0

    def step(self, seen):
        """Executes one cycle with synchronised pin levels `seen` (gpio -> 0/1)."""
        op = self.p["code"][self.pc]
        k, jump = op[0], None
        if k == "wait":
            if seen[self.in_base + op[2]] != op[1]:
                return                                       # stall
        elif k == "in":
            if self.isr_n == 31 and len(self.rx) >= self.depth:
                return                                       # autopush into a full FIFO stalls
            self.isr = ((self.isr << 1) | seen[self.in_base]) & MASK
            self.isr_n += 1
            if self.isr_n == 32:
                self.rx.append(self.isr)
                self.isr, self.isr_n = 0, 0
        elif k == "out":
            self.out_value = self.osr >> 31
            self.osr = (self.osr << 1) & MASK
        elif k == "jmp":
            cond = op[1]
            if cond is None:
                jump = op[2]
            elif cond == "x--":
                if self.x != 0:
                    jump = op[2]
                self.x = (self.x - 1) & MASK
            elif cond == "pin" and seen[self.jmp_pin]:
                jump = op[2]
        elif k == "set":
            setattr(self, op[1], op[2])
        elif k == "mov":
            dst, src = op[1], op[2]
            if dst == "isr":
                self.isr, self.isr_n = 0, 0
            elif dst == "x":
                self.x = 0
            elif dst == "y":
                self.y = self.osr
            else:
                self.osr = self.y
        elif k == "pull":
            self.osr = self.tx.popleft() if self.tx else self.x
        if jump is not None:
            self.pc = self.p["labels"][jump]
        elif self.pc == self.p["wrap"]:
            self.pc = self.p["wrap_target"]
        else:
            self.pc += 1


class I2SBus:
    """PCM1808 as I2S master: SCLK = 64 fs, LRCK low = left, MSB one SCLK after each LRCK edge, data changes
       t_data after each SCLK falling edge.  Word k of each channel goes out in frame k."""

    def __init__(self, left, right, fs=48000.0, t0=0.0, t_data=30e-9):
        self.L, self.R, self.fs, self.t0, self.t_data = left, right, fs, t0, t_data
        self.half = 1.0 / (128 * fs)
        self.glitches = []                                   # (start, length): extra SCLK high pulses

    def h(self, t):
        return int((t - self.t0) // self.half)

    def word_bit(self, g, L, R):
        f, b = divmod(g, 64)
        if b == 0:
            return R[f - 1] & 1 if 0 < f <= len(R) else 0
        if f >= len(L):
            return 0
        if b <= 32:
            return (L[f] >> (32 - b)) & 1
        return (R[f] >> (64 - b)) & 1

    def pins(self, t):
        h = self.h(t)
        sclk = h & 1
        for start, length in self.glitches:
            if start <= t < start + length:
                sclk = 1
        lrck = 1 if (h // 2) % 64 >= 32 else 0
        sdout = self.word_bit(self.h(t - self.t_data) // 2, self.L, self.R)
        return sclk, lrck, sdout


class Amp:
    """MAX98357A input: samples DIN on SCLK rising edges, decodes both slots of every frame."""

    def __init__(self, frames):
        self.L, self.R = [0] * (frames + 2), [0] * (frames + 2)
        self.min_setup = 1.0

    def sample(self, g, bit, setup):
        self.min_setup = min(self.min_setup, setup)
        f, b = divmod(g, 64)
        if b == 0:
            if f >= 1:
                self.R[f - 1] |= bit
        elif b <= 32:
            self.L[f] |= bit << (32 - b)
        else:
            self.R[f] |= bit << (64 - b)


def run(sys_hz, left, right, core_delay_us=3.0, start_us=7.3, pause=None, glitch_at=None, frames=None):
    """Simulates RX (pio0) and TX (pio1) on one shared bus with core 1's loop from audio_io.c in between:
       wait for an RX word, drain to the newest, spend core_delay_us, queue it for TX only if the TX FIFO is
       empty.  pause = (start_s, length_s) stops core 1 (flash write).  Returns ([(bus frame at the push,
       word)], amp)."""
    import os
    progs = assemble(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src", "i2s.pio"))
    SDOUT, SCLK, LRCK, DIN = 2, 3, 4, 12
    bus = I2SBus(left, right, t0=-start_us * 1e-6)
    if glitch_at is not None:
        bus.glitches.append((glitch_at, 30e-9))
    rx = SM(progs["i2s_rx_slave"], "entry", in_base=SDOUT, jmp_pin=LRCK)
    tx = SM(progs["i2s_tx_slave"], "entry", in_base=SCLK, jmp_pin=LRCK, out_pin=DIN)
    frames = frames or len(left)
    amp = Amp(frames)
    dt = 1.0 / sys_hz
    n_end = int(frames / 48000.0 * sys_hz)
    hist = deque([(0, 0, 0)] * 3, maxlen=3)                 # 2-flop synchroniser
    din, din_t, din_prev, din_prev_t = 0, -1.0, 0, -1.0                   # DIN low long before the start
    pushed, core_busy_until, core_word = [], None, None
    prev_h = bus.h(0.0)
    for n in range(n_end):
        t = n * dt
        h = bus.h(t)
        for hh in range(prev_h + 1, h + 1):                 # SCLK rising edges since the last cycle
            if hh & 1:
                te = bus.t0 + hh * bus.half
                if din_t <= te:
                    amp.sample(hh // 2, din, te - din_t)
                else:                                       # DIN changed after this edge
                    amp.sample(hh // 2, din_prev, te - din_prev_t)
        prev_h = h
        hist.append(bus.pins(t))
        sclk, lrck, sdout = hist[0]
        seen = {SDOUT: sdout, SCLK: sclk, LRCK: lrck}
        n_rx = len(rx.rx)
        rx.step(seen)
        if len(rx.rx) > n_rx:
            pushed.append((h // 128, rx.rx[-1]))
        tx.step(seen)
        if tx.out_value != din:
            din_prev, din_prev_t = din, din_t
            din, din_t = tx.out_value, t + dt
        paused = pause is not None and pause[0] <= t < pause[0] + pause[1]
        if paused:
            continue
        if core_busy_until is None and rx.rx:
            while rx.rx:
                core_word = rx.rx.popleft()
            core_busy_until = t + core_delay_us * 1e-6
        if core_busy_until is not None and t >= core_busy_until:
            if not tx.tx:
                tx.tx.append(core_word)
            core_busy_until = None
    return pushed, amp
