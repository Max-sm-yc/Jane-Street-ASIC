"""P7b: rings, host slot, TX/RX paths."""
import pytest

from dmem_helpers import (NS, I, jmp, out, pull, run, set_, setup, uart_tx_prog)  # noqa: F401
from polyglot.chip import Chip
from polyglot.engine import EngineConfig
from polyglot.isa import Cond, InSrc, Instr, Op, OutDst, SetDst, encode  # noqa: F401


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
    c.pop_rx(0)                                   # empty RX ring
    run(c, 2 * (n + 1))
    assert c.snapshot()["host_unf"][0] and c.host_read_result() is None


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


def test_restart_drops_inflight_read_and_flushes_own_tx_ring_only():
    c = setup(2)
    c.set_ring(0, "tx", 0, 8)
    c.set_ring(0, "rx", 16, 8)
    c.step()
    c.engines[0].rx_fifo.extend([5, 6])
    run(c, 9)
    for w in (9, 10, 11, 12, 13, 14):
        c.push_tx(0, w)
        run(c, 3)
    run(c, 12)
    assert c.dmem.tx[0].count == 2                    # fifo full (4), ring holds 2
    c.engines[0].tx_fifo.popleft()                    # make room: a read goes in flight
    while not c.snapshot()["dmem_rd_pend"]:
        c.step()
    pre_rx = c.snapshot()["rings"][0][1]
    assert pre_rx == (16, 8, 0, 2, 2)
    c.ctrl(restart=1)
    c.step()
    s = c.snapshot()
    assert s["dmem_rd_pend"] is None
    assert s["rings"][0][0] == (0, 8, 0, 0, 0)       # TX ring flushed
    assert s["rings"][0][1] == pre_rx                # RX (sniffer) ring kept
    run(c, 6)
    assert c.snapshot()["engines"][0]["tx_fifo"] == ()


def test_set_ring_and_dest_ignored_while_running_set_wr_err():
    c = setup(2)
    c.set_ring(0, "tx", 0, 4)
    c.step()
    c.ctrl(run=1)
    c.step()
    c.set_ring(0, "tx", 8, 2)
    c.step()
    s = c.snapshot()
    assert s["wr_err"] and s["rings"][0][0] == (0, 4, 0, 0, 0)
    c2 = setup(2)
    c2.ctrl(run=1)
    c2.step()
    c2.set_rx_dest(0, 1)
    c2.step()
    assert c2.snapshot()["wr_err"] and c2.snapshot()["rx_dest"][0] == 0xF
    c3 = setup(2)                     # other engine halted: allowed
    c3.ctrl(run=1)
    c3.step()
    c3.set_ring(1, "rx", 0, 4)
    c3.step()
    assert not c3.snapshot()["wr_err"] and c3.snapshot()["rings"][1][1][1] == 4


def test_set_ring_drops_inflight_read():
    """Config applies at the end of the clk, after that clk's slot service, so only
    a read issued in the same clk is in flight and dropped (its word is lost)."""
    c = setup(2)
    c.set_ring(0, "tx", 0, 4)
    c.step()
    c.push_tx(0, 9)
    while c.dmem.tx[0].count != 1:
        c.step()
    assert c.cycle % 3 == 0                    # next clk is engine 0's slot: read issues
    c.set_ring(0, "rx", 20, 4)
    c.step()
    assert c.snapshot()["dmem_rd_pend"] is None
    assert c.snapshot()["rings"][0][0][1] == 4  # TX ring itself untouched by an rx config
    run(c, 6)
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
def test_host_pop_from_rx_ring_via_result_register(n):
    c = setup(n)
    c.set_ring(0, "rx", 30, 4)
    c.step()
    c.engines[0].rx_fifo.extend([7, 8, 9])
    run(c, 6 * (n + 1))
    assert c.snapshot()["rings"][0][1] == (30, 4, 0, 3, 3)
    c.pop_rx(0)
    c.pop_rx(0)
    served = []
    for _ in range(3 * (n + 1)):
        cyc = c.cycle
        c.step()
        s = c.snapshot()
        if s["host_rd_pend"] is not None:       # read issued in the host slot
            served.append((cyc, s["host_rd_pend"]))
            assert s["host_rq"] == (7,) if len(served) == 2 else s["host_rq"] == ()
    assert [w for _, w in served] == [7, 8]
    assert all(cyc % (n + 1) == n for cyc, _ in served)    # one per host slot
    assert c.snapshot()["rings"][0][1] == (30, 4, 2, 3, 1)
    s = c.snapshot()
    assert s["host_rdata"] == 7 and s["host_rvalid"] and s["host_rq"] == (7, 8) or \
        s["host_rq"] == (7,) and s["host_rd_pend"] == 8
    run(c, 2)
    assert c.snapshot()["host_rq"] == (7, 8)
    assert (c.host_read_result(), c.host_read_result(), c.host_read_result()) == (7, 8, None)
    c.pop_rx(0)
    run(c, 2 * (n + 1))
    assert c.host_read_result() == 9 and not any(c.snapshot()["host_unf"])


