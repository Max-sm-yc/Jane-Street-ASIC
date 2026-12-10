"""External device models for the firmware tests: callables ``dev(bench, cycle)``
run after each clk. They see what the chip drives (``bench.pin``) and set the
inputs for the next clk (``bench.set_in``). Model latency is one clk."""
from __future__ import annotations


class SpiTargetModel:
    """SPI target, modes 0-3, any word length and bit order. Pins default to the
    ``spi_ctrl.pasm`` map: SCK=P0, MOSI=P1, CS=P2 (chip outputs), MISO=P8 (input)."""

    def __init__(self, cpol: int, cpha: int, bits: int, lsb: bool, tx_words: list[int],
                 sck: int = 0, mosi: int = 1, cs: int = 2, miso: int = 8):
        self.cpol, self.cpha, self.bits, self.lsb = cpol, cpha, bits, lsb
        self.tx_words = list(tx_words)
        self.p = (sck, mosi, cs, miso)
        self.rx: list[int] = []          # words seen on MOSI, one per complete frame
        self.partial: list[int] = []     # bit counts of incomplete frames
        self.prev = (cpol, 1)            # (sck, cs)
        self.out_bits: list[int] = []
        self.in_bits: list[int] = []
        self.launched = 0
        self.frames = 0
        self.armed = False

    def _order(self, w: int) -> list[int]:
        r = range(self.bits)
        return [(w >> (i if self.lsb else self.bits - 1 - i)) & 1 for i in r]

    def _word(self, bits: list[int]) -> int:
        v = 0
        for i, x in enumerate(bits):
            v |= x << (i if self.lsb else self.bits - 1 - i)
        return v

    def __call__(self, b, cycle: int) -> None:
        psck, pmosi, pcs, pmiso = self.p
        sck, cs, mosi = b.pin(psck), b.pin(pcs), b.pin(pmosi)
        if not self.armed:               # CS reads 0 until the controller drives it
            self.armed = cs == 1
            self.prev = (sck, cs)
            return
        psck_v, pcs_v = self.prev
        if cs != pcs_v:
            if cs == 0:                                  # frame start
                w = self.tx_words[self.frames] if self.frames < len(self.tx_words) else 0
                self.out_bits = self._order(w)
                self.in_bits, self.launched = [], 0
                if self.cpha == 0:                       # first bit is on the wire at CS
                    b.set_in(pmiso, self.out_bits[0])
                    self.launched = 1
            else:                                        # frame end
                if len(self.in_bits) == self.bits:
                    self.rx.append(self._word(self.in_bits))
                else:
                    self.partial.append(len(self.in_bits))
                self.frames += 1
                b.set_in(pmiso, 0)
        elif cs == 0 and sck != psck_v:
            leading = sck != self.cpol
            sample = leading if self.cpha == 0 else not leading
            if sample:
                if len(self.in_bits) < self.bits:
                    self.in_bits.append(mosi)
            elif self.launched < self.bits:
                b.set_in(pmiso, self.out_bits[self.launched])
                self.launched += 1
        self.prev = (sck, cs)


