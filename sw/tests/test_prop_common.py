"""Shared Hypothesis profiles and strategies for the test_prop_* suites.

Profiles (select with HYPOTHESIS_PROFILE): ``default`` keeps the whole property
suite under about a minute; ``slow`` runs many more examples; ``ci`` is in between.
"""
import os

from hypothesis import HealthCheck, settings
from hypothesis import strategies as st

from polyglot.isa import (IMEM_DEPTH, CfgSel, Cond, FIELDS, Instr, Op, WaitSrc,
                          CFG_IMM_MASK, MAX_CODER_MODE, check_reserved, encode)

_SUPPRESS = [HealthCheck.too_slow, HealthCheck.data_too_large]
settings.register_profile("default", max_examples=60, deadline=None,
                          suppress_health_check=_SUPPRESS)
settings.register_profile("ci", max_examples=200, deadline=None,
                          suppress_health_check=_SUPPRESS)
settings.register_profile("slow", max_examples=3000, deadline=None,
                          suppress_health_check=_SUPPRESS)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "default"))


def scaled(n: int) -> int:
    """Per-test example budget: ``n`` in the default profile, scaled up in others."""
    prof = os.environ.get("HYPOTHESIS_PROFILE", "default")
    return {"default": n, "ci": n * 4, "slow": n * 40}.get(prof, n)


def _u(bits: int):
    return st.integers(0, (1 << bits) - 1)


# biased towards low addresses so random programs jump around inside themselves
addr = st.one_of(st.integers(0, 15), st.integers(0, 15), st.integers(0, 15),
                 st.integers(0, IMEM_DEPTH - 1))
delay = st.integers(0, 31)
side = st.integers(0, 15)


@st.composite
def _args(draw, op: Op) -> dict:
    """Valid (non-reserved, in-range) args for ``op``."""
    if op is Op.JMP:
        return dict(cond=draw(st.sampled_from(list(Cond))), target=draw(addr))
    if op is Op.WAIT:
        src = draw(st.sampled_from(list(WaitSrc)))
        idx_max = {WaitSrc.EDGE: 2, WaitSrc.IRQ: 7}.get(src, 31)
        en = draw(st.booleans())
        return dict(pol=draw(_u(1)), src=src, idx=draw(st.integers(0, idx_max)),
                    timeout_en=int(en), alt=draw(addr) if en else draw(st.sampled_from([0, 0, 5])))
    if op is Op.MOV:
        return dict(dst=draw(_u(3)), op=draw(st.integers(0, 2)), src=draw(_u(3)))
    if op is Op.IRQ:
        clr = draw(_u(1))
        return dict(clr=clr, wait=0 if clr else draw(_u(1)), idx=draw(_u(3)))
    if op is Op.CFG:
        sel = draw(st.sampled_from(list(CfgSel)))
        imm = draw(_u(14)) & CFG_IMM_MASK[sel]
        if sel in (CfgSel.CODER_TX, CfgSel.CODER_RX):
            imm = (imm & ~15) | draw(st.integers(0, MAX_CODER_MODE))
        return dict(sel=sel, imm=imm)
    if op is Op.JTAB:
        return dict(base=draw(addr), lo=draw(_u(5)), width=draw(_u(3)))
    return {n: draw(_u(w)) for n, w in FIELDS[op]}


@st.composite
def instrs(draw, ops=None) -> Instr:
    """Any valid Instr: encodable, no reserved encoding."""
    op = draw(st.sampled_from(sorted(ops or Op)))
    i = Instr(op, delay=draw(delay), side=draw(side), args=draw(_args(op)))
    encode(i)
    return i


def straight_ops():
    """Non-stalling, non-jumping, side-effect-local ops."""
    return [Op.SET, Op.SETR, Op.ADD, Op.SUB, Op.AND, Op.OR, Op.XOR, Op.MOV]


@st.composite
def straight_instr(draw) -> Instr:
    i = draw(instrs(straight_ops()))
    if i.op is Op.MOV and i.args["dst"] == 7:  # MOV PC jumps
        i = Instr(Op.MOV, i.delay, i.side, {**i.args, "dst": 1})
    if i.op is Op.SETR and i.args["dst"] == 3:  # SETR DIV retimes the clock
        i = Instr(Op.SETR, i.delay, i.side, {**i.args, "dst": 0})
    return i


def instr_noreserved(i: Instr) -> bool:
    try:
        check_reserved(i)
        return True
    except ValueError:
        return False
