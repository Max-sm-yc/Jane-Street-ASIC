import random

import pytest

from polyglot.isa import (
    FIELDS,
    IMEM_DEPTH,
    TARGET_BITS,
    CfgSel,
    Cond,
    Instr,
    Op,
    decode,
    encode,
)


def _rand_instr(rng: random.Random, op: Op) -> Instr:
    args = {n: rng.randrange(1 << w) for n, w in FIELDS[op]}
    if "target" in args:
        args["target"] = rng.randrange(IMEM_DEPTH)
    if "base" in args:
        args["base"] = rng.randrange(IMEM_DEPTH)
    if op is Op.JMP:
        args["cond"] = rng.randrange(18)
    elif op is Op.WAIT:
        if args["src"] == 3:
            args["idx"] = rng.randrange(3)
        elif args["src"] == 2:
            args["idx"] = rng.randrange(8)
    elif op is Op.MOV:
        args["op"] = rng.randrange(3)
    elif op is Op.IRQ:
        args["wait"] = 0 if args["clr"] else args["wait"]
    elif op is Op.CFG:
        sel = args["sel"] = rng.randrange(6)
        masks = {0: 0xFFF, 1: 0xFFF, 2: 0x1, 3: 0x1F, 4: 0xFF, 5: 0xF}
        imm = rng.randrange(masks[sel] + 1)
        if sel in (0, 1):
            imm = (imm & ~15) | rng.randrange(4)
        args["imm"] = imm
    if "alt" in args:
        args["alt"] = rng.randrange(IMEM_DEPTH)
    return Instr(op, delay=rng.randrange(32), side=rng.randrange(16), args=args)


def test_constants():
    assert IMEM_DEPTH == 256
    assert TARGET_BITS == 9
    assert len(Cond) == 21 and Cond.IRQ_SET == 17
    assert Cond.LTX_EMPTY == 18 and Cond.LRX_AVAIL == 19 and Cond.NOT_LTX_EMPTY == 20
    assert Cond.RX_BOTH_LOW == 14 and not hasattr(Cond, "SE0")
    assert Op.SETR == 16 and len(Op) == 17
    assert CfgSel.LINE_FORCE == 5


def test_roundtrip_all_ops():
    rng = random.Random(1234)
    for op in Op:
        for _ in range(200):
            i = _rand_instr(rng, op)
            w = encode(i)
            assert 0 <= w < 1 << 32
            assert decode(w) == i
            assert hash(decode(w)) == hash(i)


def test_args_ergonomic_and_hashable():
    a = Instr(Op.JMP, args={"cond": 0, "target": 5})
    b = Instr(Op.JMP, args={"target": 5, "cond": 0})
    assert a == b and hash(a) == hash(b)
    assert a.args["target"] == 5


def test_known_encoding():
    w = encode(Instr(Op.JMP, delay=3, side=2, args={"cond": Cond.X_DEC, "target": 7}))
    assert w >> 27 == Op.JMP
    assert (w >> 22) & 31 == 3
    assert (w >> 18) & 15 == 2
    assert (w >> 13) & 31 == Cond.X_DEC
    assert (w >> 4) & 0x1FF == 7
    assert w & 0xF == 0


def test_field_overflow_raises():
    with pytest.raises(ValueError):
        encode(Instr(Op.JMP, delay=32, args={"cond": 0, "target": 0}))
    with pytest.raises(ValueError):
        encode(Instr(Op.JMP, side=16, args={"cond": 0, "target": 0}))
    with pytest.raises(ValueError):
        encode(Instr(Op.IN, args={"src": 8, "count": 0}))
    with pytest.raises(ValueError):
        encode(Instr(Op.IN, delay=-1, args={"src": 0, "count": 0}))


def test_unknown_arg_raises():
    with pytest.raises(ValueError):
        encode(Instr(Op.JMP, args={"cond": 0, "target": 0, "bogus": 1}))


def test_target_out_of_range_raises():
    # 300 fits in 9 bits but exceeds IMEM_DEPTH - 1 = 255.
    with pytest.raises(ValueError):
        encode(Instr(Op.JMP, args={"cond": 0, "target": 300}))
    with pytest.raises(ValueError):
        encode(Instr(Op.JTAB, args={"base": 300, "lo": 0, "width": 0}))


def test_operand_fits_18_bits():
    for op in Op:
        assert sum(w for _, w in FIELDS[op]) <= 18, op


def test_decode_rejects_bad_opcode():
    for opv in range(17, 32):
        with pytest.raises(ValueError):
            decode(opv << 27)
    assert decode(16 << 27).op is Op.SETR
    with pytest.raises(ValueError):
        decode(1 << 32)


def test_decode_ignores_unused_bits():
    base = encode(Instr(Op.PUSHPULL, args={"dir": 1, "if_fullempty": 0, "block": 1}))
    assert decode(base | 0x7FFF) == decode(base)


def _bad(opcode, **args):
    with pytest.raises(ValueError):
        encode(Instr(opcode, args=args))


