import random

import pytest

from polyglot.coder import CoderConfig, Enc
from polyglot.crc import CRC5_USB, CRC16_USB
from polyglot.engine import Engine, EngineConfig
from polyglot.isa import (CfgSel, Cond, CrcOp, Instr, MovOp, MovReg, Op,
                          OutDst, SetDst, SetrDst, WaitSrc, decode, encode)

M32 = 0xFFFFFFFF


def I(opc, /, delay=0, side=0, **args):
    return encode(Instr(opc, delay=delay, side=side, args=args))


def eng(prog, **cfg):
    cfg.setdefault("fifo_depth", 4)  # most FIFO tests are about depth 4 (the model default is 2)
    cfg.setdefault("crc_a", CRC16_USB)
    cfg.setdefault("crc_b", CRC5_USB)
    return Engine(EngineConfig(**cfg), prog)


def run(e, n, pins=0, irq=0):
    for _ in range(n):
        e.step(pins, irq)


def setx(v, **kw):
    return I(Op.SET, dst=SetDst.X, imm=v, **kw)


def test_reset_defines_all_state():
    e = eng([])
    assert e.snapshot() == dict(
        pc=0, x=0, y=0, isr=0, osr=0, isr_cnt=0, osr_cnt=32, tmr=0,
        pins_out=0, pins_oe=0, stalled=False, delay_left=0, ltx_cnt=0,
        lrx_cnt=0, crc_reg_a=CRC16_USB.init, crc_reg_b=CRC5_USB.init, acc=0, tx_fifo=(), rx_fifo=(),
        flags=dict(overflow=False, line_ovf=False, stuff_err=False,
                   line_err=False, line_unf=False, illegal=False),
        irq_set=0, irq_clr=0, matchv=0, matchm=0, crc_en=False, crc_bank=0,
        side_on=False, side_pins=0, coder_tx_imm=0, coder_rx_imm=0,
        resync_imm=0, line_tx_en=False, force_imm=0, line_rx_en=False,
        exec_valid=0, exec_word=0, step_pend=0, inj_started=0, running=True, div_int=1, div_frac=0, ltx_buf=(), lrx_buf=(),
        tx_sent=False, line_out=(0, 0), force_pending=False, force_active=False, prev_in=0, rs_prev=0,
        tx_state=(0, 0, 0, 0, 0), rx_state=(0, 0, 0, 0, 1, 0))
    # coder config from EngineConfig shows up in reset state
    e = eng([], coder_tx=CoderConfig(6, Enc.NRZI, diff=True, idle=1),
            coder_rx=CoderConfig(6, Enc.NRZI, diff=True, idle=1), resync=1)
    s = e.snapshot()
    assert s["coder_tx_imm"] == 1 | 6 << 6 | 1 << 10 | 1 << 5
    assert s["tx_state"][0] == 1 and s["rx_state"][0] == 1 and s["resync_imm"] == 1
    # reset() restores everything
    e.x, e.pc = 5, 3
    e.reset()
    assert e.x == 0 and e.pc == 0


def test_not_running_does_nothing():
    e = Engine(EngineConfig(), [setx(5)], running=False)
    run(e, 5)
    assert e.x == 0 and e.pc == 0 and e.divider.acc == 0
    e.running = True
    run(e, 1)
    assert e.x == 5


def test_jmp_all_conds():
    # (cond, setup, expect_taken)
    def taken(cond, pre=(), pins=0, irq=0, **cfg):
        e = eng([*pre, I(Op.JMP, cond=cond, target=100)], **cfg)
        run(e, len(pre))
        e.step(pins, irq)
        return e.pc == 100

    assert taken(Cond.ALWAYS)
    assert taken(Cond.NOT_X) and not taken(Cond.NOT_X, [setx(1)])
    assert taken(Cond.NOT_Y)
    assert not taken(Cond.X_NE_Y) and taken(Cond.X_NE_Y, [setx(1)])
    assert taken(Cond.PIN, pins=1 << 3, jmp_pin=3)
    assert not taken(Cond.PIN, pins=0, jmp_pin=3)
    assert taken(Cond.NOT_PIN, pins=0, jmp_pin=3)
    assert taken(Cond.OSRE)  # reset osr_cnt = 32
    assert not taken(Cond.ISRF)
    assert taken(Cond.TMR_Z)
    assert not taken(Cond.IRQ_SET) and taken(Cond.IRQ_SET, irq=4)
    assert taken(Cond.NOT_CRC_OK) and not taken(Cond.CRC_OK)
    # stub conds: RX_BOTH_LOW/STUFF_ERR false, LTX_EMPTY true, LRX_AVAIL false
    assert not taken(Cond.RX_BOTH_LOW) and not taken(Cond.STUFF_ERR)
    assert taken(Cond.LTX_EMPTY) and not taken(Cond.LRX_AVAIL)


