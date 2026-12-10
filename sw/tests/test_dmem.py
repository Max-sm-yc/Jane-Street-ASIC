"""P7b: shared DMEM, TDM slots, TX/RX rings, chaining."""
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


# -- configuration ----------------------------------------------------------
@NS
def test_ring_config_applied_end_of_clk_and_reset_pointers(n):
    c = setup(n)
    c.set_ring(0, "tx", 10, 8)
    assert c.snapshot()["rings"][0][0] == (0, 0, 0, 0, 0)  # queued, not applied
    c.step()
    s = c.snapshot()
    assert s["rings"][0][0] == (10, 8, 0, 0, 0) and s["rings"][0][1] == (0, 0, 0, 0, 0)
    c.set_rx_dest(0, 1)
    c.step()
    assert c.snapshot()["rx_dest"][0] == 1 and c.snapshot()["rx_dest"][1] == 0xF


def test_config_validation():
    c = setup(2, dmem_words=64)
    with pytest.raises(ValueError):
        c.set_ring(0, "tx", 60, 8)       # does not fit
    with pytest.raises(ValueError):
        c.set_ring(2, "tx", 0, 8)        # no such engine
    with pytest.raises(ValueError):
        c.set_ring(0, "bogus", 0, 8)
    for bad in (0, 2, 5):                # self, out of range
        with pytest.raises(ValueError):
            c.set_rx_dest(0, bad)
    c.set_rx_dest(0, 1)
    c.set_rx_dest(0, 0xF)
    assert c.snapshot()["slot"] == 0


# -- TDM / host slot -----------------------------------------------------------
@NS
def test_host_ring_push_one_word_per_host_slot(n):
    c = setup(n)
    c.set_ring(0, "tx", 100, 16)
    c.step()
    for w in (11, 22, 33):
        c.push_tx(0, w)
    writes = []
    for _ in range(4 * (n + 1)):
        cyc = c.snapshot()["cycle"]
        c.step()
        wr = c.snapshot()["dmem_wr"]
        if wr:
            writes.append((cyc, wr))
    # DMEM writes by the host only when slot == n; one word per host slot
    assert [w for _, w in writes] == [(100, 11), (101, 22), (102, 33)]
    assert all(cyc % (n + 1) == n for cyc, _ in writes)
    assert c.dmem_dump()[100:103] == [11, 22, 33]
    assert c.snapshot()["rings"][0][0] == (100, 16, 3, 3, 0)  # drained to tx_fifo


def test_slot_counter_in_snapshot():
    c = setup(3)
    seen = []
    for _ in range(9):
        seen.append(c.snapshot()["slot"])
        c.step()
    assert seen == [0, 1, 2, 3, 0, 1, 2, 3, 0]


@NS
def test_host_ring_push_overflow_and_pop_underflow(n):
    c = setup(n)
    c = setup(n, depth=2)  # tx_fifo takes 2 words, the ring 2 more
    c.set_ring(0, "tx", 0, 2)
    c.set_ring(0, "rx", 8, 2)
    c.step()
    for w in (1, 2, 3):
        c.push_tx(0, w)
    run(c, 3 * (n + 1))
    for w in (4, 5):
        c.push_tx(0, w)
    run(c, 3 * (n + 1))
    s = c.snapshot()
    assert s["host_ovf"][0] and s["rings"][0][0] == (0, 2, 0, 0, 2)
    assert s["engines"][0]["tx_fifo"] == (1, 2)
    assert c.dmem_dump()[:2] == [3, 4]            # fifth word dropped
    assert not s["host_unf"][0]
    assert c.pop_rx(0) == 0                       # empty RX ring
    run(c, 2 * (n + 1))
    assert c.snapshot()["host_unf"][0]


def test_hostq_depth_visible_and_bounded():
    c = setup(2)
    c.set_ring(0, "tx", 0, 64)
    c.step()
    for w in range(6):
        c.push_tx(0, w)
    c.step()                       # 6 requests applied: 4 queue, 2 dropped
    s = c.snapshot()
    assert len(s["hostq"]) == 4 and s["host_ovf"][0]
    assert s["hostq"][0] == ("push", 0, 0)


# -- TX path -----------------------------------------------------------------
@NS
def test_tx_read_latency_and_room_counts_inflight(n):
    c = setup(n, depth=2)
    c.set_ring(0, "tx", 0, 8)
    c.step()
    for w in (5, 6, 7, 8):
        c.push_tx(0, w)
    reads = []
    for _ in range(12 * (n + 1)):
        before = c.snapshot()["cycle"]
        c.step()
        s = c.snapshot()
        e0 = s["engines"][0]
        assert len(e0["tx_fifo"]) + (1 if s["dmem_rd_pend"] else 0) <= 2
        if s["dmem_rd_pend"]:
            reads.append((before, s["dmem_rd_pend"]))
            assert before % (n + 1) == 0      # issued in engine 0's slot
    # FIFO of 2 is full, nothing consumes it: exactly 2 words read
    assert [w for _, (_, w) in reads] == [5, 6]
    assert c.snapshot()["engines"][0]["tx_fifo"] == (5, 6)
    assert c.snapshot()["rings"][0][0][2:] == (2, 4, 2)  # head, tail, count


