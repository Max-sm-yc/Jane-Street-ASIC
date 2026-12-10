"""P7c: register map (exact values in docs/host.md), config rules, W1C, STATUS."""
import dataclasses

import pytest

from polyglot import regmap as rm
from polyglot.chip import Chip
from polyglot.coder import CoderConfig, Enc
from polyglot.crc import CRC16_USB, CRC32_ETH, CRC5_USB
from polyglot.engine import EngineConfig
from spi_helpers import NS, eng_base, make

# reset values of every engine register (offset name -> value), N independent
RESET = {"DIV": 1, "PIN_IN": 0, "PIN_OUT": 0, "PIN_SET": 0, "PIN_SIDE": 0, "SHIFT": 0x00202003,
         "FIFO": 4, "RESYNC": 0, "CODER_TX": 0, "CODER_RX": 0,
         "CRC_A_CTL": 0x20, "CRC_A_POLY": 0, "CRC_A_INIT": 0, "CRC_A_XOROUT": 0,
         "CRC_A_RESIDUE": 0, "CRC_B_CTL": 0x20, "CRC_B_POLY": 0, "CRC_B_INIT": 0,
         "CRC_B_XOROUT": 0, "CRC_B_RESIDUE": 0, "WRAP": 0xFF00,
         "TX_RING_BASE": 0, "TX_RING_SIZE": 0, "TX_RING_HEAD": 0, "TX_RING_TAIL": 0,
         "RX_RING_BASE": 0, "RX_RING_SIZE": 0, "RX_RING_HEAD": 0, "RX_RING_TAIL": 0,
         "RX_DEST": 0xF, "PC": 0, "FLAGS": 0, "STATE": 0, "TX_RING_COUNT": 0, "RX_RING_COUNT": 0}


def test_reset_value_table_covers_every_register():
    assert set(RESET) == set(rm.E_REGS)
    assert len(set(rm.E_REGS.values())) == len(rm.E_REGS)
    assert all(v % 4 == 0 for v in rm.E_REGS.values())


@NS
def test_every_register_reads_its_reset_value_over_spi(n):
    c, h = make(n)
    assert h.read_reg(0x00) == rm.ID and h.read_reg(0x04) == rm.VERSION
    assert h.read_reg(0x08) == n << 8       # nothing running, nothing exec-pending
    for g in (0x0C, 0x10, 0x14, 0x18, 0x1C):
        assert h.read_reg(g) == 0, hex(g)
    for e in range(n):
        for name, off in rm.E_REGS.items():
            assert h.read_reg(eng_base(e) + off) == RESET[name], (e, name)


def test_unmapped_addresses_read_zero_and_writes_set_wr_err():
    c, h = make(2)
    for a in (0x0020, 0x0300, 0x0F00, 0x1000, 0x0190, 0x01FC):  # hole, no engine, bad block
        assert h.read_reg(a) == 0, hex(a)
    assert not c.wr_err
    for a in (0x0020, 0x0300, 0x1100):
        c2, h2 = make(2)
        h2.write_reg(a, 1)
        assert c2.wr_err, hex(a)


def test_read_ignores_address_low_bits():
    c, h = make()
    assert h.read_reg(0x0001) == rm.ID and h.read_reg(0x0007) == rm.VERSION


PATTERN = {
    "DIV": (0x00AB1234, dict(div_int=0x1234, div_frac=0xAB)),
    "PIN_IN": (0x0A05, dict(in_base=5, jmp_pin=10)),
    "PIN_OUT": (0x1003, dict(out_base=3, out_count=16)),
    "PIN_SET": (0x0509, dict(set_base=9, set_count=5)),
    "PIN_SIDE": (0x020E, dict(side_base=14, side_count=2)),
    "SHIFT": (0x0010050C, dict(in_shift_right=False, out_shift_right=False, autopush=True,
                                 autopull=True, push_thresh=5, pull_thresh=16)),
    "FIFO": (2, dict(fifo_depth=2)),
    "RESYNC": (0x13, dict(resync=0x13)),
    "WRAP": (0x0001_0A03, dict(wrap_bottom=3, wrap_top=10, wrap_en=True)),
}


