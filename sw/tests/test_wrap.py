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


# -- pc-writing instructions at wrap_top, stalls, restart -------------------------
from polyglot.isa import MovReg, Op, OutDst, WaitSrc  # noqa: E402
from dmem_helpers import I  # noqa: E402

WRAP01 = dict(wrap_bottom=0, wrap_top=1, wrap_en=True)


def test_jtab_at_wrap_top_wins():
    e = Engine(EngineConfig(**WRAP01), [set_(SetDst.X, 1), I(Op.JTAB, base=10, lo=0, width=2)])
    assert pcs(e, 3) == [0, 1, 10]


def test_out_pc_and_mov_pc_at_wrap_top_win():
    e = Engine(EngineConfig(**WRAP01), [set_(SetDst.X, 1), I(Op.OUT, dst=OutDst.PC, count=8)])
    e.osr, e.osr_cnt = 9, 0
    e.osr_cnt = 32
    assert pcs(e, 3) == [0, 1, 9]
    e = Engine(EngineConfig(**WRAP01), [set_(SetDst.X, 7), I(Op.MOV, dst=MovReg.PC, src=MovReg.X)])
    assert pcs(e, 3) == [0, 1, 7]


def test_stalled_instruction_at_wrap_top_does_not_wrap_until_done():
    e = Engine(EngineConfig(**WRAP01), [set_(SetDst.X, 1), I(Op.WAIT, pol=1, src=WaitSrc.PIN, idx=0)])
    tr = []
    for pin in (0, 0, 0, 0, 1, 0):
        tr.append(e.pc)
        e.step(pin, 0)
    # pc 1 held while the wait stalls (pin 0); it completes on pin = 1 and wraps to 0
    assert tr == [0, 1, 1, 1, 1, 0]


def test_wrap_top_equals_bottom_is_a_one_instruction_loop():
    e = Engine(EngineConfig(wrap_bottom=2, wrap_top=2, wrap_en=True),
               [set_(SetDst.X, 1)] * 2 + [set_(SetDst.Y, 3, delay=2)])
    assert pcs(e, 8) == [0, 1, 2, 2, 2, 2, 2, 2]
    assert e.y == 3
    e = Engine(EngineConfig(wrap_bottom=2, wrap_top=2, wrap_en=True),
               [set_(SetDst.X, 1)] * 2 + [set_(SetDst.Y, 3)])
    assert pcs(e, 6) == [0, 1, 2, 2, 2, 2]


def test_restart_sets_pc_zero_not_wrap_bottom():
    """PIO-style programs put init code before .wrap_target; restart re-runs it."""
    cfg = EngineConfig(wrap_bottom=3, wrap_top=4, wrap_en=True)
    e = Engine(cfg, [set_(SetDst.X, 1)] * 5)
    for _ in range(9):
        e.step(0, 0)
    assert e.pc in (3, 4)
    e.restart()
    assert e.pc == 0