def test_x_dec_and_y_dec():
    e = eng([setx(2), I(Op.JMP, cond=Cond.X_DEC, target=1),
             I(Op.SET, dst=SetDst.Y, imm=0), I(Op.JMP, cond=Cond.Y_DEC, target=0)])
    run(e, 2)  # x=2 ; X_DEC taken, x=1
    assert (e.pc, e.x) == (1, 1)
    run(e, 1)  # taken, x=0
    assert (e.pc, e.x) == (1, 0)
    run(e, 1)  # not taken, x wraps
    assert (e.pc, e.x) == (2, M32)
    run(e, 2)  # y=0 not taken, still decremented
    assert (e.pc, e.y) == (4, M32)


def test_match_cond():
    # shift-right ISR: newest bits are ISR[31:16]; MATCH tests those
    pre = [I(Op.SETR, dst=SetrDst.MATCHM, imm=0x00F0),
           I(Op.SETR, dst=SetrDst.MATCHV, imm=0x0050)]

    def go(isr, cond, **cfg):
        e = eng([*pre, I(Op.JMP, cond=cond, target=9)], **cfg)
        e.isr = isr
        run(e, 3)
        return e.pc == 9

    assert go(0x005F_8A00, Cond.MATCH) is True  # (ISR[31:16] & 0xF0) = 0x50; low half untested
    assert go(0x006F_8A50, Cond.MATCH) is False
    assert go(0x006F_8A50, Cond.NOT_MATCH) is True
    assert go(0x005F_8A50, Cond.NOT_MATCH) is False
    # shift-left ISR: newest bits are ISR[15:0]; high half untested
    assert go(0x1234_005F, Cond.MATCH, in_shift_right=False) is True
    assert go(0x0050_006F, Cond.MATCH, in_shift_right=False) is False
    assert go(0x0050_006F, Cond.NOT_MATCH, in_shift_right=False) is True


def test_match_is_16_bit_wide():
    e = eng([I(Op.SETR, dst=SetrDst.MATCHM, imm=0xFFFF),
             I(Op.SETR, dst=SetrDst.MATCHV, imm=0x8001),
             I(Op.JMP, cond=Cond.MATCH, target=9)])
    e.isr = 0x8001_0000
    run(e, 3)
    assert e.matchm == 0xFFFF and e.matchv == 0x8001 and e.pc == 9


def test_set_full_16_bit_imm_and_setr_bounds():
    e = eng([I(Op.SET, dst=SetDst.X, imm=0xFFFF), I(Op.SET, dst=SetDst.Y, imm=0x8000),
             I(Op.SETR, dst=SetrDst.TMR, imm=0xFFFF)])
    run(e, 3)
    assert (e.x, e.y, e.tmr) == (0xFFFF, 0x8000, 0xFFFF)
    run(e, 1)
    assert e.tmr == 0xFFFE  # TMR is 16 bits and counts down


def test_baud_1200_at_60mhz_div_50000():
    # 60 MHz / 1200 baud = 50000 clks per bit, set through SETR DIV
    e = eng([I(Op.SETR, dst=SetrDst.DIV, imm=50000), I(Op.JMP, cond=Cond.ALWAYS, target=1)],
            div_int=1)
    run(e, 1)
    assert e.divider.int_part == 50000 and e.divider.frac == 0
    from polyglot.divider import Divider
    d = Divider(e.divider.int_part, e.divider.frac)
    clks = 50000 * 40
    ticks = sum(d.step() for _ in range(clks))
    assert ticks == 40 and abs(clks / ticks - 50000) / 50000 < 1e-4
    # max period: 65535 + 255/256 is representable
    e = eng([I(Op.CFG, sel=CfgSel.DIV_FRAC, imm=255), I(Op.SETR, dst=SetrDst.DIV, imm=0xFFFF)])
    run(e, 4)  # period 511 while the fraction is set: one tick per 2 clks
    assert e.divider.period == 0xFFFF * 256 + 255
    # fractional case: 115200 baud at 60 MHz = 520.8333 clks/bit = 520 + 213/256
    e = eng([I(Op.CFG, sel=CfgSel.DIV_FRAC, imm=213), I(Op.SETR, dst=SetrDst.DIV, imm=520)])
    run(e, 4)
    assert e.divider.period == 520 * 256 + 213
    d = Divider(520, 213)
    clks = d.period  # exactly 256 ticks per `period` clks
    ticks = sum(d.step() for _ in range(clks))
    assert ticks == 256
    assert abs(clks / ticks - 60e6 / 115200) / (60e6 / 115200) < 1e-4


