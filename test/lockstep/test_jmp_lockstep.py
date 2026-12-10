"""R2 lockstep tests: the NOP/JMP-only engine and the divider, RTL against the golden model every clk."""
import os
from dataclasses import asdict

from hypothesis import given, strategies as st

from harness import LockstepMismatch, Stimulus, Vproc, run_lockstep
from polyglot import gen_hw
from polyglot.asm import disassemble
from polyglot.engine import EngineConfig
from polyglot.fuzz import configs, programs, words
from polyglot.isa import Cond, Instr, MovReg, Op, encode

CYCLES = 2000
_mask = st.sampled_from([0, 1, 2, 3, 3, 3])
_events = st.lists(st.tuples(st.integers(0, CYCLES - 1), _mask, _mask, _mask, _mask), max_size=5)
stimuli = st.builds(Stimulus, run=st.sampled_from([1, 2, 3, 3, 3]), events=_events.map(tuple),
                    pin_seed=st.integers(0, 2**31), pins=st.booleans())


def _explain(e: LockstepMismatch, progs, cfgs, stim) -> AssertionError:
    pasm = "\n".join(f"--- engine {k} program (pasm) ---\n{disassemble(words(p))}" for k, p in enumerate(progs))
    dflt = asdict(EngineConfig())
    cfg = "\n".join(f"engine {k} config (non-default): "
                    f"{ {f: v for f, v in asdict(c).items() if v != dflt[f]} }" for k, c in enumerate(cfgs))
    return AssertionError(f"{e}\n\n{pasm}\n\n{cfg}\n{stim}")


@given(progs=st.lists(programs(), min_size=2, max_size=2), cfgs=st.lists(configs(), min_size=2, max_size=2),
       stim=stimuli)
def test_jmp_loop_lockstep(progs, cfgs, stim):
    """Random NOP/JMP programs, dividers, wrap, run/halt/step/restart events, 2 engines, 2000 clks."""
    try:
        run_lockstep([words(p) for p in progs], cfgs, stim, CYCLES)
    except LockstepMismatch as e:
        raise _explain(e, progs, cfgs, stim) from None


def test_reset_random_init():
    """Ten different random initial flop/memory states, same stimulus: all must match the model, so reset
    alone defines every register. The pre-reset dump must differ between seeds (else the test is vacuous)."""
    pre = set()
    nop = Instr(Op.MOV, delay=3, args=dict(dst=MovReg.Y, op=0, src=MovReg.Y))
    jmp = Instr(Op.JMP, args=dict(cond=Cond.ALWAYS, target=0))
    prog = [[encode(nop), encode(nop), encode(jmp)], [encode(nop)]]  # engine 1 runs on into zero words
    cfg = [EngineConfig(div_int=2, wrap_en=True, wrap_top=2), EngineConfig(div_int=1, div_frac=77)]
    for seed in range(10):
        p = Vproc(seed)
        try:
            pre.add(tuple(sorted(p.dump().items())))
        finally:
            p.close()
        res = run_lockstep(prog, cfg, Stimulus(run=3, events=((300, 0, 1, 0, 0), (310, 3, 0, 0, 1))), 600,
                           seed=seed)
        assert res.skipped == len(gen_hw.unimplemented_keys())
    assert len(pre) == 10, "x-initial unique is not randomizing the flops (seeds gave identical pre-reset state)"
    assert os.path.exists(os.path.join(os.path.dirname(__file__), "unimplemented_keys.txt"))
