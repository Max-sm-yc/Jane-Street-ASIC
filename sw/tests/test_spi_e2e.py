"""P7c end to end: everything over the SPI pins."""
from dataclasses import replace
from pathlib import Path

import pytest

from polyglot.asm import assemble
from polyglot.host import SpiHost
from spi_helpers import NS, make

FW = Path(__file__).resolve().parents[1] / "firmware"
BIT = 60   # clks per bit at 1 Mbaud, 60 MHz


def uart_wave(data, start, gap=2):
    """cycle -> line level for 8N1 LSB-first bytes starting at clk ``start``."""
    level = {}
    t = start
    for b in data:
        bits = [0] + [b >> i & 1 for i in range(8)] + [1] * gap
        for k, v in enumerate(bits):
            level[t + k * BIT] = v
        t += len(bits) * BIT
    return level, t


def decode_uart(samples, bit_clks=BIT):
    """samples: list of line levels per clk. Returns decoded bytes (8N1, LSB first)."""
    out, i = [], 0
    while i < len(samples):
        if samples[i] == 0 and i and samples[i - 1] == 1:   # idle high -> start bit
            mid = i + bit_clks // 2
            byte = sum(samples[mid + (k + 1) * bit_clks] << k for k in range(8))
            assert samples[mid + 9 * bit_clks] == 1, "stop bit"
            out.append(byte)
            i += 9 * bit_clks
        else:
            i += 1
    return out


def uart_tx_from_trace(trace, bit=4):
    return decode_uart([(t[0] >> bit) & 1 for t in trace])


@NS
@pytest.mark.parametrize("div", [4, 8])
def test_uart_tx_load_configure_start_run_over_spi(n, div):
    prog = assemble((FW / "uart_tx.pasm").read_text())
    c, h = make(n, div)
    h.trace = []
    h.load_program(0, prog.words)
    h.configure(0, replace(prog.config, fifo_depth=4))  # the host pushes 4 words at once
    h.start(1)
    h.tx_push(0, [0x55, 0x41, 0x00, 0xFF])
    h.idle(4 * 11 * BIT)
    assert not c.wr_err
    assert uart_tx_from_trace(h.trace) == [0x55, 0x41, 0x00, 0xFF]


@NS
def test_two_engine_uart_bridge_over_spi_with_tx_ring(n):
    rx = assemble((FW / "uart_rx.pasm").read_text())
    tx = assemble((FW / "uart_tx.pasm").read_text())
    c, h = make(n, 4)
    h.trace = []
    msg = [0x48, 0x65, 0x6C, 0x6C, 0x6F, 0x80, 0x01, 0xA5]
    line = [1]
    h.load_program(0, rx.words)
    h.load_program(1, tx.words)
    h.configure(0, rx.config)
    h.configure(1, tx.config)
    h.set_ring(1, "tx", 100, 16)         # engine 1 TX ring
    h.set_rx_dest(0, 1)                  # engine 0 RX words -> engine 1 TX ring
    h.start(0b11)
    t0 = h.cycle + 600
    levels, t_end = uart_wave(msg, t0)

    def drive(cyc):
        if cyc in levels:
            line[0] = levels[cyc]
        return line[0] << 3, 0
    h.drive = drive
    # SPI traffic keeps flowing while the bridge runs (read registers and DMEM)
    while h.cycle < t_end + 20 * BIT:
        h.read_reg(0x100 + 0x78)         # engine 0 PC
        assert h.read_reg(0x00) == 0x504C5947
    assert not c.wr_err
    assert c.snapshot()["rx_dest"][0] == 1
    assert uart_tx_from_trace(h.trace) == msg
    ring = c.dmem.tx[1]       # words really went through engine 1's TX ring, not the FIFO
    assert ring.size == 16 and ring.tail == len(msg) % 16 and ring.head == ring.tail
    # the bridge ran with no host data movement: nothing in either host FIFO
    assert not c.engines[0].rx_fifo and not c.host_ovf[1]