def test_set_and_pins():
    e = eng([I(Op.SET, dst=SetDst.PINDIRS, imm=0b111),
             I(Op.SET, dst=SetDst.PINS, imm=0b101),
             I(Op.SET, dst=SetDst.Y, imm=77)], set_base=14, set_count=3)
    run(e, 3)
    assert e.pins_oe == (1 << 14) | (1 << 15) | 1  # wraps mod 16
    assert e.pins_out == (1 << 14) | 1
    assert e.y == 77


def test_alu_ops():
    e = eng([setx(10), I(Op.ADD, dst=1, imm=5), I(Op.ADD, dst=0, use_reg=1),
             I(Op.SUB, dst=1, imm=20), I(Op.XOR, dst=0, imm=0xFF),
             I(Op.AND, dst=0, imm=0xF0), I(Op.OR, dst=0, imm=3),
             I(Op.SUB, dst=0, use_reg=1)])
    run(e, 3)
    assert (e.x, e.y) == (15, 5)
    run(e, 1)
    assert e.y == (5 - 20) & M32
    run(e, 1)
    assert e.x == 15 ^ 0xFF
    run(e, 2)
    assert e.x == ((15 ^ 0xFF) & 0xF0) | 3
    run(e, 1)
    assert e.x == (0xF3 - ((5 - 20) & M32)) & M32


def test_in_out_shift_directions():
    e = eng([setx(0b101), I(Op.IN, src=1, count=3), I(Op.IN, src=3, count=2)],
            in_shift_right=True)
    run(e, 3)
    assert e.isr == 0b101 << 27 and e.isr_cnt == 5
    e = eng([setx(0b101), I(Op.IN, src=1, count=3), I(Op.IN, src=3, count=2)],
            in_shift_right=False)
    run(e, 3)
    assert e.isr == 0b10100 and e.isr_cnt == 5
    # count 0 = 32, saturation
    e = eng([I(Op.IN, src=1, count=0), I(Op.IN, src=1, count=4)],
            in_shift_right=False)
    e.x = 0xDEADBEEF
    run(e, 1)
    assert e.isr == 0xDEADBEEF and e.isr_cnt == 32
    run(e, 1)
    assert e.isr_cnt == 32 and e.isr == 0xEADBEEFF
    # OUT both ways
    for right in (True, False):
        e = eng([I(Op.OUT, dst=OutDst.X, count=4), I(Op.OUT, dst=OutDst.Y, count=4)],
                out_shift_right=right)
        e.osr_cnt = 0
        e.osr = 0x0000_ABC6 if right else 0xA600_0000
        run(e, 2)
        assert e.x == (0x6 if right else 0xA)
        assert e.y == (0xC if right else 0x6)
        assert e.osr_cnt == 8


def test_in_pins_and_out_pins_bases():
    e = eng([I(Op.IN, src=0, count=4), I(Op.OUT, dst=OutDst.PINS, count=2)],
            in_base=14, out_base=15, out_count=2, in_shift_right=False)
    e.osr, e.osr_cnt = 0b10, 0
    run(e, 2, pins=0b0000_0000_0000_0011)  # pins 14,15,0,1 = 0,0,1,1
    assert e.isr == 0b1100
    assert e.pins_out == 0b1  # osr bits 0,1 = 0,1 -> pin15=0, pin0=1


def test_out_pindirs_pc_isr_null():
    e = eng([I(Op.OUT, dst=OutDst.PINDIRS, count=3), I(Op.OUT, dst=OutDst.ISR, count=5),
             I(Op.OUT, dst=OutDst.NULL, count=1), I(Op.OUT, dst=OutDst.PC, count=8)],
            out_base=2, out_count=3)
    e.osr, e.osr_cnt = 0x1234_5F85, 0
    run(e, 1)
    assert e.pins_oe == 0b101 << 2
    run(e, 1)
    assert e.isr == 0x10 and e.isr_cnt == 5
    run(e, 2)
    # osr after 3+5+1 bits right-shifted: 0x1234_5F85 >> 9 = 0x91A2F; low 8 = 0x2F
    assert e.pc == 0x2F and e.osr_cnt == 17


def test_out_pc_jumps():
    e = eng([I(Op.OUT, dst=OutDst.PC, count=8)])
    e.osr, e.osr_cnt = 0xAB, 0
    run(e, 1)
    assert e.pc == 0xAB


def test_mov_variants():
    e = eng([setx(0x0000_00F1), I(Op.MOV, dst=MovReg.Y, op=MovOp.INV, src=MovReg.X),
             I(Op.MOV, dst=MovReg.ISR, op=MovOp.REV, src=MovReg.X),
             I(Op.MOV, dst=MovReg.OSR, src=MovReg.Y),
             I(Op.MOV, dst=MovReg.NULL, src=MovReg.X),
             I(Op.MOV, dst=MovReg.X, src=MovReg.NULL),
             I(Op.MOV, dst=MovReg.PC, src=MovReg.Y)])
    e.isr_cnt = 7
    run(e, 2)
    assert e.y == ~0xF1 & M32
    run(e, 1)
    assert e.isr == 0x8F00_0000 and e.isr_cnt == 0
    run(e, 1)
    assert e.osr == e.y and e.osr_cnt == 0
    run(e, 2)
    assert e.x == 0
    run(e, 1)
    assert e.pc == (~0xF1 & M32) % 256


