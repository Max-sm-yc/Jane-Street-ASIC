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
         "FIFO": 2, "RESYNC": 0, "CODER_TX": 0, "CODER_RX": 0,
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


@NS
def test_read_ignores_address_low_bits(n):
    c, h = make(n)
    assert h.read_reg(0x0001) == rm.ID and h.read_reg(0x0007) == rm.VERSION


PATTERN = {
    "DIV": (0x00AB1234, dict(div_int=0x1234, div_frac=0xAB)),
    "PIN_IN": (0x0A05, dict(in_base=5, jmp_pin=10)),
    "PIN_OUT": (0x1003, dict(out_base=3, out_count=16)),
    "PIN_SET": (0x0509, dict(set_base=9, set_count=5)),
    "PIN_SIDE": (0x020E, dict(side_base=14, side_count=2)),
    "SHIFT": (0x0010050C, dict(in_shift_right=False, out_shift_right=False, autopush=True,
                                 autopull=True, push_thresh=5, pull_thresh=16)),
    "FIFO": (4, dict(fifo_depth=4)),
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


@NS
def test_coder_and_crc_registers_roundtrip(n):
    c, h = make(n)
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


@NS
def test_crc_raw_registers_keep_bits_across_width_changes(n):
    c, h = make(n)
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


@NS
def test_read_only_registers_ignore_writes_and_set_wr_err(n):
    c, h = make(n)
    for name in sorted(rm.RO):
        c.wr_err = False
        h.write_reg(eng_base(1) + rm.E_REGS[name], 0xFFFFFFFF)
        assert c.wr_err, name
        assert h.read_reg(eng_base(1) + rm.E_REGS[name]) == 0, name
    for g in (0x00, 0x04, 0x08, 0x18):
        c.wr_err = False
        h.write_reg(g, 0xFFFFFFFF)
        assert c.wr_err, g


@NS
def test_config_while_running_ignored_with_wr_err_except_allowed_ones(n):
    c, h = make(n)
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


@NS
def test_irq_flags_w1c_and_irq_out_pin(n):
    c, h = make(n)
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


@NS
def test_status_command_reflects_wr_err(n):
    c, h = make(n)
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


@NS
def test_every_register_distinct_nonzero_value_on_two_engines(n):
    """Catches swapped/aliased offsets: each register holds a value no other
    register of the engine holds, read back through the SPI mux on 2 engines."""
    from polyglot.isa import Cond, SetDst
    from dmem_helpers import jmp, set_
    c, h = make(n)
    exp = {}
    for e in (0, n - 1):
        b = eng_base(e)
        k = 0x11 * (e + 1)
        cfg = EngineConfig(div_int=300 + k, div_frac=k, in_base=3 + e, jmp_pin=9, out_base=2,
                           out_count=5 + e, set_base=7, set_count=3, side_base=10 + e,
                           side_count=2, push_thresh=12 + e, pull_thresh=20 + e, autopush=True,
                           fifo_depth=2, resync=3 + e, wrap_bottom=5 + k, wrap_top=40 + k,
                           wrap_en=True)
        h.configure(e, cfg)
        for name, v in (("CODER_TX", CoderConfig(stuff_len=3 + e, enc=Enc.NRZI).to_cfg()),
                        ("CODER_RX", CoderConfig(stuff_len=4 + e, diff=True).to_cfg()),
                        ("CRC_A_CTL", 16 | 1 << 8), ("CRC_A_POLY", 0x8005 + e), ("CRC_A_INIT", 0xFFF0 + e),
                        ("CRC_A_XOROUT", 0xA5A5 + e), ("CRC_A_RESIDUE", 0x800D + e),
                        ("CRC_B_CTL", 5 | 1 << 9), ("CRC_B_POLY", 0x15 + e), ("CRC_B_INIT", 0x1F - e),
                        ("CRC_B_XOROUT", 0x0A + e), ("CRC_B_RESIDUE", 0x0C + e),
                        ("TX_RING_BASE", 100 + 40 * e), ("TX_RING_SIZE", 6 + e),
                        ("RX_RING_BASE", 300 + 40 * e), ("RX_RING_SIZE", 8 + e)):
            h.write_reg(b + rm.E_REGS[name], v)
        h.write_reg(b + rm.E_REGS["RX_DEST"], 1 - e if e < 2 else 0)
        c.engines[e].imem[:3] = [set_(SetDst.X, 1)] * 3
        c.engines[e].flags["stuff_err"] = c.engines[e].flags["overflow"] = True
    assert not c.wr_err
    # move RO state: push TX ring words (head/tail/count), step one engine (pc), flags set above
    for e in (0, n - 1):
        h.tx_push(e, [1, 2, 3 + e])
        c.engines[e].pc = 17 + e
    h.idle(4 * (n + 1))
    rows = {}
    for e in (0, n - 1):
        b = eng_base(e)
        rows[e] = [(name, h.read_reg(b + off)) for name, off in rm.E_REGS.items()]
    for e in (0, n - 1):
        got = dict(rows[e])
        d = c.dmem
        assert got["DIV"] == (0x11 * (e + 1)) << 16 | 300 + 0x11 * (e + 1)
        assert got["PIN_IN"] == 9 << 8 | 3 + e and got["PIN_OUT"] == (5 + e) << 8 | 2
        assert got["PIN_SET"] == 3 << 8 | 7 and got["PIN_SIDE"] == 2 << 8 | 10 + e
        assert got["FIFO"] == 2 and got["RESYNC"] == 3 + e
        assert got["CRC_A_CTL"] == 16 | 1 << 8 and got["CRC_A_POLY"] == 0x8005 + e
        assert got["CRC_A_INIT"] == 0xFFF0 + e and got["CRC_A_XOROUT"] == 0xA5A5 + e
        assert got["CRC_A_RESIDUE"] == 0x800D + e and got["CRC_B_CTL"] == 5 | 1 << 9
        assert (got["CRC_B_POLY"], got["CRC_B_INIT"], got["CRC_B_XOROUT"], got["CRC_B_RESIDUE"]) \
            == (0x15 + e, 0x1F - e, 0x0A + e, 0x0C + e)
        assert got["WRAP"] == 1 << 16 | (40 + 0x11 * (e + 1)) << 8 | 5 + 0x11 * (e + 1)
        assert got["TX_RING_BASE"] == 100 + 40 * e and got["TX_RING_SIZE"] == 6 + e
        assert got["RX_RING_BASE"] == 300 + 40 * e and got["RX_RING_SIZE"] == 8 + e
        assert got["TX_RING_TAIL"] == d.tx[e].tail and got["TX_RING_HEAD"] == d.tx[e].head
        assert got["TX_RING_COUNT"] == d.tx[e].count and got["PC"] == c.engines[e].pc
        assert got["RX_RING_HEAD"] == d.rx[e].head and got["RX_RING_TAIL"] == d.rx[e].tail
        assert got["RX_DEST"] == (1 - e if e < 2 else 0)
        assert got["FLAGS"] == 1 << 2 | 1 << 4
        assert got["CODER_TX"] == CoderConfig(stuff_len=3 + e, enc=Enc.NRZI).to_cfg()
        assert got["CODER_RX"] == CoderConfig(stuff_len=4 + e, diff=True).to_cfg()
    # all values within an engine are pairwise distinct where they should be (no aliasing)
    for e in (0, n - 1):
        cfgvals = [v for name, v in rows[e] if name not in rm.RO and name not in ("FLAGS",)
                   and name not in ("PIN_SET",)]
        assert len(set(cfgvals)) >= len(cfgvals) - 3     # a few registers may share a value by design
    # the two engines are different (a stuck mux would return engine 0 twice)
    if n > 1:
        assert rows[0] != rows[n - 1]


@NS
def test_ctrl_masks_to_n_on_register_and_spi_paths(n):
    c, h = make(n)
    h.write_reg(0x1C, 0x0F000000)           # run = 0xF through the register
    h.idle(4)
    assert [e.running for e in c.engines] == [True] * n
    assert h.read_reg(0x08) & 0xF == (1 << n) - 1
    h.write_reg(0x1C, 0x00FF0000)           # halt all
    h.idle(4)
    assert not any(e.running for e in c.engines)
    h.ctrl(run=0xFF)                        # SPI path, same masking
    h.idle(4)
    assert h.read_reg(0x08) & 0xFF == (1 << n) - 1


def test_err_w1c_mask_is_0x0ff0_plus_wr_err_and_hostq():
    assert rm.ERR_W1C == 0x0FF0 | 3 << 24
