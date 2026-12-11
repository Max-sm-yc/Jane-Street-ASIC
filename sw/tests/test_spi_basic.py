"""P7c: SPI pins, framing, commands, abort."""
import pytest

from polyglot.chip import Chip
from polyglot.engine import EngineConfig
from polyglot.regmap import ID, VERSION
from polyglot.host import SpiHost
from spi_helpers import DIVS, NS, make


@NS
@DIVS
def test_id_version_over_pins(n, div):
    c, h = make(n, div)
    assert h.read_reg(0x0000) == ID == 0x504C5947
    assert h.read_reg(0x0004) == VERSION == 0x00010200
    assert h.read_reg(0x0000, 2) == [ID, VERSION]   # auto-increment by 4


def test_max_rate_is_clk_over_4():
    c, _ = make()
    try:
        SpiHost(c, sck_div=2)
    except ValueError:
        pass
    else:
        raise AssertionError("sck_div < 4 must be refused")


@NS
@DIVS
def test_write_then_read_reg_auto_increment(n, div):
    c, h = make(n, div)
    h.write_reg(0x0010, 0xA5)            # irq_out_mask (runs while halted or not)
    assert h.read_reg(0x0010) == 0xA5
    h.write_reg(0x0010, 0x0F)
    assert c.irq_out_mask == 0x0F


@NS
def test_miso_is_zero_when_cs_high_and_outside_reads(n):
    c, h = make(n)
    h.read_reg(0, 1)
    assert c.uo_out >> 7 == 0
    h.idle(10)
    assert c.uo_out >> 7 == 0


def test_two_flop_sync_latency_exact():
    """Every SPI input has the 2-flop sync: an edge driven in clk t is acted on in
    clk t+2 (state visible after that step)."""
    from polyglot.chip import Chip
    c = Chip()
    c.step(ui_in=0x40)
    c.step(ui_in=0x40)
    c.step(ui_in=0x40)                      # CS_n high: idle
    assert c.snapshot()["spi"]["active"] is False
    c.step(ui_in=0x00)                      # t: CS_n falls
    assert c.snapshot()["spi"]["active"] is False
    c.step(ui_in=0x00)                      # t+1
    assert c.snapshot()["spi"]["active"] is False
    c.step(ui_in=0x00)                      # t+2: acted on
    assert c.snapshot()["spi"]["active"] is True
    c.step(ui_in=0x80 | 0x20)               # r: SCK rises with MOSI = 1
    assert c.snapshot()["spi"]["bitc"] == 0
    c.step(ui_in=0x00)                      # r+1 (SCK low again, MOSI low)
    assert c.snapshot()["spi"]["bitc"] == 0
    c.step(ui_in=0x00)                      # r+2: the rising edge is seen
    assert c.snapshot()["spi"]["bitc"] == 1 and c.snapshot()["spi"]["sh"] == 1


def test_miso_launch_is_2_clks_after_the_rising_edge():
    c, h = make(2, 4)
    h.write_reg(0x100 + 0x2C, 0xFFFFFFFF)     # engine 0 CRC_A_POLY, MSB set
    h.record = True
    h.trace = []
    h._csn = 0
    h.idle(4)
    for b in (0x02, 0x01, 0x2C, 0x00):
        for i in range(8):
            if (b, i) == (0x00, 7):
                rise = h.cycle + h.div // 2    # index of the clk that drives the last rise
            h._bit(b >> (7 - i) & 1)
    h.idle(4)
    miso = [t[0] >> 7 for t in h.trace]
    base = len(h.trace) - 4 - 0
    # trace index of the rise step = rise - (cycle at trace start)
    first = h.cycle - len(h.trace)
    r = rise - first
    assert miso[r] == 0 and miso[r + 1] == 0 and miso[r + 2] == 1
    h._csn = 1
    h.idle(6)


@NS
def test_unknown_command_sets_wr_err_and_is_ignored(n):
    c, h = make(n)
    h.frame([0x7E, 1, 2, 3, 4, 5, 6])
    assert c.wr_err
    assert h.status() >> 24 & 1


@NS
def test_write_imem_dmem_and_read_dmem(n):
    c, h = make(n)
    h.write_dmem(5, [0x11111111, 0x22222222, 0x33333333])
    assert h.read_dmem(5, 3) == [0x11111111, 0x22222222, 0x33333333]
    assert c.dmem.mem[6] == 0x22222222
    h.load_program(1, [0xDEADBEEF, 0xCAFEF00D], addr=254)   # addr8 wraps mod 256
    assert c.engines[1].imem[254] == 0xDEADBEEF and c.engines[1].imem[255] == 0xCAFEF00D
    h.load_program(0, [7, 8, 9], addr=255)
    assert c.engines[0].imem[255] == 7 and c.engines[0].imem[0] == 8


@NS
def test_write_imem_while_running_sets_wr_err(n):
    c, h = make(n)
    h.start(1)
    h.load_program(0, [123])
    assert c.wr_err and c.engines[0].imem[0] != 123