def test_reserved_encodings_raise_decode_passes():
    from polyglot.isa import CfgSel, WaitSrc

    cases = [
        (Op.JMP, dict(cond=21, target=0)),
        (Op.JMP, dict(cond=31, target=0)),
        (Op.WAIT, dict(src=WaitSrc.EDGE, idx=3)),
        (Op.WAIT, dict(src=WaitSrc.IRQ, idx=8)),
        (Op.MOV, dict(dst=0, op=3, src=0)),
        (Op.IRQ, dict(clr=1, wait=1, idx=0)),
        (Op.CFG, dict(sel=6, imm=0)),
        (Op.CFG, dict(sel=15, imm=0)),
        (Op.CFG, dict(sel=CfgSel.CODER_TX, imm=5)),
        (Op.CFG, dict(sel=CfgSel.CODER_TX, imm=4)),
        (Op.CFG, dict(sel=CfgSel.CODER_RX, imm=15)),
        (Op.CFG, dict(sel=CfgSel.CRC_CTL, imm=2)),
        (Op.CFG, dict(sel=CfgSel.LINE_FORCE, imm=0x10)),
        (Op.CFG, dict(sel=CfgSel.CODER_TX, imm=1 << 12)),
    ]
    for op, args in cases:
        _bad(op, **args)
        # decode returns reserved words as-is
        w = (int(op) << 27)
        from polyglot.isa import FIELDS as F

        pos = 18
        for n, wd in F[op]:
            pos -= wd
            w |= args.get(n, 0) << pos
        assert decode(w) == Instr(op, args=args)


def test_cfg_undefined_imm_bits_raise():
    from polyglot.isa import CfgSel

    _bad(Op.CFG, sel=CfgSel.CODER_TX, imm=1 << 13)
    _bad(Op.CFG, sel=CfgSel.CODER_RX, imm=1 << 12)
    _bad(Op.CFG, sel=CfgSel.CODER_RX, imm=1 << 13)
    _bad(Op.CFG, sel=CfgSel.CODER_TX, imm=1 << 12)  # force_se0 removed in v1.1
    _bad(Op.CFG, sel=CfgSel.LINE_FORCE, imm=1 << 4)
    _bad(Op.CFG, sel=CfgSel.LINE_FORCE, imm=1 << 13)
    encode(Instr(Op.CFG, args=dict(sel=CfgSel.LINE_FORCE, imm=0xF)))
    for sel, bit in ((CfgSel.CODER_TX, 11), (CfgSel.CODER_RX, 11)):
        encode(Instr(Op.CFG, args=dict(sel=sel, imm=1 << bit)))
    _bad(Op.CFG, sel=CfgSel.CRC_CTL, imm=1 << 1)
    _bad(Op.CFG, sel=CfgSel.CRC_CTL, imm=1 << 7)
    encode(Instr(Op.CFG, args=dict(sel=CfgSel.CRC_CTL, imm=1)))
    _bad(Op.CFG, sel=CfgSel.RESYNC, imm=1 << 5)
    encode(Instr(Op.CFG, args=dict(sel=CfgSel.DIV_FRAC, imm=0xFF)))
    _bad(Op.CFG, sel=CfgSel.DIV_FRAC, imm=0x100)
    encode(Instr(Op.CFG, args=dict(sel=CfgSel.CODER_TX, imm=0x7FF & ~0xF | 3)))


def test_wait_alt_range_and_edge_ok():
    from polyglot.isa import WaitSrc

    _bad(Op.WAIT, pol=1, src=WaitSrc.PIN, idx=0, timeout_en=1, alt=256)
    encode(Instr(Op.WAIT, args=dict(src=WaitSrc.EDGE, idx=2, alt=255)))


def test_non_int_and_bool_raise_typeerror():
    with pytest.raises(TypeError):
        encode(Instr(Op.JMP, args={"cond": True, "target": 0}))
    with pytest.raises(TypeError):
        encode(Instr(Op.JMP, args={"cond": 0, "target": 1.0}))
    with pytest.raises(TypeError):
        encode(Instr(Op.JMP, delay=1.5, args={"cond": 0, "target": 0}))


def test_set_setr_layout_and_widths():
    from polyglot.isa import SetDst, SetrDst

    assert FIELDS[Op.SET] == (("dst", 2), ("imm", 16))
    assert FIELDS[Op.SETR] == (("dst", 2), ("imm", 16))
    assert [d.value for d in SetDst] == [0, 1, 2, 3]
    assert (SetDst.PINS, SetDst.PINDIRS, SetDst.X, SetDst.Y) == (0, 1, 2, 3)
    assert (SetrDst.TMR, SetrDst.MATCHV, SetrDst.MATCHM, SetrDst.DIV) == (0, 1, 2, 3)
    for op in (Op.SET, Op.SETR):
        i = Instr(op, args=dict(dst=3, imm=0xFFFF))
        assert decode(encode(i)) == i
        _bad(op, dst=0, imm=1 << 16)
        _bad(op, dst=4, imm=0)
    assert encode(Instr(Op.SETR, args=dict(dst=1, imm=0xABCD))) == (16 << 27) | (1 << 16) | 0xABCD
