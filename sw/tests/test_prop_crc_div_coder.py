"""Property tests: CRC vs crcmod/reference, divider tick counts, coder round trips."""
from math import gcd

import crcmod
import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from polyglot.coder import CoderConfig, Enc, RxCoder, TxCoder
from polyglot.crc import (CRC5_USB, CRC8_MAXIM, CRC15_CAN, CRC16_USB, CRC32_ETH, Crc,
                          CrcConfig, crc_bytes)
from polyglot.divider import Divider

from test_prop_common import scaled

# ---------------------------------------------------------------- CRC ------


def _rev(v: int, w: int) -> int:
    return int(format(v, f"0{w}b")[::-1], 2)


def reference_crc(cfg: CrcConfig, data: bytes) -> int:
    """Rocksoft-model reference, independent of polyglot.crc (reflects whole
    bytes, then runs the MSB-first shift register)."""
    w, mask = cfg.width, (1 << cfg.width) - 1
    reg = cfg.init & mask
    for byte in data:
        if cfg.refin:
            byte = _rev(byte, 8)
        for k in range(7, -1, -1):
            top = (reg >> (w - 1) & 1) ^ (byte >> k & 1)
            reg = (reg << 1) & mask
            if top:
                reg ^= cfg.poly
    if cfg.refout:
        reg = _rev(reg, w)
    return reg ^ cfg.xorout


@st.composite
def crc_cfgs(draw, widths=st.integers(1, 32), same_ref=False):
    w = draw(widths)
    u = st.integers(0, (1 << w) - 1)
    refin = draw(st.booleans())
    refout = refin if same_ref else draw(st.booleans())
    return CrcConfig(w, draw(u), draw(u), refin, refout, draw(u), 0)


payload = st.binary(max_size=48)


@given(crc_cfgs(), payload)
@settings(max_examples=scaled(300))
def test_crc_matches_reference(cfg, data):
    assert crc_bytes(cfg, data) == reference_crc(cfg, data)


@given(crc_cfgs(widths=st.sampled_from([8, 16, 24, 32]), same_ref=True), payload)
@settings(max_examples=scaled(300))
def test_crc_matches_crcmod(cfg, data):
    init = _rev(cfg.init, cfg.width) if cfg.refin else cfg.init
    fn = crcmod.mkCrcFun(cfg.poly | (1 << cfg.width), initCrc=init ^ cfg.xorout,
                         rev=cfg.refin, xorOut=cfg.xorout)
    assert crc_bytes(cfg, data) == fn(data)


def _feed_value_wire_order(c: Crc, cfg: CrcConfig) -> None:
    """Append value() as the transmitter would: LSB-first if refin else MSB-first."""
    v = c.value()
    order = range(cfg.width) if cfg.refin else range(cfg.width - 1, -1, -1)
    for k in order:
        c.feed_bit(v >> k & 1)


PRESETS = [CRC5_USB, CRC16_USB, CRC32_ETH, CRC15_CAN, CRC8_MAXIM]


@pytest.mark.parametrize("cfg", PRESETS, ids=lambda c: f"crc{c.width}")
@given(data=payload)
@settings(max_examples=scaled(100))
def test_preset_ok_after_transmitted_crc(cfg, data):
    c = Crc(cfg)
    c.feed_bytes(data)
    assert not (c.ok() and cfg.poly == 0)
    _feed_value_wire_order(c, cfg)
    assert c.raw == cfg.residue
    assert c.ok()


@given(crc_cfgs(same_ref=True), payload, payload)
@settings(max_examples=scaled(200))
def test_residue_independent_of_message(cfg, d1, d2):
    """For refin == refout the post-CRC register does not depend on the data."""
    raws = []
    for d in (d1, d2):
        c = Crc(cfg)
        c.feed_bytes(d)
        _feed_value_wire_order(c, cfg)
        raws.append(c.raw)
    assert raws[0] == raws[1]


def test_inert_bank_never_ok():
    c = Crc(CrcConfig(32, 0, 0, False, False, 0, 0))
    assert not c.ok()


# ------------------------------------------------------------ divider ------


def _ticks(d: Divider, n: int) -> int:
    return sum(d.step() for _ in range(n))


@given(st.integers(1, 65535), st.integers(0, 255), st.integers(1, 3000))
@settings(max_examples=scaled(200))
def test_divider_tick_count_within_one(int_part, frac, n):
    d = Divider(int_part, frac)
    period = int_part * 256 + frac
    assert abs(_ticks(d, n) - n * 256 / period) <= 1


@given(st.integers(1, 65535), st.integers(0, 255), st.integers(1, 3000))
@settings(max_examples=scaled(200))
def test_divider_tick_count_is_floor(int_part, frac, n):
    d = Divider(int_part, frac)
    assert _ticks(d, n) == n * 256 // (int_part * 256 + frac)


