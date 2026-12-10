"""Pass 1: macro expansion, labels, directives. Instruction operands are
parsed in pass 2 (assembler.py), when every label is known."""

from __future__ import annotations

import difflib
from collections.abc import Sequence
from dataclasses import dataclass, field

from ..isa import IMEM_DEPTH
from .config import ConfigBuilder
from .expr import evaluate
from .lexer import AsmError, Token, tokenize
from .macros import Expander
from .tables import MNEMONIC_OPS

MAX_SIDE_SET = 4  # the side field is 4 bits


@dataclass
class Stmt:
    kind: str                 # "instr" or "word"
    line: int
    addr: int
    mnemonic: Token | None
    toks: list[Token]         # operands and suffix (instr) or the expression (word)
    ctx: str = ""             # " [in macro ...]" note for errors in expanded code


@dataclass
class Parsed:
    stmts: list[Stmt] = field(default_factory=list)
    labels: dict[str, int] = field(default_factory=dict)
    symbols: dict[str, int] = field(default_factory=dict)
    config: ConfigBuilder = field(default_factory=ConfigBuilder)
    origin: int = 0


def parse(src: str, origin: int, defines: dict[str, int]) -> Parsed:
    if not 0 <= origin < IMEM_DEPTH:
        raise AsmError(f"origin {origin} out of range 0..{IMEM_DEPTH - 1}", 1)
    out = Parsed(origin=origin, symbols=dict(defines))
    external = set(defines)
    sym, addr = out.symbols, origin

    def lookup(t: Token) -> int:
        if t.text not in sym:
            raise AsmError(f"undefined symbol {t.text!r}", t.line, t.col)
        return sym[t.text]

    lines = Expander().run(src)
    i = 0
    while i < len(lines):
        n, text, ctx = lines[i]
        i += 1
        try:
            toks = tokenize(text, n)
            while len(toks) >= 2 and toks[0].kind == "IDENT" and toks[1].text == ":":
                name = toks[0].text
                if name in sym:
                    raise AsmError(f"label {name!r} is already defined", n, toks[0].col)
                sym[name] = out.labels[name] = addr
                toks = toks[2:]
            if not toks:
                continue
            head = toks[0]
            if head.kind != "IDENT":
                raise AsmError(f"expected a mnemonic or directive, got {head.text!r}", n, head.col)
            word, rest = head.low, toks[1:]
            if word.startswith("."):
                if word == ".config":     # may span lines until the closing brace
                    while not any(t.text == "}" for t in rest) and i < len(lines):
                        rest = rest + tokenize(lines[i][1], lines[i][0])
                        i += 1
                addr = _directive(out, word, rest, head, lookup, external, addr, ctx)
                continue
            if word not in MNEMONIC_OPS:
                raise AsmError(_unknown_mnemonic(head, rest), n, head.col)
            addr = _emit(out, Stmt("instr", n, addr, head, rest, ctx), addr)
        except AsmError as e:
            raise e.with_note(ctx) from None
    return out


def _unknown_mnemonic(head: Token, rest: Sequence[Token]) -> str:
    msg = f"unknown mnemonic {head.text!r}"
    if rest and rest[0].kind == "IDENT" and rest[0].low in MNEMONIC_OPS:
        return msg + f" (missing ':' after label? try '{head.text}:')"
    close = difflib.get_close_matches(head.low, MNEMONIC_OPS, n=1)
    return msg + (f" (did you mean {close[0]!r}?)" if close else "")


def _emit(out: Parsed, stmt: Stmt, addr: int) -> int:
    if addr >= IMEM_DEPTH:
        raise AsmError(f"program too long: instruction memory holds {IMEM_DEPTH} words",
                       stmt.line)
    out.stmts.append(stmt)
    return addr + 1


def _directive(out: Parsed, word: str, rest: Sequence[Token], head: Token,
               lookup, external: set[str], addr: int, ctx: str = "") -> int:
    n, sym = head.line, out.symbols
    if word == ".define":
        if not rest or rest[0].kind != "IDENT" or len(rest) < 2:
            raise AsmError(".define needs a name and a value: .define NAME expr", n, head.col)
        name = rest[0].text
        if name in external:
            return addr                       # command-line / API define wins
        value = evaluate(rest[1:], lookup, n)
        if name in sym:
            raise AsmError(f"{name!r} is already defined", n, rest[0].col)
        sym[name] = value
    elif word == ".side_set":
        if not rest:
            raise AsmError(".side_set needs a count: .side_set n", n, head.col)
        if len(rest) > 1 and rest[-1].low == "opt":
            raise AsmError(".side_set opt is not supported: ISA v1.1 has no side-set enable "
                           "bit, so every instruction drives side (omitted side = 0)",
                           n, rest[-1].col)
        count = evaluate(rest, lookup, n)
        if not 0 <= count <= MAX_SIDE_SET:
            raise AsmError(f".side_set count {count} out of range 0..{MAX_SIDE_SET} "
                           "(the side field is 4 bits)", n, head.col)
        out.config.set("side_count", count, n, head.col)
    elif word == ".origin":
        if out.stmts:
            raise AsmError(".origin must come before the first instruction", n, head.col)
        origin = evaluate(rest, lookup, n)
        if not 0 <= origin < IMEM_DEPTH:
            raise AsmError(f".origin {origin} out of range 0..{IMEM_DEPTH - 1}", n, head.col)
        for name, a in out.labels.items():     # labels defined before it move too
            sym[name] = out.labels[name] = a - out.origin + origin
        out.origin = addr = origin
    elif word == ".word":
        if not rest:
            raise AsmError(".word needs a value", n, head.col)
        return _emit(out, Stmt("word", n, addr, None, list(rest), ctx), addr)
    elif word == ".config":
        out.config.apply(rest, lookup, n)
    elif word in (".wrap", ".wrap_target"):
        raise AsmError(f"{word} is not supported: the Polyglot ISA has no hardware wrap; "
                       "end the loop with 'jmp label'", n, head.col)
    else:
        raise AsmError(f"unknown directive {head.text!r}", n, head.col)
    return addr