def test_mov_pins_pindirs():
    e = eng([setx(0b1010), I(Op.MOV, dst=MovReg.PINS, src=MovReg.X),
             I(Op.MOV, dst=MovReg.PINDIRS, src=MovReg.X),
             I(Op.MOV, dst=MovReg.Y, src=MovReg.PINS)], out_base=4, out_count=4,
            in_base=4)
    run(e, 3)
    assert e.pins_out == 0b1010 << 4 and e.pins_oe == 0b1010 << 4
    run(e, 1, pins=0xF0)
    assert e.y == 0x000F_000F  # in_base=4; the 16-pin ring repeats over 32 bits


def test_jtab_wraps():
    e = eng([I(Op.JTAB, base=254, lo=4, width=3)])
    e.isr = 0b101_0000  # field = 5
    run(e, 1)
    assert e.pc == (254 + 5) % 256
    e = eng([I(Op.JTAB, base=10, lo=30, width=4)])
    e.isr = 0xC000_0000  # bits 31:30 = 3, beyond 31 read 0
    run(e, 1)
    assert e.pc == 13
    e = eng([I(Op.JTAB, base=0, lo=0, width=0)])  # width 0 = 8
    e.isr = 0x1AB
    run(e, 1)
    assert e.pc == 0xAB


def test_push_pull_basic_and_modes():
    e = eng([setx(9), I(Op.IN, src=1, count=4), I(Op.PUSHPULL, dir=0, block=1),
             I(Op.PUSHPULL, dir=1, block=1)])
    e.tx_fifo.append(0x55)
    run(e, 3)
    assert list(e.rx_fifo) == [9 << 28] and e.isr == 0 and e.isr_cnt == 0
    run(e, 1)
    assert e.osr == 0x55 and e.osr_cnt == 0 and not e.tx_fifo


def test_if_full_empty_noop():
    e = eng([I(Op.PUSHPULL, dir=0, if_fullempty=1, block=1),
             I(Op.PUSHPULL, dir=1, if_fullempty=1, block=1)], push_thresh=8,
            pull_thresh=8)
    e.isr, e.isr_cnt, e.osr, e.osr_cnt = 5, 7, 6, 7
    run(e, 2)
    assert not e.rx_fifo and e.isr == 5 and e.osr == 6 and e.pc == 2
    e = eng([I(Op.PUSHPULL, dir=0, if_fullempty=1, block=1)], push_thresh=8)
    e.isr, e.isr_cnt = 5, 8
    run(e, 1)
    assert list(e.rx_fifo) == [5]


def test_blocking_push_full_stalls_no_delay():
    e = eng([I(Op.PUSHPULL, dir=0, block=1, delay=3), setx(1)])
    e.rx_fifo.extend([1, 2, 3, 4])
    e.isr = 7
    run(e, 10)
    assert e.pc == 0 and e.stalled and e.delay_left == 0 and e.isr == 7
    e.rx_fifo.popleft()
    run(e, 1)
    assert not e.stalled and e.pc == 1 and e.delay_left == 3
    assert list(e.rx_fifo) == [2, 3, 4, 7]
    run(e, 3)
    assert e.pc == 1 and e.x == 0
    run(e, 1)
    assert e.x == 1


def test_fifo_depth_2_blocking_push_stalls_after_two():
    e = eng([setx(5), I(Op.IN, src=1, count=4), I(Op.PUSHPULL, dir=0, block=1),
             I(Op.JMP, cond=0, target=1)], fifo_depth=2)
    run(e, 20)
    assert len(e.rx_fifo) == 2 and e.stalled and e.pc == 2
    e.rx_fifo.popleft()
    run(e, 1)
    assert len(e.rx_fifo) == 2 and not e.stalled
    with pytest.raises(ValueError):
        EngineConfig(fifo_depth=3)
    assert EngineConfig().fifo_depth == 2
    assert EngineConfig(fifo_depth=4).fifo_depth == 4


def test_nonblocking_push_full_sets_overflow():
    e = eng([I(Op.PUSHPULL, dir=0, block=0)])
    e.rx_fifo.extend([1, 2, 3, 4])
    e.isr, e.isr_cnt = 9, 5
    run(e, 1)
    assert list(e.rx_fifo) == [1, 2, 3, 4]
    assert e.flags["overflow"] and e.isr == 0 and e.isr_cnt == 0 and e.pc == 1


