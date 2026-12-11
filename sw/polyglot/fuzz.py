"""Hypothesis strategies for the lockstep co-simulation (test/lockstep), built from the isa tables.

``programs(ops=...)`` draws a list of instructions restricted to an allowlist of *op classes*; every RTL task
widens ``ALL_OPS`` / the allowlist it passes as the RTL grows (R2: ``nop`` and ``jmp_always``; R3: the data ops,
the I/O-free JMP conds, JTAB, WAIT PIN/GPIO and the reserved encodings). Op classes are finer than ISA ops on
purpose: the allowlist also restricts JMP conditions (``jmp_always`` vs ``jmp_cond``) and picks the no-op form
of MOV (``nop`` = ``MOV Y,Y``, what the assembler emits for ``nop``). A program item is an ``Instr`` or, for
the ``illegal`` class, a raw 32-bit word (reserved encodings cannot go through ``encode``).

``configs()`` draws an ``EngineConfig`` varying only the fields the RTL implements so far (R3: divider, wrap,
the pin bases/counts, ``in_shift_right``). Requires hypothesis (the ``dev`` extra).
"""

from __future__ import annotations

from hypothesis import strategies as st

from . import regmap
from .engine import EngineConfig
from .isa import (CFG_IMM_MASK, FIELDS, IMEM_DEPTH, Cond, Instr, MovReg, Op, SetDst, SetrDst, WaitSrc, encode)

# op classes implemented in RTL, in the order the RTL tasks added them
R2_OPS = ("nop", "jmp_always")
R3_OPS = ("jmp_cond", "set", "setr", "mov", "alu", "jtab", "wait", "illegal")
ALL_OPS = R2_OPS + R3_OPS

# JMP conds that need no I/O beyond pins, TMR and ISR (R3)
R3_CONDS = (Cond.NOT_X, Cond.X_DEC, Cond.NOT_Y, Cond.Y_DEC, Cond.X_NE_Y, Cond.PIN, Cond.NOT_PIN,
            Cond.MATCH, Cond.NOT_MATCH, Cond.TMR_Z)

_delay = st.one_of(st.just(0), st.integers(0, 3), st.integers(0, 31))
_side = st.integers(0, 15)  # ignored while side_count == 0, so any value is legal and must not matter
_target = st.one_of(st.integers(0, 6), st.integers(0, 6), st.integers(0, IMEM_DEPTH - 1))
_small = st.one_of(st.integers(0, 3), st.integers(0, 9))
_imm16 = st.one_of(_small, st.integers(0, 0xFF), st.integers(0, 0xFFFF))


def _i(opc: Op, draw, /, **args) -> Instr:
    return Instr(opc, delay=draw(_delay), side=draw(_side), args=args)


@st.composite
def _nop(draw) -> Instr:
    return _i(Op.MOV, draw, dst=MovReg.Y, op=0, src=MovReg.Y)


@st.composite
def _jmp_always(draw) -> Instr:
    return _i(Op.JMP, draw, cond=Cond.ALWAYS, target=draw(_target))


@st.composite
def _jmp_cond(draw) -> Instr:
    return _i(Op.JMP, draw, cond=draw(st.sampled_from(R3_CONDS)), target=draw(_target))


@st.composite
def _set(draw) -> Instr:
    dst = draw(st.sampled_from(SetDst))
    imm = draw(_imm16 if dst in (SetDst.PINS, SetDst.PINDIRS) else st.one_of(_small, _small, _imm16))
    return _i(Op.SET, draw, dst=dst, imm=imm)


@st.composite
def _setr(draw) -> Instr:
    dst = draw(st.sampled_from(SetrDst))
    if dst is SetrDst.TMR:
        imm = draw(st.one_of(_small, _small, st.integers(0, 40), st.integers(0, 0xFFFF)))
    elif dst is SetrDst.DIV:  # mostly small periods: a huge one freezes the engine for the rest of the run
        imm = draw(st.one_of(st.integers(0, 4), st.integers(0, 4), st.integers(0, 12), st.integers(0, 0xFFFF)))
    else:
        imm = draw(st.one_of(st.integers(0, 0xFFFF), st.sampled_from([0, 0xFFFF, 0xFF00, 0x00FF])))
    return _i(Op.SETR, draw, dst=dst, imm=imm)


