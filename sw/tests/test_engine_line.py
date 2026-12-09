import pytest

from polyglot.coder import CoderConfig, Enc
from polyglot.crc import CRC16_USB, crc_bytes
from polyglot.engine import Engine, EngineConfig
from polyglot.isa import CfgSel, Cond, CrcOp, Instr, Op, OutDst, SetDst, WaitSrc, encode

NRZ_EN = 1 << 11
SE0 = 1 << 12


def I(opc, /, delay=0, side=0, **args):
    return encode(Instr(opc, delay=delay, side=side, args=args))


def cfg_tx(imm, **kw):
    return I(Op.CFG, sel=CfgSel.CODER_TX, imm=imm, **kw)


def cfg_rx(imm):
    return I(Op.CFG, sel=CfgSel.CODER_RX, imm=imm)


def eng(prog, **cfg):
    # park pc on a self-jump after the program so it never re-executes
    halt = I(Op.JMP, cond=Cond.ALWAYS, target=len(prog))
    return Engine(EngineConfig(**cfg), list(prog) + [halt])


def run(e, n, pins=0, irq=0):
    for _ in range(n):
        e.step(pins, irq)


def out_line(n, **kw):
    return I(Op.OUT, dst=OutDst.LINE, count=n, **kw)


def test_out_line_bit_order_and_stall():
    # right shift: osr=0b1101 -> LSB first: 1,0,1,1
    e = eng([out_line(4)], out_shift_right=True)
    e.osr, e.osr_cnt = 0b1101, 0
    run(e, 1)
    assert e.line.ltx == [1, 0, 1, 1]
    e = eng([out_line(4)], out_shift_right=False)
    e.osr, e.osr_cnt = 0b1101 << 28, 0
    run(e, 1)
    assert e.line.ltx == [1, 1, 0, 1]
    # stall when it does not fit (tx disabled, nothing drains), no delay used
    e = eng([out_line(8, delay=3), I(Op.SET, dst=SetDst.X, imm=1)])
    e.osr, e.osr_cnt = 0xFF, 0
    e.line.ltx.extend([0] * 28)
    run(e, 5)
    assert e.pc == 0 and e.stalled and e.osr == 0xFF and e.osr_cnt == 0
    del e.line.ltx[:4]
    run(e, 1)
    assert e.pc == 1 and e.ltx_cnt == 32 and e.delay_left == 3


def test_in_line_order_and_stall():
    for right, want in ((True, 0b1101 << 28), (False, 0b1011)):
        e = eng([I(Op.IN, src=6, count=4)], in_shift_right=right)
        e.line.lrx.extend([1, 0, 1, 1, 0])
        run(e, 1)
        assert e.isr == want and e.isr_cnt == 4 and e.lrx_cnt == 1
        assert e.line.lrx == [0]
    e = eng([I(Op.IN, src=6, count=4, delay=2)])
    e.line.lrx.extend([1, 1, 1])
    run(e, 4)
    assert e.pc == 0 and e.stalled and e.lrx_cnt == 3 and e.delay_left == 0
    e.line.lrx.append(0)
    run(e, 1)
    assert e.pc == 1 and e.delay_left == 2


def test_in_line_autopush_stalls_when_fifo_full():
    e = eng([I(Op.IN, src=6, count=8)], autopush=True, push_thresh=8)
    e.line.lrx.extend([1] * 8)
    e.rx_fifo.extend([0] * 4)
    run(e, 3)
    assert e.stalled and e.lrx_cnt == 8
    e.rx_fifo.popleft()
    run(e, 1)
    assert e.rx_fifo[-1] == 0xFF000000 and e.lrx_cnt == 0


def test_line_tx_drive_priority_and_oe():
    # NRZ non-diff: level = bit. line > side > set pins on pin 0.
    e = eng([I(Op.SET, dst=SetDst.PINS, imm=0b11, side=1), cfg_tx(NRZ_EN),
             I(Op.SET, dst=SetDst.PINS, imm=0b11, side=0)],
            out_base=0, set_base=0, set_count=2, side_base=0, side_count=1)
    e.line.ltx.extend([0, 1])
    run(e, 1)
    assert e.pins_out == 0b11 and e.pins_oe == 0b1  # side owns pin0
    run(e, 1)  # CFG enable; coder consumes bit 0 in same tick
    assert e.pins_out & 1 == 0 and e.pins_oe & 1 == 1
    run(e, 1)  # SET PINS 0b11 + side 0: line (bit 1 now) still wins pin0
    assert e.pins_out & 1 == 1
    # other pins unaffected
    assert e.pins_out >> 1 & 1 == 1


