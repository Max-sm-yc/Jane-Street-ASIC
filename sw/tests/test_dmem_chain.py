"""P7b: chaining and capture."""
import pytest

from dmem_helpers import (NS, I, jmp, out, pull, run, set_, setup, uart_tx_prog)  # noqa: F401
from polyglot.chip import Chip
from polyglot.engine import EngineConfig
from polyglot.isa import Cond, InSrc, Instr, Op, OutDst, SetDst, encode  # noqa: F401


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
    cfg = EngineConfig(in_base=0, autopush=True, push_thresh=32, fifo_depth=4)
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


@NS
def test_rx_ring_overflow_backpressure_no_corruption(n):
    """Ring full, nothing draining: data stays in rx_fifo, autopush IN stalls
    (blocking autopush never sets `overflow`), the ring is never overwritten."""
    stream = [(31 * i + 7) & 0xFF for i in range(1540)]
    cap = [I(Op.IN, src=InSrc.PINS, count=8), jmp(Cond.ALWAYS, 0)]
    cfg = EngineConfig(in_base=0, autopush=True, push_thresh=32, fifo_depth=4)
    cfgs = [cfg] + [EngineConfig() for _ in range(n - 1)]
    c = Chip(cfgs, [cap] + [[]] * (n - 1), n_engines=n)
    c.set_ring(0, "rx", 16, 380)
    c.step()
    c.step(0, stream[0])
    c.ctrl(run=1)
    for i, b in enumerate(stream):
        for _ in range(1 if i == 0 else 2):
            c.step(0, b)
    run(c, 60)
    words = lambda bs: [sum(bs[4 * w + k] << (8 * k) for k in range(4))  # noqa: E731
                        for w in range(len(bs) // 4)]
    exp = words(stream)
    s = c.snapshot()
    e = s["engines"][0]
    assert s["rings"][0][1] == (16, 380, 0, 0, 380)
    assert c.dmem_dump()[16:396] == exp[:380]           # first 1520 bytes intact
    assert e["rx_fifo"] == tuple(exp[380:384])          # next 4 words held, in order
    assert e["stalled"] and not e["flags"]["overflow"]  # backpressure, not overflow
    before = c.dmem_dump()
    c.pop_rx(0)
    run(c, 4 * (n + 1))
    assert c.host_read_result() == exp[0]
    after = c.dmem_dump()
    assert after[16] == exp[380] and after[17:396] == before[17:396]  # only the freed slot
    assert c.snapshot()["rings"][0][1][4] == 380
    assert not c.snapshot()["engines"][0]["flags"]["overflow"]