class I2cTarget:
    """7-bit I2C target on a resolved bus. ``step(scl, sda)`` takes the bus levels
    of this clk and updates the open-drain pulls ``pull_scl`` / ``pull_sda``.

    tx_data: bytes returned to a reading master (then 0xFF).
    stretch: clks the target holds SCL low right after the 8th data bit of each
             byte it receives (``stretch_on='ack'``) or after address match.
    nack_data_after: NACK data byte number n (0-based) written to us.
    """

    def __init__(self, addr: int, tx_data=(), stretch: int = 0, nack_data_after=None,
                 stretch_on: str = "all"):
        self.addr = addr
        self.tx = list(tx_data)
        self.stretch = stretch
        self.stretch_on = stretch_on     # 'all' bytes or only the 'addr' byte
        self.nack_after = nack_data_after
        self.pull_scl = 0
        self.pull_sda = 0
        self.rx: list[int] = []          # data bytes written to this target
        self.log: list[tuple] = []       # ("start",), ("addr", a, rw), ("w", b), ("r", b), ("stop",)
        self.mode = "idle"               # idle | rx | tx | ignore
        self.is_addr = False
        self.rise = 0
        self.sh = 0
        self.cur: list[int] = []
        self.hold = 0
        self.scl, self.sda = 1, 1
        self.in_txn = False
        self.nwr = 0

    def _drive(self, bit: int) -> None:
        self.pull_sda = 1 if bit == 0 else 0

    def _load_tx(self) -> None:
        byte = self.tx.pop(0) if self.tx else 0xFF
        self.log.append(("r", byte))
        self.cur = [(byte >> (7 - i)) & 1 for i in range(8)]
        self._drive(self.cur[0])

    def step(self, scl: int, sda: int) -> None:
        pscl, psda = self.scl, self.sda
        self.scl, self.sda = scl, sda
        if self.hold:
            self.hold -= 1
            if self.hold == 0:
                self.pull_scl = 0
        if pscl and scl:
            if psda and not sda:                       # START / repeated START
                self.log.append(("start",))
                self.in_txn = True
                self.mode, self.is_addr, self.rise, self.sh = "rx", True, 0, 0
                self.pull_sda = 0
            elif not psda and sda:                     # STOP
                if self.in_txn:
                    self.log.append(("stop",))
                self.in_txn = False
                self.mode, self.pull_sda = "idle", 0
        elif not pscl and scl and self.mode in ("rx", "tx"):          # rising
            self.rise += 1
            if self.mode == "rx" and self.rise <= 8:
                self.sh = self.sh << 1 | sda
            elif self.mode == "tx" and self.rise == 9:
                self.master_ack = sda == 0
        elif pscl and not scl and self.mode in ("rx", "tx"):          # falling
            if self.mode == "rx":
                if self.rise == 8:
                    ack = True
                    if self.is_addr:
                        rw = self.sh & 1
                        if self.sh >> 1 == self.addr:
                            self.log.append(("addr", self.sh >> 1, rw))
                            self.next = "tx" if rw else "rx"
                        else:
                            ack, self.next = False, "ignore"
                    else:
                        self.log.append(("w", self.sh))
                        self.rx.append(self.sh)
                        ack = not (self.nack_after is not None and self.nwr == self.nack_after)
                        self.nwr += 1
                    if ack:
                        self.pull_sda = 1
                        if self.stretch and (self.stretch_on == "all" or self.is_addr):
                            self.pull_scl, self.hold = 1, self.stretch
                    else:
                        self.pull_sda = 0
                        if self.is_addr:
                            self.mode = "ignore"
                elif self.rise == 9:                   # ack clock done
                    self.pull_sda = 0
                    self.rise, self.sh = 0, 0
                    if self.is_addr:
                        self.is_addr = False
                        if self.next == "tx":
                            self.mode, self.rise = "tx", 0
                            self._load_tx()
                        elif self.next == "ignore":
                            self.mode = "ignore"
            else:                                      # tx
                if 1 <= self.rise < 8:
                    self._drive(self.cur[self.rise])
                elif self.rise == 8:
                    self.pull_sda = 0
                elif self.rise == 9:
                    self.rise = 0
                    if self.master_ack:
                        self._load_tx()
                    else:
                        self.mode = "idle"


class I2cBus:
    """Wired-AND bus on P0 (SCL) / P1 (SDA) with pull-ups; one target."""

    def __init__(self, target: I2cTarget, scl: int = 0, sda: int = 1):
        self.t, self.p = target, (scl, sda)
        self.scl = self.sda = 1
        self.errors: list[tuple] = []    # push-pull high on a bus line (OE=1, value=1)

    def __call__(self, b, cycle: int) -> None:
        ps, pd = self.p
        low = lambda p: b.driven(p) and not b.pin(p)    # noqa: E731  open-drain low
        for p in self.p:
            if b.driven(p) and b.pin(p):                # a push-pull high shorts the pull-up bus
                self.errors.append((cycle, p))
        self.scl = 0 if low(ps) or self.t.pull_scl else 1
        self.sda = 0 if low(pd) or self.t.pull_sda else 1
        self.t.step(self.scl, self.sda)
        b.set_in(ps, self.scl)
        b.set_in(pd, self.sda)


