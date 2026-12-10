"""LINE port of the engine golden model (P6b): TX/RX line buffers, coders,
edge sampling. Owned by ``Engine``; see docs/isa.md "Engine model".
"""

from __future__ import annotations

from dataclasses import replace

from .coder import CoderConfig, RxCoder, TxCoder

LINE_BUF = 32


def _tx_cfg(imm: int) -> CoderConfig:
    """CODER_TX config with the diff idle level forced to the idle level (p=1)."""
    c = CoderConfig.from_cfg(imm & 0x7FF)
    return replace(c, idle=1 ^ int(c.invert)) if c.diff else c


class LinePort:
    def __init__(self, tx_imm: int, rx_imm: int):
        self.tx_imm, self.rx_imm = tx_imm & 0x7FF, rx_imm & 0x7FF
        self.tx_en = self.rx_en = False
        self.force_en = False      # CFG LINE_FORCE: en
        self.force_p = self.force_n = 0
        self.force_rel = False     # release_oe: force drives Hi-Z
        self.ltx: list[int] = []   # wire order, index 0 goes out first
        self.lrx: list[int] = []   # oldest first
        self.flags = dict(line_ovf=False, line_unf=False, stuff_err=False,
                          line_err=False)
        self.force_pending = False  # queued line force, waiting for the drain
        self.force_active = False   # the force is being driven
        self.sent = False          # a bit was sent since tx enable / last force
        self.out = (0, 0)
        self.both_low = False      # RX saw p=0,n=0 in diff mode this slot
        self.prev_in = 0           # tick-sampled in_base, for WAIT EDGE
        self.rs_prev = 0           # clk-sampled in_base, for RESYNC
        self._build_tx()
        self._build_rx()

    def _build_tx(self) -> None:
        self.tx = TxCoder(_tx_cfg(self.tx_imm))

    def _build_rx(self) -> None:
        self.rx = RxCoder(CoderConfig.from_cfg(self.rx_imm))
        self.rx.hunting = True  # idle slots give no bits until first non-idle
        self.both_low = False

    # -- CFG -----------------------------------------------------------
    def set_tx(self, imm: int) -> None:
        """CFG CODER_TX. Coder state is kept unless the encoding mode changes
        or line_tx_en goes 0->1 (reset to idle). Clearing line_tx_en cancels
        any pending/active force; setting it with a standing force queues the
        force afresh."""
        old_mode, was_en = self.tx_imm & 15, self.tx_en
        self.tx_imm = imm & 0x7FF
        self.tx_en = bool(imm >> 11 & 1)
        if (self.tx_imm & 15) != old_mode or (self.tx_en and not was_en):
            self._build_tx()
            self.sent = False
        else:
            self.tx.cfg = _tx_cfg(self.tx_imm)
        if not self.tx_en:
            self.force_pending = self.force_active = False
        elif not was_en and self.force_en:
            self.force_pending = True

    def set_force(self, imm: int) -> None:
        """CFG LINE_FORCE: [0] en, [1] p, [2] n, [3] release_oe. en 0->1 queues
        the force behind buffered data; 1->0 cancels it and resets the coder
        to idle (NRZI reference = idle level, ones = 0)."""
        was = self.force_en
        self.force_en = bool(imm & 1)
        self.force_p, self.force_n = imm >> 1 & 1, imm >> 2 & 1
        self.force_rel = bool(imm >> 3 & 1)
        if self.force_en and not was:
            self.force_pending = self.tx_en
        elif was and not self.force_en:
            was_active = self.force_active
            self.force_pending = self.force_active = False
            if was_active:  # a pending force is just dropped; coder untouched
                self.tx.idle()
                self.sent = False

    @property
    def force_imm(self) -> int:
        return (int(self.force_en) | self.force_p << 1 | self.force_n << 2
                | int(self.force_rel) << 3)

    @property
    def oe_released(self) -> bool:
        """The force holds the line pins Hi-Z (release_oe)."""
        return self.force_active and self.force_rel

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
        mid-stuff, no queued force waiting."""
        return not self.ltx and self.tx.need_bit and not self.force_pending

    # -- per tick ----------------------------------------------------------
    def tx_tick(self) -> None:
        if not self.tx_en:
            return
        if self.force_active:
            self.out = (self.force_p, self.force_n)
        elif self.force_pending and self.tx.need_bit and not self.ltx:
            self.force_pending, self.force_active = False, True
            self.tx.idle()
            self.out = (self.force_p, self.force_n)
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
        self.both_low = self.rx.both_low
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
            force_pending=self.force_pending, force_active=self.force_active,
            prev_in=self.prev_in, rs_prev=self.rs_prev,
            tx_state=(t.level, t.ones, t.slot, t.second, int(t.stuff_pending)),
            rx_state=(r.prev, r.ones, r.slot, r.first, int(r.hunting),
                      int(r.both_low)),
        )
