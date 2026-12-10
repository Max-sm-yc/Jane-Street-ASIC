"""ISA v1.2 hardware wrap: model and pasm directives."""
import pytest

from dmem_helpers import jmp, set_
from polyglot.asm import assemble
from polyglot.chip import Chip
from polyglot.engine import Engine, EngineConfig
from polyglot.isa import Cond, SetDst


def pcs(e, n):
    out = []
    for _ in range(n):
        out.append(e.pc)
        e.step(0, 0)
    return out


def test_wrap_loop_costs_sum_of_delays_only():
    prog = [set_(SetDst.X, 1, delay=2), set_(SetDst.Y, 2), set_(SetDst.X, 3, delay=1),
            set_(SetDst.Y, 4)]
    cfg = EngineConfig(wrap_bottom=1, wrap_top=3, wrap_en=True)
    e = Engine(cfg, prog)
    trace = pcs(e, 3 + 5 * 4 + 1)
    # pc shown is the next pc (it moves when the instruction executes).
    # pc 0 takes 3 clks, then every loop is sum(1+delay) = 4 clks, no jump cost
    assert trace[:3] == [0, 1, 1]
    assert trace[3:] == [1, 2, 3, 3] * 5 + [1]


def test_wrap_disabled_runs_on():
    prog = [set_(SetDst.X, 1), set_(SetDst.Y, 2), set_(SetDst.X, 3)]
    e = Engine(EngineConfig(wrap_bottom=0, wrap_top=1, wrap_en=False), prog)
    assert pcs(e, 4) == [0, 1, 2, 3]


def test_taken_jmp_at_wrap_top_wins():
    prog = [set_(SetDst.X, 1), jmp(Cond.ALWAYS, 5)] + [set_(SetDst.X, 0)] * 4
    e = Engine(EngineConfig(wrap_bottom=0, wrap_top=1, wrap_en=True), prog)
    assert pcs(e, 4) == [0, 1, 5, 6]


def test_not_taken_jmp_at_wrap_top_wraps():
    prog = [set_(SetDst.X, 1), jmp(Cond.NOT_X, 5), set_(SetDst.Y, 1)]
    e = Engine(EngineConfig(wrap_bottom=0, wrap_top=1, wrap_en=True), prog)
    assert pcs(e, 5) == [0, 1, 0, 1, 0]


def test_wrap_at_255_and_stall_unaffected():
    cfg = EngineConfig(wrap_bottom=7, wrap_top=255, wrap_en=True)
    e = Engine(cfg, [set_(SetDst.X, 0)] * 256)
    e.pc = 255
    e.step(0, 0)
    assert e.pc == 7


def test_exec_injection_never_wraps():
    c = Chip([EngineConfig(wrap_bottom=0, wrap_top=0, wrap_en=True)], [[set_(SetDst.X, 1)] * 2])
    c.exec(0, set_(SetDst.X, 5))
    for _ in range(6):
        c.step()
    assert c.engines[0].pc == 0 and c.engines[0].x == 5


def test_wrap_config_validation():
    with pytest.raises(ValueError):
        EngineConfig(wrap_top=256)


def test_pasm_wrap_directives():
    p = assemble("nop\n.wrap_target\nset x, 1\nset y, 2\n.wrap\nnop")
    c = p.config
    assert (c.wrap_bottom, c.wrap_top, c.wrap_en) == (1, 2, True)
    p = assemble(".origin 4\nnop\nnop\n.wrap\nnop")
    assert (p.config.wrap_bottom, p.config.wrap_top, p.config.wrap_en) == (4, 5, True)
    p = assemble("nop\n.wrap_target\nnop\nnop")   # no .wrap: last instruction
    assert (p.config.wrap_bottom, p.config.wrap_top) == (1, 2)
    assert assemble("nop\nnop").config.wrap_en is False


def test_pasm_wrap_program_runs_without_jump_overhead():
    p = assemble(".wrap_target\nset x, 1 [1]\nset y, 2\n.wrap")
    e = Engine(p.config, p.words)
    assert pcs(e, 9) == [0, 1, 1] * 3   # 3 clks per loop: (1+1) + 1
