"""R3 lockstep tests: engine core part 1 (data ops, I/O-free conds, side-set, timer, JTAB, WAIT PIN/GPIO, the
shared shifter, illegal words) and the pin merge, RTL against the golden model every clk.

* Directed tests: one per op / cond / dst / src / MovOp, each also checks the expected final model state
  (so a directed test cannot pass vacuously because the op never ran).
* ``test_random_straightline_lockstep``: random programs over every R3 op class, random configs, pins, host
  events and config writes; ``test_long_run_lockstep``: the same for 20k clks.
"""
import os
from dataclasses import asdict

import pytest
from hypothesis import given, settings, strategies as st

from harness import LockstepMismatch, Stimulus, run_lockstep
from polyglot import gen_hw
from polyglot.asm import disassemble
from polyglot.chip import Chip
from polyglot.engine import EngineConfig
from polyglot.fuzz import ALL_OPS, MIDRUN_REGS, configs, programs, raw_word, words
from polyglot.isa import Cond, Instr, MovOp, MovReg, Op, SetDst, SetrDst, WaitSrc, encode
from test_jmp_lockstep import stimuli

M32 = 0xFFFFFFFF
PROFILE = os.environ.get("HYPOTHESIS_PROFILE", "default")
EXAMPLES, LONG_EXAMPLES = {"ci": (300, 20), "nightly": (2000, 200)}.get(PROFILE, (30, 3))


def _explain(e: LockstepMismatch, progs, cfgs, stim) -> AssertionError:
    pasm = "\n".join(f"--- engine {k} program (pasm) ---\n{disassemble(words(p))}" for k, p in enumerate(progs))
    dflt = asdict(EngineConfig())
    cfg = "\n".join(f"engine {k} config (non-default): "
                    f"{ {f: v for f, v in asdict(c).items() if v != dflt[f]} }" for k, c in enumerate(cfgs))
    return AssertionError(f"{e}\n\n{pasm}\n\n{cfg}\n{stim}")


def _random_lockstep(progs, cfgs, stim, cycles):
    try:
        run_lockstep([words(p) for p in progs], cfgs, stim, cycles)
    except LockstepMismatch as e:
        raise _explain(e, progs, cfgs, stim) from None


@settings(max_examples=EXAMPLES)
@given(progs=st.lists(programs(ALL_OPS), min_size=2, max_size=2), cfgs=st.lists(configs(), min_size=2, max_size=2),
       stim=stimuli(cycles=500, reg_names=MIDRUN_REGS))
def test_random_straightline_lockstep(progs, cfgs, stim):
    """Random programs over every R3 op class (reserved words included), random configs, pins, run/halt/step/
    restart events and config writes (valid and refused), random initial state, 2 engines, 500 clks."""
    _random_lockstep(progs, cfgs, stim, 500)


@settings(max_examples=LONG_EXAMPLES)
@given(progs=st.lists(programs(ALL_OPS, max_len=16), min_size=2, max_size=2),
       cfgs=st.lists(configs(), min_size=2, max_size=2), stim=stimuli(cycles=20000, reg_names=MIDRUN_REGS))
def test_long_run_lockstep(progs, cfgs, stim):
    """The same, 20k clks: long TMR countdowns, divider phase drift, wrap and JTAB loops."""
    _random_lockstep(progs, cfgs, stim, 20000)


# ---- directed tests -------------------------------------------------------------------------------------------
def I(opc, /, delay=0, side=0, **args):
    return Instr(opc, delay=delay, side=side, args=args)


def setx(v, **kw):
    return I(Op.SET, dst=SetDst.X, imm=v, **kw)


def sety(v, **kw):
    return I(Op.SET, dst=SetDst.Y, imm=v, **kw)


def jmp(cond, target, **kw):
    return I(Op.JMP, cond=cond, target=target, **kw)


def mov(dst, src, op=MovOp.NONE, **kw):
    return I(Op.MOV, dst=dst, src=src, op=op, **kw)


def rev32(v):
    return int(format(v & M32, "032b")[::-1], 2)


def model_state(prog, cfg, clks):
    """Final flat snapshot of engine 0 of the model alone (config set directly, pins all 0)."""
    chip = Chip([cfg, EngineConfig()], [words(prog), []], n_engines=2)
    chip.ctrl(run=1)
    for _ in range(clks):
        chip.step(0, 0)
    flat = gen_hw.flatten_snapshot(chip.snapshot())
    return {k[3:]: v for k, v in flat.items() if k.startswith("e0_")}


