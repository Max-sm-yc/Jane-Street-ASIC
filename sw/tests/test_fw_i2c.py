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


RATES = {100_000: (11, 9), 400_000: (12, 8)}     # (TLOW, THIGH) ticks, see the header


def run_i2c(script, target, hz=100_000, tmo=3000, extra=0):
    tlow, thigh = RATES[hz]
    prog = build("i2c_ctrl.pasm", SCL_HZ=hz, TLOW=tlow, THIGH=thigh, TMO=tmo)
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
    assert bus.errors == [], bus.errors[:3]           # never push-pull high
    b.bus = bus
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
    acks = [t_ for _, t_ in sigrok(vcd, "i2c:scl=scl:sda=sda:address_format=shifted", "i2c=ack:nack")]
    # addr-w, data-w, addr-r, then the master ACKs byte 1 and NACKs the last one
    assert acks == ["ACK", "ACK", "ACK", "ACK", "NACK"], acks


# -- spec timing from the pin trace (NXP UM10204 Rev. 7) -----------------------------
NS = 1e9 / 60e6                       # ns per clk
# (tLOW, tHIGH, tSU;STA, tHD;STA, tSU;STO, tBUF, tSU;DAT, tHD;DAT) minimums in ns
SPEC = {100_000: (4700, 4000, 4700, 4000, 4000, 4700, 250, 0),
        400_000: (1300, 600, 600, 600, 600, 1300, 100, 0)}


def edges(rec):
    """Merged [(clk, net, value)] of scl/sda value changes (initial level is 1)."""
    ev = [(c, n, v) for n in ("scl", "sda") for c, v in rec.changes[n] if c > 0]
    return sorted(ev)


def measure(rec):
    """Min of each UM10204 timing in ns, measured on the resolved bus."""
    lv = {"scl": 1, "sda": 1}
    t_fall = t_rise = None                    # last SCL fall / rise clk
    t_start = t_stop = None
    m = {k: [] for k in ("low", "high", "su_sta", "hd_sta", "su_sto", "buf", "su_dat", "hd_dat")}
    pend_dat = None                           # SDA change clk waiting for the next SCL rise
    for c, n, v in edges(rec):
        if n == "scl":
            if v == 1:
                if t_fall is not None:
                    m["low"].append(c - t_fall)
                t_rise = c
                if pend_dat is not None:
                    m["su_dat"].append(c - pend_dat)
                    pend_dat = None
            else:
                if t_rise is not None:
                    m["high"].append(c - t_rise)
                if t_start is not None:
                    m["hd_sta"].append(c - t_start)
                    t_start = None
                t_fall = c
        else:                                  # sda
            if lv["scl"]:
                if v == 0:                     # START
                    if t_stop is not None:
                        m["buf"].append(c - t_stop)
                    if t_rise is not None:
                        m["su_sta"].append(c - t_rise)
                    t_start = c
                else:                          # STOP
                    m["su_sto"].append(c - t_rise)
                    t_stop = c
            else:
                m["hd_dat"].append(c - t_fall)
                pend_dat = c
        lv[n] = v
    return {k: min(v) * NS for k, v in m.items() if v}


def spec_script():
    return [cmd(START), cmd(WRITE, 0x50 << 1), cmd(WRITE, 0xA5), cmd(START),
            cmd(WRITE, 0x50 << 1 | 1), cmd(RACK), cmd(RNACK), cmd(STOP),
            cmd(START), cmd(WRITE, 0x50 << 1), cmd(WRITE, 0x3C), cmd(STOP)]


@pytest.mark.parametrize("hz", [100_000, 400_000])
def test_timing_meets_um10204(hz):
    t = I2cTarget(0x50, tx_data=[0x11, 0x22])
    b, prog, resp = run_i2c(spec_script(), t, hz)
    assert resp == [0, 0, 0, 0x11, 0x22, 0, 0]
    m = measure(b.rec)
    tlow, thigh, su_sta, hd_sta, su_sto, buf, su_dat, hd_dat = SPEC[hz]
    assert m["low"] >= tlow, m
    assert m["high"] >= thigh, m
    assert m["su_sta"] >= su_sta, m
    assert m["hd_sta"] >= hd_sta, m
    assert m["su_sto"] >= su_sto, m
    assert m["buf"] >= buf, m
    assert m["su_dat"] >= su_dat, m
    assert m["hd_dat"] >= hd_dat, m
    # the nominal rate is not exceeded: shortest SCL period (rise to rise)
    p = min(periods(b.rec)) * NS
    assert p >= 1e9 / hz * 0.999, (p, hz)
    print(hz, {k: round(v) for k, v in m.items()}, round(p))


@pytest.mark.parametrize("hz", [100_000, 400_000])
def test_sda_stable_while_scl_high(hz):
    """SDA changes while SCL is high only as START (fall) or STOP (rise), and
    those are exactly the events the target saw."""
    t = I2cTarget(0x50, tx_data=[0x11, 0x22])
    b, prog, resp = run_i2c(spec_script(), t, hz)
    scl = b.rec
    kinds = []
    for c, v in [x for x in scl.changes["sda"] if x[0] > 0]:
        if scl.level_at("scl", c):
            kinds.append("start" if v == 0 else "stop")
    seen = [e[0] for e in t.log if e[0] in ("start", "stop")]
    assert kinds == seen == ["start", "start", "stop", "start", "stop"]
    # and SCL never changes while SDA is mid-transition: no SDA edge in the clk of an SCL edge
    sc = {c for c, _ in scl.changes["scl"] if c > 0}
    assert not [c for c, _ in scl.changes["sda"] if c in sc and c > 0]


def test_stretch_at_400k():
    stretch = 200                                    # clks (3.3 us): about 2 low phases
    t = I2cTarget(0x50, stretch=stretch)
    script = [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x77), cmd(STOP)]
    b, prog, resp = run_i2c(script, t, 400_000, extra=6 * stretch)
    assert resp == [0, 0] and t.rx == [0x77]
    assert max(periods(b.rec)) >= 150 + stretch - 15


def test_stretch_after_address_byte_only():
    stretch = 600
    t = I2cTarget(0x50, stretch=stretch, stretch_on="addr")
    script = [cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x11), cmd(WRITE, 0x22), cmd(STOP)]
    b, prog, resp = run_i2c(script, t, extra=4 * stretch)
    assert resp == [0, 0, 0] and t.rx == [0x11, 0x22]
    long = [x for x in periods(b.rec) if x > 600 + stretch - 30]
    assert len(long) == 1                            # only the address ACK clock stretched
