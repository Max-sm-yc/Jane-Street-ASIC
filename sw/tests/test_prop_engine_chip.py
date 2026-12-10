"""Property tests: engine timing, determinism, FIFO bounds, and the headline
claim, engine non-interference (one engine's trace is independent of what the
other engine and the host do to it)."""
from dataclasses import replace

from hypothesis import given, settings
from hypothesis import strategies as st

from polyglot.chip import Chip
from polyglot.coder import CoderConfig, Enc
from polyglot.crc import CRC5_USB, CRC16_USB, INERT_CRC
from polyglot.engine import Engine, EngineConfig
from polyglot.isa import IMEM_DEPTH, Instr, Op, WaitSrc, Cond, encode

from test_prop_common import instrs, scaled, straight_instr

pins16 = st.integers(0, 0xFFFF)
prog_len = st.integers(1, 14)


def programs(ops=None, *, no_irq=False, max_size=14):
    ops = sorted(ops or Op)
    if no_irq:
        ops = [o for o in ops if o is not Op.IRQ]
    st_i = instrs(ops)
    if no_irq:
        st_i = st_i.filter(lambda i: not (i.op is Op.WAIT and i.args["src"] == WaitSrc.IRQ))
    return st.lists(st_i.map(encode), min_size=1, max_size=max_size)


@st.composite
def coder_cfgs(draw):
    enc = draw(st.sampled_from(list(Enc)))
    return CoderConfig(
        stuff_len=draw(st.integers(0, 6)), enc=enc,
        manch_inv=draw(st.booleans()) if enc is Enc.MANCH else False,
        diff=draw(st.booleans()), invert=draw(st.booleans()), idle=draw(st.integers(0, 1)))


@st.composite
def engine_cfgs(draw, *, pin_lo=0, pin_hi=16):
    """Random EngineConfig. [pin_lo, pin_hi) bounds every pin base+count (no wrap)."""
    def base_count(max_count):
        base = draw(st.integers(pin_lo, pin_hi - 1))
        return base, draw(st.integers(0, min(max_count, pin_hi - base)))
    sb, sc = base_count(4)
    ob, oc = base_count(8)
    stb, stc = base_count(5)
    if pin_hi < 16:                      # keep diff line (out_base+1) in range too
        ob = min(ob, pin_hi - 2)
        oc = min(oc, pin_hi - ob)
    return EngineConfig(
        div_int=draw(st.integers(1, 3)), div_frac=draw(st.sampled_from([0, 0, 1, 128, 255])),
        side_count=sc, side_base=sb, in_base=draw(st.integers(0, 15)),
        out_base=ob, out_count=oc, set_base=stb, set_count=stc,
        jmp_pin=draw(st.integers(0, 15)),
        coder_tx=draw(coder_cfgs()), coder_rx=draw(coder_cfgs()),
        crc_a=draw(st.sampled_from([INERT_CRC, CRC16_USB, CRC5_USB])),
        crc_b=draw(st.sampled_from([INERT_CRC, CRC16_USB, CRC5_USB])),
        autopush=draw(st.booleans()), autopull=draw(st.booleans()),
        push_thresh=draw(st.integers(1, 32)), pull_thresh=draw(st.integers(1, 32)),
        in_shift_right=draw(st.booleans()), out_shift_right=draw(st.booleans()),
        resync=draw(st.integers(0, 31)), fifo_depth=draw(st.sampled_from([2, 4])))


# ------------------------------------------------------------ timing -------


@given(st.lists(straight_instr(), min_size=1, max_size=20), st.integers(1, 4),
       pins16, st.integers(0, 255))
@settings(max_examples=scaled(150))
def test_straight_line_timing(prog, div, pins, irq):
    """Non-stalling straight-line code: instruction k executes on tick
    1 + sum_{j<k}(1+delay_j). A marker SET at index n therefore executes on tick
    sum(1+delay)+1, which is when pc first passes n (div clks per tick)."""
    n = len(prog)
    marker = encode(Instr(Op.SET, args=dict(dst=2, imm=1)))
    park = encode(Instr(Op.JMP, args=dict(cond=Cond.ALWAYS, target=n + 1)))
    e = Engine(EngineConfig(div_int=div, set_count=4, out_count=4),
               [encode(i) for i in prog] + [marker, park])
    ticks = sum(1 + i.delay for i in prog) + 1
    first = None
    for clk in range(1, (ticks + 3) * div + 1):
        e.step(pins, irq)
        assert e.pc <= n + 1
        if e.pc == n + 1 and first is None:
            first = clk
    assert first == ticks * div