@NS
def test_tx_read_lands_one_clk_after_issue(n):
    c = setup(n)
    c.set_ring(0, "tx", 0, 4)
    c.step()
    c.push_tx(0, 0xAB)
    for _ in range(3 * (n + 1)):
        c.step()
        s = c.snapshot()
        if s["dmem_rd_pend"]:
            assert s["engines"][0]["tx_fifo"] == ()
            c.step()
            assert c.snapshot()["engines"][0]["tx_fifo"] == (0xAB,)
            assert c.snapshot()["dmem_rd_pend"] is None
            return
    raise AssertionError("no read issued")


def test_ring_pointer_wrap():
    c = setup(2)
    c.set_ring(0, "tx", 20, 5)
    c.step()
    got = []
    for w in range(1, 18):
        c.push_tx(0, w)
        for _ in range(12):
            c.step()
            f = c.engines[0].tx_fifo
            while f:
                got.append(f.popleft())
    assert got == list(range(1, 18))
    r = c.snapshot()["rings"][0][0]
    assert r == (20, 5, 17 % 5, 17 % 5, 0)
    assert c.dmem_dump()[20:25] == [16, 17, 13, 14, 15]


def test_restart_drops_inflight_read():
    c = setup(2)
    c.set_ring(0, "tx", 0, 4)
    c.step()
    c.push_tx(0, 9)
    while not c.snapshot()["dmem_rd_pend"]:
        c.step()
    c.ctrl(restart=1)
    c.step()
    assert c.snapshot()["dmem_rd_pend"] is None
    run(c, 4)
    assert c.snapshot()["engines"][0]["tx_fifo"] == ()


# -- RX path / priority -----------------------------------------------------
def test_rx_tx_alternate_priority_rx_first():
    c = setup(2, depth=4)
    c.set_ring(0, "tx", 0, 8)
    c.set_ring(0, "rx", 8, 8)
    c.step()
    r = c.dmem.tx[0]                              # white box: preload 3 ring words
    c.dmem.mem[0:3] = [100, 101, 102]
    r.tail, r.count = 3, 3
    c.engines[0].rx_fifo.extend([200, 201, 202])  # test setup: RX data arrives
    # slot 0 service: RX ring write, TX read, RX, TX... (conflict-driven toggle)
    kinds = []
    for _ in range(24):
        slot = c.snapshot()["slot"]
        pre_rx = c.snapshot()["rings"][0][1][4]
        pre_tx = c.snapshot()["rings"][0][0][4]
        c.step()
        if slot == 0:
            post = c.snapshot()["rings"]
            kinds.append("rx" if post[0][1][4] > pre_rx else
                         "tx" if post[0][0][4] < pre_tx else "-")
    assert kinds[:6] == ["rx", "tx", "rx", "tx", "rx", "tx"]
    assert c.dmem_dump()[8:11] == [200, 201, 202]


@NS
def test_host_pop_from_rx_ring(n):
    c = setup(n)
    c.set_ring(0, "rx", 30, 4)
    c.step()
    c.engines[0].rx_fifo.extend([7, 8, 9])
    run(c, 6 * (n + 1))
    assert c.snapshot()["rings"][0][1] == (30, 4, 0, 3, 3)
    assert c.pop_rx(0) == 7
    assert c.pop_rx(0) == 8
    run(c, 3 * (n + 1))
    assert c.snapshot()["rings"][0][1] == (30, 4, 2, 3, 1)
    assert c.pop_rx(0) == 9
    assert not any(c.snapshot()["host_unf"])


def test_rx_ring_full_keeps_data_in_fifo():
    c = setup(2)
    c.set_ring(0, "rx", 0, 2)
    c.step()
    c.engines[0].rx_fifo.extend([1, 2, 3])
    run(c, 12)
    s = c.snapshot()
    assert s["rings"][0][1] == (0, 2, 0, 0, 2) and s["engines"][0]["rx_fifo"] == (3,)


def test_rx_without_ring_stays_in_fifo():
    c = setup(2)
    c.engines[0].rx_fifo.extend([4, 5])
    run(c, 9)
    assert c.snapshot()["engines"][0]["rx_fifo"] == (4, 5)
    assert c.snapshot()["dmem_wr"] is None


