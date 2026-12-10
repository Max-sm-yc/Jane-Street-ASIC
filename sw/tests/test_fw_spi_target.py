"""P9: SPI target firmware (modes 0 and 3, master up to clk/8) against a Python
master model and sigrok's spi decoder."""
import random

import pytest

from fw_helpers import Bench, build
from fw_models import SpiMasterModel
from polyglot.trace import have_sigrok, sigrok, write_vcd


def run_target(mode, bits, lsb, h, n_words=6, seed=1, gap=120, lead_cs=12, abort=None,
               cs_after=None):
    r = random.Random(seed)
    cpol, cpha = mode >> 1, mode & 1
    mask = (1 << bits) - 1
    mosi = [r.randrange(mask + 1) for _ in range(n_words)]
    mosi[0], mosi[1] = 0, mask
    reply = [r.randrange(mask + 1) for _ in range(n_words)]
    prog = build("spi_target.pasm", FRAME=bits, LSB=int(lsb))
    b = Bench()
    b.ext_ui = cpol << 1 | 1 << 2                 # idle: SCK = CPOL, CS high
    b.load(0, prog, tx_ring=(0, 16), rx_ring=(16, 16))
    # host alignment (see the firmware header): MSB-first replies are left-aligned
    b.host.tx_push(0, [w if lsb else w << (32 - bits) for w in reply])
    b.host.start(1)
    m = SpiMasterModel(cpol, cpha, bits, lsb, mosi, h, b.host.cycle + 400, gap=gap,
                       lead_cs=lead_cs, abort=abort, cs_after=cs_after).prepare()
    b.devices.append(m)
    b.add_net("sck", lambda b: b.ext_ui >> 1 & 1)
    b.add_net("mosi", lambda b: b.ext_ui & 1)
    b.add_net("cs", lambda b: b.ext_ui >> 2 & 1)
    b.add_net("miso", lambda b: b.pin(13))
    b.run(m.end - b.host.cycle + 200)
    got = b.drain_rx(0, n_words - len(abort or {}), limit=20_000)
    if lsb:
        got = [w >> (32 - bits) for w in got]      # LSB-first words arrive in the top bits
    assert not b.chip.wr_err
    return b, mosi, reply, got, m


@pytest.mark.parametrize("lsb", [False, True], ids=["msb", "lsb"])
@pytest.mark.parametrize("bits", [8, 32])
@pytest.mark.parametrize("mode", [0, 3])
@pytest.mark.parametrize("h", [4, 6, 30])
def test_spi_target(mode, bits, lsb, h):
    b, mosi, reply, got, m = run_target(mode, bits, lsb, h)
    assert got == mosi
    assert m.miso_words() == reply


def ok(mode, **kw):
    b, mosi, reply, got, m = run_target(mode, 8, False, 4, **kw)
    return got == mosi and m.miso_words() == reply


@pytest.mark.parametrize("mode", [0, 3])
@pytest.mark.parametrize("cs_after,gap,good", [(1, 3, False), (1, 4, True), (2, 2, False),
                                                (2, 3, True), (3, 1, False), (3, 2, True)])
def test_min_cs_spacing_boundary(mode, cs_after, gap, good):
    """Next CS fall >= 4 clks after the last rising SCK edge (cs_after + gap)."""
    assert ok(mode, cs_after=cs_after, gap=gap) is good


def test_min_cs_to_first_edge_boundary():
    """Mode 0 (SCK already low): MISO bit 0 must be out before the first rising edge."""
    assert not ok(0, lead_cs=4)
    assert ok(0, lead_cs=5)
    assert ok(3, lead_cs=5)


@pytest.mark.parametrize("mode", [0, 3])
def test_cs_abort_costs_two_frames_then_resyncs(mode):
    """No CS-abort detection: frame 2 is cut after 3 bits, the target is mid-frame
    when frame 3 starts and completes the word with its bits (garbled, one push),
    frame 4 onward is exact again."""
    b, mosi, reply, got, m = run_target(mode, 8, False, 6, n_words=8, abort={2: 3})
    assert len(got) == 7
    assert got[:2] == mosi[:2]
    assert got[3:] == mosi[4:]                      # frames 4.. are exact again
    assert got[2] != mosi[2]


@pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
@pytest.mark.parametrize("mode,bits,lsb", [(0, 8, False), (3, 32, True)])
def test_spi_target_sigrok(tmp_path, mode, bits, lsb):
    b, mosi, reply, got, m = run_target(mode, bits, lsb, 4, n_words=4, seed=5)
    vcd = tmp_path / "t.vcd"
    write_vcd(vcd, b.rec, ["sck", "mosi", "miso", "cs"], start=1)
    opt = (f"spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol={mode >> 1}:cpha={mode & 1}"
           f":wordsize={bits}:bitorder={'lsb-first' if lsb else 'msb-first'}")
    assert [int(t, 16) for _, t in sigrok(vcd, opt, "spi=mosi-data")] == mosi[:4]
    assert [int(t, 16) for _, t in sigrok(vcd, opt, "spi=miso-data")] == reply[:4]