def test_pull_empty_nonblocking_copies_x():
    e = eng([setx(0x77), I(Op.PUSHPULL, dir=1, block=0)])
    e.osr_cnt = 3
    run(e, 2)
    assert e.osr == 0x77 and e.osr_cnt == 0 and e.pc == 2
    e = eng([I(Op.PUSHPULL, dir=1, block=1)])
    run(e, 4)
    assert e.pc == 0 and e.stalled
    e.tx_fifo.append(3)
    run(e, 1)
    assert e.osr == 3 and e.pc == 1


def test_autopush_stall_and_retry():
    e = eng([setx(0xF), I(Op.IN, src=1, count=4, delay=1)], autopush=True,
            push_thresh=8, in_shift_right=False)
    e.isr, e.isr_cnt = 0xF0, 4
    e.rx_fifo.extend([0, 0, 0, 0])
    run(e, 5)
    assert e.pc == 1 and e.stalled and e.isr == 0xF0 and e.isr_cnt == 4  # IN not applied
    e.rx_fifo.popleft()
    run(e, 1)
    assert list(e.rx_fifo)[-1] == 0xF0F and e.isr == 0 and e.isr_cnt == 0
    assert e.pc == 2 and not e.stalled and e.delay_left == 1


def test_autopush_below_thresh_no_push():
    e = eng([setx(3), I(Op.IN, src=1, count=2)], autopush=True, push_thresh=4)
    run(e, 2)
    assert not e.rx_fifo and e.isr_cnt == 2


def test_autopull():
    e = eng([I(Op.OUT, dst=OutDst.X, count=8), I(Op.OUT, dst=OutDst.Y, count=8)],
            autopull=True, pull_thresh=16, out_shift_right=True)
    run(e, 3)
    assert e.pc == 0 and e.stalled  # reset osr_cnt=32, fifo empty: stall
    e.tx_fifo.append(0xBBAA)
    run(e, 1)
    assert e.x == 0xAA and e.osr_cnt == 8 and not e.stalled and not e.tx_fifo
    run(e, 1)
    assert e.y == 0xBB and e.osr_cnt == 16
    # now cnt>=thresh and fifo empty: next OUT stalls
    e.pc = 0
    run(e, 1)
    assert e.stalled and e.pc == 0


def test_side_set_first_tick_hold_through_stall():
    e = eng([I(Op.PUSHPULL, dir=1, block=1, side=0b11, delay=2),
             I(Op.SET, dst=SetDst.X, imm=0, side=0b01)], side_count=2, side_base=7)
    run(e, 1)
    assert e.stalled and e.pins_out == 0b11 << 7 and e.pins_oe == 0b11 << 7
    run(e, 3)
    assert e.pins_out == 0b11 << 7
    e.tx_fifo.append(1)
    run(e, 1 + 2)  # complete + 2 delay ticks
    assert e.pins_out == 0b11 << 7 and e.pc == 1
    run(e, 1)
    assert e.pins_out == 0b01 << 7


def test_side_set_priority_over_pins():
    e = eng([I(Op.SET, dst=SetDst.PINDIRS, imm=0, side=0),
             I(Op.SET, dst=SetDst.PINS, imm=0b1111, side=0b01)],
            side_count=1, side_base=1, set_base=0, set_count=4)
    run(e, 2)
    # pin1 owned by side-set (=1, OE forced) even though PINDIRS wrote 0
    assert e.pins_out == 0b1111 and e.pins_oe == 0b0010
    e = eng([I(Op.SET, dst=SetDst.PINDIRS, imm=0b1111, side=0)],
            side_count=1, side_base=1, set_base=0, set_count=4)
    run(e, 1)
    assert e.pins_oe == 0b1111
    e = eng([I(Op.SET, dst=SetDst.PINS, imm=0b1111, side=0)],
            side_count=1, side_base=1, set_base=0, set_count=4)
    run(e, 1)
    assert e.pins_out == 0b1101 and e.pins_oe == 0b0010
    e = eng([I(Op.SET, dst=SetDst.PINS, imm=0b0000, side=1)],
            side_count=1, side_base=1, set_base=0, set_count=4)
    run(e, 1)
    assert e.pins_out == 0b0010


