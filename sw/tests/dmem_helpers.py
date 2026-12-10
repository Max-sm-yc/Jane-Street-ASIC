"""Shared helpers for the P7b DMEM tests."""
import pytest

from polyglot.chip import Chip
from polyglot.engine import EngineConfig
from polyglot.isa import Cond, InSrc, Instr, Op, OutDst, SetDst, encode

NS = pytest.mark.parametrize("n", [2, 3])


def I(opc, /, delay=0, side=0, **args):
    return encode(Instr(opc, delay=delay, side=side, args=args))


def set_(dst, imm, **kw):
    return I(Op.SET, dst=dst, imm=imm, **kw)


def jmp(cond, target, **kw):
    return I(Op.JMP, cond=cond, target=target, **kw)


def pull(**kw):
    return I(Op.PUSHPULL, dir=1, if_fullempty=0, block=1, **kw)


def out(dst, n, **kw):
    return I(Op.OUT, dst=dst, count=n, **kw)


def run(c, k):
    for _ in range(k):
        c.step()


def setup(n, depth=4, **kw):
    cfgs = [EngineConfig(fifo_depth=depth) for _ in range(n)]
    return Chip(cfgs, n_engines=n, **kw)


def uart_tx_prog():
    """8N1 LSB first. One tick = half bit; every instruction is 1 tick unless
    delayed. P14 idles high."""
    return [set_(SetDst.PINS, 1), set_(SetDst.PINDIRS, 1),   # 0, 1
            pull(),                                          # 2: wait for a byte
            set_(SetDst.X, 7),                               # 3
            set_(SetDst.PINS, 0, delay=1),                   # 4: start, 1 bit
            out(OutDst.PINS, 1),                             # 5: data bit
            jmp(Cond.X_DEC, 5),                              # 6: 2 ticks per bit
            set_(SetDst.PINS, 1, delay=1),                   # 7: stop, 1 bit
            jmp(Cond.ALWAYS, 2)]                             # 8


