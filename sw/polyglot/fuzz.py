"""Hypothesis strategies for the lockstep co-simulation (test/lockstep), built from the isa tables.

``programs(ops=...)`` draws a list of instructions restricted to an allowlist of *op classes*; every RTL task
widens ``ALL_OPS`` / the allowlist it passes as the RTL grows (R2: ``nop`` and ``jmp_always``). Op classes are
finer than ISA ops on purpose: the allowlist also restricts JMP conditions (``jmp_always`` only) and picks the
no-op form of MOV (``nop`` = ``MOV Y,Y``, what the assembler emits for ``nop``).

``configs()`` draws an ``EngineConfig`` varying only the fields the RTL implements so far (divider, wrap).
Requires hypothesis (the ``dev`` extra).
"""

from __future__ import annotations

from hypothesis import strategies as st

from . import regmap
from .engine import EngineConfig
from .isa import IMEM_DEPTH, Cond, Instr, MovReg, Op, encode

# op classes implemented in RTL, in the order the RTL tasks added them
ALL_OPS = ("nop", "jmp_always")

_delay = st.integers(0, 31)
_side = st.integers(0, 15)  # ignored while side_count == 0, so any value is legal and must not matter
_target = st.one_of(st.integers(0, 6), st.integers(0, 6), st.integers(0, IMEM_DEPTH - 1))


@st.composite
def _nop(draw) -> Instr:
    return Instr(Op.MOV, delay=draw(_delay), side=draw(_side),
                 args=dict(dst=MovReg.Y, op=0, src=MovReg.Y))


@st.composite
def _jmp_always(draw) -> Instr:
    return Instr(Op.JMP, delay=draw(_delay), side=draw(_side),
                 args=dict(cond=Cond.ALWAYS, target=draw(_target)))


_BUILDERS = {"nop": _nop(), "jmp_always": _jmp_always()}


def instrs(ops=ALL_OPS) -> st.SearchStrategy[Instr]:
    unknown = set(ops) - set(_BUILDERS)
    if unknown:
        raise ValueError(f"unknown op classes {sorted(unknown)}; known: {sorted(_BUILDERS)}")
    return st.one_of(*[_BUILDERS[o] for o in ops])


def programs(ops=ALL_OPS, max_len: int = 12) -> st.SearchStrategy[list[Instr]]:
    """1..max_len instructions; the rest of IMEM is zero words (``JMP ALWAYS 0``)."""
    return st.lists(instrs(ops), min_size=1, max_size=max_len)


def words(program: list[Instr]) -> list[int]:
    return [encode(i) for i in program]


@st.composite
def configs(draw) -> EngineConfig:
    """Divider and hardware wrap; biased to the small periods where ticks are dense."""
    div_int = draw(st.one_of(st.just(1), st.integers(0, 4), st.integers(0, 4), st.integers(0, 300),
                             st.integers(0, 0xFFFF)))
    div_frac = draw(st.one_of(st.just(0), st.integers(0, 255)))
    wrap_en = draw(st.booleans())
    small = st.integers(0, 12)
    return EngineConfig(div_int=div_int, div_frac=div_frac, wrap_en=wrap_en,
                        wrap_bottom=draw(st.one_of(small, st.integers(0, 255))),
                        wrap_top=draw(st.one_of(small, st.integers(0, 255), st.just(255))))


@st.composite
def reg_writes(draw) -> tuple[str, int]:
    """A legal host write to one of the config registers the RTL implements (R2: DIV and WRAP): the packed
    register word of a drawn config, so it is always accepted by a halted engine."""
    reg = draw(st.sampled_from(["DIV", "WRAP"]))
    cfg = draw(configs())
    return reg, regmap.pack(cfg, regmap.SIMPLE[regmap.E_REGS[reg]])