# ------------------------------------------------------- determinism -------


@given(programs(), engine_cfgs(), st.lists(st.tuples(pins16, st.integers(0, 255)), min_size=1, max_size=60))
@settings(max_examples=scaled(80))
def test_engine_deterministic(prog, cfg, stim):
    a, b = Engine(cfg, prog), Engine(cfg, prog)
    for pins, irq in stim:
        a.step(pins, irq)
        b.step(pins, irq)
        assert a.snapshot() == b.snapshot()


# -------------------------------------------------- host activity model -----

host_op = st.one_of(
    st.tuples(st.just("run")), st.tuples(st.just("halt")), st.tuples(st.just("step")),
    st.tuples(st.just("restart")), st.tuples(st.just("pop")),
    st.tuples(st.just("push"), st.integers(0, 2**32 - 1)),
    st.tuples(st.just("imem"), st.integers(0, IMEM_DEPTH - 1), instrs().map(encode)),
    st.tuples(st.just("exec"), instrs().map(encode)),
)
# host script: {clk: [ops]}
host_script = st.dictionaries(st.integers(0, 79), st.lists(host_op, max_size=3), max_size=25)
stimulus = st.lists(st.tuples(st.integers(0, 255), st.integers(0, 255)), min_size=80, max_size=80)


def _apply(chip: Chip, engine: int, op: tuple) -> None:
    kind = op[0]
    if kind in ("run", "halt", "step", "restart"):
        chip.ctrl(**{kind: 1 << engine})
    elif kind == "push":
        chip.push_tx(engine, op[1])
    elif kind == "pop":
        chip.pop_rx(engine)
    elif kind == "imem":
        chip.write_imem(engine, op[1], op[2])
    elif kind == "exec":
        chip.exec(engine, op[1])


def _run_chip(cfg0, prog0, cfg1, prog1, script1, stim, clks=80) -> list[dict]:
    """Engine 0 runs from clk 0; host activity touches engine 1 only."""
    chip = Chip([cfg0, cfg1], [prog0, prog1], n_engines=2)
    trace = []
    for k in range(clks):
        if k == 0:
            chip.ctrl(run=1)
        for op in script1.get(k, []):
            _apply(chip, 1, op)
        chip.step(*stim[k])
        trace.append(chip.engines[0].snapshot())
    return trace


# Engine 1 is confined to P0..P12: P13..P15 are output-only pins whose driven value
# is looped back to every engine, so an engine-1 driver there is visible to engine 0
# by design (see docs/host.md pin map). Engine 1 also uses no IRQ (shared flags).
@given(prog0=programs(), cfg0=engine_cfgs(),
       progs1=st.tuples(programs(no_irq=True), programs(no_irq=True)),
       cfgs1=st.tuples(engine_cfgs(pin_hi=13), engine_cfgs(pin_hi=13)),
       scripts=st.tuples(host_script, host_script), stim=stimulus)
@settings(max_examples=scaled(40))
def test_non_interference(prog0, cfg0, progs1, cfgs1, scripts, stim):
    """Engine 0's trace is identical whatever engine 1's program, config and host
    traffic (ctrl, IMEM writes, TX pushes, RX pops, EXEC) are. Rings/IRQ unused."""
    base = _run_chip(cfg0, prog0, EngineConfig(), [], {}, stim)
    for prog1, cfg1, script1 in zip(progs1, cfgs1, scripts):
        assert _run_chip(cfg0, prog0, cfg1, prog1, script1, stim) == base


@given(prog0=programs(), cfg0=engine_cfgs(), prog1=programs(no_irq=True),
       cfg1=engine_cfgs(pin_hi=13), stim=stimulus)
