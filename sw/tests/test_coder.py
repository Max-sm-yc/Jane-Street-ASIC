import itertools
import random

import pytest

from polyglot.coder import CoderConfig, Enc, RxCoder, TxCoder
from polyglot.isa import CFG_IMM_MASK, CfgSel, Instr, Op, encode

J, K, SE0 = (1, 0), (0, 1), (0, 0)


def tx_run(cfg, bits):
    tx = TxCoder(cfg)
    it = iter(bits)
    out = []
    while True:
        if tx.need_bit:
            b = next(it, "done")
            if b == "done":
                break
        else:
            b = None
        out.append(tx.step(b))
    return out


def rx_run(cfg, pins):
    rx = RxCoder(cfg)
    return [b for p, n in pins if (b := rx.step(p, n)) is not None], rx


def all_cfgs():
    encs = [(Enc.NRZ, False), (Enc.NRZI, False), (Enc.MANCH, False), (Enc.MANCH, True)]
    for (enc, inv), diff, ioutv, idle, sl in itertools.product(
        encs, (False, True), (False, True), (0, 1), (0, 1, 3, 6, 15)
    ):
        yield CoderConfig(sl, enc, inv, diff, ioutv, idle)


USB = CoderConfig(stuff_len=6, enc=Enc.NRZI, diff=True, idle=1)


def test_usb_sync_kjkjkjkk():
    bits = [(0x80 >> i) & 1 for i in range(8)]  # LSB first
    assert bits == [0, 0, 0, 0, 0, 0, 0, 1]
    assert tx_run(USB, bits) == [K, J, K, J, K, J, K, K]


def test_bit_stuff_tx_rx():
    cfg = CoderConfig(stuff_len=6, enc=Enc.NRZ)
    tx = TxCoder(cfg)
    ps, needs = [], []
    it = iter([1] * 7)
    for _ in range(8):
        needs.append(tx.need_bit)
        ps.append(tx.step(next(it) if tx.need_bit else 99)[0])
    assert ps == [1, 1, 1, 1, 1, 1, 0, 1]
    assert needs == [True] * 6 + [False, True]
    bits, rx = rx_run(cfg, [(p, 0) for p in ps])
    assert bits == [1] * 7 and not rx.stuff_err


def test_stuff_err_on_seven_ones():
    cfg = CoderConfig(stuff_len=6, enc=Enc.NRZ)
    bits, rx = rx_run(cfg, [(1, 0)] * 7)
    assert rx.stuff_err
    rx.clear_stuff_err()
    assert not rx.stuff_err


def test_manchester_ieee_polarity():
    cfg = CoderConfig(enc=Enc.MANCH)
    assert tx_run(cfg, [1, 0]) == [(0, 0), (1, 0), (1, 0), (0, 0)]
    inv = CoderConfig(enc=Enc.MANCH, manch_inv=True)
    assert tx_run(inv, [1]) == [(1, 0), (0, 0)]
    tx = TxCoder(cfg)
    assert tx.need_bit
    tx.step(1)
    assert not tx.need_bit
    tx.step(None)
    assert tx.need_bit


def test_diff_complement_except_both_low():
    cfg = CoderConfig(enc=Enc.NRZI, diff=True)
    for p, n in tx_run(cfg, [0, 1, 1, 0, 1]):
        assert n == 1 - p
    tx = TxCoder(cfg)
    tx.step(0)
    assert tx.step(None, force_both_low=True) == SE0


def test_usb_eop_and_idle():
    tx = TxCoder(USB)
    tx.step(0)  # K
    assert tx.step(None, force_both_low=True) == SE0
    assert tx.step(None) == J  # idle
    assert tx.need_bit
    tx.step(0)
    tx.idle()
    assert tx.step(None) == J
    rx = RxCoder(USB)
    assert rx.step(*K) == 0
    assert rx.step(*SE0) is None and rx.both_low
    assert rx.step(*J) is None and not rx.both_low  # idle-hunt: no spurious bit
    assert rx.step(*J) is None
    assert rx.step(*K) == 0  # first non-idle slot, NRZI ref = idle J
    assert rx.step(*K) == 1


def test_rx_diff_line_err():
    rx = RxCoder(USB)
    assert rx.step(1, 1) is None and rx.line_err and not rx.both_low
    assert rx.step(*K) == 0 and rx.line_err
    rx.clear_line_err()
    assert not rx.line_err


def test_manchester_stuff_slot_follows_second_half():
    cfg = CoderConfig(stuff_len=3, enc=Enc.MANCH)
    tx = TxCoder(cfg)
    seq = []
    for b in [1, 1, 1]:
        seq.append((tx.need_bit, tx.step(b)))
        seq.append((tx.need_bit, tx.step(None)))
    assert [x[0] for x in seq] == [True, False] * 3
    assert not tx.need_bit  # stuff slot pending
    seq = [(tx.need_bit, tx.step(1)), (tx.need_bit, tx.step(1))]
    assert [x[1] for x in seq] == [(1, 0), (0, 0)]  # stuffed 0, input ignored
    assert [x[0] for x in seq] == [False, False]
    assert tx.need_bit
    got, rx = rx_run(cfg, tx_run(cfg, [1, 1, 1, 0, 1]))
    assert got == [1, 1, 1, 0, 1]


def test_rx_both_low_only_in_diff():
    rx = RxCoder(CoderConfig(enc=Enc.NRZ))
    rx.step(0, 0)
    assert not rx.both_low


def test_cfg_imm_roundtrip_and_isa_valid():
    for cfg in all_cfgs():
        imm = cfg.to_cfg()
        assert CoderConfig.from_cfg(imm) == cfg
        for sel in (CfgSel.CODER_TX, CfgSel.CODER_RX):
            encode(Instr(Op.CFG, args=dict(sel=sel, imm=imm)))


def test_cfg_isa_layout():
    f = CoderConfig.from_cfg
    assert f(0) == CoderConfig(enc=Enc.NRZ)
    assert f(1).enc is Enc.NRZI and f(1).stuff_len == 0
    assert f(2).enc is Enc.MANCH and not f(2).manch_inv
    assert f(3).enc is Enc.MANCH and f(3).manch_inv
    assert f(1 | 1 << 4).invert and f(1 << 5).idle == 1
    assert f(1 | 9 << 6).stuff_len == 9 and f(1 << 10).diff
    assert CoderConfig(6, Enc.NRZI).to_cfg() == 1 | 6 << 6
    for bad in (4, 5, 15, 1 << 11):
        with pytest.raises(ValueError):
            f(bad)
    with pytest.raises(ValueError):
        CoderConfig(enc=Enc.NRZI, manch_inv=True)
    # coder fields are [10:0]; bits 11/12 are engine line-enable bits (P6)
    assert CFG_IMM_MASK[CfgSel.CODER_TX] & 0x7FF == CFG_IMM_MASK[CfgSel.CODER_RX] & 0x7FF == 0x7FF


def test_random_round_trip_every_config():
    rng = random.Random(5)
    for cfg in all_cfgs():
        for _ in range(4):
            n = rng.randrange(1, 60)
            pr = rng.choice([0.5, 0.9, 0.98])
            bits = [int(rng.random() < pr) for _ in range(n)]
            got, rx = rx_run(cfg, tx_run(cfg, bits))
            assert got == bits, (cfg, bits)
            assert not rx.stuff_err and not rx.both_low
