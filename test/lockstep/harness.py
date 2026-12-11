"""Lockstep co-simulation harness: a persistent Verilator process against the Python ``Chip`` model.

``run_lockstep(...)`` drives the RTL (``build/vproc``, built once by ``make -C test/lockstep``) and
``polyglot.chip.Chip`` with identical pins, host ops and register writes every clk and compares the
implemented debug keys after every clk. The first mismatch raises ``LockstepMismatch`` with a table
(cycle, key, RTL, model) and the last 8 clks.

Cycle-alignment contract (both sides, so a one-clk skew is itself a mismatch):
  * Reset: ``R <seed>`` re-randomizes every flop and SRAM word from the seed (so each run starts from a
    random but reproducible state), holds rst_n low for 4 clks, then releases it and returns with
    ``clear == 0``. The next clk is model cycle 0 (a fresh ``Chip``), and the RTL ``cycle`` counter
    (sim-only) reads 0 here. Every flop must be defined by reset alone.
  * IMEM: back-door ``W`` at zero time into the sim RAM, all 256 words per engine (the model pads with
    zero words; an unwritten RAM word would be random). Zero = ``JMP ALWAYS 0``.
  * Config: through the real register addresses of the engine block, one write per clk on both sides
    (model: ``Chip.host_reg_write``, RTL: the ``C`` debug write port into the engine's cfg bus), during
    setup and as mid-run events. A write to a running engine is refused on both sides and sets ``wr_err``.
    Only the registers in ``RTL_REGS`` exist in RTL so far; a config that needs any other register raises
    ``NotImplementedError`` (never skipped silently).
  * Host ctrl (run/halt/step/restart): ``Chip.ctrl`` before the step / the ``X`` one-shot on the same clk;
    both apply it at the end of that clk, so the engines see it one clk later. A config write in the same
    clk is applied before it (model order), i.e. it sees the engine state of the previous clk.
  * Compare: after every clk, setup clks included. Keys without RTL (``unimplemented_keys.txt``) are
    skipped and counted in ``Result.skipped``. The model value is range-checked against the RTL width
    before masking; a ``None`` model value for an implemented key is an error, not a wildcard.
  * Coverage: ``SEEN`` records the distinct RTL values per key over all runs; ``coverage_gaps()`` (enforced
    by conftest) lists keys that never changed value and are not in ``constant_until.txt``.
  * vproc must never write to stderr: any output fails the run.
"""

from __future__ import annotations

import atexit
import fnmatch
import json
import random
import subprocess
import tempfile
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path

from polyglot import gen_hw, regmap
from polyglot.chip import Chip
from polyglot.engine import EngineConfig
from polyglot.isa import IMEM_DEPTH

HERE = Path(__file__).resolve().parent
VPROC = HERE / "build" / "vproc"
CHUNK = 64  # clks per pipe round trip (keeps both pipe directions far below the 64 KiB buffer)
# engine registers (offset) that exist in RTL so far; each RTL task adds its own
RTL_REGS = {regmap.E_REGS[n] for n in ("DIV", "WRAP", "PIN_IN", "PIN_OUT", "PIN_SET", "PIN_SIDE", "SHIFT")}
IDLE_UI = 0b010_00000  # SCK=0, CS_n=1, MOSI=0: the SPI target stays idle (no SPI RTL yet)

SEEN: dict[str, set] = defaultdict(set)  # key -> distinct RTL values seen (capped)
RUNS = 0


class LockstepMismatch(AssertionError):
    pass


@dataclass
class Stimulus:
    """What happens during the ``cycles`` compared clks (clk 0 is the first clk after the setup clks)."""
    run: int = 0b11                                   # run mask applied on clk 0
    events: tuple = ()                                # (clk, run, halt, step, restart) masks
    cfg_events: tuple = ()                            # (clk, engine, register name, value): one write per clk
    pin_seed: int = 0                                 # seeds the random ui_in[4:0] / uio_in per clk
    pins: bool = True                                 # False: all pins stay 0
    rand_seed: int = 1                                # vproc `R <seed>`: initial flop / memory state


@dataclass
class Result:
    clks: int
    compared: int      # implemented keys compared per clk
    skipped: int       # snapshot keys without RTL, skipped (see unimplemented_keys.txt)


