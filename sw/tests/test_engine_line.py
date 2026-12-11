import pytest

from polyglot.coder import CoderConfig, Enc
from polyglot.crc import CRC16_USB, crc_bytes
from polyglot.engine import Engine, EngineConfig
from polyglot.isa import (CfgSel, Cond, CrcOp, Instr, MovReg, Op, OutDst, SetDst,
                          WaitSrc, encode)

NRZ_EN = 1 << 11


def I(opc, /, delay=0, side=0, **args):
    return encode(Instr(opc, delay=delay, side=side, args=args))


def cfg_tx(imm, **kw):
    return I(Op.CFG, sel=CfgSel.CODER_TX, imm=imm, **kw)


def cfg_force(en=1, p=0, n=0, rel=0):
    return I(Op.CFG, sel=CfgSel.LINE_FORCE, imm=en | p << 1 | n << 2 | rel << 3)


def cfg_rx(imm):
    return I(Op.CFG, sel=CfgSel.CODER_RX, imm=imm)


def eng(prog, **cfg):
    # park pc on a self-jump after the program so it never re-executes
    halt = I(Op.JMP, cond=Cond.ALWAYS, target=len(prog))
    cfg.setdefault("fifo_depth", 4)  # these tests assume depth 4 (the model default is 2)
    cfg.setdefault("crc_a", CRC16_USB)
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


def test_line_force_is_queued_behind_data():
    c = NRZ_EN | 1 | 1 << 10  # NRZI diff, idle J
    e = eng([out_line(3), cfg_tx(c), cfg_force(1)], out_base=0)
    e.osr, e.osr_cnt = 0b100, 0   # wire bits 0,0,1
    seq = []
    for _ in range(6):
        e.step(0, 0)
        seq.append(e.pins_out & 3)
    # t0 OUT (coder off); t1 CFG en: bit 0 -> K; t2 CFG queues SE0: bit 0 -> J;
    # t3 bit 1 -> J (no transition); t4 SE0 starts; t5 SE0 holds
    assert seq[1:] == [0b10, 0b01, 0b01, 0b00, 0b00]
    assert not e.flags["line_unf"] and e.snapshot()["force_active"]


def test_queued_force_waits_for_data_and_stuff_then_holds():
    cfg = CoderConfig(2, Enc.NRZ, diff=True, idle=1)
    c = cfg.to_cfg() | NRZ_EN
    # bits 1,1 -> stuff slot -> SE0 x N; all through instructions
    prog = [out_line(2), cfg_tx(c), cfg_force(1)]
    e = eng(prog, coder_tx=cfg)
    e.osr, e.osr_cnt = 0b11, 0
    seq = []
    for _ in range(8):
        e.step(0, 0)
        s = e.snapshot()
        seq.append((e.pins_out & 3, s["force_pending"], s["force_active"]))
    # t0 OUT, t1 slot bit1 (J? NRZ level 1 -> p=1,n=0), t2 CFG queues, bit 1 again
    assert seq[1][0] == 0b01 and seq[2][0] == 0b01
    # t3: stuff slot (0 -> p=0,n=1) goes out first, SE0 still pending
    assert seq[3] == (0b10, True, False)
    # t4: SE0 starts, then holds
    assert seq[4] == (0b00, False, True) and seq[5] == (0b00, False, True)
    assert e.pins_oe & 3 == 3 and not e.flags["line_unf"]


def test_ltx_empty_literal_and_not_ltx_empty():
    e = eng([I(Op.JMP, cond=Cond.LTX_EMPTY, target=5),
             I(Op.JMP, cond=Cond.NOT_LTX_EMPTY, target=6)])
    assert e.line.tx_empty()
    run(e, 1)
    assert e.pc == 5
    e = eng([I(Op.JMP, cond=Cond.NOT_LTX_EMPTY, target=6)])
    e.line.ltx.append(1)
    run(e, 1)
    assert e.pc == 6


