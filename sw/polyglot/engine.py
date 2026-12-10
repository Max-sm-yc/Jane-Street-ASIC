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
from .isa import (IMEM_DEPTH, CfgSel, Cond, CrcOp, InSrc, Instr, MovOp, MovReg,
                  OutDst, SetDst, SetrDst, WaitSrc, check_reserved, decode)

M32 = 0xFFFFFFFF
FIFO_DEPTHS = (2, 4)
NPINS = 16
TMR_MAX = 0xFFFF
MATCH_MASK = 0xFFFF


class IllegalInstruction(Exception):
    """Reserved encoding reached the engine."""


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
    fifo_depth: int = 4  # words in each of rx/tx FIFO: 2 or 4

    def __post_init__(self):
        if self.fifo_depth not in FIFO_DEPTHS:
            raise ValueError("fifo_depth must be 2 or 4")
        for n in ("in_base", "set_base", "side_base", "out_base", "jmp_pin"):
            if not 0 <= getattr(self, n) < NPINS:
                raise ValueError(f"{n} must be 0..15")
        for n in ("side_count", "out_count", "set_count"):
            if not 0 <= getattr(self, n) <= NPINS:
                raise ValueError(f"{n} must be 0..16")
        for n in ("push_thresh", "pull_thresh"):
            if not 1 <= getattr(self, n) <= 32:
                raise ValueError(f"{n} must be 1..32")


def _mask(n: int) -> int:
    return (1 << n) - 1


def _rev32(v: int) -> int:
    return int(format(v & M32, "032b")[::-1], 2)


