"""LINE port of the engine golden model (P6b): TX/RX line buffers, coders,
edge sampling. Owned by ``Engine``; see docs/isa.md "Engine model".
"""

from __future__ import annotations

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
        self.se0_pending = False   # queued force_se0, waiting for the drain
        self.se0_active = False    # SE0 is being driven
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
        """CFG CODER_TX. Coder state is kept unless the encoding mode changes
        or line_tx_en goes 0->1 (reset to idle). force_se0 0->1 queues an SE0
        behind the buffered data; 1->0 cancels it and resets the coder to
        idle (NRZI reference J, ones = 0)."""
        old_mode, was_en, was_se0 = self.tx_imm & 15, self.tx_en, self.force_se0
        self.tx_imm = imm & 0x7FF
        self.tx_en = bool(imm >> 11 & 1)
        self.force_se0 = bool(imm >> 12 & 1)
        if (self.tx_imm & 15) != old_mode or (self.tx_en and not was_en):
            self._build_tx()
            self.sent = False
        else:
            self.tx.cfg = _tx_cfg(self.tx_imm)
        if not self.tx_en:
            self.se0_pending = self.se0_active = False
        elif self.force_se0 and not was_se0:
            self.se0_pending = True
        elif was_se0 and not self.force_se0:
            self.se0_pending = self.se0_active = False
            self.tx.idle()
            self.sent = False

    def set_rx(self, imm: int) -> None:
        """CFG CODER_RX. Rebuilds (hunting) only if the mode changes or
        line_rx_en goes 0->1; otherwise state is kept. Clears STUFF_ERR."""
        old_mode, was_en = self.rx_imm & 15, self.rx_en
        self.rx_imm = imm & 0x7FF
        self.rx_en = bool(imm >> 11 & 1)
        if (self.rx_imm & 15) != old_mode or (self.rx_en and not was_en):
            self._build_rx()
        else:
            self.rx.cfg = CoderConfig.from_cfg(self.rx_imm)
            self.rx.clear_stuff_err()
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
        """LTX_EMPTY (pre-slot state): buffer empty, coder not mid-bit or
        mid-stuff, no queued SE0 waiting."""
        return not self.ltx and self.tx.need_bit and not self.se0_pending

    # -- per tick ----------------------------------------------------------
    def tx_tick(self) -> None:
        if not self.tx_en:
            return
        if self.se0_active:
            self.out = (0, 0)
        elif self.se0_pending and self.tx.need_bit and not self.ltx:
            self.se0_pending, self.se0_active = False, True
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
            se0_pending=self.se0_pending, se0_active=self.se0_active,
            prev_in=self.prev_in, rs_prev=self.rs_prev,
            tx_state=(t.level, t.ones, t.slot, t.second, int(t.stuff_pending)),
            rx_state=(r.prev, r.ones, r.slot, r.first, int(r.hunting),
                      int(r.se0)),
        )