def test_ltx_empty_reads_pre_slot_state_and_stuff():
    cfg = CoderConfig(2, Enc.NRZ)
    c = cfg.to_cfg() | NRZ_EN
    e = eng([cfg_tx(c), out_line(2), I(Op.SET, dst=SetDst.X, imm=0),
             I(Op.SET, dst=SetDst.X, imm=0), I(Op.SET, dst=SetDst.X, imm=0)],
            coder_tx=cfg)
    e.osr, e.osr_cnt = 0b11, 0
    run(e, 2)  # CFG; OUT: bit 1 consumed in the same tick
    assert e.ltx_cnt == 1 and not e.line.tx_empty()
    run(e, 1)  # last bit consumed, stuff slot now pending
    assert e.ltx_cnt == 0 and e.line.tx.stuff_pending and not e.line.tx_empty()
    run(e, 1)  # stuff slot out
    assert e.line.tx_empty() and e.pins_out & 1 == 0


def test_manchester_second_half_is_not_empty():
    cfg = CoderConfig(0, Enc.MANCH)
    e = eng([out_line(1), cfg_tx(cfg.to_cfg() | NRZ_EN)], coder_tx=cfg)
    e.osr, e.osr_cnt = 1, 0
    run(e, 2)
    assert e.ltx_cnt == 0 and not e.line.tx_empty()
    run(e, 1)
    assert e.line.tx_empty()


def test_coder_tx_rewrite_preserves_state_mid_packet():
    cfg = CoderConfig(3, Enc.NRZI, diff=True, idle=1)
    c = cfg.to_cfg() | NRZ_EN
    # rewriting the same CODER_TX word mid-packet must not disturb the coder
    prog = [out_line(0), cfg_tx(c), I(Op.SET, dst=SetDst.X, imm=0),
            cfg_tx(c)]
    e = eng(prog, coder_tx=cfg)
    e.osr, e.osr_cnt = 0xFFFF_FFFF, 0  # 32 ones: stuffing every 3rd
    run(e, 3)
    st = e.snapshot()["tx_state"]
    assert st[1] == 2  # ones count mid-run
    before = e.snapshot()["tx_state"]
    run(e, 1)  # CFG rewrite executes; this tick's slot is one more bit
    after = e.snapshot()["tx_state"]
    # same stream continues: ones 2 -> 3 -> stuff pending, level unchanged (1s)
    assert after[1] == 3 and after[0] == before[0] and after[4] == 1
    # a mode change resets the coder instead
    e2 = eng([out_line(0), cfg_tx(c), I(Op.SET, dst=SetDst.X, imm=0),
              cfg_tx(NRZ_EN | 1 << 10 | 0)], coder_tx=cfg)
    e2.osr, e2.osr_cnt = 0xFFFF_FFFF, 0
    run(e2, 4)
    assert e2.snapshot()["tx_state"][1] == 1  # reset, then one bit sent


def test_line_force_release_resets_nrzi_reference_to_j():
    c = NRZ_EN | 1 | 1 << 10
    prog = [out_line(0), cfg_tx(c), cfg_force(1),
            I(Op.JMP, cond=Cond.NOT_LTX_EMPTY, target=3),
            cfg_force(0), I(Op.MOV, dst=MovReg.OSR, src=MovReg.NULL), out_line(1)]
    e = eng(prog)
    e.osr, e.osr_cnt = 0x1, 0  # wire bits 1,0,0,...: ends on K after toggles
    seen = False
    for _ in range(120):
        e.step(0, 0)
        if e.snapshot()["force_active"]:
            seen = True
        if seen and not e.snapshot()["force_active"]:
            break
    assert seen and e.pins_out & 3 == 0b01  # released: idle J slot right away
    assert e.line.tx.level == 1 and e.line.tx.ones == 0
    run(e, 2)  # MOV OSR=0, OUT LINE 1: wire bit 0 toggles from J -> K
    assert e.pins_out & 3 == 0b10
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
    # line force clears the "sent" condition
    e = eng([cfg_tx(NRZ_EN)])
    e.line.ltx.append(1)
    run(e, 1)
    e.line.set_force(1)
    run(e, 1)
    e.line.set_force(0)
    run(e, 3)
    assert not e.flags["line_unf"]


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
    assert not e.rx_both_low
    rx_feed(e, [SE], cfg)
    assert e.rx_both_low
    rx_feed(e, [J, J], cfg)  # hunting after SE0: idle gives no bits
    assert e.lrx_cnt == 3 and not e.rx_both_low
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


