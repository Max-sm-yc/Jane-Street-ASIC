"""P9 fix round 1: UART RX baud tolerance sweep, 256-byte streams, framing error
and break behaviour."""
import pytest

from fw_helpers import Bench, build, stim_device
from test_fw_uart import F, expect_words, rand_bytes, run_rx

PASS_LO, PASS_HI = -5.0, 5.5            # % sender-bit-time mismatch, measured (see below)
SPEC_BAND = 4.0                         # documented tolerance, 1 % margin to the measured band


def sweep_data():
    data = rand_bytes(64, seed=3)
    data[:4] = [0x00, 0xFF, 0x00, 0x80]  # longest edge-free runs: worst drift
    return data


def passes(baud, pct):
    data = sweep_data()
    b, prog, words, bit = run_rx(baud, data, mismatch=pct / 100, phase=7)
    return words == expect_words(data, "8N1")


@pytest.mark.parametrize("pct", [-5.0, -2.5, 0.0, 2.5, 5.0])
def test_rx_mismatch_subset_1m(pct):
    assert passes(1_000_000, pct)


@pytest.mark.slow
@pytest.mark.parametrize("baud", [1_000_000, 115_200])
def test_rx_mismatch_sweep_full(baud):
    """-5 % .. +5 % in 0.5 % steps, 64 bytes each. Measured on this model: every
    point passes; the band edges are -5.0 % / +5.5 % (probed outside the sweep)."""
    bad = [k * 0.5 for k in range(-10, 11) if not passes(baud, k * 0.5)]
    assert bad == []


@pytest.mark.slow
@pytest.mark.parametrize("pct", [-5.5, 6.0])
def test_rx_fails_outside_measured_band(pct):
    assert not passes(1_000_000, pct)


def test_rx_256_bytes_115200():
    data = rand_bytes(256, seed=21)
    b, prog, words, bit = run_rx(115_200, data, mismatch=0.01)
    assert words == expect_words(data, "8N1")


@pytest.mark.slow
def test_rx_256_bytes_9600():
    data = rand_bytes(256, seed=22)
    b, prog, words, bit = run_rx(9600, data, mismatch=-0.01)
    assert words == expect_words(data, "8N1")


# -- framing error / break ---------------------------------------------------------
def raw_rx(bits, baud=1_000_000, tail_bits=40, n_words=None):
    """Feed an explicit bit list (1 = idle high) and return the pushed words."""
    b = Bench()
    b.ext_ui = 1 << 3
    prog = build("uart_rx_line.pasm", BAUD=baud, FRAME=10)
    b.load(0, prog, rx_ring=(256, 64))
    b.host.start(1)
    bit = F / baud
    ev, t = [(0, 1)], b.host.cycle + 600
    for v in bits:
        ev.append((round(t), v))
        t += bit
    b.devices.append(stim_device(ev, 11))
    b.run(t - b.host.cycle + tail_bits * bit)
    cnt = b.drain_rx(0, 64, limit=3000) if n_words is None else b.drain_rx(0, n_words, limit=3000)
    return cnt


def frame(byte, stop=1):
    return [0] + [byte >> i & 1 for i in range(8)] + [stop]


def test_frame_right_after_framing_error_is_decoded():
    """Stop bit low = framing error: the word shows a clear tail bit, and the
    next frame, even back to back, is decoded normally (the decoder re-hunts
    after every frame)."""
    bits = [1] * 8 + frame(0x55, stop=0) + [1] + frame(0xA3) + frame(0x3C) + [1] * 12
    w = raw_rx(bits, n_words=3)
    assert w[0] == 0x55                     # tail (stop) bit clear = framing error
    assert w[1] == 0xA3 | 1 << 8
    assert w[2] == 0x3C | 1 << 8


def test_break_floods_zero_words_then_recovers():
    """A break (line low for longer than a frame) reads as consecutive all-zero
    frames with a clear stop bit (one per 10 bit times); the last, partial chunk
    ends in idle and can look like a valid byte (here 0xF0). The 10-bit chunking
    is aligned to the break start, so the first real frame needs the line idle for
    the rest of the last chunk: >= 9 idle bits make it safe."""
    brk = 25
    bits = [1] * 8 + [0] * brk + [1] * 12 + frame(0xC5) + frame(0x1B) + [1] * 12
    w = raw_rx(bits, n_words=5)
    assert w[:2] == [0, 0]                  # two full all-zero chunks (stop bit clear)
    assert w[2] == 0x1F0                    # 5 low bits then 5 idle: looks like 0xF0 + stop
    assert w[3:] == [0xC5 | 1 << 8, 0x1B | 1 << 8]
