"""P9: UART firmware (line-coder TX, resync line-decoder RX) on the Chip model.

Loaded over SPI (SpiHost), streamed through DMEM rings, checked by the in-repo
decoder and by sigrok-cli's uart decoder.
"""
import random

import pytest

from fw_helpers import Bench, build, stim_device, ticks_clks
from polyglot.refdec import uart_decode, uart_wave
from polyglot.trace import have_sigrok, scaled_rate, sigrok, write_vcd

F = 60_000_000
FMTS = {   # name -> (data_bits, parity, stop)
    "8N1": (8, None, 1), "8E1": (8, "even", 1), "7N2": (7, None, 2),
}
RATES = [1_000_000, 3_000_000, 115_200]
needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


def rand_bytes(n, bits=8, seed=1):
    r = random.Random(seed)
    return [r.randrange(1 << bits) for _ in range(n)]


def sigrok_uart(tmp_path, rec, net, baud, fmt, start=0, downsample=1):
    d, par, stop = FMTS[fmt]
    vcd = tmp_path / "uart.vcd"
    write_vcd(vcd, rec, [net], start=start)
    opts = (f"uart:rx={net}:baudrate={scaled_rate(baud):.0f}:data_bits={d}"
            f":parity={'none' if par is None else par}:stop_bits={float(stop)}")
    out = sigrok(vcd, opts, "uart=rx-data", downsample=downsample)
    warn = sigrok(vcd, opts, "uart=rx-warnings", downsample=downsample)
    assert not warn, warn
    return [int(t, 16) for _, t in out]


# -- TX -------------------------------------------------------------------------
def run_tx(baud, data, fmt="8N1", n=2, tail_frames=2):
    d, par, stop = FMTS[fmt]
    prog = build("uart_tx_line.pasm", BAUD=baud, DATA_BITS=d,
                 PARITY=int(par is not None), STOP_BITS=stop)
    b = Bench(n=n)
    b.add_net("tx", lambda b: b.pin(14))
    ring = max(len(data), 2)
    b.load(0, prog, tx_ring=(0, ring))
    b.host.start(1)
    t0 = b.host.cycle
    b.host.tx_push(0, data)
    bit = F / baud
    frame = (1 + d + (par is not None) + stop) * bit
    # the SPI push can be slower than the line at high baud; run until both are done
    b.run(max(tail_frames * frame + 400,
              t0 + len(data) * frame + tail_frames * frame + 400 - b.host.cycle))
    assert not b.chip.wr_err
    return b, prog, bit


@pytest.mark.parametrize("baud", RATES)
def test_tx_8n1_rates(baud, tmp_path):
    n = 256 if baud >= 1_000_000 else 48
    data = rand_bytes(n)
    b, prog, bit = run_tx(baud, data)
    ticks = ticks_clks(prog)
    assert abs(ticks - F / baud) < 1 / 256 + 1e-9          # one tick per bit
    got = uart_decode(b.rec.changes["tx"], bit, b.rec.end)
    assert [x for x, ok in got] == data and all(ok for _, ok in got)


@needs_sigrok
@pytest.mark.parametrize("baud", RATES)
def test_tx_8n1_rates_sigrok(baud, tmp_path):
    data = rand_bytes(64)
    b, prog, bit = run_tx(baud, data)
    start = next(c for c, v in b.rec.changes["tx"] if v == 1)
    assert sigrok_uart(tmp_path, b.rec, "tx", baud, "8N1", start=start - 1) == data


@pytest.mark.parametrize("fmt", ["8E1", "7N2"])
@pytest.mark.parametrize("baud", [1_000_000, 115_200])
def test_tx_formats(fmt, baud, tmp_path):
    d, par, stop = FMTS[fmt]
    data = rand_bytes(48, bits=d, seed=5)
    b, prog, bit = run_tx(baud, data, fmt)
    got = uart_decode(b.rec.changes["tx"], bit, b.rec.end, d, par, stop)
    assert [x for x, ok in got] == data and all(ok for _, ok in got)


@needs_sigrok
@pytest.mark.parametrize("fmt", ["8E1", "7N2"])
@pytest.mark.parametrize("baud", [1_000_000, 115_200])
def test_tx_formats_sigrok(fmt, baud, tmp_path):
    d, par, stop = FMTS[fmt]
    data = rand_bytes(32, bits=d, seed=5)
    b, prog, bit = run_tx(baud, data, fmt)
    start = next(c for c, v in b.rec.changes["tx"] if v == 1)
    assert sigrok_uart(tmp_path, b.rec, "tx", baud, fmt, start=start - 1) == data


@pytest.mark.slow
@pytest.mark.parametrize("baud", [9600, 115_200])
def test_tx_slow_full(baud, tmp_path):
    data = rand_bytes(256, seed=9)
    b, prog, bit = run_tx(baud, data)
    got = uart_decode(b.rec.changes["tx"], bit, b.rec.end)
    assert [x for x, ok in got] == data and all(ok for _, ok in got)
    start = next(c for c, v in b.rec.changes["tx"] if v == 1)
    assert sigrok_uart(tmp_path, b.rec, "tx", baud, "8N1", start=start - 1,
                       downsample=10 if baud == 9600 else 1) == data