@st.composite
def _mov(draw) -> Instr:
    # bias towards registers that hold interesting values, and towards ISR/OSR as destinations (they are
    # otherwise written only by MOV in R3)
    dst = st.one_of(st.sampled_from(MovReg), st.sampled_from([MovReg.ISR, MovReg.OSR, MovReg.X, MovReg.Y]))
    src = st.one_of(st.sampled_from(MovReg), st.sampled_from([MovReg.X, MovReg.Y, MovReg.PC, MovReg.PINDIRS]))
    return _i(Op.MOV, draw, dst=draw(dst), op=draw(st.integers(0, 2)), src=draw(src))


@st.composite
def _alu(draw) -> Instr:
    return _i(draw(st.sampled_from([Op.ADD, Op.SUB, Op.AND, Op.OR, Op.XOR])), draw, dst=draw(st.integers(0, 1)),
              use_reg=draw(st.integers(0, 1)), imm=draw(_imm16))


@st.composite
def _jtab(draw) -> Instr:
    return _i(Op.JTAB, draw, base=draw(_target), lo=draw(st.one_of(st.integers(0, 31), st.integers(0, 3))),
              width=draw(st.integers(0, 7)))


@st.composite
def _wait(draw) -> Instr:
    return _i(Op.WAIT, draw, pol=draw(st.integers(0, 1)), src=draw(st.sampled_from([WaitSrc.PIN, WaitSrc.GPIO])),
              idx=draw(st.one_of(st.integers(0, 15), st.integers(0, 31))), timeout_en=draw(st.integers(0, 1)),
              alt=draw(_target))


def raw_word(opc: int, delay: int = 0, side: int = 0, /, **fields: int) -> int:
    """A raw instruction word (no reserved-encoding check): operand fields packed MSB first like encode()."""
    word = opc << 27 | delay << 22 | side << 18
    if opc in set(Op):
        pos = 18
        for name, width in FIELDS[Op(opc)]:
            pos -= width
            word |= (fields.get(name, 0) & ((1 << width) - 1)) << pos
    else:
        word |= fields.get("operand", 0) & 0x3FFFF
    return word


@st.composite
def _illegal(draw) -> int:
    """Every kind of reserved encoding in isa.check_reserved, plus opcodes 17-31; random delay and side."""
    d, s = draw(_delay), draw(_side)
    kind = draw(st.integers(0, 8))
    if kind == 0:
        return raw_word(draw(st.integers(17, 31)), d, s, operand=draw(st.integers(0, 0x3FFFF)))
    if kind == 1:
        return raw_word(Op.JMP, d, s, cond=draw(st.integers(21, 31)), target=draw(_target))
    if kind == 2:
        return raw_word(Op.WAIT, d, s, src=WaitSrc.EDGE, idx=draw(st.integers(3, 31)), pol=draw(st.integers(0, 1)),
                        timeout_en=draw(st.integers(0, 1)), alt=draw(_target))
    if kind == 3:
        return raw_word(Op.WAIT, d, s, src=WaitSrc.IRQ, idx=draw(st.integers(8, 31)), pol=draw(st.integers(0, 1)),
                        timeout_en=draw(st.integers(0, 1)), alt=draw(_target))
    if kind == 4:
        return raw_word(Op.MOV, d, s, dst=draw(st.integers(0, 7)), op=3, src=draw(st.integers(0, 7)))
    if kind == 5:
        return raw_word(Op.IRQ, d, s, clr=1, wait=1, idx=draw(st.integers(0, 7)))
    if kind == 6:
        return raw_word(Op.CFG, d, s, sel=draw(st.integers(6, 15)), imm=draw(st.integers(0, 0x3FFF)))
    if kind == 7:  # undefined imm bits for a defined sel
        sel = draw(st.sampled_from(sorted(CFG_IMM_MASK)))
        undefined = 0x3FFF & ~CFG_IMM_MASK[sel]
        bad = (draw(st.integers(1, 0x3FFF)) & undefined) or undefined
        return raw_word(Op.CFG, d, s, sel=sel, imm=bad | (draw(st.integers(0, 3)) & CFG_IMM_MASK[sel]))
    return raw_word(Op.CFG, d, s, sel=draw(st.integers(0, 1)), imm=draw(st.integers(4, 15)))  # coder mode 4-15


