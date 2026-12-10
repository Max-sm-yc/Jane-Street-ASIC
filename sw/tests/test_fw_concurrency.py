"""P9: two-engine demos. (1) UART RX -> chained engine -> I2C writes with no host in
the loop. (2) SPI controller and UART TX running at the same time."""
import random

import pytest

from fw_helpers import Bench, build, stim_device
from fw_models import I2cBus, I2cTarget, SpiTargetModel
from polyglot.refdec import uart_decode, uart_wave
from polyglot.trace import have_sigrok, sigrok, write_vcd

F = 60_000_000


def run_bridge():
    baud = 115_200
    bridge = build("uart_i2c_bridge.pasm", BAUD=baud, ADDR=0x50)
    i2c = build("i2c_ctrl.pasm", SCL_HZ=400_000, TLOW=12, THIGH=8)
    t = I2cTarget(0x50)
    b = Bench(n=2)
    b.ext_ui = 1 << 3
    b.devices.append(I2cBus(t))
    b.add_net("scl", lambda b: b.ext_uio & 1)
    b.add_net("sda", lambda b: b.ext_uio >> 1 & 1)
    b.add_net("rx", lambda b: b.ext_ui >> 3 & 1)
    b.load(0, bridge, rx_dest=1)                    # engine 0 RX words -> engine 1 TX path
    b.load(1, i2c, rx_ring=(0, 64))                 # ACK words collect in the RX ring
    b.host.start(0b11)
    packets = [[3, 0x10, 0x20, 0x30], [2, 0xA5, 0x00]]
    stream = [x for p in packets for x in p]
    ev, end = uart_wave(stream, F / baud, b.host.cycle + 600, gap_bits=1.0)
    b.devices.append(stim_device(ev, 11))
    # the host is idle from here on: it only advances the clock and reads results afterwards
    b.run(end - b.host.cycle + 30000)
    assert t.log == [("start",), ("addr", 0x50, 0), ("w", 0x10), ("w", 0x20), ("w", 0x30),
                     ("stop",),
                     ("start",), ("addr", 0x50, 0), ("w", 0xA5), ("w", 0x00), ("stop",)]
    assert t.rx == [0x10, 0x20, 0x30, 0xA5, 0x00]
    assert b.drain_rx(1, 7) == [0] * 7              # address + data bytes all ACKed
    assert not b.chip.wr_err
    return b


def test_uart_to_i2c_bridge_no_host():
    run_bridge()


@pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
def test_bridge_sigrok_both_sides(tmp_path):
    b = run_bridge()
    vcd = tmp_path / "br.vcd"
    write_vcd(vcd, b.rec, ["scl", "sda", "rx"], start=1)
    out = sigrok(vcd, "i2c:scl=scl:sda=sda", "i2c=data-write")
    assert [t.split(": ")[1] for _, t in out] == ["10", "20", "30", "A5", "00"]
    u = sigrok(vcd, f"uart:rx=rx:baudrate={115200 * 1e9 / F:.0f}", "uart=rx-data")
    assert [int(t, 16) for _, t in u] == [3, 0x10, 0x20, 0x30, 2, 0xA5, 0x00]


def run_spi_and_uart():
    r = random.Random(4)
    spi = build("spi_ctrl.pasm", FRAME=32, CPOL=0, CPHA=1, LSB=0, HALF=2, TICK=1)  # clk/4
    uart = build("uart_tx_line.pasm", BAUD=1_000_000)
    tx_words = [r.randrange(1 << 32) for _ in range(8)]
    peer = [r.randrange(1 << 32) for _ in range(8)]
    msg = [r.randrange(256) for _ in range(40)]
    b = Bench(n=2)
    dev = SpiTargetModel(0, 1, 32, False, peer)
    b.devices.append(dev)
    for n_, f in (("sck", lambda b: b.pin(0)), ("mosi", lambda b: b.pin(1)),
                  ("cs", lambda b: b.pin(2)), ("miso", lambda b: b.ext_ui & 1),
                  ("tx", lambda b: b.pin(14))):
        b.add_net(n_, f)
    b.load(0, spi, tx_ring=(0, 16), rx_ring=(16, 16))
    b.load(1, uart, tx_ring=(32, 64))
    b.host.start(0b11)
    b.host.tx_push(0, tx_words)
    b.host.tx_push(1, msg)
    b.run(len(msg) * 600 + 3000)
    assert dev.rx == tx_words
    assert b.drain_rx(0, 8) == peer
    got = uart_decode(b.rec.changes["tx"], 60, b.rec.end)
    assert [x for x, ok in got] == msg and all(ok for _, ok in got)
    return b, tx_words, peer, msg


def test_spi_controller_and_uart_tx_simultaneously():
    run_spi_and_uart()


@pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
def test_spi_and_uart_concurrent_sigrok(tmp_path):
    b, tx_words, peer, msg = run_spi_and_uart()
    if True:
        s = next(c for c, v in b.rec.changes["cs"] if v == 1) + 1
        vcd = tmp_path / "c.vcd"
        write_vcd(vcd, b.rec, ["sck", "mosi", "miso", "cs", "tx"], start=s)
        o = "spi:clk=sck:mosi=mosi:miso=miso:cs=cs:cpol=0:cpha=1:wordsize=32"
        assert [int(t, 16) for _, t in sigrok(vcd, o, "spi=mosi-data")] == tx_words
        assert [int(t, 16) for _, t in sigrok(vcd, o, "spi=miso-data")] == peer
        u = sigrok(vcd, f"uart:rx=tx:baudrate={1e6 * 1e9 / F:.0f}", "uart=rx-data")
        assert [int(t, 16) for _, t in u] == msg