def directed(prog, expect, cfg=None, clks=80, pins=False, park_side=0, **cfgkw):
    """Lockstep the program (parked on a self-jump after its last instruction), then check ``expect``
    ({snapshot key: value}) on the model's final state. ``pins`` randomizes the pins instead of tying them to 0
    (then ``expect`` must not depend on them). ``park_side`` is the side field of the parking jump."""
    prog = list(prog) + [jmp(Cond.ALWAYS, len(prog), side=park_side)]  # with side_count > 0 even the park jump sets side
    cfg = cfg or EngineConfig(**cfgkw)
    run_lockstep([words(prog), []], [cfg], Stimulus(run=1, pins=pins, pin_seed=7, rand_seed=11), clks)
    st_ = model_state(prog, cfg, clks)
    for k, v in expect.items():
        if callable(v):
            assert v(st_[k]), f"{k}: model {st_[k]:#x} fails its predicate"
        else:
            assert st_[k] == v, f"{k}: model {st_[k]:#x}, expected {v:#x}"


def test_set_x_y():
    directed([setx(5), sety(0xFFFF)], dict(x=5, y=0xFFFF, pc=2))


def test_set_pins_and_pindirs():
    directed([I(Op.SET, dst=SetDst.PINDIRS, imm=0xF), I(Op.SET, dst=SetDst.PINS, imm=0b1010)],
             dict(pins_out=0b1010 << 3, pins_oe=0xF << 3), set_base=3, set_count=4)


def test_set_pins_wrap_around_the_16_pin_ring():
    directed([I(Op.SET, dst=SetDst.PINDIRS, imm=0xFFFF), I(Op.SET, dst=SetDst.PINS, imm=0x1234)],
             dict(pins_out=((0x1234 << 12) | (0x1234 >> 4)) & 0xFFFF, pins_oe=0xFFFF), set_base=12, set_count=16)


def test_set_pins_count_zero_writes_nothing():
    directed([I(Op.SET, dst=SetDst.PINDIRS, imm=0xFFFF), I(Op.SET, dst=SetDst.PINS, imm=0xFFFF)],
             dict(pins_out=0, pins_oe=0), set_base=5, set_count=0)


def test_setr_tmr_counts_down_and_saturates():
    directed([I(Op.SETR, dst=SetrDst.TMR, imm=5)], dict(tmr=0), clks=40)


def test_setr_tmr_wins_over_the_decrement():
    # SETR TMR every other tick: the SETR tick never decrements (9), the JMP tick does (8)
    directed([I(Op.SETR, dst=SetrDst.TMR, imm=9), jmp(Cond.ALWAYS, 0)], dict(tmr=lambda t: t in (8, 9)))


def test_tmr_z_exit_after_timer_expires():
    directed([I(Op.SETR, dst=SetrDst.TMR, imm=6), jmp(Cond.TMR_Z, 3), jmp(Cond.ALWAYS, 1), setx(1)], dict(x=1))


def test_setr_matchv_matchm():
    directed([I(Op.SETR, dst=SetrDst.MATCHV, imm=0xAB), I(Op.SETR, dst=SetrDst.MATCHM, imm=0xFF00)],
             dict(matchv=0xAB, matchm=0xFF00))


def _isr_x(imm, shr):
    """Prologue that leaves ISR = imm (shift-left ISR) or imm << 16 (the shift-right window), 16-bit imm."""
    prog = [setx(imm)]
    if shr:
        for _ in range(16):  # X <<= 1 through Y: Y = X; X += Y
            prog += [mov(MovReg.Y, MovReg.X), I(Op.ADD, dst=0, use_reg=1, imm=0)]
    return prog + [mov(MovReg.ISR, MovReg.X)]


@pytest.mark.parametrize("shr", [False, True])
@pytest.mark.parametrize("cond,want_taken", [(Cond.MATCH, True), (Cond.NOT_MATCH, False)])
@pytest.mark.parametrize("match", [True, False])
def test_match_uses_the_newest_16_isr_bits(shr, cond, want_taken, match):
    imm = 0x00AB
    prog = _isr_x(imm, shr) + [I(Op.SETR, dst=SetrDst.MATCHV, imm=imm if match else imm ^ 1),
                               I(Op.SETR, dst=SetrDst.MATCHM, imm=0x00FF)]
    at = len(prog)
    prog += [jmp(cond, at + 3), sety(1), jmp(Cond.ALWAYS, at + 4), sety(2)]
    taken = want_taken == match
    directed(prog, dict(isr=imm << (16 if shr else 0), y=2 if taken else 1), in_shift_right=shr, clks=300)