@settings(max_examples=scaled(30))
def test_engine0_same_in_two_chip_sizes(prog0, cfg0, prog1, cfg1, stim):
    """A 2-engine chip with a running neighbour matches a 1-engine chip, as seen
    from engine 0 (ring-free)."""
    solo = Chip([cfg0], [prog0], n_engines=1)
    duo = Chip([cfg0, cfg1], [prog0, prog1], n_engines=2)
    solo.ctrl(run=1)
    duo.ctrl(run=3)
    for ui, uio in stim:
        solo.step(ui, uio)
        duo.step(ui, uio)
        assert solo.engines[0].snapshot() == duo.engines[0].snapshot()


# ------------------------------------------------- chip determinism --------


@given(prog0=programs(), cfg0=engine_cfgs(), prog1=programs(), cfg1=engine_cfgs(),
       script=host_script, stim=stimulus)
@settings(max_examples=scaled(30))
def test_chip_deterministic(prog0, cfg0, prog1, cfg1, script, stim):
    def run():
        chip = Chip([cfg0, cfg1], [prog0, prog1], n_engines=2)
        snaps = []
        for k in range(80):
            if k == 0:
                chip.ctrl(run=1)
            for op in script.get(k, []):
                _apply(chip, 1, op)
            out = chip.step(*stim[k])
            snaps.append((out, chip.snapshot()))
        return snaps
    assert run() == run()


# --------------------------------------------------- FIFO invariants -------


def _check_bounds(chip: Chip) -> None:
    for k, e in enumerate(chip.engines):
        d = e.cfg.fifo_depth
        assert 0 <= len(e.rx_fifo) <= d, f"engine {k} rx_fifo"
        assert 0 <= len(e.tx_fifo) <= d, f"engine {k} tx_fifo"
        assert 0 <= e.ltx_cnt <= 32 and 0 <= e.lrx_cnt <= 32
        assert 0 <= e.isr_cnt <= 32 and 0 <= e.osr_cnt <= 32
        for ring in (chip.dmem.tx[k], chip.dmem.rx[k]):
            assert 0 <= ring.count <= ring.size
            if ring.size:
                assert 0 <= ring.head < ring.size and 0 <= ring.tail < ring.size
    assert len(chip.dmem.hostq) <= 4 and len(chip.dmem.rq) <= 4


ring_cfg = st.one_of(st.none(), st.tuples(st.integers(0, 400), st.integers(1, 8)))
fifo_op = st.one_of(
    st.tuples(st.just("push"), st.integers(0, 1), st.integers(0, 2**32 - 1)),
    st.tuples(st.just("pop"), st.integers(0, 1)),
    st.tuples(st.just("wait"), st.integers(1, 12)),
    st.tuples(st.just("read")),
)


@given(prog=programs(ops=[Op.PUSHPULL, Op.IN, Op.OUT, Op.MOV, Op.SET, Op.JMP, Op.CRC, Op.CFG,
                          Op.ADD, Op.SUB], max_size=10),
       cfg=engine_cfgs(), rings=st.tuples(ring_cfg, ring_cfg, ring_cfg, ring_cfg),
       chain=st.booleans(), ops=st.lists(fifo_op, max_size=60),
       stim=st.lists(st.tuples(st.integers(0, 255), st.integers(0, 255)), min_size=1, max_size=8))
@settings(max_examples=scaled(60))
def test_fifo_and_ring_bounds(prog, cfg, rings, chain, ops, stim):
    """FIFO / ring / queue occupancy stays in range under any host op sequence."""
    chip = Chip([cfg, replace(cfg)], [prog, prog], n_engines=2)
    for (kind, k), r in zip([("tx", 0), ("rx", 0), ("tx", 1), ("rx", 1)], rings):
        if r:
            chip.set_ring(k, kind, *r)
    if chain:
        chip.set_rx_dest(0, 1)
    chip.step()
    chip.ctrl(run=3)
    n = 0
    for op in ops:
        if op[0] == "push":
            chip.push_tx(op[1], op[2])
            steps = 1
        elif op[0] == "pop":
            chip.pop_rx(op[1])
            steps = 1
        elif op[0] == "read":
            chip.host_read_result()
            steps = 0
        else:
            steps = op[1]
        for _ in range(steps):
            chip.step(*stim[n % len(stim)])
            n += 1
            _check_bounds(chip)