@NS
def test_dmem_address_is_16_bit_and_wraps_to_dmem_words(n):
    c, h = make(n)
    w = c.dmem_words
    h.write_dmem(w - 2, [1, 2, 3, 4])                  # auto-increment wraps 511 -> 0
    assert [c.dmem.mem[w - 2], c.dmem.mem[w - 1], c.dmem.mem[0], c.dmem.mem[1]] == [1, 2, 3, 4]
    assert h.read_dmem(w - 2, 4) == [1, 2, 3, 4]
    h.write_dmem(600, [9])                              # 600 mod 512
    assert c.dmem.mem[600 % w] == 9 and h.read_dmem(600 % w, 1) == [9]
    h.write_dmem(0xFFFF, [5, 6])                        # 16-bit address wraps to 0
    assert c.dmem.mem[0xFFFF % w] == 5 and c.dmem.mem[0] == 6
    assert h.read_dmem(0xFFFF, 2) == [5, 6]
    assert not c.wr_err


@NS
def test_tx_push_and_rx_pop_fifo_mode(n):
    c, h = make(n, cfgs=[EngineConfig(fifo_depth=4) for _ in range(n)])
    h.tx_push(0, [1, 2, 3])
    assert list(c.engines[0].tx_fifo) == [1, 2, 3]
    c.engines[1].rx_fifo.extend([10, 20, 30])   # test setup only (engine-side state)
    assert h.rx_pop(1, 3) == [10, 20, 30]
    assert not c.engines[1].rx_fifo and not c.host_unf[1]


@NS
def test_rx_pop_of_captured_ring_bytes(n):
    c, h = make(n)
    h.set_ring(0, "rx", 100, 8)
    for w in range(5):                                 # engine-side producer (test setup)
        c.engines[0].rx_fifo.append(0x40 + w)
        h.idle(10)
    assert h.rx_pop(0, 5) == [0x40 + w for w in range(5)]
    assert c.dmem.rx[0].count == 0


@NS
def test_rx_pop_empty_sets_host_unf_only_for_delivered_words(n):
    c, h = make(n)
    c.engines[1].rx_fifo.extend([7])
    assert h.rx_pop(1, 2) == [7, 0]      # second word delivered while empty
    assert c.host_unf[1]
    c2, h2 = make(n)
    c2.engines[1].rx_fifo.extend([7])
    assert h2.rx_pop(1, 1) == [7]        # the lookahead peek found nothing: not an error
    assert not c2.host_unf[1]


@NS
def test_rx_pop_does_not_lose_lookahead_word(n):
    c, h = make(n)
    c.engines[0].rx_fifo.extend([1, 2, 3])
    assert h.rx_pop(0, 1) == [1]
    assert list(c.engines[0].rx_fifo) == [2, 3]
    assert h.rx_pop(0, 2) == [2, 3]


@NS
def test_exec_over_spi_and_ctrl_step(n):
    from dmem_helpers import jmp, set_
    from polyglot.isa import Cond, SetDst
    c, h = make(n)
    h.load_program(0, [set_(SetDst.X, 9), set_(SetDst.Y, 3)])
    h.step_engines(1)
    h.idle(10)
    assert c.engines[0].x == 9 and c.engines[0].pc == 1
    h.exec(0, set_(SetDst.Y, 5))
    h.idle(10)
    assert c.engines[0].y == 5 and c.engines[0].pc == 1
    h.exec(0, jmp(Cond.ALWAYS, 0))
    h.idle(10)
    assert c.engines[0].pc == 0


# -- abort rules --------------------------------------------------------------------
@NS
def test_abort_mid_write_word_has_no_effect_but_completed_words_stay(n):
    c, h = make(n)
    h.abort([1, 0x00, 0x10, 0, 0, 0, 0xA5, 0, 0, 0], extra_bits=17)   # word1 done, word2 partial
    assert c.irq_out_mask == 0xA5
    h.read_reg(0x10)
    assert c.irq_out_mask == 0xA5
    assert not c.wr_err      # the partial word wrote nothing (not even to 0x14)


@NS
def test_abort_ctrl_before_4th_byte_drops_it(n):
    c, h = make(n)
    h.abort([0x0A, 0x01, 0x00, 0x00], extra_bits=7)   # restart byte incomplete
    h.idle(10)
    assert not c.engines[0].running
    h.abort([0x0A, 0x01, 0x00, 0x00, 0x00])           # complete: applied at the 4th byte
    h.idle(10)
    assert c.engines[0].running


@NS
def test_abort_read_has_no_side_effects_and_next_frame_is_clean(n):
    c, h = make(n)
    c.engines[0].rx_fifo.extend([5, 6, 7])
    h.abort([0x07, 0, 0], extra_bits=8)     # word 0 clocked out for 8 bits only
    assert list(c.engines[0].rx_fifo) == [5, 6, 7]       # nothing committed
    assert h.rx_pop(0, 3) == [5, 6, 7]                   # no stale lookahead result leaks
    h.write_dmem(0, [0x1234])
    h.abort([0x05, 0, 0, 0], extra_bits=3)               # READ_DMEM aborted in word 0
    assert h.read_dmem(0, 1) == [0x1234]