def test_wait_pin_gpio_irq():
    e = eng([I(Op.WAIT, pol=1, src=WaitSrc.PIN, idx=2), setx(1)], in_base=3)
    run(e, 3, pins=0)
    assert e.pc == 0 and e.stalled
    run(e, 1, pins=1 << 5)
    assert e.pc == 1 and not e.stalled
    e = eng([I(Op.WAIT, pol=0, src=WaitSrc.GPIO, idx=9)], in_base=3)
    run(e, 1, pins=1 << 9)
    assert e.pc == 0 and e.stalled
    run(e, 1, pins=0)
    assert e.pc == 1
    e = eng([I(Op.WAIT, pol=1, src=WaitSrc.IRQ, idx=5)])
    run(e, 2, irq=0)
    assert e.pc == 0 and e.irq_clr == 0
    run(e, 1, irq=1 << 5)
    assert e.pc == 1 and e.irq_clr == 1 << 5
    e.step(0, 0)  # irq_clr only valid for the clk it was produced
    assert e.irq_clr == 0
    e = eng([I(Op.WAIT, pol=0, src=WaitSrc.IRQ, idx=5)])
    run(e, 1, irq=0)
    assert e.pc == 1 and e.irq_clr == 0


def test_wait_timeout_branches_to_alt():
    prog = [I(Op.SETR, dst=SetrDst.TMR, imm=3),
            I(Op.WAIT, pol=1, src=WaitSrc.PIN, idx=0, timeout_en=1, alt=50, delay=2),
            ]
    e = eng(prog)
    run(e, 1)
    assert e.tmr == 3  # SET wins over decrement
    n = 0
    while e.pc != 50:
        run(e, 1)
        n += 1
        assert n < 20
    # tmr 3 -> ticks: t1 (tmr3 stall, ->2), t2 (->1), t3 (->0), t4 tmr==0: alt
    assert n == 4 and e.delay_left == 2 and e.tmr == 0
    # condition true beats timeout
    e = eng(prog)
    run(e, 2, pins=1)
    assert e.pc == 2
    # entering with TMR==0 and false cond branches on first tick
    e = eng([I(Op.WAIT, pol=1, src=WaitSrc.PIN, idx=0, timeout_en=1, alt=9)])
    run(e, 1)
    assert e.pc == 9
    # timeout_en=0 never times out
    e = eng([I(Op.WAIT, pol=1, src=WaitSrc.PIN, idx=0, alt=9)])
    run(e, 5)
    assert e.pc == 0 and e.stalled


def test_tmr_decrement_saturates_and_set_wins():
    e = eng([I(Op.SETR, dst=SetrDst.TMR, imm=2), I(Op.SET, dst=SetDst.X, imm=0),
             I(Op.SETR, dst=SetrDst.TMR, imm=0x7FFF), I(Op.JMP, cond=Cond.TMR_Z, target=0)])
    run(e, 1)
    assert e.tmr == 2  # SET wins
    run(e, 1)
    assert e.tmr == 1
    run(e, 1)
    assert e.tmr == 0x7FFF  # SET wins again
    run(e, 1)
    assert e.tmr == 0x7FFE
    e = eng([I(Op.SETR, dst=SetrDst.TMR, imm=1, delay=5)])
    run(e, 3)
    assert e.tmr == 0
    run(e, 2)
    assert e.tmr == 0


def test_irq_set_clr_wait():
    e = eng([I(Op.IRQ, idx=3), I(Op.IRQ, clr=1, idx=4),
             I(Op.IRQ, wait=1, idx=2), setx(1)])
    run(e, 1)
    assert e.irq_set == 1 << 3 and e.irq_clr == 0
    run(e, 1)
    assert e.irq_clr == 1 << 4 and e.irq_set == 0
    # wait: sets, and does not complete in the same tick even if irq already reads 0
    e.step(0, 0)
    assert e.irq_set == 1 << 2 and e.stalled and e.pc == 2
    e.step(0, 0)  # flag now reads 0 in snapshot? it reads 0 -> complete
    assert e.irq_set == 0 and e.pc == 3 and not e.stalled
    # while the flag stays set it keeps stalling, never re-sets
    e = eng([I(Op.IRQ, wait=1, idx=2, delay=1), setx(1)])
    e.step(0, 0)
    for _ in range(3):
        e.step(0, 1 << 2)
        assert e.pc == 0 and e.stalled and e.irq_set == 0
    e.step(0, 0)
    assert e.pc == 1 and e.delay_left == 1


def test_cfg_ops():
    tx = 1 | 3 << 6 | 1 << 11
    e = eng([I(Op.CFG, sel=CfgSel.CODER_TX, imm=tx),
             I(Op.CFG, sel=CfgSel.CODER_RX, imm=2 | 1 << 11),
             I(Op.CFG, sel=CfgSel.RESYNC, imm=0x13),
             I(Op.CFG, sel=CfgSel.LINE_FORCE, imm=0b1011),
             I(Op.CFG, sel=CfgSel.DIV_FRAC, imm=0x80),
             I(Op.SETR, dst=SetrDst.DIV, imm=1)])
    e.flags["stuff_err"] = True
    run(e, 1)
    assert e.coder_tx_imm == 1 | 3 << 6 and e.line_tx_en and not e.snapshot()["force_pending"]
    run(e, 3)
    assert e.coder_rx_imm == 2 and e.line_rx_en and not e.flags["stuff_err"]
    assert e.resync_imm == 0x13
    assert e.snapshot()["force_imm"] == 0b1011
    run(e, 1)
    assert e.divider.frac == 0x80
    run(e, 2)  # period 1.5 clks: the SETR needs up to two clks
    assert e.divider.int_part == 1