def test_conds_rx_both_low_lrx_avail():
    cfg = CoderConfig(0, Enc.NRZ, diff=True, idle=1)
    prog = [cfg_rx(cfg.to_cfg() | NRZ_EN), I(Op.JMP, cond=Cond.LRX_AVAIL, target=5),
            I(Op.JMP, cond=Cond.RX_BOTH_LOW, target=6)]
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


def test_out_line_then_emit_with_tx_live_back_to_back():
    prog = [cfg_tx(NRZ_EN), I(Op.CRC, op=CrcOp.RESET), I(Op.CRC, op=CrcOp.ENABLE),
            I(Op.PUSHPULL, dir=1, block=1), out_line(8), I(Op.CRC, op=CrcOp.EMIT)]
    e = eng(prog, out_base=0)
    e.tx_fifo.append(0xC3)
    wire = []
    for _ in range(60):
        e.step(0, 0)
        if e.snapshot()["tx_sent"] or wire:
            wire.append(e.pins_out & 1)
    crc = crc_bytes(CRC16_USB, b"\xc3")
    expect = [(0xC3 >> k) & 1 for k in range(8)] + [(crc >> k) & 1 for k in range(16)]
    assert wire[:24] == expect  # drained while EMIT was queued: no idle gap
    assert e.flags["line_unf"]  # dry afterwards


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


def _tx_prog():
    c = USB.to_cfg() | NRZ_EN
    return [I(Op.CRC, op=CrcOp.RESET), I(Op.CRC, op=CrcOp.ENABLE),
            I(Op.PUSHPULL, dir=1, block=1), out_line(8),
            I(Op.PUSHPULL, dir=1, block=1), out_line(8),
            I(Op.CRC, op=CrcOp.EMIT), I(Op.CRC, op=CrcOp.DISABLE), cfg_tx(c),
            cfg_force(1),                                  # queue the EOP
            I(Op.JMP, cond=Cond.NOT_LTX_EMPTY, target=10),     # 1-instr poll
            cfg_force(0),                                      # release
            cfg_tx(0), I(Op.JMP, cond=Cond.ALWAYS, target=13)]


def _rx_prog():
    c = USB.to_cfg() | NRZ_EN
    return [I(Op.CRC, op=CrcOp.RESET), I(Op.CRC, op=CrcOp.ENABLE), cfg_rx(c),
            I(Op.CFG, sel=CfgSel.RESYNC, imm=1),
            I(Op.IN, src=6, count=8), I(Op.IN, src=6, count=8),
            I(Op.IN, src=6, count=16), I(Op.JMP, cond=Cond.ALWAYS, target=7)]


def _packet(data):
    tx = Engine(EngineConfig(div_int=5, coder_tx=USB, out_base=0, crc_a=CRC16_USB), _tx_prog())
    rx = Engine(EngineConfig(div_int=5, coder_rx=USB, in_base=0, autopush=True,
                             push_thresh=8, coder_tx=USB, crc_a=CRC16_USB, fifo_depth=4), _rx_prog())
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
    tx, rx, s = _packet(data)
    assert _clean(rx, tx, data)
    assert not rx.flags["stuff_err"] and not rx.flags["line_err"]
    assert not rx.flags["line_ovf"] and not tx.flags["line_unf"]
    first = s.index(0)  # SE0 on the wire: exactly 2 bit times (10 clks), then J
    assert s[first:first + 10] == [0] * 10 and s[first + 10] == 0b01




