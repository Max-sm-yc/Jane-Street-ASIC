"""Test bench for the protocol firmware (P9).

Everything goes through the chip pins the way a user would: programs are loaded
and engines configured and started over the SPI host interface (``SpiHost``),
data is streamed through the DMEM rings, and external devices are Python models
that see the chip outputs and drive ``ui_in[4:0]`` / ``uio_in`` every clk.
"""
from __future__ import annotations

import re
from pathlib import Path

from polyglot.asm import assemble
from polyglot.chip import Chip
from polyglot.host import SpiHost
from polyglot.regmap import E_REGS
from polyglot.trace import F_CLK, Recorder

FW = Path(__file__).resolve().parents[1] / "firmware"


def fw_source(name: str) -> str:
    """Firmware text with ``.include "file"`` lines expanded (pasm has none)."""
    text = (FW / name).read_text()
    return re.sub(r'^\s*\.include\s+"([^"]+)"\s*$',
                  lambda m: (FW / m.group(1)).read_text(), text, flags=re.M)


def build(name: str, **defines):
    return assemble(fw_source(name), defines=defines or None)


def ticks_clks(prog) -> float:
    return (prog.config.div_int * 256 + prog.config.div_frac) / 256


class Bench:
    """Chip + SpiHost + external-device hooks + value-change recorder.

    ``devices`` are callables ``dev(bench, cycle)`` run after every clk; they
    read ``bench.pin(P)`` (what the chip drives) and set ``bench.ext_ui`` /
    ``bench.ext_uio`` for the next clk. ``add_net`` registers a recorded net.
    """

    def __init__(self, n: int = 2, sck_div: int = 8, f_clk: int = F_CLK):
        self.chip = Chip(n_engines=n, f_clk=f_clk)
        self.f_clk = f_clk
        self.host = SpiHost(self.chip, sck_div=sck_div, drive=self._drive,
                            on_clk=self._on_clk)
        self.ext_ui = 0       # ui_in[4:0] = logical P8..P12
        self.ext_uio = 0      # uio_in = P0..P7
        self.uo = self.uio = self.oe = 0
        self.devices: list = []
        self.nets: dict = {}
        self.rec = Recorder([])
        self.progs: dict[int, object] = {}

    # -- pins --------------------------------------------------------------
    def pin(self, p: int) -> int:
        """Level the chip drives on logical pin ``p`` (0 if not driven)."""
        if p < 8:
            return (self.uio >> p) & 1 if (self.oe >> p) & 1 else 0
        if 13 <= p <= 15:
            return (self.uo >> (p - 10)) & 1
        raise ValueError("P8-P12 are input only")

    def driven(self, p: int) -> bool:
        return bool((self.oe >> p) & 1) if p < 8 else p >= 13

    def set_in(self, p: int, v: int) -> None:
        """External level on input pin P0-P7 (uio_in) or P8-P12 (ui_in)."""
        if p < 8:
            self.ext_uio = (self.ext_uio & ~(1 << p)) | (v & 1) << p
        else:
            self.ext_ui = (self.ext_ui & ~(1 << (p - 8))) | (v & 1) << (p - 8)

    def add_net(self, name: str, fn) -> None:
        self.nets[name] = fn
        self.rec.names.append(name)
        self.rec.changes[name] = []
        self.rec._last[name] = None

    def _drive(self, cycle):
        return self.ext_ui, self.ext_uio

    def _on_clk(self, cycle, uo, uio, oe):
        self.uo, self.uio, self.oe = uo, uio, oe
        for d in self.devices:
            d(self, cycle)
        if self.nets:
            self.rec.log(cycle, **{n: f(self) for n, f in self.nets.items()})

    # -- host helpers -------------------------------------------------------
    def load(self, e: int, prog, tx_ring: tuple[int, int] | None = None,
             rx_ring: tuple[int, int] | None = None, rx_dest: int | None = None) -> None:
        """Load program + config over SPI (engine ``e`` halted)."""
        h = self.host
        h.load_program(e, prog.words)
        h.configure(e, prog.config)
        if tx_ring:
            h.set_ring(e, "tx", *tx_ring)
        if rx_ring:
            h.set_ring(e, "rx", *rx_ring)
        if rx_dest is not None:
            h.set_rx_dest(e, rx_dest)
        self.progs[e] = prog

    def run(self, clks: int) -> None:
        self.host.idle(int(clks))

    def run_until(self, cond, limit: int, step: int = 64) -> bool:
        for _ in range(0, int(limit), step):
            if cond():
                return True
            self.host.idle(step)
        return cond()

    def drain_rx(self, e: int, n: int, limit: int = 2_000_000) -> list[int]:
        """Pop ``n`` words from engine ``e``'s RX ring/FIFO over SPI (waits for them)."""
        out: list[int] = []
        cnt_reg = 0x100 * (e + 1) + E_REGS["RX_RING_COUNT"]
        waited = 0
        while len(out) < n:
            cnt = self.host.read_reg(cnt_reg)
            if cnt:
                out += self.host.rx_pop(e, min(cnt, n - len(out)))
            else:
                if waited > limit:
                    break
                self.run(2000)
                waited += 2000
        return out


def stim_device(events: list[tuple[int, int]], pin: int):
    """Device driving input ``pin`` from ``(clk, level)`` events."""
    it = iter(events)
    nxt = [next(it, None)]

    def dev(b: Bench, cycle: int) -> None:
        # events apply to the clk after ``cycle``: drive(cycle + 1)
        while nxt[0] is not None and nxt[0][0] <= cycle + 1:
            b.set_in(pin, nxt[0][1])
            nxt[0] = next(it, None)
    return dev