@NS
def test_abort_after_word_bit0_commits_that_word_only(n):
    c, h = make(n)
    c.engines[0].rx_fifo.extend([5, 6, 7])
    # dummy + exactly one word + 1 pulse into the next word
    h.abort([0x07, 0, 0], extra_bits=32 + 1)
    assert list(c.engines[0].rx_fifo) == [6, 7]


@NS
def test_ctrl_applied_atomically_run_two_engines_same_clk(n):
    c, h = make(n)
    h.ctrl(run=3)
    h.idle(8)
    assert c.engines[0].running and c.engines[1].running


@NS
@pytest.mark.parametrize("extra", [8, 20, 32, 33, 40, 64, 65])
def test_abort_rx_pop_ring_mode_keeps_exact_data(n, extra):
    """Ring mode: the lookahead peek may still sit in hostq/host_pend when CS_n
    rises. Whatever the abort point, only fully clocked words are consumed and no
    stale result leaks into the next frame."""
    c, h = make(n)
    h.set_ring(0, "rx", 64, 8)
    for w in range(6):
        c.engines[0].rx_fifo.append(0x100 + w)
        h.idle(2 * (n + 1) + 2)
    assert c.dmem.rx[0].count == 6
    h.abort([0x07, 0, 0], extra_bits=extra)
    done = extra // 32          # words whose bit 0 was clocked (pulse 32(k+1))
    assert c.dmem.rx[0].count == 6 - done and c.dmem.rx[0].head == done
    assert h.rx_pop(0, 6 - done) == [0x100 + w for w in range(done, 6)]
    assert c.dmem.rx[0].count == 0 and not c.host_unf[0]
    assert (c.snapshot()["spi"]["outst"], c.snapshot()["spi"]["discard"]) == (0, 0)          # outst/discard settled


def test_read_request_with_full_hostq_is_a_noop_without_flags():
    """An SPI read lookahead that finds hostq full leaves no trace (an aborted read
    must have no side effects): no hostq_ovf, an invalid 0 result instead."""
    from polyglot.chip import Chip
    c = Chip(n_engines=2)
    c.set_ring(0, "rx", 10, 8)
    c.step()
    for i in range(4):
        c.dmem_write(i, i)
    c.host_peek(0, 1)
    c.dmem_read(3)
    c.step()
    assert len(c.dmem.hostq) == 4
    assert not c.hostq_ovf and not c.wr_err and not any(c.host_unf)
    assert list(c.dmem.rq) == [0, 0] and list(c.dmem.rqok) == [False, False]
    # a dropped *write* still reports (a committed op that could not be queued)
    c2 = Chip(n_engines=2)
    for i in range(5):
        c2.dmem_write(i, i)
    c2.step()
    assert c2.hostq_ovf


def test_cs_hold_after_last_sck_rise():
    """CS_n and SCK have the same sync delay. CS_n rising in the SAME clk as the last
    SCK rise masks the edge (dropped, no effect); 1 clk later keeps it. Documented
    minimum hold: 1 clk (SpiHost always gives >= div/2 = 2)."""
    from polyglot.chip import Chip
    from polyglot.host import SpiHost

    def frame(hold):
        c = Chip(n_engines=2)
        h = SpiHost(c, 4)
        h.idle(4)
        h._csn = 0
        h.idle(4)
        bits = [int(x) for x in format(0x01, "08b") + format(0x0010, "016b") + format(0xA5, "032b")]
        for b in bits[:-1]:
            h._bit(b)
        h._mosi = bits[-1]
        h._clk()
        h._clk()                           # SCK low half
        h._sck = 1
        if hold == 0:
            h._csn = 1                     # CS_n rises in the same clk as the edge
        h._clk()                           # the rising edge is driven in this clk
        for _ in range(max(hold - 1, 0)):
            h._clk()
        h._csn = 1
        h._clk()
        h.idle(8)
        return c.irq_out_mask
    assert frame(0) == 0          # same clk: the last word's edge is lost
    assert frame(1) == 0xA5       # documented minimum
    assert frame(2) == 0xA5 and frame(3) == 0xA5


@NS
def test_spi_counters_stay_narrow(n):
    c, h = make(n)
    seen = []
    h.on_clk = lambda cyc, uo, uio, oe: seen.append(c.snapshot()["spi"])
    h.write_reg(0x10, [1, 2, 3])
    h.read_reg(0, 3)
    h.rx_pop(0, 2)
    assert max(s["bitc"] for s in seen) == 7 and max(s["wb"] for s in seen) == 3
    assert max(s["dbit"] for s in seen) == 31 and max(s["nbyte"] for s in seen) <= 4
    assert max(len(s["hdr"]) for s in seen) <= 3


@pytest.mark.parametrize("skew,ok", [(-1, True), (0, True), (1, True), (-2, False)])
def test_clk4_miso_sample_margin(skew, ok):
    """At clk/4 the master may sample 1 clk early or 1 clk late (and 2 late if the
    period allowed); 2 clks early reads the previous bit."""
    c = Chip(n_engines=2)
    h = SpiHost(c, 4, miso_sample_delay=skew)
    got = h.read_reg(0, 2)
    assert (got == [ID, VERSION]) is ok
