"""P8: disassembler round trip (seeded fuzz), CLI, UART TX integration."""
import json
import random
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from polyglot.asm import assemble, disassemble
from polyglot.chip import Chip
from polyglot.isa import (CFG_IMM_MASK, FIELDS, IMEM_DEPTH, MAX_COND, CfgSel,
                          Instr, Op, check_reserved, decode, encode)

FIRMWARE = Path(__file__).resolve().parents[1] / "firmware"


def rand_instr(rng: random.Random) -> int:
    """Random valid (non-reserved) instruction built from the isa.py tables."""
    while True:
        op = rng.choice(list(Op))
        args = {n: rng.randrange(1 << w) for n, w in FIELDS[op]}
        for n in ("target", "base", "alt"):
            if n in args:
                args[n] = rng.randrange(IMEM_DEPTH)
        if op is Op.JMP:
            args["cond"] = rng.randrange(MAX_COND + 1)
        if op is Op.CFG:
            args["sel"] = rng.choice(list(CfgSel))
            args["imm"] = rng.randrange(1 << 14) & CFG_IMM_MASK[args["sel"]]
        if op in (Op.ADD, Op.SUB, Op.AND, Op.OR, Op.XOR) and args["use_reg"] and rng.random() < .8:
            args["imm"] = 0
        i = Instr(op, delay=rng.randrange(32), side=rng.randrange(16), args=args)
        try:
            check_reserved(i)
            return encode(i)
        except ValueError:
            continue


@pytest.mark.parametrize("seed", range(5))
def test_fuzz_roundtrip(seed):
    rng = random.Random(seed)
    for _ in range(100):  # 5 x 100 = 500 programs
        words = [rand_instr(rng) for _ in range(rng.randrange(1, 40))]
        text = disassemble(words)
        again = assemble(text).words
        assert again == words, text


def test_roundtrip_raw_words_become_dot_word():
    words = [0x1 << 27 | 0x3FFFF, 0xFFFFFFFF, 0, encode(Instr(Op.CRC, args={"op": 1}))]
    words.append(Op.CRC << 27 | 0x3FFFF)   # nonzero unused bits: not canonical
    assert assemble(disassemble(words)).words == words


def test_disasm_text_and_labels():
    src = "start: set x, 3\nloop: jmp x-- loop\n jmp start side 0 [2]\n"
    words = assemble(src).words
    text = disassemble(words)
    assert "L1:" in text and "jmp x-- L1" in text and "jmp L0 [2]" in text
    assert "jmp x--" in text and "set x, 3" in text
    named = disassemble(words, labels={"top": 0, "again": 1})
    assert "top:" in named and "again:" in named and "jmp x-- again" in named
    assert assemble(named).words == words


def test_disasm_unfollowed_target_and_nop():
    words = assemble("nop [3]\njmp 200").words
    text = disassemble(words)
    assert "nop [3]" in text and "jmp 200" in text


# -- CLI ------------------------------------------------------------------------
def run_cli(*args):
    return subprocess.run([sys.executable, "-m", "polyglot.asm", *map(str, args)],
                          capture_output=True, text=True)


def test_cli_roundtrip(tmp_path):
    src = tmp_path / "in.pasm"
    src.write_text(".config { out_base=14 out_count=1 baud=115200 fclk=60000000 "
                   "crc_a=CRC5_USB }\n.side_set 1\nl: set x, 4 side 1 [2]\njmp x-- l\n")
    out = tmp_path / "out.json"
    r = run_cli(src, "-o", out)
    assert r.returncode == 0, r.stderr
    d = json.loads(out.read_text())
    prog = assemble(src.read_text())
    assert [int(w, 16) for w in d["words"]] == prog.words
    assert all(isinstance(w, str) and w.startswith("0x") for w in d["words"])
    assert d["config"]["div_int"] == 520 and d["config"]["out_base"] == 14
    assert d["labels"] == {"l": 0}
    r = run_cli("--disasm", out)
    assert r.returncode == 0, r.stderr
    assert assemble(r.stdout).words == prog.words


def test_cli_error_exit(tmp_path):
    src = tmp_path / "bad.pasm"
    src.write_text("nop\njmp nowhere\n")
    r = run_cli(src, "-o", tmp_path / "o.json")
    assert r.returncode == 1
    assert "line 2" in r.stderr and "nowhere" in r.stderr
    assert not (tmp_path / "o.json").exists()


def test_cli_defines(tmp_path):
    src = tmp_path / "d.pasm"
    src.write_text(".define K 1\nset x, K\n")
    out = tmp_path / "o.json"
    assert run_cli(src, "-o", out, "-D", "K=7").returncode == 0
    assert json.loads(out.read_text())["words"] == [hex(assemble("set x, 7").words[0])]


# -- integration: UART TX 8N1 on two engines --------------------------------------
def sample_uart(trace, bit_clks, pin):
    """trace: per-clk uo_out. Returns decoded bytes (idle high, LSB first)."""
    bits = [(v >> pin) & 1 for v in trace]
    out, i = [], bits.index(1)   # skip pre-init low (OE off)
    while i < len(bits):
        if bits[i] == 0:                      # start bit edge
            mid = i + bit_clks // 2
            assert bits[mid] == 0, "start bit"
            val = 0
            for k in range(8):
                val |= bits[mid + bit_clks * (k + 1)] << k
            assert bits[mid + bit_clks * 9] == 1, "stop bit"
            out.append(val)
            i += bit_clks * 10 - 1
        i += 1
    return out


def test_uart_tx_integration():
    src = (FIRMWARE / "uart_tx.pasm").read_text()
    p0 = assemble(src)                          # P14 = uo_out[4]
    p1 = assemble(src, defines={"PIN": 13})     # P13 = uo_out[3]
    assert p0.config.out_base == 14 and p1.config.out_base == 13
    chip = Chip([replace(p0.config, fifo_depth=4), replace(p1.config, fifo_depth=4)], [p0.words, p1.words],
                n_engines=2, f_clk=60_000_000)
    msg0, msg1 = [0x55, 0xA3, 0x00, 0xFF], [0x31, 0x80]
    for b in msg0:
        chip.push_tx(0, b)
        chip.step()
    for b in msg1:
        chip.push_tx(1, b)
        chip.step()
    chip.ctrl(run=0b11)
    trace = [chip.step()[0] for _ in range(60 * 10 * 5 + 600)]
    # tick = div clks; the firmware spends 2 ticks per bit
    period = p0.config.div_int * 256 + p0.config.div_frac
    assert period == 30 * 256
    ticks_per_bit = 2
    bit_clks = period // 256 * ticks_per_bit
    assert bit_clks * 1_000_000 == 60_000_000          # 1 Mbaud at 60 MHz
    assert sample_uart(trace, bit_clks, 4) == msg0     # 1 Mbaud at 60 MHz = 60 clks/bit
    assert sample_uart(trace, bit_clks, 3) == msg1


def test_jtab_window_beyond_isr_is_dot_word():
    w = encode(Instr(Op.JTAB, args={"base": 0, "lo": 31, "width": 4}))
    assert ".word" in disassemble([w])
    assert assemble(disassemble([w])).words == [w]


def test_cli_disasm_bad_json(tmp_path):
    for body in ("not json", "{}", '{"words": ["zz"]}', '{"words": [1]}'):
        f = tmp_path / "bad.json"
        f.write_text(body)
        r = run_cli("--disasm", f)
        assert r.returncode == 1, body
        assert "Traceback" not in r.stderr and "bad.json" in r.stderr, body
    r = run_cli("--disasm", tmp_path / "missing.json")
    assert r.returncode == 1 and "Traceback" not in r.stderr