@NS
@pytest.mark.parametrize("name", list(PATTERN))
def test_config_register_roundtrip_and_effect(n, name):
    val, fields = PATTERN[name]
    c, h = make(n)
    e = n - 1
    h.write_reg(eng_base(e) + rm.E_REGS[name], val)
    assert not c.wr_err
    assert h.read_reg(eng_base(e) + rm.E_REGS[name]) == val
    for f, v in fields.items():
        assert getattr(c.engines[e].cfg, f) == v
    other = c.engines[0].cfg if e else c.engines[1].cfg
    assert other == EngineConfig()          # other engines untouched


def test_coder_and_crc_registers_roundtrip():
    c, h = make()
    b = eng_base(0)
    tx = CoderConfig(stuff_len=6, enc=Enc.NRZI, diff=True, idle=1)
    h.write_reg(b + rm.E_REGS["CODER_TX"], tx.to_cfg())
    h.write_reg(b + rm.E_REGS["CODER_RX"], 0x2)
    assert c.engines[0].cfg.coder_tx == tx
    assert h.read_reg(b + rm.E_REGS["CODER_TX"]) == tx.to_cfg()
    assert c.engines[0].line.tx_imm == tx.to_cfg()       # live state reloaded
    h.configure(0, dataclasses.replace(EngineConfig(), crc_a=CRC32_ETH, crc_b=CRC5_USB))
    assert c.engines[0].cfg.crc_a == CRC32_ETH and c.engines[0].cfg.crc_b == CRC5_USB
    assert h.read_reg(b + rm.E_REGS["CRC_A_POLY"]) == 0x04C11DB7
    assert h.read_reg(b + rm.E_REGS["CRC_B_CTL"]) == 5 | 1 << 8 | 1 << 9
    assert c.engines[0]._crcs[0].raw == 0xFFFFFFFF and c.engines[0]._crcs[1].raw == 0x1F


def test_crc_raw_registers_keep_bits_across_width_changes():
    c, h = make()
    b = eng_base(0)
    h.write_reg(b + rm.E_REGS["CRC_A_POLY"], 0x04C11DB7)
    h.write_reg(b + rm.E_REGS["CRC_A_CTL"], 8)          # width 8: the cfg masks the poly
    assert c.engines[0].cfg.crc_a.poly == 0xB7
    assert h.read_reg(b + rm.E_REGS["CRC_A_POLY"]) == 0x04C11DB7   # raw register kept
    h.write_reg(b + rm.E_REGS["CRC_A_CTL"], 32)
    assert c.engines[0].cfg.crc_a.poly == 0x04C11DB7


@pytest.mark.parametrize("name,val", [
    ("FIFO", 3), ("FIFO", 0), ("SHIFT", 0), ("SHIFT", 0x2000 | 0x210000 | 0x40 << 16),
    ("PIN_OUT", 17 << 8), ("PIN_SET", 20 << 8), ("CODER_TX", 0x800), ("CODER_TX", 0xF),
    ("CODER_RX", 0x1000), ("CRC_A_CTL", 0), ("CRC_B_CTL", 33), ("RX_DEST", 0),
    ("RX_DEST", 5), ("TX_RING_SIZE", 513), ("RX_RING_BASE", 600),
])
def test_invalid_values_are_ignored_with_wr_err(name, val):
    c, h = make()
    before = c.engines[0].cfg
    h.write_reg(eng_base(0) + rm.E_REGS[name], val)
    assert c.wr_err
    assert c.engines[0].cfg == before
    assert h.read_reg(eng_base(0) + rm.E_REGS[name]) == RESET[name]


def test_read_only_registers_ignore_writes_and_set_wr_err():
    c, h = make()
    for name in sorted(rm.RO):
        c.wr_err = False
        h.write_reg(eng_base(1) + rm.E_REGS[name], 0xFFFFFFFF)
        assert c.wr_err, name
        assert h.read_reg(eng_base(1) + rm.E_REGS[name]) == 0, name
    for g in (0x00, 0x04, 0x08, 0x18):
        c.wr_err = False
        h.write_reg(g, 0xFFFFFFFF)
        assert c.wr_err, g


