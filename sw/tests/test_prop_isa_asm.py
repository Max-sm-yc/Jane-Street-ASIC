"""Property tests: ISA encode/decode and pasm assemble/disassemble round trips."""
import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from polyglot.asm import assemble, disassemble
from polyglot.isa import FIELDS, OPERAND_BITS, Instr, decode, encode

from test_prop_common import instrs, scaled

words32 = st.integers(0, (1 << 32) - 1)


def _unused_mask(op) -> int:
    used = sum(w for _, w in FIELDS[op])
    return ((1 << (OPERAND_BITS - used)) - 1)


@given(words32)
@settings(max_examples=scaled(400))
def test_decode_total_and_canonical(w):
    """decode raises ValueError (invalid opcode) or returns an Instr whose
    re-encoding is w up to unused operand bits; encode may refuse a reserved
    or out-of-range encoding, but never returns a different word."""
    try:
        i = decode(w)
    except ValueError as e:
        assert w >> 27 > 16 and "invalid opcode" in str(e)
        return
    try:
        w2 = encode(i)
    except ValueError:
        return  # reserved encoding or address field >= IMEM_DEPTH
    assert w2 == w & ~_unused_mask(i.op)
    assert decode(w2) == i  # canonical word decodes to the same Instr


@given(instrs())
@settings(max_examples=scaled(400))
def test_encode_decode_roundtrip(i):
    w = encode(i)
    assert 0 <= w < 1 << 32
    assert decode(w) == i
    assert encode(decode(w)) == w


@given(st.lists(instrs(), min_size=1, max_size=40))
@settings(max_examples=scaled(80))
def test_asm_roundtrip_valid_instrs(prog):
    words = [encode(i) for i in prog]
    text = disassemble(words)
    assert assemble(text).words == words


@given(st.lists(words32, min_size=1, max_size=40))
@settings(max_examples=scaled(80))
def test_asm_roundtrip_random_words(words):
    """Arbitrary words (reserved, bad opcodes, dirty bits) via the .word fallback."""
    text = disassemble(words)
    assert assemble(text).words == words


@given(st.lists(st.one_of(words32, instrs().map(encode)), min_size=1, max_size=40))
@settings(max_examples=scaled(80))
def test_asm_roundtrip_mixed(words):
    assert assemble(disassemble(words)).words == words