def test_ring_pop_data_lands_one_clk_after_host_slot():
    c = setup(2)
    c.set_ring(0, "rx", 0, 4)
    c.step()
    c.engines[0].rx_fifo.append(0x77)
    run(c, 6)
    c.pop_rx(0)
    while c.snapshot()["host_rd_pend"] is None:
        c.step()
    assert c.snapshot()["host_rvalid"] is False and c.snapshot()["slot"] == 0
    c.step()
    s = c.snapshot()
    assert s["host_rvalid"] and s["host_rdata"] == 0x77 and s["host_rd_pend"] is None


def test_hostq_overfill_with_pops_sets_hostq_ovf_not_host_unf():
    c = setup(2)
    c.set_ring(0, "rx", 0, 8)
    c.step()
    for _ in range(6):
        c.pop_rx(0)
    c.step()                                  # 4 queued, 2 dropped (global queue)
    s = c.snapshot()
    assert s["hostq_ovf"] and len(s["hostq"]) == 4 and not any(s["host_unf"])
    assert not setup(2).snapshot()["hostq_ovf"]


def test_result_queue_full_stalls_host_slot_without_loss():
    c = setup(2)
    c.set_ring(0, "rx", 0, 8)
    c.step()
    c.engines[0].rx_fifo.extend([1, 2, 3, 4])
    run(c, 15)
    c.engines[0].rx_fifo.extend([5, 6])
    run(c, 9)
    for _ in range(4):
        c.pop_rx(0)
    run(c, 15)
    assert c.snapshot()["host_rq"] == (1, 2, 3, 4)
    c.pop_rx(0)
    c.pop_rx(0)
    run(c, 30)
    s = c.snapshot()
    assert s["host_rq"] == (1, 2, 3, 4) and len(s["hostq"]) == 2   # waiting, not lost
    assert not s["hostq_ovf"] and not any(s["host_unf"])
    assert c.host_read_result() == 1
    run(c, 12)
    assert c.snapshot()["host_rq"] == (2, 3, 4, 5)
    assert [c.host_read_result() for _ in range(4)] == [2, 3, 4, 5]
    run(c, 12)
    assert c.host_read_result() == 6 and c.host_read_result() is None


def test_fifo_mode_pop_with_full_result_queue_keeps_word():
    c = setup(2, depth=4)
    c.engines[0].rx_fifo.extend([1, 2, 3, 4])
    for _ in range(4):
        c.pop_rx(0)
    c.step()
    c.engines[1].rx_fifo.append(99)
    c.pop_rx(1)
    c.step()
    s = c.snapshot()
    assert s["host_rq"] == (1, 2, 3, 4) and s["hostq_ovf"]
    assert s["engines"][1]["rx_fifo"] == (99,)


# -- co-sim memory check -----------------------------------------------------
def test_dmem_hash_replay_and_single_write_path():
    import inspect
    import struct
    import zlib

    from polyglot import dmem
    src = inspect.getsource(dmem.Dmem)
    assert src.count("self.mem[") - src.count("= self.mem[") - src.count("(self.mem[") == 1
    assert "def _store" in src
    c = setup(3)
    c.set_ring(0, "tx", 0, 8)
    c.set_ring(0, "rx", 8, 8)
    c.set_ring(1, "tx", 16, 8)
    c.set_rx_dest(0, 1)
    c.set_ring(2, "rx", 32, 8)
    c.step()
    h, mem, nwr = 0, [0] * 512, 0
    for k in range(200):
        if k % 5 == 0:
            c.push_tx(0, 0x1000 + k)
        if k % 7 == 0:
            c.engines[2].rx_fifo.append(0x2000 + k)
        if k % 11 == 0:
            c.engines[0].rx_fifo.append(0x3000 + k)
        c.step()
        w = c.snapshot()["dmem_wr"]
        if w:
            nwr += 1
            mem[w[0]] = w[1]
            h = zlib.crc32(struct.pack("<HI", *w), h)
        assert c.snapshot()["dmem_hash"] == h
    assert nwr > 30 and mem == c.dmem_dump()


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