# --- generic LINE_FORCE (v1.1) --------------------------------------------------
DIFF_EN = NRZ_EN | 1 << 10


def test_line_force_arbitrary_levels_and_release_oe():
    for p_, n_ in ((1, 1), (0, 1), (1, 0), (0, 0)):
        e = eng([cfg_tx(DIFF_EN), cfg_force(1, p_, n_)], out_base=0)
        run(e, 3)
        assert e.pins_out & 3 == p_ | n_ << 1 and e.pins_oe & 3 == 3
        assert e.snapshot()["force_active"] and e.snapshot()["force_imm"] == 1 | p_ << 1 | n_ << 2
    # release_oe: both line pins Hi-Z while the force holds
    e = eng([cfg_tx(DIFF_EN), cfg_force(1, 1, 0, 1)], out_base=4,
            side_count=0)
    run(e, 1)
    assert e.pins_oe & (3 << 4) == 3 << 4  # coder drives until the force starts
    run(e, 2)
    assert e.snapshot()["force_active"] and e.pins_oe & (3 << 4) == 0
    assert not e.flags["line_unf"]
    # releasing the force drives the idle level again
    e.line.set_force(0)
    run(e, 1)
    assert e.pins_oe & (3 << 4) == 3 << 4 and e.pins_out >> 4 & 3 == 0b01


def test_line_force_non_diff_uses_p_only():
    e = eng([cfg_tx(NRZ_EN), cfg_force(1, 1, 0)], out_base=2)
    run(e, 3)
    assert e.pins_out >> 2 & 1 == 1 and e.pins_oe >> 2 & 3 == 1


def test_line_force_inactive_without_tx_en_queues_on_enable():
    e = eng([cfg_force(1, 1, 1), I(Op.SET, dst=SetDst.X, imm=0), cfg_tx(DIFF_EN)], out_base=0)
    run(e, 2)
    assert not e.snapshot()["force_pending"] and not e.snapshot()["force_active"]
    assert e.pins_oe == 0
    run(e, 1)  # tx enable: a standing force is queued fresh
    s = e.snapshot()
    assert s["force_active"] and e.pins_out & 3 == 3


def test_line_force_release_resets_ones_and_nrzi_level():
    cfg = CoderConfig(6, Enc.NRZI, diff=True, idle=1)
    c = cfg.to_cfg() | NRZ_EN
    # wire bits 0,1,1 leave the NRZI level at K with ones > 0; the force, once
    # released, must leave the coder at the idle level with ones = 0
    prog = [out_line(3), cfg_tx(c), cfg_force(1),
            I(Op.JMP, cond=Cond.NOT_LTX_EMPTY, target=3), cfg_force(0)]
    e = eng(prog, coder_tx=cfg)
    e.osr, e.osr_cnt = 0b110, 0  # wire bits 0,1,1: level K, ones = 2 mid-packet
    run(e, 3)
    assert e.line.tx.level == 0 and e.line.tx.ones == 1
    saw = False
    for _ in range(10):
        e.step(0, 0)
        saw = saw or e.snapshot()["force_active"]
        if saw and not e.snapshot()["force_active"]:
            break
    assert saw
    t = e.snapshot()["tx_state"]
    assert t[0] == 1 and t[1] == 0  # idle level (J), ones reset
    assert e.pins_out & 3 == 0b01


def test_ltx_empty_false_while_force_pending():
    e = eng([cfg_tx(NRZ_EN)])
    e.line.set_tx(NRZ_EN)
    assert e.line.tx_empty()
    e.line.set_force(1)
    assert e.snapshot()["force_pending"] and not e.line.tx_empty()


def test_rx_both_low_cond_diff():
    cfg = CoderConfig(0, Enc.NRZ, diff=True, idle=1)
    e = eng([cfg_rx(cfg.to_cfg() | NRZ_EN), I(Op.JMP, cond=Cond.RX_BOTH_LOW, target=5)],
            coder_rx=cfg)
    run(e, 1, pins=0b01)
    run(e, 1, pins=0b00)  # slot sees p=0,n=0; the cond reads the pre-slot state
    assert e.pc == 2 and e.rx_both_low


