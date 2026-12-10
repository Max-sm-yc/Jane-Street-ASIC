"""P8 pasm assembler: per-op encodings, errors, defines, macros, config."""
import pytest

from polyglot.asm import AsmError, Program, assemble
from polyglot.asm.tables import MNEMONIC_OPS
from polyglot.crc import CRC5_USB, CRC16_USB
from polyglot.isa import (CfgSel, Cond, CrcOp, InSrc, Instr, MovOp, MovReg, Op,
                          OutDst, SetDst, SetrDst, WaitSrc, encode)


def E(opc, /, delay=0, side=0, **args):
    return encode(Instr(opc, delay=delay, side=side, args=args))


def lc(e):
    return e.name.lower()


# Generated from the isa.py enums, so a new enum value / op is caught.
CASES = []  # (source, expected word)
for c in Cond:
    CASES.append((f"jmp {lc(c)} 5", E(Op.JMP, cond=c, target=5)))
for src in WaitSrc:
    for pol in (0, 1):
        idx = 2 if src is WaitSrc.EDGE else 6
        name = {0: "any", 1: "rising", 2: "falling"}[idx] if src is WaitSrc.EDGE else str(idx)
        CASES.append((f"wait {pol} {lc(src)} {name}",
                      E(Op.WAIT, pol=pol, src=src, idx=idx)))
CASES.append(("wait 1 pin 3 timeout 9", E(Op.WAIT, pol=1, src=0, idx=3, timeout_en=1, alt=9)))
for s in InSrc:
    CASES.append((f"in {lc(s)}, 7", E(Op.IN, src=s, count=7)))
CASES += [("in x, 32", E(Op.IN, src=1, count=0)), ("in x, 1", E(Op.IN, src=1, count=1))]
for d in OutDst:
    CASES.append((f"out {lc(d)}, 5", E(Op.OUT, dst=d, count=5)))
CASES.append(("out x, 32", E(Op.OUT, dst=1, count=0)))
for d, name in ((0, "push"), (1, "pull")):
    CASES += [(name, E(Op.PUSHPULL, dir=d, block=1)),
              (f"{name} noblock", E(Op.PUSHPULL, dir=d, block=0)),
              (f"{name} {'iffull' if d == 0 else 'ifempty'} block",
               E(Op.PUSHPULL, dir=d, if_fullempty=1, block=1))]
for d in MovReg:
    for s in MovReg:
        CASES.append((f"mov {lc(d)}, {lc(s)}", E(Op.MOV, dst=d, src=s)))
for m, pre in ((MovOp.INV, "~"), (MovOp.INV, "!"), (MovOp.REV, "::")):
    CASES.append((f"mov x, {pre}y", E(Op.MOV, dst=1, op=m, src=2)))
CASES.append(("nop", E(Op.MOV, dst=MovReg.Y, src=MovReg.Y)))
CASES += [("irq 3", E(Op.IRQ, idx=3)), ("irq set 3", E(Op.IRQ, idx=3)),
          ("irq clear 7", E(Op.IRQ, clr=1, idx=7)), ("irq wait 0", E(Op.IRQ, wait=1))]
for d in SetDst:
    CASES.append((f"set {lc(d)}, 0xBEEF", E(Op.SET, dst=d, imm=0xBEEF)))
for d in SetrDst:
    CASES.append((f"setr {lc(d)}, 0xFFFF", E(Op.SETR, dst=d, imm=0xFFFF)))
for s in CfgSel:
    CASES.append((f"cfg {lc(s)}, 0", E(Op.CFG, sel=s)))
CASES += [("cfg coder_tx, 0x801", E(Op.CFG, sel=0, imm=0x801)),
          ("cfg coder_tx mode=nrzi stuff=6 diff en",
           E(Op.CFG, sel=0, imm=1 | 6 << 6 | 1 << 10 | 1 << 11)),
          ("cfg crc_ctl bank=1", E(Op.CFG, sel=2, imm=1)),
          ("cfg line_force en=1 p=1 release_oe=1", E(Op.CFG, sel=5, imm=0b1011)),
          ("cfg div_frac frac=213", E(Op.CFG, sel=4, imm=213))]
for o in CrcOp:
    CASES.append((f"crc {lc(o)}", E(Op.CRC, op=o)))
CASES += [("jtab 16, 4, 3", E(Op.JTAB, base=16, lo=4, width=3)),
          ("jtab 16, 4, 8", E(Op.JTAB, base=16, lo=4, width=0))]
