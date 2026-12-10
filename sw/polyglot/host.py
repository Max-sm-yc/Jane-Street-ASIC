"""SPI host driver (P7c): drives a ``Chip`` through its pins only.

``SpiHost`` generates cycle-level pin stimulus (mode 0) with ``sck_div`` clks
per SCK period (even, >= 4: clk/4 is the maximum rate). It never calls a
back-door helper of the chip; the only chip method it uses is ``step``.

MISO is sampled at the SCK rising edge from the outputs the chip returned
BEFORE that edge was driven, the way a real master samples (no late sample).

Non-SPI pins: ``drive(cycle) -> (ui_bits, uio_in)`` supplies ``ui_in[4:0]`` and
``uio_in`` every clk (also during SPI traffic); ``on_clk(cycle, uo, uio, oe)``
sees every clk's outputs. ``trace`` records them when ``record`` is set.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence

from . import spi_target as sp
from .engine import EngineConfig
from .regmap import E_REGS, config_words

CS_SETUP = 4   # clks with CS_n low before the first SCK edge
CS_HOLD = 6    # clks with CS_n high after a frame (target sees it >= 2 clks later)


class SpiHost:
    def __init__(self, chip, sck_div: int = 4,
                 drive: Callable[[int], tuple[int, int]] | None = None,
                 on_clk: Callable[[int, int, int, int], None] | None = None,
                 record: bool = False, miso_sample_delay: int = 0):
        if sck_div < 4 or sck_div % 2:
            raise ValueError("sck_div must be an even number >= 4 (max SCK = clk/4)")
        if not -(sck_div // 2) <= miso_sample_delay < sck_div // 2:
            raise ValueError("miso_sample_delay must stay inside the SCK period")
        self.chip, self.div = chip, sck_div
        self.skew = miso_sample_delay   # clks after the rising edge (negative = before)
        self.drive, self.on_clk = drive, on_clk
        self.trace: list[tuple[int, int, int]] | None = [] if record else None
        self.cycle = 0
        self._uo = 0
        self._csn, self._sck, self._mosi = 1, 0, 0

    # -- pins ------------------------------------------------------------------
    def _clk(self) -> None:
        ui, uio = self.drive(self.cycle) if self.drive else (0, 0)
        ui = ui & 0x1F | self._mosi << 5 | self._csn << 6 | self._sck << 7
        uo, uio_out, oe = self.chip.step(ui, uio)
        self._uo = uo
        if self.trace is not None:
            self.trace.append((uo, uio_out, oe))
        if self.on_clk:
            self.on_clk(self.cycle, uo, uio_out, oe)
        self.cycle += 1

    def idle(self, clks: int) -> None:
        for _ in range(clks):
            self._clk()

    def _bit(self, mosi: int) -> int:
        """One SCK period: low half, rise, high half. Returns MISO as seen at the rise
        (``miso_sample_delay`` clks later or earlier if set)."""
        self._mosi = mosi
        sample = 0
        for i in range(self.div):
            if i == self.div // 2 + self.skew:
                sample = self._uo >> 7 & 1   # outputs held before this clk
            if i == self.div // 2:
                self._sck = 1
            self._clk()
        self._sck = 0
        return sample

    def frame(self, tx: Sequence[int], rx_bits: int = 0) -> list[int]:
        """CS_n low, clock out ``tx`` bytes then ``rx_bits`` more pulses (MOSI 0),
        CS_n high. Returns the sampled MISO bits of the pulses."""
        self._csn = 0
        self.idle(CS_SETUP)
        for b in tx:
            for i in range(8):
                self._bit(b >> (7 - i) & 1)
        bits = [self._bit(0) for _ in range(rx_bits)]
        self.idle(self.div // 2)
        self._csn = 1
        self.idle(CS_HOLD)
        return bits

    def abort(self, tx: Sequence[int], extra_bits: int = 0) -> None:
        """Clock ``tx`` bytes plus ``extra_bits`` bits, then raise CS_n mid-frame."""
        self._csn = 0
        self.idle(CS_SETUP)
        for b in tx:
            for i in range(8):
                self._bit(b >> (7 - i) & 1)
        for _ in range(extra_bits):
            self._bit(1)
        self.idle(self.div // 2)
        self._csn = 1
        self.idle(CS_HOLD)

    # -- commands --------------------------------------------------------------
    @staticmethod
    def _w(words: Sequence[int]) -> list[int]:
        return [x for w in words for x in (w >> 24 & 255, w >> 16 & 255, w >> 8 & 255, w & 255)]

    @staticmethod
    def _words(bits: list[int], n: int) -> list[int]:
        # the first pulse after the dummy byte samples bit 31 (MISO leads by one bit)
        return [int("".join(map(str, bits[32 * i:32 * i + 32])), 2) for i in range(n)]

    def write_reg(self, addr: int, data: int | Sequence[int]) -> None:
        words = [data] if isinstance(data, int) else list(data)
        self.frame([sp.CMD_WRITE_REG, addr >> 8, addr & 255, *self._w(words)])

    def read_reg(self, addr: int, n: int = 1) -> int | list[int]:
        bits = self.frame([sp.CMD_READ_REG, addr >> 8, addr & 255, 0], 32 * n)
        out = self._words(bits, n)
        return out[0] if n == 1 else out

    def load_program(self, engine: int, words: Sequence[int], addr: int = 0) -> None:
        self.frame([sp.CMD_WRITE_IMEM, engine, addr, *self._w(words)])

    def configure(self, engine: int, cfg: EngineConfig) -> None:
        """Write every config register of ``engine`` (must be halted)."""
        base = 0x100 * (engine + 1)
        for off, val in config_words(cfg):
            self.write_reg(base + off, val)

    def set_ring(self, engine: int, kind: str, base: int, size: int) -> None:
        r = 0x100 * (engine + 1) + E_REGS[f"{kind.upper()}_RING_BASE"]
        self.write_reg(r, base)
        self.write_reg(r + 4, size)

    def set_rx_dest(self, engine: int, dest: int) -> None:
        self.write_reg(0x100 * (engine + 1) + E_REGS["RX_DEST"], dest)

    def ctrl(self, run: int = 0, halt: int = 0, step: int = 0, restart: int = 0) -> None:
        self.frame([sp.CMD_CTRL, run, halt, step, restart])

    def start(self, mask: int) -> None:
        self.ctrl(run=mask)

    def halt(self, mask: int) -> None:
        self.ctrl(halt=mask)

    def step_engines(self, mask: int) -> None:
        self.ctrl(step=mask)

    def restart(self, mask: int) -> None:
        self.ctrl(restart=mask)

    def tx_push(self, engine: int, words: int | Sequence[int]) -> None:
        words = [words] if isinstance(words, int) else list(words)
        self.frame([sp.CMD_TX_PUSH, engine, *self._w(words)])

    def rx_pop(self, engine: int, n: int = 1) -> list[int]:
        return self._words(self.frame([sp.CMD_RX_POP, engine, 0], 32 * n), n)

    def read_dmem(self, addr: int, n: int = 1) -> list[int]:
        return self._words(self.frame([sp.CMD_READ_DMEM, addr >> 8, addr & 255, 0], 32 * n), n)

    def write_dmem(self, addr: int, words: Sequence[int]) -> None:
        self.frame([sp.CMD_WRITE_DMEM, addr >> 8, addr & 255, *self._w(words)])

    def exec(self, engine: int, word: int) -> None:
        self.frame([sp.CMD_EXEC, engine, *self._w([word])])

    def status(self) -> int:
        return self._words(self.frame([sp.CMD_STATUS, 0], 32), 1)[0]