# -- chaining ------------------------------------------------------------------
@pytest.mark.parametrize("ring", [False, True])
@NS
def test_chain_moves_words_in_source_slot(n, ring):
    c = setup(n)
    c.set_rx_dest(0, 1)
    if ring:
        c.set_ring(1, "tx", 40, 8)
    c.step()
    c.engines[0].rx_fifo.extend([1, 2, 3])
    moved = []
    for _ in range(60 * (n + 1)):
        cyc = c.snapshot()["cycle"]
        before = len(c.engines[0].rx_fifo)
        c.step()
        if len(c.engines[0].rx_fifo) < before:
            moved.append(cyc % (n + 1))
        # consumer 1 drains its tx_fifo slowly
        if c.engines[1].tx_fifo and cyc % 7 == 0:
            moved.append(("got", c.engines[1].tx_fifo.popleft()))
    assert [m for m in moved if not isinstance(m, tuple)] == [0, 0, 0]  # source's slot
    assert [m[1] for m in moved if isinstance(m, tuple)] == [1, 2, 3]
    if ring:
        assert c.dmem_dump()[40:43] == [1, 2, 3]


def test_chain_fifo_target_full_applies_backpressure():
    c = setup(2, depth=2)
    c.set_rx_dest(0, 1)
    c.step()
    c.engines[0].rx_fifo.extend([1, 2, 3, 4])
    run(c, 30)
    s = c.snapshot()
    assert s["engines"][1]["tx_fifo"] == (1, 2) and s["engines"][0]["rx_fifo"] == (3, 4)


def test_chain_ring_full_applies_backpressure():
    c = setup(2)
    c.set_rx_dest(0, 1)
    c.set_ring(1, "tx", 0, 2)
    c.step()
    c.engines[0].rx_fifo.extend([1, 2, 3])
    run(c, 30)
    # words of the ring drain to engine 1's tx_fifo (depth 4) so all 3 pass eventually
    assert list(c.engines[1].tx_fifo) == [1, 2, 3]


def _bytes(k):
    return [(7 * i + 1) % 256 for i in range(k)]


@pytest.mark.parametrize("ring", [False, True])
@NS
def test_engine_chain_loopback_integrity(n, ring):
    """Engine 0 captures a byte bus, engine 1 re-emits it; no host in the loop."""
    nwords = 40
    data = _bytes(4 * nwords)
    cap = [I(Op.IN, src=InSrc.PINS, count=8), jmp(Cond.ALWAYS, 0)]
    emit = [set_(SetDst.PINDIRS, 0xFF), pull()] + \
           [out(OutDst.PINS, 8, delay=3) for _ in range(4)] + [jmp(Cond.ALWAYS, 1)]
    cfgs = [EngineConfig(div_int=8, in_base=0, autopush=True, push_thresh=32),
            EngineConfig(div_int=1, set_base=0, set_count=8, out_base=0, out_count=8)]
    cfgs += [EngineConfig() for _ in range(n - 2)]
    c = Chip(cfgs, [cap, emit] + [[]] * (n - 2), n_engines=n)
    c.set_rx_dest(0, 1)
    if ring:
        c.set_ring(1, "tx", 100, 16)
    c.step()
    c.ctrl(run=0b11)
    seen = []
    last = None
    for i in range(len(data) * 16 + 400):
        b = data[i // 16] if i // 16 < len(data) else 0
        _, uo, _ = c.step(0, b)
        if uo != last and c.snapshot()["engines"][1]["pc"] != 0:
            seen.append(uo)
        last = uo
    # after the stream the bus idles at 0, which engine 0 captures too
    assert seen[:len(data)] == data and set(seen[len(data):]) <= {0}
    assert not c.snapshot()["engines"][0]["flags"]["overflow"]


# -- capture ----------------------------------------------------------------
@NS
def test_rx_ring_captures_1518_byte_frame(n):
    frame = [(31 * i + 7) & 0xFF for i in range(1518)] + [0, 0]  # padded to 380 words
    cap = [I(Op.IN, src=InSrc.PINS, count=8), jmp(Cond.ALWAYS, 0)]
    cfg = EngineConfig(in_base=0, autopush=True, push_thresh=32)
    cfgs = [cfg] + [EngineConfig() for _ in range(n - 1)]
    c = Chip(cfgs, [cap] + [[]] * (n - 1), n_engines=n)
    c.set_ring(0, "rx", 16, 380)
    c.step()
    # alignment: the engine's first IN samples the byte presented 2 clks before
    # the first engine step, so byte 0 is presented once before ctrl and once after
    c.step(0, frame[0])
    c.ctrl(run=1)
    for i, b in enumerate(frame):
        for _ in range(1 if i == 0 else 2):
            c.step(0, b)
    run(c, 40)
    s = c.snapshot()
    assert s["rings"][0][1] == (16, 380, 0, 0, 380)  # full, tail wrapped to 0
    assert not s["engines"][0]["flags"]["overflow"]
    words = c.dmem_dump()[16:16 + 380]
    got = [(w >> (8 * k)) & 0xFF for w in words for k in range(4)]
    assert got == frame


# -- UART TX fed from a ring --------------------------------------------------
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