for op in (Op.ADD, Op.SUB, Op.AND, Op.OR, Op.XOR):
    n = lc(op)
    CASES += [(f"{n} x, 1234", E(op, dst=0, imm=1234)),
              (f"{n} y, 0xFFFF", E(op, dst=1, imm=0xFFFF)),
              (f"{n} x, y", E(op, dst=0, use_reg=1)),
              (f"{n} y, x", E(op, dst=1, use_reg=1))]
CASES.append(("nop [31]", E(Op.MOV, delay=31, dst=2, src=2)))


def test_every_op_has_cases_and_mnemonic():
    covered = {decode_op(w) for _, w in CASES}
    assert covered == set(Op)
    assert set(MNEMONIC_OPS.values()) >= set(Op)


def decode_op(w):
    return Op(w >> 27)


@pytest.mark.parametrize("src,word", CASES)
def test_encodings(src, word):
    assert assemble(src).words == [word]


def test_case_insensitive_and_suffixes():
    p = assemble(".side_set 2\nJMP X-- 0 SIDE 3 [5]\nNOP side 1")
    assert p.words == [E(Op.JMP, cond=Cond.X_DEC, side=3, delay=5, target=0),
                       E(Op.MOV, side=1, dst=2, src=2)]


def test_symbolic_conds():
    syms = {"!x": 1, "x--": 2, "!y": 3, "y--": 4, "x!=y": 5, "pin": 6, "!pin": 7,
            "osre": 8, "isrf": 9, "match": 10, "!match": 11, "crc_ok": 12,
            "!crc_ok": 13, "rx_both_low": 14, "stuff_err": 15, "tmr_z": 16,
            "irq_set": 17, "ltx_empty": 18, "lrx_avail": 19, "!ltx_empty": 20}
    for s, c in syms.items():
        assert assemble(f"jmp {s}, 4").words == [E(Op.JMP, cond=c, target=4)], s
    assert assemble("jmp 4").words == [E(Op.JMP, cond=0, target=4)]


def test_labels_forward_backward_and_origin():
    p = assemble("start: jmp end\n nop\nend: jmp start\n", origin=10)
    assert p.labels == {"start": 10, "end": 12}
    assert p.words[0] == E(Op.JMP, target=12)
    assert p.words[2] == E(Op.JMP, target=10)
    q = assemble(".origin 4\nl: jmp l")
    assert q.labels["l"] == 4 and q.words == [E(Op.JMP, target=4)]


def test_source_map_and_word_directive():
    p = assemble("; c\nnop\n\n.word 0x12345678 // x\nnop")
    assert p.words[1] == 0x12345678
    assert p.source_map == [2, 4, 5]


def test_return_types():
    p = assemble("nop")
    assert isinstance(p, Program) and p.config.div_int == 1


# -- errors ------------------------------------------------------------------
def bad(src, line, frag):
    with pytest.raises(AsmError) as ei:
        assemble(src)
    assert ei.value.line == line, ei.value
    assert frag in str(ei.value)
    return ei.value


def test_undefined_label():
    bad("nop\nnop\njmp nowhere", 3, "nowhere")


def test_delay_overflow():
    bad("nop\nnop [32]", 2, "delay")


def test_side_errors():
    bad("nop side 1", 1, "side")                 # no .side_set
    bad(".side_set 1\nnop\nnop side 2", 3, "side")  # too wide
    bad(".side_set 5\nnop", 1, "side_set")
    assemble(".side_set 4\nnop side 15")


def test_range_errors():
    bad("set x, 65536", 1, "imm")
    bad("set x, -1", 1, "imm")
    bad("jmp 256", 1, "target")
    bad("nop\nin x, 33", 2, "count")
    bad("in x, 0", 1, "count")
    bad("irq 8", 1, "idx")
    bad("wait 1 irq 9", 1, "idx")
    bad("wait 2 pin 1", 1, "pol")
    bad("wait 1 edge 3", 1, "idx")
    bad("jtab 0, 0, 9", 1, "width")
    bad("jtab 0, 32, 1", 1, "lo")
    bad("cfg crc_ctl, 2", 1, "undefined bits")
    bad("cfg coder_tx mode=9", 1, "mode")
    bad("cfg line_force en=2", 1, "en")
    bad("wait 1 pin 3 timeout 256", 1, "alt")
    bad(".word 0x100000000", 1, "word")


