"""P9: WS2812 transmitter, timing checked against the datasheet tolerances and
decoded by sigrok's rgb_led_ws281x."""
import random

import pytest

from fw_helpers import Bench, build
from polyglot.refdec import ws2812_decode, ws2812_pulses
from polyglot.trace import F_CLK, have_sigrok, sigrok, write_vcd

SPEC = {"t0h": (400, 150), "t0l": (850, 150), "t1h": (800, 150), "t1l": (450, 150)}


LATCH_US = 280           # WS2812B datasheet reset/latch time, low for >= 280 us


def run(pixels, gap_clks=18_000, frames=1):
    prog = build("ws2812_tx.pasm")
    b = Bench()
    b.add_net("din", lambda b: b.pin(14))
    b.load(0, prog, tx_ring=(0, 64))
    b.host.start(1)
    for _ in range(frames):
        b.host.tx_push(0, [p << 8 for p in pixels])
        b.run(len(pixels) * 75 * 24 + gap_clks)
    return b, prog


def pixels(n, seed=1):
    r = random.Random(seed)
    return [r.randrange(1 << 24) for _ in range(n)]


def test_ws2812_timing_within_datasheet_tolerance():
    px = [0xFFFFFF, 0x000000, 0xA5A5A5, 0x0F0F0F] + pixels(12)
    b, prog = run(px)
    pulses = ws2812_pulses(b.rec.changes["din"], F_CLK)
    assert len(pulses) == 24 * len(px)
    for i, (hi, lo) in enumerate(pulses[:-1]):
        bit = hi > 600
        th, tl = SPEC["t1h" if bit else "t0h"], SPEC["t1l" if bit else "t0l"]
        assert abs(hi - th[0]) <= th[1], (i, hi)
        assert abs(lo - tl[0]) <= tl[1], (i, lo)
        assert abs(hi + lo - 1250) < 20            # 800 kHz
    assert ws2812_decode(pulses) == [px]


def test_ws2812_two_frames_latch_gap():
    px = pixels(5, seed=2)
    b, prog = run(px, frames=2)
    pulses = ws2812_pulses(b.rec.changes["din"], F_CLK)
    frames = ws2812_decode(pulses)            # default latch threshold = 280 us
    assert frames == [px, px]
    gap = pulses[len(px) * 24 - 1][1]          # low time after the first frame's last bit
    assert gap >= LATCH_US * 1000, gap


def test_ws2812_gap_below_latch_time_does_not_latch():
    """With only a 100 us pause the pixels are not split into two frames."""
    px = pixels(3, seed=4)
    b, prog = run(px, frames=2, gap_clks=6000)
    assert ws2812_decode(ws2812_pulses(b.rec.changes["din"], F_CLK)) == [px + px]


@pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
def test_ws2812_sigrok(tmp_path):
    px = pixels(8, seed=3)
    b, prog = run(px)
    start = next(c for c, v in b.rec.changes["din"] if v == 1) - 600
    vcd = tmp_path / "ws.vcd"
    write_vcd(vcd, b.rec, ["din"], real=True, start=start)
    out = sigrok(vcd, "rgb_led_ws281x:din=din", "rgb_led_ws281x=rgb")
    got = [int(t.strip().lstrip("#"), 16) for _, t in out]
    assert len(got) == len(px)
    # the wire order is GRB, sigrok reports RGB
    exp = [((p >> 8 & 255) << 16) | ((p >> 16 & 255) << 8) | (p & 255) for p in px]
    assert got == exp, (out[:3], exp[:3])
