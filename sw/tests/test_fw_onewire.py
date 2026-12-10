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
    nresp = sum(1 for w in script if w >> 8 in (RESET, READ8, READ1, 6))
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


CRC_RESET, CRC_STATUS = 5, 6


def rom_crc_script():
    return ([cmd(RESET), cmd(WRITE8, 0x33), cmd(CRC_RESET)] + [cmd(READ8)] * 8
            + [cmd(CRC_STATUS)])


def test_onchip_crc_good_rom():
    s = OneWireSlave(make_rom())
    b, prog, resp = run_ow(rom_crc_script(), s, 960 + 9 * 8 * 70 + 300)
    assert bytes(resp[1:9]) == make_rom()
    assert resp[9] == 1                       # CRC_OK from the chip's CRC unit
    assert prog.config.crc_a == CRC8_MAXIM    # bank A loaded from the config


@pytest.mark.parametrize("bad", [0, 3, 7])
def test_onchip_crc_corrupt_rom(bad):
    rom = bytearray(make_rom())
    rom[bad] ^= 0x10                          # flip one bit in a body byte / the crc byte
    s = OneWireSlave(bytes(rom))
    b, prog, resp = run_ow(rom_crc_script(), s, 960 + 9 * 8 * 70 + 300)
    assert bytes(resp[1:9]) == bytes(rom)
    assert resp[9] == 0


def test_crc_reset_restarts_check():
    """CRC_STATUS covers only the bits read since the last CRC_RESET."""
    s = OneWireSlave(make_rom())
    script = [cmd(RESET), cmd(WRITE8, 0x33), cmd(READ1), cmd(CRC_RESET)] + [cmd(READ8)] * 7 \
        + [cmd(CRC_STATUS)]
    # reading from bit 1 on does not give a valid ROM frame -> not ok
    b, prog, resp = run_ow(script, s, 960 + 8 * 8 * 70 + 300)
    assert resp[-1] == 0


def test_slot_timing_from_trace():
    rom = make_rom()
    s = OneWireSlave(rom)
    script = [cmd(RESET), cmd(WRITE8, 0x00)] + [cmd(READ8)] * 2
    s.commands = []
    b, prog, resp = run_ow(script, s, 960 + 3 * 8 * 70 + 200)
    lw = lows(b.rec)
    reset = lw[0]
    slots = [x for x in lw if x[0] > reset[1] + 300 * US]
    writes = slots[:8]                         # write-0 slots
    for (f, r), nxt in zip(writes[:7], slots[1:8]):
        assert 60 <= (r - f) / US <= 64        # tLOW0 60..120, near the minimum
        assert (nxt[0] - r) / US >= 9.5        # recovery ~10 us
        assert 69 <= (nxt[0] - f) / US <= 75   # slot >= 60 us (about 73)
    reads = slots[8:8 + 16]
    for (f, r), nxt in zip(reads, slots[9:]):
        assert 5 <= (r - f) / US <= 8          # master low: 1..15 us
        assert 60 <= (nxt[0] - f) / US <= 90   # slot >= 60 us (byte gaps include the push)


@pytest.mark.parametrize("hold, expect", [(14, 0), (4, 1)])
def test_read_sample_window(hold, expect):
    """The master samples after releasing (>~7 us) and before 15 us: a device
    holding the line for 14 us reads 0, one that lets go after 4 us reads 1."""
    rom = bytes([0x00] * 8)                   # every ROM bit is 0
    s = OneWireSlave(rom, hold_us=hold)
    b, prog, resp = run_ow([cmd(RESET), cmd(WRITE8, 0x33), cmd(READ1)], s, 960 + 9 * 70 + 200)
    assert resp[1] == expect