def test_syntax_errors():
    bad("frobnicate x", 1, "frobnicate")
    bad("mov x", 1, "expected ','")
    bad("set q, 1", 1, "q")
    bad("push iffull iffull", 1, "given twice")
    bad("pull iffull", 1, "iffull")
    bad("add x, x", 1, "other")
    bad("nop 3", 1, "unexpected '3'")
    bad("nop [1] side 1", 1, "before '[delay]'")
    bad("jmp @", 1, "unexpected character")
    bad("x: x: nop", 1, "x")
    bad(".wrap", 1, "wrap")
    bad("nop\n.wrap\n.wrap", 3, "twice")
    bad(".wrap_target", 1, "wrap")
    bad(".bogus", 1, "bogus")
    bad(".origin 1\nnop\n.origin 2", 3, "origin")
    e = bad("nop\n  jmp 3 +", 2, "ends too early")
    assert e.col == 9   # the dangling '+'
    assert "line 2" in str(e)


def test_origin_overflow():
    with pytest.raises(AsmError):
        assemble("nop", origin=300)
    with pytest.raises(AsmError):
        assemble("\n".join(["nop"] * 257))


# -- defines / expressions -----------------------------------------------------
def test_define_and_expr():
    p = assemble(".define N 3\n.define M (N+1)*4\nset x, M-N<<1\nset y, ~0 & 0xFF | 0b100\n"
                 "set x, 7/2 + 0x10")
    assert p.words[0] == E(Op.SET, dst=2, imm=13 << 1)
    assert p.words[1] == E(Op.SET, dst=3, imm=0xFF)
    assert p.words[2] == E(Op.SET, dst=2, imm=3 + 16)


def test_label_expr_and_external_defines():
    p = assemble("a: nop\nb: jmp b+1-a\n", defines={"K": 5})
    assert p.words[1] == E(Op.JMP, target=1 + 1 - 0)
    q = assemble(".define K 1\nset x, K", defines={"K": 9})   # external wins
    assert q.words[0] == E(Op.SET, dst=2, imm=9)


def test_expr_errors():
    bad("set x, 1/0", 1, "zero")
    bad("set x, (1", 1, "missing ')'")
    bad(".define A\nnop", 1, "define")
    bad(".define A 1\n.define A 2", 2, "A")


# -- macros ----------------------------------------------------------------------
MAC = """\
.macro delayloop n, reg
    set \\reg, \\n
\\@loop:
    jmp \\reg-- \\@loop
.endm
delayloop 3, x
delayloop 5, y
"""


def test_macro_local_labels_two_expansions():
    p = assemble(MAC.replace("\\reg--", "x--") .replace("\\reg", "x"))
    assert len(p.words) == 4
    assert p.words[1] == E(Op.JMP, cond=Cond.X_DEC, target=1)
    assert p.words[3] == E(Op.JMP, cond=Cond.X_DEC, target=3)
    assert len(p.labels) == 2


def test_macro_args_and_label_prefix():
    p = assemble(MAC)
    assert p.words == [E(Op.SET, dst=2, imm=3), E(Op.JMP, cond=2, target=1),
                       E(Op.SET, dst=3, imm=5), E(Op.JMP, cond=4, target=3)]
    assert p.source_map == [6, 6, 7, 7]
    q = assemble(".macro two\nnop\nnop\n.endm\nstart: two\njmp start")
    assert q.labels["start"] == 0 and len(q.words) == 3


def test_macro_errors():
    bad(".macro m a\nnop\n", 1, "endm")
    bad(".endm", 1, "endm")
    bad(".macro m a\nset x, \\a\n.endm\nm 1, 2", 4, "argument")
    bad(".macro m\nm\n.endm\nm", 4, "recurs")


# -- config ------------------------------------------------------------------------
def test_config_fields_and_conveniences():
    p = assemble(""".config {
        out_base=14 out_count=1  set_base=3 set_count=2 autopull=true
        push_thresh=8 in_shift_right=0 jmp_pin=5 fifo_depth=2
        crc_a=CRC5_USB crc_b=CRC16_USB
    }
    .side_set 2
    nop""")
    c = p.config
    assert (c.out_base, c.out_count, c.set_base, c.set_count) == (14, 1, 3, 2)
    assert c.autopull is True and c.in_shift_right is False
    assert (c.push_thresh, c.jmp_pin, c.fifo_depth, c.side_count) == (8, 5, 2, 2)
    assert c.crc_a == CRC5_USB and c.crc_b == CRC16_USB


def test_config_coder_fields():
    from polyglot.coder import Enc
    c = assemble(".config { coder_tx.enc=NRZI coder_tx.stuff_len=6 coder_rx.diff=1 }").config
    assert c.coder_tx.enc is Enc.NRZI and c.coder_tx.stuff_len == 6
    assert c.coder_rx.diff is True


