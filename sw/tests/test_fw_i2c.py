"""P9: I2C controller firmware (open drain via PINDIRS, clock stretching with a
WAIT+TMR timeout) against a Python target on a wired-AND bus and sigrok's i2c."""
import pytest

from fw_helpers import Bench, build
from fw_models import I2cBus, I2cTarget
from polyglot.trace import have_sigrok, sigrok, write_vcd

START, WRITE, RACK, RNACK, STOP = 0, 1, 2, 3, 4
ERR = 0xFFFFFFFF
needs_sigrok = pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")


def cmd(c, byte=0):
    return c << 8 | byte


def run_i2c(script, target, hz=100_000, half=10, tmo=3000, extra=0):
    prog = build("i2c_ctrl.pasm", SCL_HZ=hz, HALF=half, TMO=tmo)
    b = Bench()
    bus = I2cBus(target)
    b.devices.append(bus)
    b.add_net("scl", lambda b: bus.scl)
    b.add_net("sda", lambda b: bus.sda)
    b.load(0, prog, tx_ring=(0, 64), rx_ring=(64, 64))
    b.host.start(1)
    b.host.tx_push(0, script)
    nresp = sum(1 for w in script if w >> 8 in (WRITE, RACK, RNACK))
    period = 60e6 / hz
    b.run(len(script) * 10 * period * 1.1 + extra + 3000)
    resp = b.drain_rx(0, nresp)
    assert not b.chip.wr_err
    return b, prog, resp


def periods(rec, name="scl"):
    ups = [c for c, v in rec.changes[name] if v == 1]
    return [b - a for a, b in zip(ups, ups[1:])]


@pytest.mark.parametrize("hz", [100_000, 400_000])
def test_write_transaction(hz):
    t = I2cTarget(0x50)
    script = [cmd(START), cmd(WRITE, 0x50 << 1), cmd(WRITE, 0x12), cmd(WRITE, 0xFF),
              cmd(WRITE, 0x00), cmd(STOP)]
    b, prog, resp = run_i2c(script, t, hz)
    assert resp == [0, 0, 0, 0]
    assert t.log == [("start",), ("addr", 0x50, 0), ("w", 0x12), ("w", 0xFF), ("w", 0),
                     ("stop",)]
    # SCL period of the data bits: within 4 % of nominal and never faster than nominal
    nominal = 60e6 / hz
    p = sorted(periods(b.rec))
    mid = p[len(p) // 2]
    assert nominal * 0.995 <= mid <= nominal * 1.04, (mid, nominal)


@pytest.mark.parametrize("hz", [100_000, 400_000])
def test_read_transaction(hz):
    t = I2cTarget(0x3C, tx_data=[0xDE, 0xAD, 0x00, 0xFF])
    script = [cmd(START), cmd(WRITE, 0x3C << 1 | 1), cmd(RACK), cmd(RACK), cmd(RACK),
              cmd(RNACK), cmd(STOP)]
    b, prog, resp = run_i2c(script, t, hz)
    assert resp == [0, 0xDE, 0xAD, 0x00, 0xFF]
    assert t.log == [("start",), ("addr", 0x3C, 1), ("r", 0xDE), ("r", 0xAD), ("r", 0),
                     ("r", 0xFF), ("stop",)]


def test_repeated_start_register_read():
    t = I2cTarget(0x68, tx_data=[0x5A])
    script = [cmd(START), cmd(WRITE, 0x68 << 1), cmd(WRITE, 0x75),
              cmd(START), cmd(WRITE, 0x68 << 1 | 1), cmd(RNACK), cmd(STOP)]
    b, prog, resp = run_i2c(script, t)
    assert resp == [0, 0, 0, 0x5A]
    assert t.log == [("start",), ("addr", 0x68, 0), ("w", 0x75), ("start",),
                     ("addr", 0x68, 1), ("r", 0x5A), ("stop",)]


def test_nack_on_address_and_data():
    t = I2cTarget(0x20, nack_data_after=1)
    b, prog, resp = run_i2c([cmd(START), cmd(WRITE, 0x21 << 1), cmd(STOP)], t)
    assert resp == [1] and t.log == [("start",), ("stop",)]      # wrong address: NACK
    t = I2cTarget(0x20, nack_data_after=1)
    script = [cmd(START), cmd(WRITE, 0x40), cmd(WRITE, 1), cmd(WRITE, 2), cmd(STOP)]
    b, prog, resp = run_i2c(script, t)
    assert resp == [0, 0, 1]                                     # 2nd data byte NACKed


def test_clock_stretching():
    stretch = 400                                    # clks the target holds SCL low
    t = I2cTarget(0x50, stretch=stretch)
    script = [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x77), cmd(STOP)]
    b, prog, resp = run_i2c(script, t, extra=3 * stretch)
    assert resp == [0, 0] and t.rx == [0x77]
    p = periods(b.rec)
    assert max(p) >= 600 + stretch - 20              # some SCL period was stretched


def test_clock_stretch_timeout_reports_bus_error():
    # TMO 40 ticks * 30 clks = 1200 clks < the 4000-clk stretch
    t = I2cTarget(0x50, stretch=4000)
    script = [cmd(START), cmd(WRITE, 0xA0), cmd(STOP)]
    b, prog, resp = run_i2c(script, t, tmo=40, extra=6000)
    assert resp[0] == ERR
    assert t.pull_scl == 0                           # target let go eventually
    assert b.chip.engines[0].snapshot()["pc"] < 40   # back in the command loop


@needs_sigrok
@pytest.mark.parametrize("hz", [100_000, 400_000])
def test_i2c_sigrok(tmp_path, hz):
    t = I2cTarget(0x50, tx_data=[0x11, 0x22])
    script = [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x07), cmd(START),
              cmd(WRITE, 0xA1), cmd(RACK), cmd(RNACK), cmd(STOP)]
    b, prog, resp = run_i2c(script, t, hz)
    vcd = tmp_path / "i2c.vcd"
    write_vcd(vcd, b.rec, ["scl", "sda"])
    out = sigrok(vcd, "i2c:scl=scl:sda=sda:address_format=shifted",
                 "i2c=start:repeat-start:stop:address-read:address-write:data-read:data-write")
    got = [(a, v) for a, v in (t_.split(": ") if ": " in t_ else (t_, "") for _, t_ in out)
           if a not in ("Write", "Read")]          # bare R/W markers next to the address
    assert got == [("Start", ""), ("Address write", "50"), ("Data write", "07"),
                   ("Start repeat", ""), ("Address read", "50"), ("Data read", "11"),
                   ("Data read", "22"), ("Stop", "")], got