class OneWireSlave:
    """1-Wire device on DQ (default P0): presence pulse after a reset, command
    byte via write slots, then (READ ROM 0x33) 64 ROM bits in read slots."""

    def __init__(self, rom: bytes, pin: int = 0, us: int = 60, hold_us: int = 40):
        assert len(rom) == 8
        self.rom_bits = [(rom[i // 8] >> (i % 8)) & 1 for i in range(64)]
        self.pin, self.us, self.hold_us = pin, us, hold_us
        self.state = "idle"
        self.m_prev = 0
        self.t_fall = 0
        self.pull = 0
        self.pull_until = None
        self.presence_at = None
        self.sample_at = None
        self.cmdbits: list[int] = []
        self.k = 0
        self.bus = 1
        self.resets = 0
        self.commands: list[int] = []

    def __call__(self, b, cycle: int) -> None:
        us = self.us
        m = int(b.driven(self.pin) and not b.pin(self.pin))      # master pulls low
        if self.pull_until is not None and cycle >= self.pull_until:
            self.pull, self.pull_until = 0, None
        if self.presence_at is not None and cycle >= self.presence_at:
            self.pull, self.pull_until, self.presence_at = 1, cycle + 120 * us, None
        if m and not self.m_prev:                                # falling edge
            self.t_fall = cycle
            if self.state == "cmd":
                self.sample_at = cycle + 30 * us
            elif self.state == "tx":
                if self.rom_bits[self.k] == 0:
                    self.pull, self.pull_until = 1, cycle + self.hold_us * us
                self.k += 1
                if self.k == 64:
                    self.state = "idle"
        elif self.m_prev and not m:                              # master released
            if cycle - self.t_fall >= 400 * us:                  # reset pulse
                self.state, self.cmdbits = "cmd", []
                self.presence_at = cycle + 30 * us
                self.resets += 1
        if self.sample_at is not None and cycle >= self.sample_at:
            self.cmdbits.append(0 if m else 1)
            self.sample_at = None
            if len(self.cmdbits) == 8:
                byte = sum(v << i for i, v in enumerate(self.cmdbits))
                self.commands.append(byte)
                self.state, self.k = ("tx", 0) if byte == 0x33 else ("idle", 0)
        self.m_prev = m
        self.bus = 0 if (m or self.pull) else 1
        b.set_in(self.pin, self.bus)


class PulledUpLine:
    """Open-drain line with only a pull-up (no device): reflects the master."""

    def __init__(self, pin: int = 0):
        self.pin, self.bus = pin, 1

    def __call__(self, b, cycle: int) -> None:
        self.bus = 0 if (b.driven(self.pin) and not b.pin(self.pin)) else 1
        b.set_in(self.pin, self.bus)


class SpiMasterModel:
    """Python SPI master driving the ``spi_target.pasm`` pins: MOSI=P8, SCK=P9,
    CS=P10 (chip inputs), MISO=P13 (chip output). ``h`` = clks per half SCK
    period (clk/8 is h=4). Samples MISO like real hardware: from the outputs
    present before it drives the sampling edge."""

    def __init__(self, cpol, cpha, bits, lsb, words, h, start, gap=120, lead_cs=12, abort=None,
                 cs_after=None):
        self.cpol, self.cpha, self.bits, self.lsb, self.h = cpol, cpha, bits, lsb, h
        self.ev: dict[int, dict[str, int]] = {}
        self.samples: list[int] = []         # cycles (the step in which the edge is driven)
        self.frame_of: list[int] = []
        self.rx_bits: list[list[int]] = [[] for _ in words]
        self.state = {"cs": 1, "sck": cpol, "mosi": 0}
        t = start
        for fi, w in enumerate(words):
            order = [(w >> (i if lsb else bits - 1 - i)) & 1 for i in range(bits)]
            self.ev.setdefault(t, {})["cs"] = 0
            t0 = t + lead_cs
            if abort and fi in abort:
                order = order[:abort[fi]]          # CS goes high after this many bits
            for k, bit in enumerate(order):
                lead = t0 + 2 * h * k
                trail = lead + h
                setm = lead - 3 if cpha == 0 else lead
                self.ev.setdefault(setm, {})["mosi"] = bit
                self.ev.setdefault(lead, {})["sck"] = 1 - cpol
                self.ev.setdefault(trail, {})["sck"] = cpol
                self.samples.append(lead if cpha == 0 else trail)
                self.frame_of.append(fi)
            t = t0 + 2 * h * len(order) + h
            if cs_after is not None and order:     # CS rises this many clks after the last
                k_ = len(order) - 1                # rising SCK edge (the target's sample edge)
                lead_ = t0 + 2 * h * k_
                t = (lead_ if cpol == 0 else lead_ + h) + cs_after
            self.ev.setdefault(t, {})["cs"] = 1
            t += gap
        self.end = t
        self.words_out = len(words)

    def __call__(self, b, cycle):
        nxt = cycle + 1
        for k, v in self.ev.get(nxt, {}).items():
            self.state[k] = v
        b.ext_ui = self.state["mosi"] | self.state["sck"] << 1 | self.state["cs"] << 2
        if nxt in self._smp:
            self.rx_bits[self._smp[nxt]].append(b.pin(13))

    def prepare(self):
        self._smp = {c: f for c, f in zip(self.samples, self.frame_of)}
        return self

    def miso_words(self):
        out = []
        for bits in self.rx_bits:
            v = 0
            for i, x in enumerate(bits):
                v |= x << (i if self.lsb else self.bits - 1 - i)
            out.append(v)
        return out
