"""P9: 1-Wire controller firmware (standard speed) against a Python slave and
sigrok's onewire_link decoder."""
import pytest

from fw_helpers import Bench, build
from fw_models import OneWireSlave, PulledUpLine
from polyglot.crc import CRC8_MAXIM, crc_bytes
from polyglot.trace import F_CLK, have_sigrok, sigrok, write_vcd

RESET, WRITE8, READ8, WRITE1, READ1 = 0, 1, 2, 3, 4
US = F_CLK // 1_000_000
needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


def make_rom():
    body = bytes([0x28, 0x11, 0x22, 0x33, 0x44, 0x55, 0x66])
    return body + bytes([crc_bytes(CRC8_MAXIM, body)])


def cmd(c, byte=0):
    return c << 8 | byte


def run_ow(script, slave, total_us):
    prog = build("onewire_ctrl.pasm")
    b = Bench()
    b.devices.append(slave)
    b.add_net("dq", lambda b: slave.bus)
    b.load(0, prog, tx_ring=(0, 32), rx_ring=(32, 32))
    b.host.start(1)
    b.host.tx_push(0, script)
    nresp = sum(1 for w in script if w >> 8 in (RESET, READ8, READ1))
    b.run(total_us * US + 4000)
    resp = b.drain_rx(0, nresp)
    assert not b.chip.wr_err
    return b, prog, resp


def lows(rec):
    """[(fall_clk, rise_clk)] of every low pulse on dq."""
    ch = rec.changes["dq"]
    out = []
    for (c0, v0), (c1, v1) in zip(ch, ch[1:]):
        if v0 == 0 and v1 == 1:
            out.append((c0, c1))
    return out


def test_read_rom_with_crc():
    rom = make_rom()
    s = OneWireSlave(rom)
    script = [cmd(RESET), cmd(WRITE8, 0x33)] + [cmd(READ8)] * 8
    b, prog, resp = run_ow(script, s, 960 + 9 * 8 * 70 + 200)
    assert resp[0] == 0                       # presence
    got = bytes(resp[1:])
    assert got == rom and s.commands == [0x33]
    assert crc_bytes(CRC8_MAXIM, got[:7]) == got[7]
    # reset pulse and slot timing from the trace
    lw = [(f, r) for f, r in lows(b.rec)]
    reset = lw[0]
    assert abs((reset[1] - reset[0]) / US - 490) <= 8
    # write-1 / write-0 low times within spec (1-15 us and 60-120 us), 70 us slots
    cmd_slots = [x for x in lw if x[0] > reset[1] + 300 * US][:8]
    for k, (f, r) in enumerate(cmd_slots):
        bit = 0x33 >> k & 1
        d = (r - f) / US
        assert (1 <= d <= 15) if bit else (60 <= d <= 120), (k, d)


def test_no_device_reports_absent():
    b, prog, resp = run_ow([cmd(RESET)], PulledUpLine(), 960 + 100)
    assert resp == [1]


def test_bit_commands_round_trip():
    rom = make_rom()
    s = OneWireSlave(rom)
    script = [cmd(RESET)]
    script += [cmd(WRITE1, 1), cmd(WRITE1, 1), cmd(WRITE1, 0), cmd(WRITE1, 0),
               cmd(WRITE1, 1), cmd(WRITE1, 1), cmd(WRITE1, 0), cmd(WRITE1, 0)]   # 0x33 bitwise
    script += [cmd(READ1)] * 8
    b, prog, resp = run_ow(script, s, 960 + 16 * 70 + 200)
    assert resp[0] == 0 and s.commands == [0x33]
    assert sum(v << i for i, v in enumerate(resp[1:])) == rom[0]
    assert all(v in (0, 1) for v in resp[1:])


@needs_sigrok
def test_onewire_sigrok(tmp_path):
    rom = make_rom()
    s = OneWireSlave(rom)
    script = [cmd(RESET), cmd(WRITE8, 0x33)] + [cmd(READ8)] * 3
    b, prog, resp = run_ow(script, s, 960 + 4 * 8 * 70 + 200)
    vcd = tmp_path / "ow.vcd"
    write_vcd(vcd, b.rec, ["dq"], real=True, start=next(c for c, v in b.rec.changes["dq"]
                                                        if v == 0) - 600)
    out = sigrok(vcd, "onewire_link:owr=dq", "onewire_link=bit:reset:presence", downsample=10)
    texts = [t for _, t in out]
    assert "Reset" in texts and "Slave presence detected" in texts, texts[:5]
    bits = [int(t.split()[-1]) for t in texts if t.startswith("Bit")]
    # 8 command bits (0x33 LSB first) then 24 data bits (rom[0:3] LSB first)
    exp = [0x33 >> i & 1 for i in range(8)] + [rom[k] >> i & 1 for k in range(3)
                                              for i in range(8)]
    assert bits == exp, (bits, exp)