def test_match_ignores_the_oldest_isr_bits():
    # shift-right window is ISR[31:16]: junk in ISR[15:0] must not matter, mask 0xFFFF compares all 16 bits
    prog = [setx(0x1234), mov(MovReg.ISR, MovReg.X), I(Op.SETR, dst=SetrDst.MATCHV, imm=0),
            I(Op.SETR, dst=SetrDst.MATCHM, imm=0xFFFF), jmp(Cond.MATCH, 6), sety(1), sety(2)]
    directed(prog, dict(y=2), in_shift_right=True)


def test_setr_div_changes_the_period_without_touching_acc():
    directed([I(Op.SETR, dst=SetrDst.DIV, imm=3), setx(1)], dict(div_int=3), clks=200)


# MOV: every src with every MovOp into X, then every dst
def _mov_apply(op, v):
    return {MovOp.NONE: v, MovOp.INV: ~v & M32, MovOp.REV: rev32(v)}[op]


_MOV_PRO = [setx(0x1234), sety(0x4321), mov(MovReg.ISR, MovReg.X), mov(MovReg.OSR, MovReg.Y),
            I(Op.SET, dst=SetDst.PINDIRS, imm=0x00F3)]
_SRC_VAL = {MovReg.X: 0x1234, MovReg.Y: 0x4321, MovReg.NULL: 0, MovReg.ISR: 0x1234, MovReg.OSR: 0x4321,
            MovReg.PINDIRS: 0xF3, MovReg.PC: len(_MOV_PRO), MovReg.PINS: 0}


@pytest.mark.parametrize("op", list(MovOp))
@pytest.mark.parametrize("src", list(MovReg))
def test_mov_every_src_and_op(src, op):
    directed(_MOV_PRO + [mov(MovReg.X, src, op)], dict(x=_mov_apply(op, _SRC_VAL[src]), isr=0x1234, osr=0x4321),
             set_base=0, set_count=16)


@pytest.mark.parametrize("in_base", [0, 5, 15])
@pytest.mark.parametrize("op", list(MovOp))
def test_mov_src_pins_rotates_by_in_base_random_pins(in_base, op):
    directed([mov(MovReg.X, MovReg.PINS, op), mov(MovReg.Y, MovReg.PINS, op)] * 3, {}, pins=True, in_base=in_base)


@pytest.mark.parametrize("op", [MovOp.NONE, MovOp.INV, MovOp.REV])
def test_mov_dst_pins_and_pindirs(op):
    v = _mov_apply(op, 0x1234) & 0xFFFF
    rot = ((v << 2) | (v >> 14)) & 0xFFFF
    directed([setx(0x1234), mov(MovReg.PINS, MovReg.X, op), mov(MovReg.PINDIRS, MovReg.X, op)],
             dict(pins_out=rot, pins_oe=rot), out_base=2, out_count=16)


def test_mov_dst_pins_count_limits_the_written_bits():
    directed([setx(0xFFFF), mov(MovReg.PINDIRS, MovReg.X), mov(MovReg.PINS, MovReg.NULL),
              setx(0x5), mov(MovReg.PINS, MovReg.X)], dict(pins_out=0x5 << 9, pins_oe=0x7 << 9), out_base=9,
             out_count=3)


def test_mov_dst_isr_and_osr_reset_their_counters():
    directed([setx(0x1234), mov(MovReg.ISR, MovReg.X), mov(MovReg.OSR, MovReg.X)],
             dict(isr=0x1234, osr=0x1234, isr_cnt=0, osr_cnt=0))


def test_mov_dst_null_discards():
    directed([setx(0x1234), mov(MovReg.NULL, MovReg.X)], dict(x=0x1234, y=0))


def test_mov_dst_pc_jumps():
    directed([setx(4), mov(MovReg.PC, MovReg.X), sety(9), sety(9), sety(3)], dict(y=3))


def test_mov_dst_pc_takes_the_value_mod_256():
    directed([setx(0x0105), mov(MovReg.PC, MovReg.X), sety(9), sety(9), sety(9), sety(5)], dict(y=5))


# ALU
def _alu_expect(op, a, b):
    return {Op.ADD: a + b, Op.SUB: a - b, Op.AND: a & b, Op.OR: a | b, Op.XOR: a ^ b}[op] & M32