def test_config_while_running_ignored_with_wr_err_except_allowed_ones():
    c, h = make()
    h.start(1)
    b = eng_base(0)
    for name in ("DIV", "SHIFT", "CODER_TX", "CRC_A_POLY", "WRAP", "RX_DEST", "TX_RING_SIZE"):
        c.wr_err = False
        h.write_reg(b + rm.E_REGS[name], 3)
        assert c.wr_err, name
        assert h.read_reg(b + rm.E_REGS[name]) == RESET[name]
    h.write_reg(0x10, 0x81)          # irq_out_mask works while running
    assert c.irq_out_mask == 0x81
    assert h.read_reg(b + rm.E_REGS["STATE"]) & 1 == 1       # ring/pointer reads work
    c.engines[0].flags["line_err"] = True
    h.write_reg(b + rm.E_REGS["FLAGS"], 1 << 3)               # W1C works while running
    assert not c.engines[0].flags["line_err"]
    h.halt(1)
    h.write_reg(b + rm.E_REGS["DIV"], 7)
    assert c.engines[0].cfg.div_int == 7


def test_irq_flags_w1c_and_irq_out_pin():
    c, h = make()
    c.irq_flags = 0b1011
    assert h.read_reg(0x0C) == 0b1011
    h.write_reg(0x0C, 0b0011)
    assert c.irq_flags == 0b1000 and h.read_reg(0x0C) == 0b1000
    h.write_reg(0x10, 0x08)
    h.idle(2)
    assert c.uo_out >> 6 & 1 == 1          # IRQ_OUT = flags & mask
    h.write_reg(0x0C, 0xFF)
    h.idle(2)
    assert c.uo_out >> 6 & 1 == 0 and c.irq_flags == 0


def test_status_word_layout_and_err_flags_w1c():
    c, h = make(3)
    c.wr_err = True
    c.hostq_ovf = True
    c.host_ovf[1] = True
    c.host_unf[2] = True
    c.engines[2].flags["overflow"] = True
    c.engines[0].flags["line_ovf"] = True
    c.irq_flags = 0x5A
    c.engines[1].running = True
    st = h.status()
    assert st & 0xF == 0b010                       # running
    assert st >> 4 & 0xF == 0b0010                 # host_ovf
    assert st >> 8 & 0xF == 0b0100                 # host_unf
    assert st >> 12 & 0xF == 0b0101                # line_ovf | overflow per engine
    assert st >> 16 & 0xFF == 0x5A                 # irq flags
    assert st >> 24 & 1 and st >> 25 & 1           # wr_err, hostq_ovf
    assert h.read_reg(0x18) == st
    assert h.read_reg(0x14) == st & (0xFFF0 | 3 << 24)
    h.write_reg(0x14, 0xFFFFFFFF)                  # W1C; eng_ovf bits are read-only views
    err = h.read_reg(0x14)
    assert err == 0b0101 << 12
    assert not c.wr_err and not any(c.host_ovf) and not any(c.host_unf)
    c.engines[0].flags["line_ovf"] = c.engines[2].flags["overflow"] = False
    assert h.read_reg(0x14) == 0


def test_status_command_reflects_wr_err():
    c, h = make()
    assert h.status() >> 24 & 1 == 0
    h.write_reg(0x18, 1)                           # RO write
    assert h.status() >> 24 & 1 == 1


@NS
def test_spi_configure_equals_constructor_config(n):
    from polyglot.crc import CRC16_USB
    cfgs = [EngineConfig(div_int=30, div_frac=17, out_base=14, out_count=1, set_base=14,
                         set_count=1, in_base=11, push_thresh=8, autopush=True, fifo_depth=2,
                         side_count=2, side_base=3, crc_a=CRC16_USB, crc_b=CRC5_USB,
                         coder_tx=CoderConfig(stuff_len=5, enc=Enc.NRZI),
                         coder_rx=CoderConfig(enc=Enc.MANCH, manch_inv=True), resync=1,
                         wrap_bottom=4, wrap_top=9, wrap_en=True)
            for _ in range(n)]
    ref = Chip(cfgs, n_engines=n)
    c, h = make(n)
    for e in range(n):
        h.configure(e, cfgs[e])
    assert not c.wr_err
    for e in range(n):
        assert c.engines[e].cfg == cfgs[e]
        assert c.engines[e].snapshot() == ref.engines[e].snapshot()   # every derived field
        for off in rm.E_REGS.values():
            assert ref.regmap.read(eng_base(e) + off) == c.regmap.read(eng_base(e) + off)