def test_diff_drive_uses_two_pins_and_idle_j():
    e = eng([cfg_tx(NRZ_EN | 1 | 1 << 10)], out_base=4)  # NRZI diff, idle bit 0
    run(e, 1)
    # empty buffer: idle = J = (p=1, n=0)
    assert e.pins_out == 0b01 << 4 and e.pins_oe == 0b11 << 4
    e = eng([cfg_tx(NRZ_EN | 1 | 1 << 10 | 1 << 4)], out_base=4)  # inverted
    run(e, 1)
    assert e.pins_out == 0b01 << 4  # J on the physical pins


def test_force_se0_and_nrzi_reference_reset():
    imm = NRZ_EN | 1 | 1 << 10
    e = eng([cfg_tx(imm), I(Op.NOP if False else Op.JMP, cond=Cond.ALWAYS, target=1),
             ], out_base=0)
    e.line.ltx.extend([0, 0, 1])
    run(e, 1)  # bit 0 -> toggles from J to K
    assert (e.pins_out & 3) == 0b10
    e.line.set_tx(imm | SE0)
    run(e, 1)
    assert e.pins_out & 3 == 0 and e.pins_oe & 3 == 3 and e.ltx_cnt == 2
    e.line.set_tx(imm)
    run(e, 1)  # next bit 0 toggles from J again (reference reset), not from K
    assert e.pins_out & 3 == 0b10 and e.ltx_cnt == 1
    assert not e.flags["line_unf"]


def test_line_unf_only_after_sending():
    e = eng([cfg_tx(NRZ_EN)])
    e.line.ltx.append(1)
    run(e, 1)
    assert not e.flags["line_unf"]
    run(e, 1)
    assert e.flags["line_unf"] and e.pins_out & 1 == 0  # idle level
    # idle-only: never sent, never underruns
    e = eng([cfg_tx(NRZ_EN)])
    run(e, 5)
    assert not e.flags["line_unf"]
    # force_se0 clears the "sent" condition
    e = eng([cfg_tx(NRZ_EN)])
    e.line.ltx.append(1)
    run(e, 1)
    e.line.set_tx(NRZ_EN | SE0)
    run(e, 1)
    e.line.set_tx(NRZ_EN)
    run(e, 3)
    assert not e.flags["line_unf"]


def test_ltx_empty_lookahead_and_stuff():
    def empty(e):
        return e.line.tx_empty()

    # stuff_len 2: bits 1,1 are followed by a stuff slot
    cfg = CoderConfig(2, Enc.NRZ)
    e = eng([cfg_tx(cfg.to_cfg() | NRZ_EN)], coder_tx=cfg)
    run(e, 1)
    e.line.ltx.extend([1, 1])
    assert not empty(e)
    run(e, 1)  # slot 1 sent
    assert not empty(e)  # last bit goes this tick
    run(e, 1)  # slot: bit1 -> now stuff pending
    assert e.line.tx.stuff_pending and e.ltx_cnt == 0
    # buffer empty but the next slot is a stuff slot: lookahead says empty only
    # once that slot is out
    # after the stuff slot is output the coder is free
    assert empty(e)  # this tick's slot is the stuff slot; after it, free
    run(e, 1)
    assert empty(e) and e.pins_out & 1 == 0  # stuff 0
    # plain: lookahead says empty on the tick the last bit leaves
    e = eng([cfg_tx(NRZ_EN)])
    run(e, 1)
    e.line.ltx.append(1)
    assert empty(e)
    e.line.ltx.append(0)
    assert not empty(e)
    # JMP cond reads the same thing
    e = eng([I(Op.JMP, cond=Cond.LTX_EMPTY, target=9)])
    e.line.ltx.extend([1, 1])
    run(e, 1)
    assert e.pc == 1


def rx_feed(e, slots, rx_cfg, diff=True):
    """Feed (p,n) slots, one per tick (div 1)."""
    for p, n in slots:
        e.step(p | n << 1, 0)


J, K, SE = (1, 0), (0, 1), (0, 0)


