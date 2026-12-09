"""LINE port of the engine golden model (P6b): TX/RX line buffers, coders,
edge sampling. Owned by ``Engine``; see docs/isa.md "Engine model".
"""

from __future__ import annotations

import copy
from dataclasses import replace

from .coder import CoderConfig, RxCoder, TxCoder

LINE_BUF = 32


def _tx_cfg(imm: int) -> CoderConfig:
    """CODER_TX config with the diff idle level forced to J (p=1)."""
    c = CoderConfig.from_cfg(imm & 0x7FF)
    return replace(c, idle=1 ^ int(c.invert)) if c.diff else c


class LinePort:
    def __init__(self, tx_imm: int, rx_imm: int):
        self.tx_imm, self.rx_imm = tx_imm & 0x7FF, rx_imm & 0x7FF
        self.tx_en = self.force_se0 = self.rx_en = False
        self.ltx: list[int] = []   # wire order, index 0 goes out first
        self.lrx: list[int] = []   # oldest first
        self.flags = dict(line_ovf=False, line_unf=False, stuff_err=False,
                          line_err=False)
        self.sent = False          # a bit was sent since tx enable / last SE0
        self.out = (0, 0)
        self.se0 = False
        self.prev_in = 0           # tick-sampled in_base, for WAIT EDGE
        self.rs_prev = 0           # clk-sampled in_base, for RESYNC
        self._build_tx()
        self._build_rx()

    def _build_tx(self) -> None:
        self.tx = TxCoder(_tx_cfg(self.tx_imm))

    def _build_rx(self) -> None:
        self.rx = RxCoder(CoderConfig.from_cfg(self.rx_imm))
        self.rx.hunting = True  # idle slots give no bits until first non-idle
        self.se0 = False

    # -- CFG -----------------------------------------------------------
    def set_tx(self, imm: int) -> None:
        was = self.tx_en
        self.tx_imm = imm & 0x7FF
        self.tx_en = bool(imm >> 11 & 1)
        self.force_se0 = bool(imm >> 12 & 1)
        self._build_tx()
        if self.tx_en and not was:
            self.sent = False
        if self.force_se0:
            self.sent = False

    def set_rx(self, imm: int) -> None:
        self.rx_imm = imm & 0x7FF
        self.rx_en = bool(imm >> 11 & 1)
        self._build_rx()
        self.flags["stuff_err"] = False

    @property
    def diff(self) -> bool:
        return self.tx.cfg.diff

    # -- buffers -----------------------------------------------------------
    @property
    def ltx_cnt(self) -> int:
        return len(self.ltx)

    @property
    def lrx_cnt(self) -> int:
        return len(self.lrx)

    def tx_empty(self) -> bool:
        """LTX_EMPTY: after this tick's TX slot the buffer is empty and the
        coder is not mid-bit or mid-stuff (one-slot lookahead, so a CFG in the
        next tick lands on the very next slot)."""
        t, n = self.tx, len(self.ltx)
        if self.tx_en and not self.force_se0:
            t = copy.copy(t)
            if t.need_bit and n:
                t.step(self.ltx[0])
                n -= 1
            else:
                t.step(None)
        return n == 0 and t.need_bit

    # -- per tick ----------------------------------------------------------
    def tx_tick(self) -> None:
        if not self.tx_en:
            return
        if self.force_se0:
            self.out = self.tx.step(None, se0=True)
            self.sent = False
        elif self.tx.need_bit and self.ltx:
            self.out = self.tx.step(self.ltx.pop(0))
            self.sent = True
        else:
            if self.tx.need_bit and self.sent:
                self.flags["line_unf"] = True
            self.out = self.tx.step(None)

    def rx_tick(self, p: int, n: int) -> int | None:
        if not self.rx_en:
            return None
        bit = self.rx.step(p, n)
        self.se0 = self.rx.se0
        if self.rx.stuff_err:
            self.flags["stuff_err"] = True
        if self.rx.line_err:
            self.flags["line_err"] = True
        if bit is not None:
            if len(self.lrx) < LINE_BUF:
                self.lrx.append(bit)
            else:
                self.flags["line_ovf"] = True
        return bit

    def edge(self, cur: int) -> tuple[int, int, int]:
        """(any, rising, falling) vs the previous tick's sample."""
        p = self.prev_in
        return (int(cur != p), int(cur > p), int(cur < p))

    def state(self) -> dict:
        t, r = self.tx, self.rx
        return dict(
            ltx_buf=tuple(self.ltx), lrx_buf=tuple(self.lrx),
            tx_sent=self.sent, line_out=self.out,
            prev_in=self.prev_in, rs_prev=self.rs_prev,
            tx_state=(t.level, t.ones, t.slot, t.second, int(t.stuff_pending)),
            rx_state=(r.prev, r.ones, r.slot, r.first, int(r.hunting),
                      int(r.se0)),
        )