_BUILDERS = {"nop": _nop(), "jmp_always": _jmp_always(), "jmp_cond": _jmp_cond(), "set": _set(), "setr": _setr(),
             "mov": _mov(), "alu": _alu(), "jtab": _jtab(), "wait": _wait(), "illegal": _illegal()}


def instrs(ops=ALL_OPS) -> st.SearchStrategy[Instr | int]:
    unknown = set(ops) - set(_BUILDERS)
    if unknown:
        raise ValueError(f"unknown op classes {sorted(unknown)}; known: {sorted(_BUILDERS)}")
    return st.one_of(*[_BUILDERS[o] for o in ops])


def programs(ops=ALL_OPS, max_len: int = 12) -> st.SearchStrategy[list[Instr | int]]:
    """1..max_len instructions; the rest of IMEM is zero words (``JMP ALWAYS 0``)."""
    return st.lists(instrs(ops), min_size=1, max_size=max_len)


def words(program: list[Instr | int]) -> list[int]:
    return [i if isinstance(i, int) else encode(i) for i in program]


_count = st.one_of(st.integers(0, 16), st.integers(0, 4), st.just(16))


@st.composite
def configs(draw) -> EngineConfig:
    """Divider, hardware wrap, pin bases/counts and ISR shift direction; biased to the small periods where ticks
    are dense. Fields the RTL does not implement yet stay at their defaults."""
    div_int = draw(st.one_of(st.just(1), st.integers(0, 4), st.integers(0, 4), st.integers(0, 300),
                             st.integers(0, 0xFFFF)))
    div_frac = draw(st.one_of(st.just(0), st.integers(0, 255)))
    wrap_en = draw(st.booleans())
    small = st.integers(0, 12)
    base = st.integers(0, 15)
    return EngineConfig(div_int=div_int, div_frac=div_frac, wrap_en=wrap_en,
                        wrap_bottom=draw(st.one_of(small, st.integers(0, 255))),
                        wrap_top=draw(st.one_of(small, st.integers(0, 255), st.just(255))),
                        in_base=draw(base), jmp_pin=draw(base), out_base=draw(base), out_count=draw(_count),
                        set_base=draw(base), set_count=draw(_count), side_base=draw(base),
                        side_count=draw(st.one_of(st.just(0), _count)), in_shift_right=draw(st.booleans()))


# registers the RTL implements (R3 added the pin and shift registers)
REG_NAMES = ("DIV", "WRAP", "PIN_IN", "PIN_OUT", "PIN_SET", "PIN_SIDE", "SHIFT")
# Mid-run (non-setup) writes exclude PIN_SIDE: after a host write that changes the side-set mask of an engine whose
# side-set is active, the model's Chip._merge (run before the host ops of the same clk) shows the old mask on the
# chip-level outputs for one clk while the engine's own pins_out is live (notebook section 6, mismatch 1).
MIDRUN_REGS = tuple(n for n in REG_NAMES if n != "PIN_SIDE")
_RAW = st.one_of(st.integers(0, 0xFFFFFFFF), st.integers(0, 0x1F1F1F1F))


@st.composite
def reg_writes(draw, names=REG_NAMES) -> tuple[str, int]:
    """A host write to one of the config registers the RTL implements: mostly the packed register word of a
    drawn config (always valid), sometimes a raw 32-bit word (a count above 16 or a threshold outside 1..32 must
    be refused with wr_err and change nothing)."""
    reg = draw(st.sampled_from(list(names)))
    if draw(st.integers(0, 3)) == 0:
        return reg, draw(_RAW)
    cfg = draw(configs())
    return reg, regmap.pack(cfg, regmap.SIMPLE[regmap.E_REGS[reg]])