def test_rx_decode_nrzi_diff_with_hunt_and_flags():
    cfg = CoderConfig(6, Enc.NRZI, diff=True, idle=1)
    e = eng([cfg_rx(cfg.to_cfg() | NRZ_EN)], coder_rx=cfg, in_base=0)
    run(e, 1, pins=0b01)  # idle J while hunting: no bits
    assert e.lrx_cnt == 0
    # K (transition)=0, K (no transition)=1, J=0
    rx_feed(e, [K, K, J], cfg)
    assert e.line.lrx == [0, 1, 0]
    assert not e.se0
    rx_feed(e, [SE], cfg)
    assert e.se0
    rx_feed(e, [J, J], cfg)  # hunting after SE0: idle gives no bits
    assert e.lrx_cnt == 3 and not e.se0
    # line error (1,1)
    rx_feed(e, [(1, 1)], cfg)
    assert e.flags["line_err"]
    # overflow: sticky, bit dropped
    e = eng([cfg_rx(NRZ_EN)])
    run(e, 1)
    run(e, 32, pins=1)
    assert e.lrx_cnt == 32 and not e.flags["line_ovf"]
    run(e, 1, pins=1)
    assert e.lrx_cnt == 32 and e.flags["line_ovf"]


def test_stuff_err_sticky_cond_and_cleared_by_cfg_rx():
    cfg = CoderConfig(2, Enc.NRZ)
    prog = [cfg_rx(cfg.to_cfg() | NRZ_EN)] + [I(Op.JMP, cond=Cond.STUFF_ERR, target=7)] * 3
    e = eng(prog, coder_rx=cfg)
    run(e, 1)
    run(e, 3, pins=1)  # 1,1 then a 1 where a stuff 0 was due
    assert e.flags["stuff_err"]
    e.pc = 1
    run(e, 1)
    assert e.pc == 7  # cond true, and not cleared by reading it
    e.pc = 1
    run(e, 1)
    assert e.pc == 7
    e.imem[0] = prog[0]
    e.pc = 0
    run(e, 1)
    assert not e.flags["stuff_err"]


def test_conds_se0_lrx_avail():
    cfg = CoderConfig(0, Enc.NRZ, diff=True, idle=1)
    prog = [cfg_rx(cfg.to_cfg() | NRZ_EN), I(Op.JMP, cond=Cond.LRX_AVAIL, target=5),
            I(Op.JMP, cond=Cond.SE0, target=6)]
    e = eng(prog, coder_rx=cfg)
    run(e, 1)
    run(e, 1, pins=0b01)  # J: hunting -> no bits; LRX_AVAIL false (sampled before)
    assert e.pc == 2
    run(e, 1, pins=0b00)  # SE0 slot at this tick; cond reads state before it
    assert e.pc == 3
    e = eng(prog, coder_rx=cfg)
    e.line.lrx.append(1)
    e.pc = 1
    run(e, 1)
    assert e.pc == 5


def test_wait_edge():
    for idx, pins_seq, ok in (
        (0, [0, 1], True), (0, [1, 1], False),
        (1, [0, 1], True), (1, [1, 0], False),
        (2, [1, 0], True), (2, [0, 1], False),
    ):
        e = eng([I(Op.WAIT, pol=1, src=WaitSrc.EDGE, idx=idx), I(Op.SET, dst=SetDst.X, imm=1)])
        e.line.prev_in = pins_seq[0]
        run(e, 1, pins=pins_seq[1])
        assert (e.pc == 1) == ok, (idx, pins_seq)
    # evaluated every tick, even during delay ticks and with rx disabled
    e = eng([I(Op.SET, dst=SetDst.X, imm=1, delay=1), I(Op.WAIT, src=WaitSrc.EDGE, idx=1, pol=1)])
    run(e, 1, pins=0)
    run(e, 1, pins=1)  # delay tick sees the rising edge, WAIT not yet running
    assert e.pc == 1
    run(e, 1, pins=1)  # no edge now
    assert e.stalled and e.pc == 1
    # in_base relative, raw p
    e = eng([I(Op.WAIT, pol=1, src=WaitSrc.EDGE, idx=0)], in_base=3)
    run(e, 1, pins=0b0100)
    assert e.pc == 0
    run(e, 1, pins=0b1100)
    assert e.pc == 1


def test_resync_conditions_and_effect():
    def mk(imm_resync, rx, tx):
        cfgs = []
        if imm_resync is not None:
            cfgs.append(I(Op.CFG, sel=CfgSel.RESYNC, imm=imm_resync))
        e = eng(cfgs + [I(Op.JMP, cond=Cond.ALWAYS, target=len(cfgs))], div_int=5)
        run(e, 10)
        e.line.rx_en, e.line.tx_en = rx, tx
        return e

    def acc_after_edge(e):
        e.step(0, 0)
        e.step(1, 0)  # edge on in_base
        return e.divider.acc

    e = mk(1, True, False)
    assert acc_after_edge(e) == 5 * 256 // 2
    # the clk of the edge never ticks, tick comes 3 clks later
    e = mk(1, True, False)
    e.step(0, 0)
    ticks = []
    e.step(1, 0)
    for k in range(1, 4):
        a = e.divider.acc
        e.step(1, 0)
        ticks.append(e.divider.acc < a)
    assert ticks == [False, False, True]
    assert acc_after_edge(mk(0, True, False)) != 640   # max_corr 0: disabled
    assert acc_after_edge(mk(1, False, False)) != 640  # rx off
    assert acc_after_edge(mk(1, True, True)) != 640    # tx on


