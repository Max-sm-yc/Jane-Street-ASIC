"""P7b: UART feed, TDM determinism, throughput."""
import pytest

from dmem_helpers import (NS, I, jmp, out, pull, run, set_, setup, uart_tx_prog)  # noqa: F401
from polyglot.chip import Chip
from polyglot.engine import EngineConfig
from polyglot.isa import Cond, InSrc, Instr, Op, OutDst, SetDst, encode  # noqa: F401


# -- UART TX fed from a ring --------------------------------------------------
@NS
def test_ring_feeds_uart_tx_600_words_no_underrun(n):
    f_clk, baud = 60_000_000, 1_000_000
    bit = f_clk // baud                       # 60 clks
    cfg = EngineConfig(div_int=bit // 2, set_base=14, set_count=1, out_base=14, out_count=1)
    cfgs = [cfg] + [EngineConfig() for _ in range(n - 1)]
    c = Chip(cfgs, [uart_tx_prog()] + [[]] * (n - 1), n_engines=n, f_clk=f_clk)
    c.set_ring(0, "tx", 0, 256)
    c.step()
    data = [(i * 13 + 5) & 0xFF for i in range(600)]
    c.ctrl(run=1)
    sent = 0
    prev, starts, samples = 0, [], []  # pin undriven (0) until the engine enables OE
    pull_pc = 2
    gaps = 0                                   # clks engine waited on an empty FIFO mid-stream
    while len(starts) < 600:
        # (attribute access, not snapshot(): 400k clks)
        hq = c.dmem.hostq
        if sent < 600 and c.dmem.tx[0].count + len(hq) < 256 and len(hq) < 4:
            c.push_tx(0, data[sent])
            sent += 1
        uo, _, _ = c.step()
        line = uo >> 4 & 1
        cyc = c.cycle
        if prev == 1 and line == 0 and (not starts or cyc - starts[-1] > 10 * bit):
            starts.append(cyc)
            samples.append([])
        if starts:
            samples[-1].append(line)
        prev = line
        e = c.engines[0]
        if len(starts) > 1 and e.pc == pull_pc and e.stalled and not e.tx_fifo:
            gaps += 1
    for _ in range(bit * 12):
        uo, _, _ = c.step()
        samples[-1].append(uo >> 4 & 1)
    decoded = []
    for fr in samples:
        # clks since the falling edge: bit k centred at k*bit + bit/2 (edge seen 1 clk late)
        decoded.append(sum(fr[bit * (k + 1) + bit // 2 - 1] << k for k in range(8)))
    assert decoded == data
    assert gaps == 0
    # constant frame period: engine is rate-limited by itself, never by DMEM
    deltas = {b - a for a, b in zip(starts, starts[1:])}
    assert deltas == {23 * (bit // 2)}


# -- TDM determinism ---------------------------------------------------------
@NS
def test_tdm_slot_timing_independent_of_other_engines(n):
    toggler = [set_(SetDst.PINDIRS, 1), set_(SetDst.PINS, 1), set_(SetDst.PINS, 0),
               jmp(Cond.ALWAYS, 1)]

    def trace(busy):
        cfgs = [EngineConfig(div_int=3, set_base=14, set_count=1, out_base=14, out_count=1)]
        cfgs += [EngineConfig(set_base=1 + k, set_count=1, in_base=0, autopush=True)
                 for k in range(n - 1)]
        progs = [uart_tx_prog()] + [toggler] * (n - 1)
        c = Chip(cfgs, progs, n_engines=n)
        c.set_ring(0, "tx", 0, 32)
        c.step()
        for w in range(20):
            c.push_tx(0, w + 1)
            run(c, n + 1)
        run(c, 3 * (n + 1))                      # host queue drained
        if busy:
            for e in range(1, n):
                c.set_ring(e, "tx", 64 * e, 32)
                c.set_ring(e, "rx", 64 * e + 32, 16)
                c.set_rx_dest(e, 0xF)
            c.step()
            for w in range(8):
                for e in range(1, n):
                    c.push_tx(e, 0xF00 + w)
                    c.engines[e].rx_fifo.append(w)
                run(c, 2)
        while c.snapshot()["cycle"] % (n + 1):
            c.step()
        c.ctrl(run=(1 << n) - 1 if busy else 1)
        out_ = []
        for _ in range(900):
            c.step()
            s = c.snapshot()
            out_.append((s["engines"][0], s["rings"][0], s["dmem_rd_pend"]
                         if s["dmem_rd_pend"] and s["dmem_rd_pend"][0] == 0 else None))
        return out_, c.dmem_dump()

    (idle, d_idle), (busy, d_busy) = trace(False), trace(True)
    assert not any(d_idle[64:]) and any(w >> 8 == 0xF for w in d_busy[64:128])  # others did use DMEM
    assert idle == busy  # engine 0 snapshot, its rings and read-pending are identical


@NS
def test_high_rate_rx_ring_throughput_one_word_per_n_plus_1(n):
    """Engine produces a word every 2 ticks at div=1 (faster than the slot rate):
    ring fills at exactly 1 word per N+1 clks, rx_fifo backpressures the engine."""
    prog = []
    for _ in range(100):
        prog += [I(Op.ADD, dst=0, use_reg=0, imm=1), I(Op.IN, src=InSrc.X, count=0)]
    prog.append(jmp(Cond.ALWAYS, 0))
    cfgs = [EngineConfig(autopush=True, push_thresh=32, fifo_depth=4)] + [EngineConfig() for _ in range(n - 1)]
    c = Chip(cfgs, [prog] + [[]] * (n - 1), n_engines=n)
    c.set_ring(0, "rx", 0, 100)
    c.step()
    c.ctrl(run=1)
    writes = []
    stalled_with_full_fifo = 0
    for _ in range(600):
        c.step()
        w = c.dmem.wr
        if w:
            writes.append((c.cycle - 1, w))
        e = c.engines[0]
        if e.stalled and len(e.rx_fifo) == 4:
            stalled_with_full_fifo += 1
    assert [w[1] for _, w in writes] == list(range(1, 101))       # no loss, no reorder
    assert all(cyc % (n + 1) == 0 for cyc, _ in writes)           # engine 0's slot only
    deltas = {b[0] - a[0] for a, b in zip(writes[3:], writes[4:])}
    assert deltas == {n + 1}                                      # 1 word per N+1 clks
    assert stalled_with_full_fifo > 100                           # engine was throttled
    assert c.snapshot()["rings"][0][1] == (0, 100, 0, 0, 100)