def test_config_div_baud():
    c = assemble(".config { baud=115200 fclk=60000000 }").config
    assert (c.div_int, c.div_frac) == (520, 213)
    c = assemble(".config { fclk=60000000 baud=115200 }").config
    assert (c.div_int, c.div_frac) == (520, 213)
    c = assemble(".config { div=520.83 }").config
    assert (c.div_int, c.div_frac) == (520, 212)   # round(.83*256)=212.48
    c = assemble(".config { div=2.999 }").config
    assert (c.div_int, c.div_frac) == (3, 0)       # fraction rounds up into int
    assert assemble(".config { div=30 }").config.div_int == 30
    c = assemble(".config { baud=1000000 }").config  # fclk defaults to 60 MHz
    assert c.div_int == 60


def test_config_errors():
    e = bad(".config { frob=1 }", 1, "frob")
    assert "out_base" in str(e) and "baud" in str(e)
    bad(".config { out_base=99 }", 1, "out_base: out_base must be 0..15")
    bad(".config { crc_a=NOPE }", 1, "NOPE")
    bad(".config { div=0 }", 1, "div")
    bad(".config { div=70000 }", 1, "div")
    bad(".config { div=2 baud=5 }", 1, "div")
    bad(".config { out_base=1\nnop", 1, "}")
    bad(".config { out_base }", 1, "out_base")
    bad("nop\n.config { out_base=1 out_base=2 }", 2, "out_base")


# -- review fixes (round 1) -------------------------------------------------------
def test_wait_pin_gpio_idx_range():
    for src in ("pin", "gpio"):
        assemble(f"wait 1 {src} 15")
        bad(f"wait 1 {src} 16", 1, "index 16 out of range 0..15")
    assemble("wait 1 irq 7")


def test_ticks_per_bit():
    c = assemble(".config { baud=1000000 fclk=60000000 ticks_per_bit=2 }").config
    assert (c.div_int, c.div_frac) == (30, 0)
    c = assemble(".config { baud=115200 fclk=60000000 ticks_per_bit=8 }").config
    assert c.div_int * 256 + c.div_frac == (60_000_000 * 256 * 2 + 115200 * 8) // (2 * 115200 * 8)
    c = assemble(".config { ticks_per_bit=2 baud=1000000 }").config   # default fclk
    assert c.div_int == 30
    bad(".config { div=4 ticks_per_bit=2 }", 1, "ticks_per_bit")
    bad(".config { baud=9600 ticks_per_bit=0 }", 1, "ticks_per_bit must be positive")


def test_div_below_one_rejected():
    bad(".config { div=0.5 }", 1, "below 1.0")
    assert assemble(".config { div=1 }").config.div_int == 1
    bad(".config { baud=100000000 fclk=60000000 }", 1, "below 1.0")


def test_unknown_mnemonic_hints():
    bad("start\n  set x, 1", 1, "unknown mnemonic 'start'")
    bad("loop set x, 1", 1, "missing ':' after label?")
    bad("jmpp 3", 1, "did you mean 'jmp'?")
    bad("pul block", 1, "did you mean 'pull'?")


def test_jmp_condition_diagnostics():
    bad("jmp xx foo", 1, "unknown condition 'xx'")
    e = bad("jmp !z foo", 1, "unknown condition '!z'")
    assert "x--" in str(e) and "!ltx_empty" in str(e)   # valid list
    p = assemble("pin: nop\njmp pin+0\njmp pin + 1")   # a label that is named like a cond
    assert p.words[1] == E(Op.JMP, target=0) and p.words[2] == E(Op.JMP, target=1)
    q = assemble("jmp pin, 3\njmp pin 3\njmp 1+1")
    assert q.words[0] == q.words[1] == E(Op.JMP, cond=Cond.PIN, target=3)
    assert q.words[2] == E(Op.JMP, target=2)


def test_macro_name_collisions():
    bad(".macro jmp a\nnop\n.endm", 1, "collides with a mnemonic")
    bad(".macro nop\nnop\n.endm", 1, "collides with a mnemonic")
    bad(".macro .word a\nnop\n.endm", 1, "collides with a directive")


def test_macro_body_error_reports_both_lines():
    e = bad(".macro m a\nnop\nset x, \\a\n.endm\nnop\nm 70000", 6, "SET.imm=70000")
    assert "body line 3" in str(e) and "macro 'm'" in str(e) and "invoked at line 6" in str(e)


def test_jtab_window_beyond_isr():
    assemble("jtab 0, 29, 3")
    bad("jtab 0, 30, 3", 1, "lo+width = 33")
    bad("jtab 0, 25, 8", 1, "lo+width = 33")