@pytest.mark.parametrize("op", [Op.ADD, Op.SUB, Op.AND, Op.OR, Op.XOR])
@pytest.mark.parametrize("dst", [0, 1])
@pytest.mark.parametrize("use_reg", [0, 1])
def test_alu(op, dst, use_reg):
    x0, y0, imm = 0xF234, 0x00FF, 0x8001
    prog = [setx(x0), sety(y0), I(op, dst=dst, use_reg=use_reg, imm=imm)]
    a, other = (y0, x0) if dst else (x0, y0)
    r = _alu_expect(op, a, other if use_reg else imm)
    directed(prog, dict(x=x0 if dst else r, y=r if dst else y0))


def test_alu_wraps_32_bits():
    directed([setx(0), I(Op.SUB, dst=0, use_reg=0, imm=1), sety(0), I(Op.ADD, dst=1, use_reg=1, imm=7)],
             dict(x=M32, y=M32))


# JMP conditions
def _cond_test(pre, cond, taken, **kw):
    at = len(pre)
    prog = list(pre) + [jmp(cond, at + 3), sety(1), jmp(Cond.ALWAYS, at + 4), sety(2)]
    directed(prog, dict(y=2 if taken else 1), **kw)


@pytest.mark.parametrize("x", [0, 1])
def test_jmp_not_x(x):
    _cond_test([setx(x)], Cond.NOT_X, x == 0)


@pytest.mark.parametrize("y", [0, 1])
def test_jmp_not_y(y):
    _cond_test([sety(y)], Cond.NOT_Y, y == 0)


@pytest.mark.parametrize("x,y", [(1, 1), (1, 2), (0, 0), (0, 9)])
def test_jmp_x_ne_y(x, y):
    _cond_test([setx(x), sety(y)], Cond.X_NE_Y, x != y)


def test_jmp_x_dec_loop_decrements_also_when_not_taken():
    # body runs for x = 3, 2, 1, 0; the final X_DEC is not taken but still decrements (wraps to 2^32-1)
    directed([setx(3), sety(0), I(Op.ADD, dst=1, use_reg=0, imm=1), jmp(Cond.X_DEC, 2)], dict(x=M32, y=4))


def test_jmp_y_dec_loop_decrements_also_when_not_taken():
    directed([sety(2), setx(0), I(Op.ADD, dst=0, use_reg=0, imm=1), jmp(Cond.Y_DEC, 2)], dict(y=M32, x=3))


def test_jmp_x_dec_not_taken_does_not_jump_but_decrements_zero():
    directed([setx(0), jmp(Cond.X_DEC, 0), sety(7)], dict(x=M32, y=7))


@pytest.mark.parametrize("cond,taken", [(Cond.PIN, False), (Cond.NOT_PIN, True)])
def test_jmp_pin_with_all_pins_low(cond, taken):
    _cond_test([], cond, taken, jmp_pin=3)


@pytest.mark.parametrize("cond", [Cond.PIN, Cond.NOT_PIN])
@pytest.mark.parametrize("jmp_pin", [0, 7, 11, 13, 15])
def test_jmp_pin_random_pins(cond, jmp_pin):
    directed([jmp(cond, 0, delay=1), jmp(Cond.ALWAYS, 0)] * 4, {}, pins=True, jmp_pin=jmp_pin)


def test_jmp_tmr_z():
    _cond_test([I(Op.SETR, dst=SetrDst.TMR, imm=0)], Cond.TMR_Z, True)
    _cond_test([I(Op.SETR, dst=SetrDst.TMR, imm=40)], Cond.TMR_Z, False, clks=40)


def test_jmp_not_taken_wraps_and_taken_does_not():
    prog = [setx(1), sety(1), jmp(Cond.NOT_X, 9), I(Op.ADD, dst=0, use_reg=0, imm=1)]
    directed(prog, dict(pc=lambda p: p in (2, 3)), clks=60, wrap_en=True, wrap_bottom=2, wrap_top=3)


# JTAB
@pytest.mark.parametrize("lo,width,rev", [(2, 3, False), (0, 0, False), (31, 1, True), (28, 7, True), (5, 4, False),
                                          (24, 0, True)])