class Engine:
    def __init__(self, cfg: EngineConfig, imem: list[int], running: bool = True):
        if len(imem) > IMEM_DEPTH:
            raise ValueError("imem too large")
        self.cfg = cfg
        self.imem = list(imem) + [0] * (IMEM_DEPTH - len(imem))
        self.running = running
        self._crcs = (Crc(cfg.crc_a), Crc(cfg.crc_b))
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
        self._smask = 0
        for k in range(c.side_count):
            self._smask |= 1 << ((c.side_base + k) % NPINS)
        self.divider = Divider(c.div_int, c.div_frac)
        self.crc_bank = 0
        for crc in self._crcs:
            crc.reset()
        self.crc_en = False
        self.line = LinePort(c.coder_tx.to_cfg(), c.coder_rx.to_cfg())
        self.flags = self.line.flags
        self.flags["overflow"] = False
        self.resync_imm = c.resync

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
            running=self.running, div_int=self.divider.int_part,
            div_frac=self.divider.frac, **self.line.state(),
        )

    # -- clock -----------------------------------------------------------
    def restart(self) -> None:
        """Host restart: pc, delay, stall and EXEC cleared, FIFOs emptied."""
        self.pc = self.delay_left = 0
        self.stalled = False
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
        try:
            i = decode(self._exec_word if inj else self.imem[self.pc])
            check_reserved(i)
        except ValueError as e:
            raise IllegalInstruction(f"pc={self.pc}: {e}") from None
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

    # -- pin helpers -----------------------------------------------------
    @staticmethod
    def _spread(v: int, base: int, n: int) -> int:
        out = 0
        for k in range(n):
            out |= ((v >> k) & 1) << ((base + k) % NPINS)
        return out

    @staticmethod
    def _gather(pins: int, base: int, n: int) -> int:
        v = 0
        for k in range(n):
            v |= ((pins >> ((base + k) % NPINS)) & 1) << k
        return v

    def _write_pins(self, v: int, base: int, n: int, dirs: bool) -> None:
        m = self._spread(_mask(n), base, n)
        bits = self._spread(v, base, n)
        if dirs:
            self._oe = (self._oe & ~m) | bits
        else:
            self._out = (self._out & ~m) | bits

    @property
    def _next(self) -> int:
        return self.pc if self._exec_word is not None else self.pc + 1

    # -- ops -------------------------------------------------------------
    def _op_jmp(self, i: Instr, pins: int, irq: int):
        a, c = i.args, Cond(i.args["cond"])
        x, y = self.x, self.y
        if c is Cond.X_DEC:
            t = x != 0
            self.x = (x - 1) & M32
        elif c is Cond.Y_DEC:
            t = y != 0
            self.y = (y - 1) & M32
        else:
            # newest bits: ISR[31:16] when shifting right, ISR[15:0] when left
            win = self.isr >> 16 if self.cfg.in_shift_right else self.isr & MATCH_MASK
            m = (win & self.matchm) == self.matchv
            t = {
                Cond.ALWAYS: True, Cond.NOT_X: x == 0, Cond.NOT_Y: y == 0,
                Cond.X_NE_Y: x != y,
                Cond.PIN: bool(pins >> self.cfg.jmp_pin & 1),
                Cond.NOT_PIN: not pins >> self.cfg.jmp_pin & 1,
                Cond.OSRE: self.osr_cnt >= self.cfg.pull_thresh,
                Cond.ISRF: self.isr_cnt >= self.cfg.push_thresh,
                Cond.MATCH: m, Cond.NOT_MATCH: not m,
                Cond.CRC_OK: self.crc.ok(), Cond.NOT_CRC_OK: not self.crc.ok(),
                Cond.RX_BOTH_LOW: self.rx_both_low, Cond.STUFF_ERR: self.flags["stuff_err"],
                Cond.TMR_Z: self.tmr == 0, Cond.IRQ_SET: irq != 0,
                Cond.LTX_EMPTY: self.line.tx_empty(),
                Cond.NOT_LTX_EMPTY: not self.line.tx_empty(),
                Cond.LRX_AVAIL: self.lrx_cnt > 0,
            }[c]
        return a["target"] if t else self._next

    def _op_wait(self, i: Instr, pins: int, irq: int):
        a = i.args
        src, idx, pol = a["src"], a["idx"], a["pol"]
        if src == WaitSrc.EDGE:
            lvl = self.line.edge(pins >> self.cfg.in_base & 1)[idx]
        elif src == WaitSrc.PIN:
            lvl = pins >> ((self.cfg.in_base + idx) % NPINS) & 1
        elif src == WaitSrc.GPIO:
            lvl = pins >> (idx % NPINS) & 1
        else:
            lvl = irq >> idx & 1
        if lvl == pol:
            if src == WaitSrc.IRQ and pol:
                self.irq_clr |= 1 << idx
            return self._next
        if a["timeout_en"] and self.tmr == 0:
            return a["alt"]
        return None

    def _shift_in(self, bits: int, n: int) -> None:
        if self.cfg.in_shift_right:
            self.isr = ((self.isr >> n) | (bits << (32 - n))) & M32
        else:
            self.isr = ((self.isr << n) | bits) & M32
        self.isr_cnt = min(32, self.isr_cnt + n)

    def _push(self) -> None:
        self.rx_fifo.append(self.isr)
        self.isr = 0
        self.isr_cnt = 0

    def _op_in(self, i: Instr, pins: int, irq: int):
        src, n = i.args["src"], i.args["count"] or 32
        if src == InSrc.LINE:
            if self.line.lrx_cnt < n:
                return None
            bits = self.line.lrx[:n]
            v = sum(b << (k if self.cfg.in_shift_right else n - 1 - k)
                    for k, b in enumerate(bits))
        else:
            v = {InSrc.PINS: lambda: self._gather(pins, self.cfg.in_base, 32),
             InSrc.X: lambda: self.x, InSrc.Y: lambda: self.y,
             InSrc.NULL: lambda: 0, InSrc.ISR: lambda: self.isr,
             InSrc.OSR: lambda: self.osr,
                 InSrc.CRC: lambda: self.crc.value()}[InSrc(src)]()
        cfg = self.cfg
        full = len(self.rx_fifo) >= self.cfg.fifo_depth
        if cfg.autopush and full and min(32, self.isr_cnt + n) >= cfg.push_thresh:
            return None  # stall before the IN takes effect; retried
        self._shift_in(v & _mask(n), n)
        if src == InSrc.LINE:
            del self.line.lrx[:n]
        if cfg.autopush and self.isr_cnt >= cfg.push_thresh:
            self._push()
        return self._next

    def _op_out(self, i: Instr, pins: int, irq: int):
        dst, n = i.args["dst"], i.args["count"] or 32
        cfg = self.cfg
        if dst == OutDst.LINE and self.line.ltx_cnt + n > 32:
            return None
        if cfg.autopull and self.osr_cnt >= cfg.pull_thresh:
            if not self.tx_fifo:
                return None
            self.osr = self.tx_fifo.popleft()
            self.osr_cnt = 0
        if cfg.out_shift_right:
            v = self.osr & _mask(n)
            self.osr >>= n
        else:
            v = self.osr >> (32 - n)
            self.osr = (self.osr << n) & M32
        self.osr_cnt = min(32, self.osr_cnt + n)
        npc = self._next
        if dst == OutDst.LINE:
            self._line_push([(v >> (k if cfg.out_shift_right else n - 1 - k)) & 1
                             for k in range(n)])
        elif dst == OutDst.PINS:
            self._write_pins(v, cfg.out_base, cfg.out_count, False)
        elif dst == OutDst.PINDIRS:
            self._write_pins(v, cfg.out_base, cfg.out_count, True)
        elif dst == OutDst.X:
            self.x = v
        elif dst == OutDst.Y:
            self.y = v
        elif dst == OutDst.PC:
            npc = v % IMEM_DEPTH
        elif dst == OutDst.ISR:
            self.isr, self.isr_cnt = v, n
        return npc

    def _line_push(self, bits: list[int]) -> None:
        self.line.ltx.extend(bits)
        if self.crc_en:
            for b in bits:
                self.crc.feed_bit(b)

    def _op_pushpull(self, i: Instr, pins: int, irq: int):
        a, cfg = i.args, self.cfg
        if a["dir"] == 0:  # PUSH
            if a["if_fullempty"] and self.isr_cnt < cfg.push_thresh:
                return self._next
            if len(self.rx_fifo) >= self.cfg.fifo_depth:
                if a["block"]:
                    return None
                self.flags["overflow"] = True
                self.isr, self.isr_cnt = 0, 0
            else:
                self._push()
        else:  # PULL
            if a["if_fullempty"] and self.osr_cnt < cfg.pull_thresh:
                return self._next
            if self.tx_fifo:
                self.osr = self.tx_fifo.popleft()
            elif a["block"]:
                return None
            else:
                self.osr = self.x
            self.osr_cnt = 0
        return self._next

    def _read_reg(self, r: int, pins: int) -> int:
        return {MovReg.PINS: lambda: self._gather(pins, self.cfg.in_base, 32),
                MovReg.X: lambda: self.x, MovReg.Y: lambda: self.y,
                MovReg.NULL: lambda: 0, MovReg.ISR: lambda: self.isr,
                MovReg.OSR: lambda: self.osr, MovReg.PINDIRS: lambda: self.pins_oe,
                MovReg.PC: lambda: self.pc}[MovReg(r)]()

    def _op_mov(self, i: Instr, pins: int, irq: int):
        a, cfg = i.args, self.cfg
        v = self._read_reg(a["src"], pins)
        if a["op"] == MovOp.INV:
            v = ~v & M32
        elif a["op"] == MovOp.REV:
            v = _rev32(v)
        dst, npc = MovReg(a["dst"]), self._next
        if dst == MovReg.PINS:
            self._write_pins(v, cfg.out_base, cfg.out_count, False)
        elif dst == MovReg.PINDIRS:
            self._write_pins(v, cfg.out_base, cfg.out_count, True)
        elif dst == MovReg.X:
            self.x = v
        elif dst == MovReg.Y:
            self.y = v
        elif dst == MovReg.ISR:
            self.isr, self.isr_cnt = v, 0
        elif dst == MovReg.OSR:
            self.osr, self.osr_cnt = v, 0
        elif dst == MovReg.PC:
            npc = v % IMEM_DEPTH
        return npc

    def _op_irq(self, i: Instr, pins: int, irq: int):
        a = i.args
        bit = 1 << a["idx"]
        if a["clr"]:
            self.irq_clr |= bit
        elif not a["wait"]:
            self.irq_set |= bit
        elif not self.stalled:
            self.irq_set |= bit
            return None  # check starts next tick
        elif irq & bit:
            return None
        return self._next

    def _op_set(self, i: Instr, pins: int, irq: int):
        d, imm, cfg = SetDst(i.args["dst"]), i.args["imm"], self.cfg
        if d == SetDst.PINS:
            self._write_pins(imm, cfg.set_base, cfg.set_count, False)
        elif d == SetDst.PINDIRS:
            self._write_pins(imm, cfg.set_base, cfg.set_count, True)
        elif d == SetDst.X:
            self.x = imm
        else:
            self.y = imm
        return self._next

    def _op_setr(self, i: Instr, pins: int, irq: int):
        d, imm = SetrDst(i.args["dst"]), i.args["imm"]
        if d == SetrDst.TMR:
            self.tmr = imm & TMR_MAX
            self._tmr_written = True
        elif d == SetrDst.MATCHV:
            self.matchv = imm
        elif d == SetrDst.MATCHM:
            self.matchm = imm
        else:
            self.divider.set_int(imm)
        return self._next

    def _op_cfg(self, i: Instr, pins: int, irq: int):
        sel, imm = i.args["sel"], i.args["imm"]
        if sel == CfgSel.CODER_TX:
            self.line.set_tx(imm)
        elif sel == CfgSel.CODER_RX:
            self.line.set_rx(imm)
        elif sel == CfgSel.CRC_CTL:
            self.crc_bank = imm & 1  # select only; neither register is touched
        elif sel == CfgSel.RESYNC:
            self.resync_imm = imm
        elif sel == CfgSel.LINE_FORCE:
            self.line.set_force(imm)
        else:
            self.divider.set_frac(imm & 0xFF)
        return self._next

    def _op_crc(self, i: Instr, pins: int, irq: int):
        op = i.args["op"]
        if op == CrcOp.RESET:
            self.crc.reset()
        elif op == CrcOp.ENABLE:
            self.crc_en = True
        elif op == CrcOp.DISABLE:
            self.crc_en = False
        else:  # EMIT: value() bits in wire order, not fed to the CRC
            w = self.crc.cfg.width
            if self.line.ltx_cnt + w > 32:
                return None
            v = self.crc.value()
            bits = [(v >> (k if self.crc.cfg.refin else w - 1 - k)) & 1
                    for k in range(w)]
            self.line.ltx.extend(bits)
        return self._next

    def _op_jtab(self, i: Instr, pins: int, irq: int):
        a = i.args
        w = a["width"] or 8
        return a["base"] + ((self.isr >> a["lo"]) & _mask(w))

    def _alu(self, i: Instr, f):
        a = i.args
        dst = self.y if a["dst"] else self.x
        opd = (self.x if a["dst"] else self.y) if a["use_reg"] else a["imm"]
        r = f(dst, opd) & M32
        if a["dst"]:
            self.y = r
        else:
            self.x = r

    def _op_add(self, i, pins, irq):
        self._alu(i, lambda d, o: d + o)
        return self._next

    def _op_sub(self, i, pins, irq):
        self._alu(i, lambda d, o: d - o)
        return self._next

    def _op_and(self, i, pins, irq):
        self._alu(i, lambda d, o: d & o)
        return self._next

    def _op_or(self, i, pins, irq):
        self._alu(i, lambda d, o: d | o)
        return self._next

    def _op_xor(self, i, pins, irq):
        self._alu(i, lambda d, o: d ^ o)
        return self._next
