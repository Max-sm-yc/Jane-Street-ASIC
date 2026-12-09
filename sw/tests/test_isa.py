import random

import pytest

from polyglot.isa import (
    FIELDS,
    IMEM_DEPTH,
    TARGET_BITS,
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
    return Instr(op, delay=rng.randrange(32), side=rng.randrange(16), args=args)


def test_constants():
    assert IMEM_DEPTH == 256
    assert TARGET_BITS == 9
    assert len(Cond) == 18 and Cond.IRQ_SET == 17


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
    for opv in range(16, 32):
        with pytest.raises(ValueError):
            decode(opv << 27)
    with pytest.raises(ValueError):
        decode(1 << 32)


def test_decode_ignores_unused_bits():
    base = encode(Instr(Op.PUSHPULL, args={"dir": 1, "if_fullempty": 0, "block": 1}))
    assert decode(base | 0x7FFF) == decode(base)