# -- RX -------------------------------------------------------------------------
def run_rx(baud, data, fmt="8N1", mismatch=0.0, phase=0, resync=1, gap_bits=0.0, n=2):
    """Drive ``data`` into P11 with sender bit time = nominal * (1 + mismatch)."""
    d, par, stop = FMTS[fmt]
    frame_bits = 1 + d + (par is not None) + stop
    prog = build("uart_rx_line.pasm", BAUD=baud, FRAME=frame_bits, RESYNC=resync)
    b = Bench(n=n)
    b.add_net("rx", lambda b: b.ext_ui >> 3 & 1)
    b.ext_ui = 1 << 3                                   # idle high
    b.load(0, prog, rx_ring=(256, 256))
    b.host.start(1)
    bit = F / baud * (1 + mismatch)
    ev, end = uart_wave(data, bit, b.host.cycle + 600 + phase, d, par, stop, gap_bits)
    b.devices.append(stim_device(ev, 11))
    b.run(end - b.host.cycle + 20 * bit)
    words = b.drain_rx(0, len(data), limit=20_000)
    return b, prog, words, bit


def expect_words(data, fmt):
    d, par, stop = FMTS[fmt]
    out = []
    for x in data:
        tail, k = 0, 0
        if par:
            tail |= bin(x).count("1") & 1
            k = 1
        tail |= (2 ** stop - 1) << k
        out.append(x | tail << d)
    return out


@pytest.mark.parametrize("baud", RATES)
def test_rx_8n1_rates(baud, tmp_path):
    data = rand_bytes(256 if baud >= 1_000_000 else 48, seed=2)
    b, prog, words, bit = run_rx(baud, data)
    assert words == expect_words(data, "8N1")
    assert not b.chip.wr_err


@needs_sigrok
@pytest.mark.parametrize("baud", RATES)
def test_rx_stimulus_is_valid_uart_sigrok(baud, tmp_path):
    """Oracle of the oracle: sigrok decodes the stimulus we feed to the RX firmware."""
    data = rand_bytes(48, seed=2)
    b, prog, words, bit = run_rx(baud, data)
    assert words == expect_words(data, "8N1")
    assert sigrok_uart(tmp_path, b.rec, "rx", baud, "8N1") == data


@pytest.mark.parametrize("mismatch", [0.02, -0.02])
@pytest.mark.parametrize("baud", [1_000_000, 3_000_000, 115_200])
def test_rx_baud_mismatch_2pct(baud, mismatch):
    data = rand_bytes(96, seed=3)
    # 0x00 and 0xFF have the longest edge-free runs: worst case for drift
    data[:4] = [0x00, 0xFF, 0x00, 0x80]
    b, prog, words, bit = run_rx(baud, data, mismatch=mismatch, phase=7)
    assert words == expect_words(data, "8N1")


@pytest.mark.parametrize("fmt", ["8E1", "7N2"])
@pytest.mark.parametrize("baud", [1_000_000, 115_200])
def test_rx_formats(fmt, baud):
    d, par, stop = FMTS[fmt]
    data = rand_bytes(64, bits=d, seed=4)
    b, prog, words, bit = run_rx(baud, data, fmt, mismatch=0.01)
    assert words == expect_words(data, fmt)


def test_rx_gaps_between_frames():
    data = rand_bytes(40, seed=6)
    b, prog, words, bit = run_rx(1_000_000, data, gap_bits=2.5, phase=13)
    assert words == expect_words(data, "8N1")


def test_rx_resync_is_load_bearing():
    """Same firmware, same stimulus: RESYNC on decodes every start phase at +-2.5 %
    mismatch, RESYNC off (free-running tick phase) fails for some phases."""
    data = rand_bytes(24, seed=8)
    data[:2] = [0x00, 0xFF]
    exp = expect_words(data, "8N1")
    bad_off = 0
    for mismatch in (0.025, -0.025):
        for phase in range(0, 20, 2):   # start edge at varied phases of the tick
            on = run_rx(3_000_000, data, mismatch=mismatch, phase=phase, resync=1)[2]
            off = run_rx(3_000_000, data, mismatch=mismatch, phase=phase, resync=0)[2]
            assert on == exp, (mismatch, phase)
            bad_off += off != exp
    assert bad_off >= 4


def test_rx_framing_error_visible():
    """A missing stop bit shows up as a clear tail bit in the pushed word."""
    b = Bench()
    b.ext_ui = 1 << 3
    baud = 1_000_000
    prog = build("uart_rx_line.pasm", BAUD=baud, FRAME=10)
    b.load(0, prog, rx_ring=(256, 16))
    b.host.start(1)
    bit = F / baud
    # frame: start, 0x55 LSB first, stop bit LOW (framing error), then idle
    bits = [0] + [0x55 >> i & 1 for i in range(8)] + [0, 1, 1, 1, 1, 1]
    ev, t = [(0, 1)], b.host.cycle + 600
    for v in bits:
        ev.append((round(t), v))
        t += bit
    b.devices.append(stim_device(ev, 11))
    b.run(t - b.host.cycle + 400)
    w = b.drain_rx(0, 1)[0]
    assert w & 0xFF == 0x55 and w >> 8 == 0


def test_rx_and_tx_loopback_two_engines():
    """Engine 1 transmits, engine 0 receives its pin (external wire P14 -> P11)."""
    baud = 1_000_000
    data = rand_bytes(64, seed=11)
    rx = build("uart_rx_line.pasm", BAUD=baud, FRAME=10)
    tx = build("uart_tx_line.pasm", BAUD=baud)
    b = Bench(n=2)
    b.ext_ui = 1 << 3

    seen = []

    def wire(bench, cycle):                 # P14 (uo_out[4]) -> P11 (ui_in[3]), pulled up
        if bench.pin(14):
            seen.append(1)                  # P14 reads 0 until the TX engine enables it
        bench.set_in(11, bench.pin(14) if seen else 1)
    b.devices.append(wire)
    b.load(0, rx, rx_ring=(256, 128))
    b.load(1, tx, tx_ring=(0, 128))
    b.host.start(0b11)
    b.host.tx_push(1, data)
    b.run(len(data) * 10 * 60 + 3000)
    assert b.drain_rx(0, len(data)) == expect_words(data, "8N1")
