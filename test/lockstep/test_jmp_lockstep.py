"""R2 lockstep tests: the NOP/JMP-only engine and the divider, RTL against the golden model every clk."""
from dataclasses import asdict

from hypothesis import given, strategies as st

from harness import LockstepMismatch, Stimulus, Vproc, run_lockstep
from polyglot.asm import disassemble
from polyglot.engine import EngineConfig
from polyglot.fuzz import MIDRUN_REGS, R2_OPS, configs, programs, reg_writes, words
from polyglot.isa import Cond, Instr, MovReg, Op, encode

CYCLES = 2000
_mask = st.sampled_from([0, 1, 2, 3, 3, 3])


@st.composite
def stimuli(draw, cycles: int = CYCLES, reg_names=MIDRUN_REGS) -> Stimulus:
    """Host ctrl events, config writes at random times (mostly refused: the engine is running), and
    halt -> write -> run episodes (accepted writes, divider re-created, wrap changed mid-program).
    ``reg_names`` restricts the registers written mid-run (default: all the RTL implements)."""
    _clk = st.integers(0, cycles - 1)
    reg_writes_ = reg_writes(reg_names)
    events = list(draw(st.lists(st.tuples(_clk, _mask, _mask, _mask, _mask), max_size=5)))
    cfg_events = [(clk, eng, *reg) for clk, eng, reg in
                  draw(st.lists(st.tuples(_clk, st.integers(0, 1), reg_writes_), max_size=4))]
    for _ in range(draw(st.integers(0, 2))):
        start, eng = draw(st.integers(0, cycles - 40)), draw(st.integers(0, 1))
        gap1, gap2 = draw(st.integers(0, 6)), draw(st.integers(0, 6))
        events.append((start, 0, 1 << eng, 0, 0))                           # halt
        for k, reg in enumerate(draw(st.lists(reg_writes_, min_size=1, max_size=2))):
            cfg_events.append((start + 1 + gap1 + k, eng, *reg))            # writes while halted
        events.append((start + 3 + gap1 + gap2, 1 << eng, 0, 0, 0))         # run again
    return Stimulus(run=draw(st.sampled_from([1, 2, 3, 3, 3])), events=tuple(events),
                    cfg_events=tuple(cfg_events), pin_seed=draw(st.integers(0, 2**31)),
                    pins=draw(st.booleans()), rand_seed=draw(st.integers(1, 2**31 - 1)))


def _explain(e: LockstepMismatch, progs, cfgs, stim) -> AssertionError:
    pasm = "\n".join(f"--- engine {k} program (pasm) ---\n{disassemble(words(p))}" for k, p in enumerate(progs))
    dflt = asdict(EngineConfig())
    cfg = "\n".join(f"engine {k} config (non-default): "
                    f"{ {f: v for f, v in asdict(c).items() if v != dflt[f]} }" for k, c in enumerate(cfgs))
    return AssertionError(f"{e}\n\n{pasm}\n\n{cfg}\n{stim}")


@given(progs=st.lists(programs(R2_OPS), min_size=2, max_size=2), cfgs=st.lists(configs(), min_size=2, max_size=2),
       stim=stimuli())
def test_jmp_loop_lockstep(progs, cfgs, stim):
    """Random NOP/JMP programs, dividers, wrap, run/halt/step/restart events, mid-run and halted config writes,
    random initial state per example, 2 engines, 2000 clks."""
    try:
        run_lockstep([words(p) for p in progs], cfgs, stim, CYCLES)
    except LockstepMismatch as e:
        raise _explain(e, progs, cfgs, stim) from None


def test_reset_random_init():
    """Ten different random initial flop/memory states (`R <seed>`), same stimulus: all must match the model,
    so reset alone defines every register. Same seed = same state, different seeds = different state (else
    the test would be vacuous)."""
    nop = Instr(Op.MOV, delay=3, args=dict(dst=MovReg.Y, op=0, src=MovReg.Y))
    jmp = Instr(Op.JMP, args=dict(cond=Cond.ALWAYS, target=0))
    prog = [[encode(nop), encode(nop), encode(jmp)], [encode(nop)]]  # engine 1 runs on into zero words
    cfg = [EngineConfig(div_int=2, wrap_en=True, wrap_top=2), EngineConfig(div_int=1, div_frac=77)]
    p = Vproc(99)
    try:
        pre = {}
        for seed in range(1, 11):
            p.send(f"Z {seed}\n")
            pre[seed] = tuple(sorted(p.dump().items()))
            p.send(f"Z {seed}\n")
            assert tuple(sorted(p.dump().items())) == pre[seed], f"seed {seed} is not reproducible"
            run_lockstep(prog, cfg, Stimulus(run=3, events=((300, 0, 1, 0, 0), (310, 3, 0, 0, 1))), 600,
                         seed=seed, proc=p)
        assert len(set(pre.values())) == 10, "`Z <seed>` does not randomize: seeds gave identical pre-reset state"
    finally:
        p.close()