def test_crc_tap_tx_rx_and_emit_not_fed():
    # TX: bits enter the CRC at OUT LINE time, wire order
    e = eng([I(Op.CRC, op=CrcOp.ENABLE), out_line(8), I(Op.CRC, op=CrcOp.EMIT)],
            out_shift_right=True)
    e.osr, e.osr_cnt = 0x31, 0
    run(e, 2)
    from polyglot.crc import Crc
    ref = Crc(CRC16_USB)
    ref.feed_bytes(b"\x31")
    assert e.crc.raw == ref.raw and e.ltx_cnt == 8
    run(e, 1)  # EMIT: 16 bits, crc register unchanged
    assert e.ltx_cnt == 24 and e.crc.raw == ref.raw
    v = ref.value()
    assert e.line.ltx[8:] == [(v >> k) & 1 for k in range(16)]  # refin: bit0 first
    # disabled: no feed
    e = eng([out_line(8)])
    e.osr, e.osr_cnt = 0x31, 0
    run(e, 1)
    assert e.crc.raw == CRC16_USB.init


def test_crc_emit_stalls_if_it_does_not_fit_and_msb_first_when_not_refin():
    from polyglot.crc import CRC15_CAN

    e = eng([I(Op.CRC, op=CrcOp.EMIT), I(Op.SET, dst=SetDst.X, imm=1)])
    e.line.ltx.extend([0] * 20)
    run(e, 3)
    assert e.pc == 0 and e.stalled and e.ltx_cnt == 20
    del e.line.ltx[:4]
    run(e, 1)
    assert e.pc == 1 and e.ltx_cnt == 32
    e = eng([I(Op.CRC, op=CrcOp.EMIT)], crc_a=CRC15_CAN)
    e.crc.raw = 0b101_0000_0000_0001
    run(e, 1)
    v = e.crc.value()
    assert e.line.ltx == [(v >> (14 - k)) & 1 for k in range(15)]


def test_rx_crc_tap_uses_decoded_bits():
    cfg = CoderConfig(0, Enc.NRZ)
    e = eng([I(Op.CRC, op=CrcOp.ENABLE), cfg_rx(NRZ_EN)])
    run(e, 2)
    ref_bits = [1, 0, 1, 1]
    for b in ref_bits:
        e.step(b, 0)
    from polyglot.crc import Crc
    ref = Crc(CRC16_USB)
    for b in ref_bits:
        ref.feed_bit(b)
    assert e.crc.raw == ref.raw
    assert cfg is not None


# --- (a) data then CRC EMIT back to back ------------------------------------
def test_out_line_then_crc_emit_back_to_back():
    prog = [I(Op.CRC, op=CrcOp.RESET), I(Op.CRC, op=CrcOp.ENABLE),
            I(Op.PUSHPULL, dir=1, block=1), out_line(8),
            I(Op.CRC, op=CrcOp.EMIT), cfg_tx(NRZ_EN)]
    e = eng(prog, out_base=0, in_base=1)  # in_base elsewhere: RX off anyway
    e.tx_fifo.append(0x5A)
    wire = []
    for _ in range(40):
        e.step(0, 0)
        if e.line_tx_en:
            wire.append(e.pins_out & 1)
    assert e.pins_oe & 1
    data = [(0x5A >> k) & 1 for k in range(8)]
    crc = crc_bytes(CRC16_USB, b"\x5a")
    expect = data + [(crc >> k) & 1 for k in range(16)]
    assert wire[:24] == expect          # no idle gap between data and CRC
    assert e.flags["line_unf"]          # then the buffer runs dry
    # decode by hand through the RX CRC: residue check
    from polyglot.crc import Crc
    c = Crc(CRC16_USB)
    for b in wire[:24]:
        c.feed_bit(b)
    assert c.ok()


