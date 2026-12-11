"""Cycle-accurate golden model of one Polyglot engine (P6a core).

Semantics: docs/isa.md (normative). ``step(pins_in, irq)`` is called once per
clk; everything except the divider happens only on divider ticks. The LINE
port, CRC tap, RESYNC and coder integration are P6b: IN LINE, OUT LINE,
CRC EMIT and WAIT EDGE raise NotImplementedError("P6b") for now.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field

from .coder import CoderConfig
from .crc import INERT_CRC, Crc, CrcConfig
from .divider import Divider
from .engine_line import LinePort
from .engine_ops import (M32, MATCH_MASK, NPINS, TMR_MAX, EngineOps, _mask,
                         _rev32)
from .isa import (IMEM_DEPTH, CfgSel, Cond, CrcOp, InSrc, Instr, MovOp, MovReg,
                  Op, OutDst, SetDst, SetrDst, WaitSrc, check_reserved, decode)

FIFO_DEPTHS = (2, 4)


@dataclass
class EngineConfig:
    div_int: int = 1
    div_frac: int = 0
    side_count: int = 0
    in_base: int = 0
    out_base: int = 0
    out_count: int = 0
    set_base: int = 0
    set_count: int = 0
    side_base: int = 0
    jmp_pin: int = 0
    coder_tx: CoderConfig = field(default_factory=CoderConfig)  # P6b
    coder_rx: CoderConfig = field(default_factory=CoderConfig)  # P6b
    crc_a: CrcConfig = INERT_CRC  # inert: width 32, all-zero parameters
    crc_b: CrcConfig = INERT_CRC
    autopush: bool = False
    autopull: bool = False
    push_thresh: int = 32
    pull_thresh: int = 32
    in_shift_right: bool = True
    out_shift_right: bool = True
    resync: int = 0  # initial CFG RESYNC imm (P6b)
    fifo_depth: int = 2  # words in each of rx/tx FIFO: 2 or 4 (default 2: R0 area ruling)
    wrap_bottom: int = 0  # ISA v1.2 hardware wrap
    wrap_top: int = 255
    wrap_en: bool = False

    def __post_init__(self):
        if self.fifo_depth not in FIFO_DEPTHS:
            raise ValueError("fifo_depth must be 2 or 4")
        for n in ("in_base", "set_base", "side_base", "out_base", "jmp_pin"):
            if not 0 <= getattr(self, n) < NPINS:
                raise ValueError(f"{n} must be 0..15")
        for n in ("side_count", "out_count", "set_count"):
            if not 0 <= getattr(self, n) <= NPINS:
                raise ValueError(f"{n} must be 0..16")
        for n in ("wrap_bottom", "wrap_top"):
            if not 0 <= getattr(self, n) <= 255:
                raise ValueError(f"{n} must be 0..255")
        for n in ("push_thresh", "pull_thresh"):
            if not 1 <= getattr(self, n) <= 32:
                raise ValueError(f"{n} must be 1..32")


class Engine(EngineOps):
    def __init__(self, cfg: EngineConfig, imem: list[int], running: bool = True):
        if len(imem) > IMEM_DEPTH:
            raise ValueError("imem too large")
        self.cfg = cfg
        self.imem = list(imem) + [0] * (IMEM_DEPTH - len(imem))
        self.running = running
        self._crcs = [Crc(cfg.crc_a), Crc(cfg.crc_b)]
        self.reset()

    def reset(self) -> None:
        c = self.cfg
        self.pc = 0
        self.x = self.y = self.isr = self.osr = 0
        self.isr_cnt = 0
        self.osr_cnt = 32
        self.tmr = 0
        self.matchv = self.matchm = 0
        self.tx_fifo: deque[int] = deque()
        self.rx_fifo: deque[int] = deque()
        self.delay_left = 0
        self.stalled = False
        self._exec_word: int | None = None  # host EXEC injection, see inject()
        self._inj_started = False
        self._force_tick = False  # halted-engine single step
        self.irq_set = self.irq_clr = 0
        self._out = self._oe = 0
        self._side_on = False
        self._side_pins = 0
        self._calc_smask()
        self.divider = Divider(c.div_int, c.div_frac)
        self.crc_bank = 0
        for crc in self._crcs:
            crc.reset()
        self.crc_en = False
        self.line = LinePort(c.coder_tx.to_cfg(), c.coder_rx.to_cfg())
        self.flags = self.line.flags
        self.flags["overflow"] = False
        self.flags["illegal"] = False  # sticky: a reserved encoding was executed as a NOP
        self.resync_imm = c.resync

    def _calc_smask(self) -> None:
        c = self.cfg
        self._smask = 0
        for k in range(c.side_count):
            self._smask |= 1 << ((c.side_base + k) % NPINS)

    def reconfigure(self, cfg: EngineConfig) -> None:
        """Host config write (engine halted): install ``cfg`` and reload the live
        state derived from the fields that changed. Divider: new period, acc 0.
        A CRC bank: register back to its init. Coder/resync: the LINE port is
        rebuilt (buffers, coder state, force, tx/rx enables reset; the flags are
        kept). Everything else (pc, x, y, ISR/OSR, FIFOs, pins) is untouched."""
        old, self.cfg = self.cfg, cfg
        if (cfg.div_int, cfg.div_frac) != (old.div_int, old.div_frac):
            self.divider = Divider(cfg.div_int, cfg.div_frac)
        if (cfg.side_base, cfg.side_count) != (old.side_base, old.side_count):
            self._calc_smask()
        for k, (new, was) in enumerate(((cfg.crc_a, old.crc_a), (cfg.crc_b, old.crc_b))):
            if new != was:
                self._crcs[k] = Crc(new)
        if (cfg.coder_tx, cfg.coder_rx, cfg.resync) != (old.coder_tx, old.coder_rx, old.resync):
            flags = dict(self.line.flags)
            rs_prev, prev_in = self.line.rs_prev, self.line.prev_in
            self.line = LinePort(cfg.coder_tx.to_cfg(), cfg.coder_rx.to_cfg())
            self.line.flags.update(flags)
            self.line.rs_prev, self.line.prev_in = rs_prev, prev_in
            self.flags = self.line.flags
            self.resync_imm = cfg.resync

    exec_pending = property(lambda self: self._exec_word is not None)

    # -- derived state ---------------------------------------------------
    ltx_cnt = property(lambda self: self.line.ltx_cnt)
    lrx_cnt = property(lambda self: self.line.lrx_cnt)
    rx_both_low = property(lambda self: self.line.both_low)
    line_tx_en = property(lambda self: self.line.tx_en)
    force_imm = property(lambda self: self.line.force_imm)
    line_rx_en = property(lambda self: self.line.rx_en)
    coder_tx_imm = property(lambda self: self.line.tx_imm)
    coder_rx_imm = property(lambda self: self.line.rx_imm)
    @property
    def crc(self) -> Crc:
        return self._crcs[self.crc_bank]

    def _line_mask(self) -> int:
        if not self.line.tx_en:
            return 0
        c = self.cfg
        m = 1 << c.out_base
        if self.line.diff:
            m |= 1 << ((c.out_base + 1) % NPINS)
        return m

    @property
    def pins_out(self) -> int:
        v = (self._out & ~self._smask & 0xFFFF) | (self._side_pins if self._side_on else 0)
        lm = self._line_mask()
        if lm:
            p, n = self.line.out
            c = self.cfg
            v = (v & ~lm) | p << c.out_base | (n << ((c.out_base + 1) % NPINS) if self.line.diff else 0)
        return v

    @property
    def pins_oe(self) -> int:
        oe = self._oe | (self._smask if self._side_on else 0)
        lm = self._line_mask()
        return oe & ~lm if self.line.oe_released else oe | lm

    def snapshot(self) -> dict:
        return dict(
            pc=self.pc, x=self.x, y=self.y, isr=self.isr, osr=self.osr,
            isr_cnt=self.isr_cnt, osr_cnt=self.osr_cnt, tmr=self.tmr,
            pins_out=self.pins_out, pins_oe=self.pins_oe, stalled=self.stalled,
            delay_left=self.delay_left, ltx_cnt=self.ltx_cnt, lrx_cnt=self.lrx_cnt,
            crc_reg_a=self._crcs[0].raw, crc_reg_b=self._crcs[1].raw, acc=self.divider.acc,
            tx_fifo=tuple(self.tx_fifo), rx_fifo=tuple(self.rx_fifo),
            flags=dict(self.flags),
            irq_set=self.irq_set, irq_clr=self.irq_clr,
            matchv=self.matchv, matchm=self.matchm,
            crc_en=self.crc_en, crc_bank=self.crc_bank,
            side_on=self._side_on, side_pins=self._side_pins,
            coder_tx_imm=self.coder_tx_imm, coder_rx_imm=self.coder_rx_imm,
            resync_imm=self.resync_imm, line_tx_en=self.line_tx_en,
            force_imm=self.force_imm, line_rx_en=self.line_rx_en,
            exec_valid=int(self._exec_word is not None),
            exec_word=self._exec_word or 0,
            step_pend=int(self._force_tick), inj_started=int(self._inj_started),
            running=self.running, div_int=self.divider.int_part,
            div_frac=self.divider.frac, **self.line.state(),
        )

    # -- clock -----------------------------------------------------------
    def restart(self) -> None:
        """Host restart: pc, delay, stall, EXEC and divider acc cleared, FIFOs emptied."""
        self.pc = self.delay_left = 0
        self.stalled = False
        self.divider.acc = 0  # tick phase realigned across restarted engines
        self._exec_word, self._inj_started, self._force_tick = None, False, False
        self.tx_fifo.clear()
        self.rx_fifo.clear()

    def inject(self, word: int) -> bool:
        """Host EXEC: run ``word`` on the next tick instead of imem[pc]; a
        stalled word is retried until done. Only a jump changes pc. Returns
        False (ignored) if an EXEC is already pending."""
        if self._exec_word is not None:
            return False
        self._exec_word = word & M32
        return True

    def request_tick(self) -> None:
        """Host step on a halted engine: one tick next clk, divider bypassed."""
        self._force_tick = True

    def step(self, pins_in: int, irq: int) -> None:
        self.irq_set = self.irq_clr = 0
        if not self.running:
            self.line.rs_prev = pins_in >> self.cfg.in_base & 1  # tracked while halted
            # halted: only a host step or a pending EXEC ticks (no divider)
            if self._force_tick or self._exec_word is not None:
                self._force_tick = False
                self._tick(pins_in & 0xFFFF, irq & 0xFF)
            return
        pins_in &= 0xFFFF
        ln = self.line
        cur = pins_in >> self.cfg.in_base & 1
        edge = cur != ln.rs_prev
        ln.rs_prev = cur
        resync = (edge and self.resync_imm & 15 and ln.rx_en and not ln.tx_en)
        if self.divider.step(resync_edge=bool(resync)):
            self._tick(pins_in, irq & 0xFF)

    def _tick(self, pins: int, irq: int) -> None:
        self._tmr_written = False
        if self.delay_left:
            self.delay_left -= 1
        else:
            self._exec(pins, irq)
        ln = self.line
        ln.tx_tick()
        b = ln.rx_tick(pins >> self.cfg.in_base & 1,
                       pins >> ((self.cfg.in_base + 1) % NPINS) & 1)
        if b is not None and self.crc_en:
            self.crc.feed_bit(b)
        ln.prev_in = pins >> self.cfg.in_base & 1
        if self.tmr and not self._tmr_written:
            self.tmr -= 1

    def _exec(self, pins: int, irq: int) -> None:
        inj = self._exec_word is not None
        if inj and not self._inj_started:
            self._inj_started, self.stalled = True, False
        raw = self._exec_word if inj else self.imem[self.pc]
        try:
            i = decode(raw)
            check_reserved(i)
        except ValueError:
            # reserved encoding: sticky `illegal` flag, then exactly `MOV Y,Y` with the word's own delay and
            # side fields (so side-set, delay and the pc step behave like a NOP; an EXEC word leaves pc alone)
            self.flags["illegal"] = True
            i = Instr(Op.MOV, delay=raw >> 22 & 31, side=raw >> 18 & 15,
                      args=dict(dst=MovReg.Y, op=0, src=MovReg.Y))
        sc = self.cfg.side_count
        if sc and not self.stalled:
            self._side_on = True
            v = i.side & _mask(sc)
            self._side_pins = self._spread(v, self.cfg.side_base, sc)
        npc = getattr(self, f"_op_{i.op.name.lower()}")(i, pins, irq)
        if npc is None:
            self.stalled = True
        else:
            self.pc = npc % IMEM_DEPTH
            self.stalled = False
            if inj:  # injected: no delay; pc moved only if it jumped
                self._exec_word, self._inj_started = None, False
            else:
                self.delay_left = i.delay