def test_jtab(lo, width, rev):
    x = 0x8001 | 0x2D0
    isr = rev32(x) if rev else x
    idx = (isr >> lo) & ((1 << (width or 8)) - 1)
    base = 20
    prog = [setx(x), mov(MovReg.ISR, MovReg.X, MovOp.REV if rev else MovOp.NONE),
            I(Op.JTAB, base=base, lo=lo, width=width)] + [mov(MovReg.Y, MovReg.Y)] * (base - 3)
    prog += [sety(k) for k in range(255 - base)]  # IMEM[base + k] sets Y = k, then runs on to the next
    assert len(prog) == 255
    directed(prog, dict(isr=isr), clks=400)
    # the first instruction after the table entry sets Y; with Y = idx at the entry and later SETs overwriting it,
    # check the jump target through the pc one tick after the JTAB
    cfg = EngineConfig()
    chip = Chip([cfg, EngineConfig()], [words(prog), []], n_engines=2)
    chip.ctrl(run=1)
    seen = []
    for _ in range(8):
        chip.step(0, 0)
        seen.append(chip.snapshot()["engines"][0]["pc"])
    assert base + idx in seen


# WAIT
def wait(pol, src, idx, timeout_en=0, alt=0, **kw):
    return I(Op.WAIT, pol=pol, src=src, idx=idx, timeout_en=timeout_en, alt=alt, **kw)


@pytest.mark.parametrize("src", [WaitSrc.PIN, WaitSrc.GPIO])
def test_wait_passes_when_the_level_matches(src):
    directed([wait(0, src, 4), sety(5)], dict(y=5, stalled=0))


@pytest.mark.parametrize("src", [WaitSrc.PIN, WaitSrc.GPIO])
def test_wait_stalls_without_timeout(src):
    directed([wait(1, src, 4, side=0b11), sety(5)], dict(y=0, stalled=1, pc=0, side_pins=0b11 << 3),
             side_count=2, side_base=3, clks=60)


@pytest.mark.parametrize("src", [WaitSrc.PIN, WaitSrc.GPIO])
def test_wait_timeout_takes_alt(src):
    directed([I(Op.SETR, dst=SetrDst.TMR, imm=6), wait(1, src, 3, timeout_en=1, alt=4, delay=2), sety(1),
              sety(1), sety(2)], dict(y=2, stalled=0), clks=120)


@pytest.mark.parametrize("src", [WaitSrc.PIN, WaitSrc.GPIO])
@pytest.mark.parametrize("in_base", [0, 13])
def test_wait_random_pins(src, in_base):
    prog = [I(Op.SETR, dst=SetrDst.TMR, imm=20)] + [wait(k & 1, src, k * 3, timeout_en=k & 2 and 1, alt=0)
                                                    for k in range(6)]
    directed(prog + [sety(1), jmp(Cond.ALWAYS, 0)], {}, pins=True, in_base=in_base, clks=300)


def test_wait_stall_keeps_delay_unconsumed_and_side_applied_once():
    directed([sety(1, side=0b01), wait(1, WaitSrc.PIN, 0, side=0b10, delay=5), sety(2, side=0b11)],
             dict(stalled=1, pc=1, delay_left=0, side_pins=0b10), side_count=2, clks=60)


# side-set and pin priority
def test_side_set_applies_on_the_first_tick_and_holds():
    directed([setx(1, side=0b01), sety(1, side=0b10, delay=2), setx(2, side=0b11)],
             dict(side_on=1, side_pins=0b11 << 5, pins_oe=0b11 << 5, pins_out=0b11 << 5), side_count=2, side_base=5,
             park_side=0b11)


def test_side_set_wraps_the_pin_ring_and_masks_the_value():
    directed([setx(1, side=0b1111)], dict(side_pins=0xC001, pins_oe=0xC001, pins_out=0xC001),
             side_count=3, side_base=14, park_side=0b1111)


def test_side_set_overrides_set_pins_and_forces_oe():
    # SET PINS drives pins 2-5 high; side-set owns pins 2-3 (value 0b01: pin 2 high, pin 3 low) and wins there
    directed([I(Op.SET, dst=SetDst.PINS, imm=0b1111, side=0b01)], dict(pins_out=0b110100, pins_oe=0b1100),
             set_base=2, set_count=4, side_base=2, side_count=2, park_side=0b01)


def test_side_count_zero_ignores_the_side_field():
    directed([setx(1, side=0b1111)], dict(side_on=0, side_pins=0, pins_oe=0, pins_out=0))


def test_mov_src_pindirs_sees_the_side_set_of_the_same_instruction():
    directed([mov(MovReg.X, MovReg.PINDIRS, side=0b11)], dict(x=0b11 << 4), side_count=2, side_base=4)


def test_set_pindirs_and_side_set_merge_oe():
    directed([I(Op.SET, dst=SetDst.PINDIRS, imm=0b11, side=0b1), mov(MovReg.X, MovReg.PINDIRS)],
             dict(x=0b11 | 0b11 << 6, pins_oe=0b11 | 0b11 << 6), set_base=0, set_count=2, side_base=6, side_count=2)