# --- (b) loopback keeps exact bit periods ---------------------------------------
def test_tx_with_resync_loopback_exact_bit_periods():
    prog = [I(Op.CFG, sel=CfgSel.RESYNC, imm=1), cfg_rx(NRZ_EN),
            I(Op.PUSHPULL, dir=1, block=1), out_line(0), cfg_tx(NRZ_EN),
            I(Op.JMP, cond=Cond.ALWAYS, target=5)]
    e = eng(prog, div_int=5, out_base=0, in_base=0)
    e.tx_fifo.append(0xAAAAAAAA)
    prev_out, loop_in = 0, 0
    edges, last = [], None
    started = None
    for clk in range(600):
        e.step(loop_in, 0)  # loopback: previous clk's pin
        out = e.pins_out & 1
        loop_in = out
        if e.line_tx_en and started is None:
            started = clk
        if started is not None and out != prev_out:
            edges.append(clk)
        prev_out = out
        # TX line must never be re-phased by its own signal
    gaps = [b - a for a, b in zip(edges, edges[1:])]
    assert len(edges) >= 20 and set(gaps[:20]) == {5}


# --- (c) USB-like packet loopback ------------------------------------------------------
USB = CoderConfig(6, Enc.NRZI, diff=True, idle=1)


def _tx_prog(pad):
    c = USB.to_cfg() | NRZ_EN
    p = [I(Op.CRC, op=CrcOp.RESET), I(Op.CRC, op=CrcOp.ENABLE),
         I(Op.PUSHPULL, dir=1, block=1), out_line(8),
         I(Op.PUSHPULL, dir=1, block=1), out_line(8),
         I(Op.CRC, op=CrcOp.EMIT), I(Op.CRC, op=CrcOp.DISABLE), cfg_tx(c)]
    p += [I(Op.SET, dst=SetDst.Y, imm=0)] * pad
    base = len(p)
    p += [I(Op.JMP, cond=Cond.LTX_EMPTY, target=base + 2),
          I(Op.JMP, cond=Cond.ALWAYS, target=base),
          cfg_tx(c | SE0, delay=1), cfg_tx(c), cfg_tx(0),
          I(Op.JMP, cond=Cond.ALWAYS, target=base + 5)]
    return p


def _rx_prog():
    c = USB.to_cfg() | NRZ_EN
    return [I(Op.CRC, op=CrcOp.RESET), I(Op.CRC, op=CrcOp.ENABLE), cfg_rx(c),
            I(Op.CFG, sel=CfgSel.RESYNC, imm=1),
            I(Op.IN, src=6, count=8), I(Op.IN, src=6, count=8),
            I(Op.IN, src=6, count=16), I(Op.JMP, cond=Cond.ALWAYS, target=7)]


def _packet(pad, data=0xFF):
    tx = Engine(EngineConfig(div_int=5, coder_tx=USB, out_base=0), _tx_prog(pad))
    rx = Engine(EngineConfig(div_int=5, coder_rx=USB, in_base=0, autopush=True,
                             push_thresh=8, coder_tx=USB), _rx_prog())
    tx.tx_fifo.extend([0x80, data])  # SYNC (LSB first: 0000_0001) and payload
    wire, slots = 0b01, []
    for _ in range(1500):
        tx.step(0, 0)
        rx.step(wire, 0)
        wire = tx.pins_out & 3 if tx.pins_oe & 3 == 3 else 0b01
        slots.append(wire)
    return tx, rx, slots


def _clean(rx, tx, data):
    crc = crc_bytes(CRC16_USB, bytes([0x80, data]))
    return (rx.crc.ok() and list(rx.rx_fifo) == [0x80 << 24, data << 24, crc << 16]
            and not tx.flags["line_unf"] and rx.lrx_cnt == 0)


@pytest.mark.parametrize("data", [0xFF, 0x3C, 0x00, 0x7E])
def test_usb_like_packet_loopback(data):
    # LTX_EMPTY polling uses a 2-instruction loop (no NOT cond), so the poll
    # phase vs the last slot depends on the stuffed length: one of two pad
    # values lands the SE0 on the slot right after the last data slot.
    runs = {pad: _packet(pad, data) for pad in (0, 1)}
    good = [pad for pad, (tx, rx, _) in runs.items() if _clean(rx, tx, data)]
    assert len(good) == 1
    tx, rx, s = runs[good[0]]
    assert not rx.flags["stuff_err"] and not rx.flags["line_err"]
    assert not rx.flags["line_ovf"] and not tx.flags["line_unf"]
    first = s.index(0)  # SE0 on the wire: exactly 2 bit times, then J idle
    assert s[first:first + 10] == [0] * 10 and s[first + 10] == 0b01
    # the slot (5 clks) before SE0 is data, not a stray idle J: the RX saw no
    # extra bit (lrx empty, CRC ok); the other phase proves the check is live
    bad = runs[1 - good[0]]
    assert not _clean(bad[1], bad[0], data)