@given(st.integers(1, 40), st.integers(0, 255))
@settings(max_examples=scaled(100))
def test_divider_long_run_mean_exact(int_part, frac):
    period = int_part * 256 + frac
    n = period // gcd(period, 256)      # one full accumulator cycle
    d = Divider(int_part, frac)
    assert _ticks(d, n) * period == n * 256
    assert d.acc == 0                    # back at the start state


@given(st.integers(0, 0), st.integers(0, 255), st.integers(1, 500))
@settings(max_examples=scaled(50))
def test_divider_period_below_256_ticks_every_clk(int_part, frac, n):
    d = Divider(int_part, frac)
    assert all(d.step() for _ in range(n))


@given(st.integers(1, 20), st.integers(0, 255), st.integers(1, 20), st.integers(0, 255),
       st.integers(0, 300))
@settings(max_examples=scaled(100))
def test_divider_reconfigure_recovers(i1, f1, i2, f2, n):
    """Changing the period mid-run (setters leave acc alone): a period <= 256
    ticks every clk; a longer one tick-bursts at most until acc < period, and
    then holds acc < period for good."""
    d = Divider(i1, f1)
    for _ in range(n):
        d.step()
    d.set_int(i2)
    d.set_frac(f2)
    if d.period <= 256:
        assert all(d.step() for _ in range(300))
        return
    burst_bound = d.acc // (d.period - 256) + 2
    ticks = [d.step() for _ in range(burst_bound)]
    assert d.acc < d.period
    for _ in range(500):
        d.step()
        assert d.acc < d.period


# -------------------------------------------------------------- coder ------


@st.composite
def coder_cfgs(draw):
    enc = draw(st.sampled_from(list(Enc)))
    return CoderConfig(
        stuff_len=draw(st.integers(0, 15)), enc=enc,
        manch_inv=draw(st.booleans()) if enc is Enc.MANCH else False,
        diff=draw(st.booleans()), invert=draw(st.booleans()), idle=draw(st.integers(0, 1)))


bitlists = st.lists(st.integers(0, 1), max_size=120)


def _tx_all(cfg: CoderConfig, bits: list[int]) -> list[tuple[int, int]]:
    """Drive TxCoder through ``bits`` plus any trailing stuff slot."""
    tx, out, it = TxCoder(cfg), [], iter(bits)
    pending = None
    while True:
        if tx.need_bit:
            pending = next(it, None)
            if pending is None:
                break
            out.append(tx.step(pending))
        else:
            out.append(tx.step(0))  # mid-Manchester or stuff slot: arg ignored
    return out


def _rx_all(cfg: CoderConfig, slots) -> tuple[list[int], RxCoder]:
    rx = RxCoder(cfg)
    got = [b for p, n in slots if (b := rx.step(p, n)) is not None]
    return got, rx


@given(coder_cfgs(), bitlists)
@settings(max_examples=scaled(300))
def test_coder_roundtrip(cfg, bits):
    slots = _tx_all(cfg, bits)
    got, rx = _rx_all(cfg, slots)
    assert got == bits
    assert not rx.stuff_err and not rx.line_err and not rx.both_low


@given(coder_cfgs(), bitlists)
@settings(max_examples=scaled(300))
def test_coder_slot_count(cfg, bits):
    """Manchester sends two slots per bit (stuff bits included)."""
    slots = _tx_all(cfg, bits)
    per = 2 if cfg.enc is Enc.MANCH else 1
    stuffed = len(slots) // per
    assert len(slots) == stuffed * per
    assert stuffed >= len(bits)
    if not cfg.stuff_len:
        assert stuffed == len(bits)


@given(coder_cfgs(), bitlists)
@settings(max_examples=scaled(300))
def test_stuffed_stream_run_limit(cfg, bits):
    assume(cfg.stuff_len > 0)
    slots = _tx_all(cfg, bits)
    from dataclasses import replace
    raw_cfg = replace(cfg, stuff_len=0)  # same line code, stuffing undone by hand
    stuffed, _ = _rx_all(raw_cfg, slots)
    run = longest = 0
    for b in stuffed:
        run = run + 1 if b else 0
        longest = max(longest, run)
    assert longest <= cfg.stuff_len
    # every full run of stuff_len ones is followed by a 0 (the stuff bit)
    for k in range(len(stuffed) - cfg.stuff_len):
        if all(stuffed[k:k + cfg.stuff_len]) and (k == 0 or not stuffed[k - 1]):
            assert stuffed[k + cfg.stuff_len] == 0


@given(coder_cfgs(), bitlists)
@settings(max_examples=scaled(100))
def test_tx_force_both_low_resets(cfg, bits):
    tx = TxCoder(cfg)
    for b in bits[:10]:
        if tx.need_bit:
            tx.step(b)
    assert tx.step(None, force_both_low=True) == (0, 0)
    assert tx.need_bit