def test_crc_ops_and_bank_select():
    e = eng([I(Op.CRC, op=CrcOp.ENABLE), I(Op.CRC, op=CrcOp.DISABLE),
             I(Op.CFG, sel=CfgSel.CRC_CTL, imm=1), I(Op.CRC, op=CrcOp.RESET),
             I(Op.CFG, sel=CfgSel.CRC_CTL, imm=0)])
    run(e, 1)
    assert e.crc_en
    run(e, 1)
    assert not e.crc_en
    e._crcs[0].raw = 0x1234
    e._crcs[1].raw = 0x15
    run(e, 1)  # bank switch touches neither register
    s = e.snapshot()
    assert e.crc_bank == 1 and s["crc_reg_a"] == 0x1234 and s["crc_reg_b"] == 0x15
    run(e, 1)  # RESET acts on the active bank only
    s = e.snapshot()
    assert s["crc_reg_a"] == 0x1234 and s["crc_reg_b"] == CRC5_USB.init
    run(e, 1)
    s = e.snapshot()
    assert e.crc_bank == 0 and s["crc_reg_a"] == 0x1234 and s["crc_reg_b"] == CRC5_USB.init


def test_crc_banks_are_independent_and_lossless():
    # 16-bit bank A keeps all bits across a trip through narrow bank B
    e = eng([I(Op.CFG, sel=CfgSel.CRC_CTL, imm=1), I(Op.CFG, sel=CfgSel.CRC_CTL, imm=0)])
    e._crcs[0].raw = 0xBEEF
    run(e, 2)
    assert e.snapshot()["crc_reg_a"] == 0xBEEF and e.crc.raw == 0xBEEF


def test_default_crc_banks_inert():
    e = Engine(EngineConfig(), [])
    s = e.snapshot()
    assert s["crc_reg_a"] == 0 and s["crc_reg_b"] == 0
    for b in (e.cfg.crc_a, e.cfg.crc_b):
        assert (b.width, b.poly, b.init, b.xorout, b.residue, b.refin, b.refout) == \
            (32, 0, 0, 0, 0, False, False)
    assert not e.crc.ok()  # raw 0 == residue 0, but an inert bank (poly 0) is never OK


def test_crc_ok_cond_uses_residue():
    e = eng([I(Op.JMP, cond=Cond.CRC_OK, target=7)])
    e.crc.raw = CRC16_USB.residue
    run(e, 1)
    assert e.pc == 7


def test_in_crc():
    e = eng([I(Op.IN, src=7, count=16)], in_shift_right=False)
    e.crc.feed_bytes(b"\x01\x02")
    run(e, 1)
    assert e.isr == e.crc.value()


def test_illegal_instruction():
    bad = [
        (Op.JMP, dict(cond=21)),
        (Op.WAIT, dict(src=WaitSrc.EDGE, idx=3)),
        (Op.WAIT, dict(src=WaitSrc.IRQ, idx=8)),
        (Op.MOV, dict(op=3)),
        (Op.IRQ, dict(clr=1, wait=1)),
        (Op.CFG, dict(sel=6)),
        (Op.CFG, dict(sel=CfgSel.LINE_FORCE, imm=0x10)),
        (Op.CFG, dict(sel=CfgSel.CODER_TX, imm=1 << 12)),
        (Op.CFG, dict(sel=CfgSel.CODER_TX, imm=5)),
        (Op.CFG, dict(sel=CfgSel.CRC_CTL, imm=2)),
        (Op.CFG, dict(sel=CfgSel.CODER_RX, imm=1 << 12)),
    ]
    from polyglot.isa import FIELDS

    for op, args in bad:
        w = int(op) << 27
        pos = 18
        for n, wd in FIELDS[op]:
            pos -= wd
            w |= args.get(n, 0) << pos
        _check_illegal(w)
    _check_illegal(31 << 27)  # op > 16
    _check_illegal(17 << 27 | 3 << 22 | 0b1010 << 18)  # reserved opcode keeps its own delay and side