# --- MATCH tests the newest bits (v1.1) -----------------------------------------
def _match_run(wire_bits, shift_right, matchm, matchv, idle=0):
    """RX NRZ, two IN LINE 8; pc==5 iff JMP MATCH taken (4 = trap for no match).
    The RX idle level must differ from the first wire bit (idle slots are hunted)."""
    prog = [cfg_rx(NRZ_EN | idle << 5), I(Op.IN, src=6, count=8), I(Op.IN, src=6, count=8),
            I(Op.JMP, cond=Cond.MATCH, target=5),
            I(Op.JMP, cond=Cond.ALWAYS, target=4), I(Op.JMP, cond=Cond.ALWAYS, target=5)]
    e = eng(prog, in_shift_right=shift_right)
    e.matchm, e.matchv = matchm, matchv
    for b in wire_bits:  # the CFG tick already samples bit 0 (same-tick slot)
        e.step(b, 0)
    run(e, 6, pins=wire_bits[-1])
    return e


def _lsb(byte):
    return [(byte >> k) & 1 for k in range(8)]


def _msb(byte):
    return [(byte >> (7 - k)) & 1 for k in range(8)]


def test_match_usb_sync_then_pid_lsb_first_shift_right():
    sync, pid = 0x80, 0xC3  # DATA0 PID byte: ~0x3 in the high nibble
    wire = _lsb(sync) + _lsb(pid)
    # newest byte (PID) lands in ISR[31:24]: no bit reversal needed
    e = _match_run(wire, True, 0xFF00, pid << 8, idle=1)
    assert e.isr >> 16 == pid << 8 | sync and e.pc == 5
    e = _match_run(wire, True, 0xFFFF, pid << 8 | sync, idle=1)  # SYNC + PID together
    assert e.pc == 5
    e = _match_run(wire, True, 0xFF00, 0x6900, idle=1)  # a different PID
    assert e.pc == 4


def test_match_ethernet_sfd_lsb_first_shift_right():
    wire = _lsb(0x55) + _lsb(0xD5)  # preamble byte then SFD, LSB-first on the wire
    e = _match_run(wire, True, 0xFF00, 0xD500)
    assert e.pc == 5 and e.isr >> 24 == 0xD5
    e = _match_run(_lsb(0x55) + _lsb(0x55), True, 0xFF00, 0xD500)  # still preamble
    assert e.pc == 4


def test_match_shift_left_tests_low_half():
    wire = _msb(0xA5) + _msb(0x7E)  # MSB-first protocol; newest byte in ISR[7:0]
    e = _match_run(wire, False, 0x00FF, 0x007E)
    assert e.isr & 0xFFFF == 0xA57E and e.pc == 5
    e = _match_run(wire, False, 0xFFFF, 0xA57E)
    assert e.pc == 5
    e = _match_run(wire, False, 0x00FF, 0x00A5)
    assert e.pc == 4


# --- force vs side-set / PINDIRS / invert, and cancellation (v1.1 review) -----------
def test_force_beats_side_set_and_pindirs_release_oe_gives_hiz():
    for rel in (0, 1):
        prog = [I(Op.SET, dst=SetDst.PINDIRS, imm=0b11, side=0b11), cfg_tx(DIFF_EN, side=0b11),
                I(Op.CFG, sel=CfgSel.LINE_FORCE, imm=1 | 1 << 2 | rel << 3, side=0b11),
                I(Op.SET, dst=SetDst.PINDIRS, imm=0b11, side=0b11)]
        e = eng(prog, out_base=0, set_base=0, set_count=2, side_base=0, side_count=2)
        run(e, 5)
        assert e.snapshot()["force_active"]
        assert e.pins_out & 3 == 0b10  # force (p=0, n=1) beats side-set 0b11
        assert e.pins_oe & 3 == (0 if rel else 3)  # release_oe beats side-set and PINDIRS OE