class Vproc:
    """The Verilator process (see vproc.cpp for the line protocol)."""

    def __init__(self, seed: int = 1):
        if not VPROC.exists():
            raise RuntimeError(f"{VPROC} missing: run `make -C test/lockstep`")
        self.seed = seed
        self.err = tempfile.TemporaryFile("w+")
        self.p = subprocess.Popen([str(VPROC), str(seed)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=self.err, text=True, bufsize=1 << 16)

    def send(self, text: str) -> None:
        self.p.stdin.write(text)
        self.p.stdin.flush()

    def read_dump(self) -> dict[str, int]:
        line = self.p.stdout.readline()
        if not line:
            raise RuntimeError(f"vproc (seed {self.seed}) died, rc={self.p.poll()}; stderr: {self.stderr()!r}")
        return json.loads(line)

    def dump(self) -> dict[str, int]:
        self.send("D\n")
        return self.read_dump()

    def stderr(self) -> str:
        self.err.flush()
        self.err.seek(0)
        return self.err.read()

    def check_stderr(self) -> None:
        text = self.stderr()
        if text:
            raise AssertionError(f"vproc wrote to stderr (any output is a failure):\n{text}")

    def close(self) -> None:
        if self.p.poll() is None:
            try:
                self.send("Q\n")
                self.p.wait(timeout=5)
            except Exception:
                self.p.kill()
        self.err.close()


_shared: Vproc | None = None


def shared_proc() -> Vproc:
    global _shared
    if _shared is None or _shared.p.poll() is not None:
        _shared = Vproc(1)
        atexit.register(_shared.close)
    return _shared


@dataclass
class _Clk:
    """One clk of stimulus, applied identically to both sides."""
    ui: int = IDLE_UI
    uio: int = 0
    ctrl: tuple = (0, 0, 0, 0)          # run, halt, step, restart masks
    cfg: tuple | None = None            # (engine, offset, value)
    phase: str = "run"


def _check_config(e: int, cfg: EngineConfig) -> list[tuple[int, int]]:
    """EngineConfig -> [(offset, value)] for the registers RTL implements. Raises if the config needs more."""
    want = dict(regmap.config_words(cfg))
    base = dict(regmap.config_words(EngineConfig()))
    unsupported = sorted(f"{o:#x}" for o in want if o not in RTL_REGS and want[o] != base[o])
    if unsupported:
        raise NotImplementedError(f"engine {e}: config needs registers {unsupported} that RTL does not implement yet "
                                  f"(RTL_REGS = {sorted(map(hex, RTL_REGS))})")
    return sorted((o, want[o]) for o in RTL_REGS)


def _ctrl_events(stim: Stimulus, cycles: int) -> dict[int, tuple]:
    ev: dict[int, list[int]] = {}
    for clk, run, halt, step, restart in stim.events:
        if 0 <= clk < cycles:
            cur = ev.setdefault(clk, [0, 0, 0, 0])
            for k, m in enumerate((run, halt, step, restart)):
                cur[k] |= m & 3
    out = {k: tuple(v) for k, v in ev.items()}
    out[0] = tuple(a | b for a, b in zip(out.get(0, (0, 0, 0, 0)), (stim.run, 0, 0, 0)))
    return out


def _cfg_events(stim: Stimulus, cycles: int) -> dict[int, tuple]:
    out: dict[int, tuple] = {}
    for clk, eng, reg, val in stim.cfg_events:
        off = regmap.E_REGS[reg]
        if off not in RTL_REGS:
            raise NotImplementedError(f"cfg event on {reg}: RTL does not implement register {off:#x}")
        if 0 <= clk < cycles and clk not in out:  # one write per clk; the first event wins
            out[clk] = (eng, off, val)
    return out


def _fmt(v) -> str:
    return "-" if v is None else f"{v} ({v:#x})"


def run_lockstep(programs: list[list[int]], configs: list[EngineConfig], stimulus: Stimulus, cycles: int,
                 n_engines: int = gen_hw.DBG_N, seed: int | None = None, proc: Vproc | None = None) -> Result:
    """Run RTL and model in lockstep; raise LockstepMismatch on the first differing key.

    ``programs[e]`` is a list of up to 256 instruction words (zero padded), ``configs[e]`` an EngineConfig.
    The run starts with ``R <seed>`` (default ``stimulus.rand_seed``) on ``proc`` or the shared process, so
    the initial flop/memory state is random but reproducible from the seed."""
    if n_engines != gen_hw.DBG_N:
        raise NotImplementedError(f"the debug bundle is generated for N={gen_hw.DBG_N}")
    proc = proc or shared_proc()
    seed = stimulus.rand_seed if seed is None else seed
    try:
        res = _run(proc, programs, configs, stimulus, cycles, n_engines, seed)
    except BaseException:
        if proc is _shared:
            proc.close()  # unread output may be pending: never reuse a process after a failure
        raise
    proc.check_stderr()
    return res


def _run(proc: Vproc, programs, configs, stim: Stimulus, cycles: int, n: int, seed: int) -> Result:
    global RUNS
    programs = [list(p) for p in programs] + [[] for _ in range(n - len(programs))]
    configs = list(configs) + [EngineConfig() for _ in range(n - len(configs))]
    if any(len(p) > IMEM_DEPTH for p in programs):
        raise ValueError("program longer than IMEM")
    writes = [(e, o, v) for e in range(n) for o, v in _check_config(e, configs[e])]

    model = Chip(n_engines=n, imems=programs)
    impl = gen_hw.dbg_implemented(n)
    skipped = len(gen_hw.unimplemented_keys(n))
    limits = {k: 1 << w for k, w in impl.items()}

    # ---- RTL side setup: re-randomize + reset, then the zero-time IMEM preload
    proc.send(f"R {seed}\nM 1\n")
    cyc0 = proc.dump()["cycle"]
    if cyc0 != 0:
        raise LockstepMismatch(f"RTL cycle counter is {cyc0} after reset, expected 0")
    for e in range(n):
        words = programs[e] + [0] * (IMEM_DEPTH - len(programs[e]))
        proc.send("".join(f"W {e} {a} {w}\n" for a, w in enumerate(words)))

    # ---- the clk schedule: one config write per clk, then the compared clks
    sched = [_Clk(cfg=w, phase="setup") for w in writes]
    ev, cev = _ctrl_events(stim, cycles), _cfg_events(stim, cycles)
    rng = random.Random(stim.pin_seed)
    for k in range(cycles):
        bits = rng.getrandbits(13)
        ui = IDLE_UI | (bits & 31) if stim.pins else IDLE_UI
        sched.append(_Clk(ui=ui, uio=(bits >> 5) & 255 if stim.pins else 0, ctrl=ev.get(k, (0, 0, 0, 0)),
                          cfg=cev.get(k)))

    hist: deque = deque(maxlen=8)
    RUNS += 1
    for lo in range(0, len(sched), CHUNK):
        part = sched[lo:lo + CHUNK]
        cmds = []
        for c in part:
            cmds.append(f"P {c.ui} {c.uio}\n")
            if any(c.ctrl):
                cmds.append("X %d %d %d %d\n" % c.ctrl)
            if c.cfg:
                cmds.append("C %d %d %d\n" % c.cfg)
            cmds.append("S 1\n")
        proc.send("".join(cmds))
        dumps = [proc.read_dump() for _ in part]  # always drain the whole chunk: the pipe stays in sync
        for c, rtl in zip(part, dumps):
            if any(c.ctrl):
                model.ctrl(*c.ctrl)
            if c.cfg:
                model.host_reg_write((c.cfg[0] + 1) << 8 | c.cfg[1], c.cfg[2])
            uo, uio, oe = model.step(c.ui, c.uio)
            flat = gen_hw.flatten_snapshot(model.snapshot())
            flat.update(out_uo=uo, out_uio=uio, out_uio_oe=oe)
            diffs = _diff(rtl, flat, impl, limits)
            for k, v in rtl.items():
                if len(SEEN[k]) < 3:
                    SEEN[k].add(v)
            hist.append((model.cycle, c.phase, {k: (rtl.get(k), flat.get(k)) for k in impl}))
            if diffs:
                raise LockstepMismatch(_report(diffs, hist, model.cycle, c.phase))
    return Result(clks=len(sched), compared=len(impl), skipped=skipped)


def _diff(rtl: dict, model: dict, impl: dict, limits: dict) -> list[str]:
    extra = sorted(set(rtl) - set(impl))
    missing = sorted(set(impl) - set(rtl))
    if extra or missing:
        raise RuntimeError(f"vproc dump keys differ from gen_hw.dbg_implemented (regenerate and rebuild): "
                           f"extra {extra}, missing {missing}")
    bad = []
    for k in impl:
        if k not in model:
            raise RuntimeError(f"implemented key {k} is not a model snapshot key")
        m = model[k]
        if m is None:
            raise RuntimeError(f"implemented key {k}: model value is None (define its RTL encoding first)")
        if not 0 <= m < limits[k]:
            raise RuntimeError(f"implemented key {k}: model value {m} does not fit the {limits[k].bit_length() - 1}"
                               f"-bit debug signal (widen it in gen_hw.DBG_*)")
        if rtl[k] != m:
            bad.append(k)
    return bad


def _report(diffs: list[str], hist: deque, cycle: int, phase: str) -> str:
    lines = [f"lockstep mismatch after model cycle {cycle} (phase {phase}); keys: {', '.join(diffs)}", "",
             f"{'cycle':>6}  {'key':<16} {'rtl':>22} {'model':>22}"]
    for cyc, ph, vals in hist:
        for k in diffs:
            r, m = vals[k]
            lines.append(f"{cyc:>6}  {k:<16} {_fmt(r):>22} {_fmt(m):>22}{'  <-- differs' if r != m else ''}")
    lines.append(f"(table: the differing keys over the last {len(hist)} clks; first differing key {diffs[0]})")
    return "\n".join(lines)


# ---- coverage of the implemented keys ---------------------------------------------------------------------
def constant_until() -> dict[str, str]:
    """glob -> R-task from constant_until.txt (keys that legitimately never change until that task)."""
    out = {}
    for line in (HERE / "constant_until.txt").read_text().splitlines():
        line = line.split("#")[0].strip()
        if line:
            pat, task = line.split()
            out[pat] = task
    return out


def coverage_gaps() -> list[str]:
    """Implemented keys whose RTL value never changed over all runs, minus the explicit allowlist."""
    allow = constant_until()
    impl = gen_hw.dbg_implemented()
    gaps = [k for k in impl if len(SEEN.get(k, ())) < 2 and not any(fnmatch.fnmatchcase(k, p) for p in allow)]
    stale = [f"constant_until.txt entry '{p}' ({t}) is stale: its keys changed value" for p, t in allow.items()
             if all(len(SEEN.get(k, ())) >= 2 for k in impl if fnmatch.fnmatchcase(k, p))
             and any(fnmatch.fnmatchcase(k, p) for k in impl)]
    return sorted(gaps) + stale