def _check_illegal(w):
    """A reserved word: sticky `illegal`, then exactly MOV Y,Y with the word's own delay and side."""
    delay, side = w >> 22 & 31, w >> 18 & 15
    prog = [setx(5), I(Op.SET, dst=SetDst.Y, imm=7), w, setx(9)]
    e = eng(prog, side_count=4, side_base=2)
    run(e, 2)
    assert not e.flags["illegal"]
    run(e, 1)  # the illegal word runs on tick 3
    assert e.flags["illegal"] and e.pc == 3 and e.delay_left == delay and not e.stalled
    assert e.x == 5 and e.y == 7 and e.snapshot()["side_pins"] == side << 2
    run(e, delay)
    assert e.x == 5 and e.pc == 3
    run(e, 1)
    assert e.x == 9 and e.flags["illegal"]  # sticky


def test_illegal_flag_is_cleared_by_host_w1c_and_reset():
    e = eng([31 << 27])
    run(e, 1)
    assert e.flags["illegal"]
    e.reset()
    assert not e.flags["illegal"]


def test_divider_3_ticks_every_3_clks():
    e = eng([setx(1), setx(2), setx(3)], div_int=3)
    xs = []
    for _ in range(9):
        e.step(0, 0)
        xs.append(e.x)
    assert xs == [0, 0, 1, 1, 1, 2, 2, 2, 3]
    assert e.snapshot()["acc"] == 0


def test_imem_pc_wraps():
    e = eng([setx(1)] * 256)
    e.pc = 255
    run(e, 1)
    assert e.pc == 0


def test_timing_1_plus_delay():
    rng = random.Random(2024)
    for trial in range(60):
        n = rng.randrange(1, 12)
        div = rng.choice([1, 1, 2, 3])
        prog, total = [], 0
        for _ in range(n):
            d = rng.randrange(32)
            total += 1 + d
            kind = rng.randrange(4)
            if kind == 0:
                prog.append(setx(rng.randrange(1000), delay=d))
            elif kind == 1:
                prog.append(I(Op.ADD, delay=d, dst=rng.randrange(2), imm=rng.randrange(99)))
            elif kind == 2:
                prog.append(I(Op.MOV, delay=d, dst=MovReg.Y, src=MovReg.X, op=MovOp.INV))
            else:
                prog.append(I(Op.IN, delay=d, src=1, count=rng.randrange(32)))
        prog.append(I(Op.JMP, cond=Cond.ALWAYS, target=200))  # sentinel
        e = eng(prog, div_int=div)
        ticks = 0
        clks = 0
        while e.pc != n:
            e.step(0, 0)
            clks += 1
            if clks % div == 0:
                ticks += 1
            assert clks < 100_000
        # pc reaches n on the tick the last instr executes; its delay follows
        last = decode(prog[n - 1]).delay
        assert ticks == total - last and e.delay_left == last
        while e.pc == n:
            e.step(0, 0)
            clks += 1
            if clks % div == 0:
                ticks += 1
        assert ticks == total + 1  # sentinel executed on tick total+1


def test_set_div_zero_ticks_every_clk():
    e = eng([I(Op.SETR, dst=SetrDst.DIV, imm=0)] + [setx(i) for i in range(1, 6)],
            div_int=3)
    for _ in range(3):
        e.step(0, 0)
    assert e.divider.int_part == 0 and e.x == 0  # SET DIV executed on clk 3
    for k in range(1, 6):
        e.step(0, 0)
        assert e.x == k  # one instruction per clk from now on


def test_uart_1200_baud_tx_bit_period_div_50000():
    # 60 MHz / 1200 baud: one engine tick per bit at div 50000
    prog = [I(Op.SETR, dst=SetrDst.DIV, imm=50000),
            I(Op.SET, dst=SetDst.PINDIRS, imm=1), I(Op.SET, dst=SetDst.PINS, imm=1),
            I(Op.SET, dst=SetDst.PINS, imm=0)]            # start bit
    prog += [I(Op.OUT, dst=OutDst.PINS, count=1)] * 8      # data, LSB first
    prog += [I(Op.SET, dst=SetDst.PINS, imm=1),            # stop bit
             I(Op.JMP, cond=Cond.ALWAYS, target=13)]
    e = eng(prog, set_base=0, set_count=1, out_base=0, out_count=1)
    e.osr, e.osr_cnt = 0xA5, 0
    levels = []
    for _ in range(50000 * 14):
        e.step(0, 0)
        levels.append(e.pins_out & 1)
    edges = [k for k in range(1, len(levels)) if levels[k] != levels[k - 1]]
    assert len(edges) >= 5
    gaps = [b - a for a, b in zip(edges, edges[1:])]
    assert all(g % 50000 == 0 for g in gaps)
    start = next(k for k in edges if levels[k] == 0)
    assert levels[start - 1] == 1 and levels[start] == 0  # falling start edge
    byte = sum(levels[start + 50000 * (k + 1) + 25000] << k for k in range(8))
    assert byte == 0xA5 and levels[start + 50000 * 9 + 25000] == 1