def test_force_drives_absolute_levels_invert_not_applied():
    for diff in (0, 1):
        c = NRZ_EN | 1 << 4 | diff << 10  # invert=1
        for p_, n_ in ((1, 0), (0, 1), (0, 0), (1, 1)):
            e = eng([cfg_tx(c), cfg_force(1, p_, n_)], out_base=0)
            run(e, 3)
            assert e.snapshot()["force_active"]
            assert e.pins_out & 1 == p_
            if diff:
                assert e.pins_out >> 1 & 1 == n_


def test_tx_en_clear_cancels_pending_and_active_force():
    # pending: data still queued behind the force
    e = eng([out_line(4), cfg_tx(DIFF_EN), cfg_force(1), cfg_tx(0)], out_base=0)
    e.osr, e.osr_cnt = 0xF, 0
    run(e, 3)
    assert e.snapshot()["force_pending"]
    run(e, 1)
    s = e.snapshot()
    assert not s["force_pending"] and not s["force_active"] and s["force_imm"] == 1
    assert e.pins_oe == 0
    # re-enable with en still 1: the force is queued afresh
    e.line.set_tx(DIFF_EN)
    assert e.snapshot()["force_pending"]
    # active
    e = eng([cfg_tx(DIFF_EN), cfg_force(1), cfg_tx(0)], out_base=0)
    run(e, 2)
    assert e.snapshot()["force_active"]
    run(e, 1)
    s = e.snapshot()
    assert not s["force_active"] and not s["force_pending"] and e.pins_oe == 0
    e.line.set_tx(DIFF_EN)
    assert e.snapshot()["force_pending"]


def test_force_en_clear_while_pending_leaves_coder_untouched():
    cfg = CoderConfig(6, Enc.NRZI, diff=True, idle=1)
    c = cfg.to_cfg() | NRZ_EN
    filler = I(Op.SET, dst=SetDst.X, imm=0)
    seqs = []
    for prog in ([out_line(3), cfg_tx(c), cfg_force(1), cfg_force(0), filler, filler],
                 [out_line(3), cfg_tx(c), filler, filler, filler, filler]):
        e = eng(prog, coder_tx=cfg)
        e.osr, e.osr_cnt = 0b110, 0  # wire bits 0,1,1
        seq = []
        for _ in range(6):
            e.step(0, 0)
            s = e.snapshot()
            seq.append((e.pins_out & 3, s["tx_state"], s["ltx_buf"], s["tx_sent"]))
            assert not s["force_active"]
        seqs.append(seq)
    assert seqs[0] == seqs[1]  # cancelling a pending force changes nothing


def test_force_en_clear_while_active_idle_resets_and_queued_data_follows():
    cfg = CoderConfig(6, Enc.NRZI, diff=True, idle=1)
    c = cfg.to_cfg() | NRZ_EN
    e = eng([cfg_tx(c), cfg_force(1), out_line(1), cfg_force(0)], coder_tx=cfg)
    e.osr, e.osr_cnt = 0, 0  # one wire bit 0: toggles from the idle reference to K
    run(e, 3)
    assert e.snapshot()["force_active"] and e.pins_out & 3 == 0b00
    assert e.ltx_cnt == 1  # written during the force: stays queued
    run(e, 1)  # release tick: idle reset, first queued bit goes out from idle
    s = e.snapshot()
    assert not s["force_active"] and e.pins_out & 3 == 0b10
    assert s["tx_state"][1] == 0 and e.ltx_cnt == 0
    assert not e.flags["line_unf"]
    # empty buffer: the release tick is an idle slot and sent is false
    e = eng([cfg_tx(c), cfg_force(1), cfg_force(0)], coder_tx=cfg)
    run(e, 3)
    assert e.pins_out & 3 == 0b01 and not e.snapshot()["tx_sent"]