# illegal words
@pytest.mark.parametrize("word", [
    raw_word(17, 0, 0), raw_word(31, 2, 0b1010), raw_word(Op.JMP, 0, 0, cond=21), raw_word(Op.JMP, 3, 0, cond=31),
    raw_word(Op.WAIT, 0, 0, src=WaitSrc.EDGE, idx=3), raw_word(Op.WAIT, 1, 0, src=WaitSrc.IRQ, idx=8),
    raw_word(Op.MOV, 0, 0, dst=1, op=3, src=2), raw_word(Op.IRQ, 0, 0, clr=1, wait=1),
    raw_word(Op.CFG, 0, 0, sel=6), raw_word(Op.CFG, 0, 0, sel=0, imm=1 << 12), raw_word(Op.CFG, 0, 0, sel=0, imm=5),
    raw_word(Op.CFG, 0, 0, sel=1, imm=15), raw_word(Op.CFG, 0, 0, sel=2, imm=2), raw_word(Op.CFG, 0, 0, sel=5, imm=0x10),
    raw_word(Op.CFG, 0, 0, sel=4, imm=0x100), raw_word(Op.CFG, 0, 0, sel=3, imm=0x20)])
def test_illegal_word_is_a_nop_with_a_sticky_flag(word):
    directed([setx(3), word, sety(4)], dict(flags_illegal=1, x=3, y=4, pc=3))


def test_illegal_word_keeps_its_own_delay_and_side():
    word = raw_word(25, 4, 0b10, operand=0x155)
    directed([word, setx(1)], dict(flags_illegal=1, x=1, side_pins=0b10 << 1), side_count=2, side_base=1, clks=40, park_side=0b10)


def test_legal_words_do_not_set_the_illegal_flag():
    directed([setx(1), jmp(Cond.NOT_X, 0), mov(MovReg.X, MovReg.Y, MovOp.REV), wait(0, WaitSrc.PIN, 1)],
             dict(flags_illegal=0))


# delays, wrap and the divider
def test_delay_stretches_the_instruction_by_that_many_ticks():
    directed([setx(1, delay=3), setx(2, delay=0), setx(3)], dict(x=3), div_int=2, div_frac=77, clks=120)


def test_hardware_wrap_loops_without_a_jump():
    directed([I(Op.ADD, dst=0, use_reg=0, imm=1), I(Op.ADD, dst=1, use_reg=0, imm=2)], dict(),
             wrap_en=True, wrap_bottom=0, wrap_top=1, clks=50)


# tick-phase: stimuli that touch the pins through the merge (P13-P15 feed back to the engines)
def test_output_only_pins_read_back_the_driven_value():
    # P13-P15 are output-only pins: the engine reads back what the merged outputs drive (bit k is pin k mod 16)
    directed([I(Op.SET, dst=SetDst.PINDIRS, imm=0b111), I(Op.SET, dst=SetDst.PINS, imm=0b101),
              mov(MovReg.X, MovReg.PINS)], dict(x=0xA000A000), set_base=13, set_count=3, in_base=0, clks=30)


# DIV shadow: the model compares a host DIV write with the last *written* config, not with the live period that
# SETR DIV changed (Engine.reconfigure); the RTL keeps a shadow register for exactly that.
@pytest.mark.parametrize("write,reloaded", [(1, False), (5, True)])
def test_host_div_write_is_compared_with_the_config_not_the_live_period(write, reloaded):
    prog = [[I(Op.SETR, dst=SetrDst.DIV, imm=3), jmp(Cond.ALWAYS, 1)], []]
    stim = Stimulus(run=1, events=((20, 0, 1, 0, 0), (30, 1, 0, 0, 0)), cfg_events=((22, 0, "DIV", write),))
    run_lockstep([words(p) for p in prog], [EngineConfig(div_int=1), EngineConfig()], stim, 80)
    chip = Chip([EngineConfig(div_int=1), EngineConfig()], [words(prog[0]), []], n_engines=2)
    chip.ctrl(run=1)
    for _ in range(40):
        chip.step(0, 0)
    chip.ctrl(halt=1)
    chip.step(0, 0)
    assert chip.snapshot()["engines"][0]["div_int"] == 3  # SETR DIV changed the live period
    chip.host_reg_write(0x100, write)
    chip.step(0, 0)
    assert chip.snapshot()["engines"][0]["div_int"] == (write if reloaded else 3)
