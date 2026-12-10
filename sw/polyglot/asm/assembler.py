"""pasm assembler: source text -> Program. All encoding goes through isa.encode."""

from __future__ import annotations

from dataclasses import dataclass

from ..engine import EngineConfig
from ..isa import DELAY_BITS, IMEM_DEPTH, Instr, encode
from .expr import evaluate
from .lexer import AsmError, Token
from .operands import HANDLERS, Args
from .parser import Parsed, Stmt, parse


@dataclass
class Program:
    words: list[int]
    config: EngineConfig
    labels: dict[str, int]
    source_map: list[int]      # source line of each word
    origin: int = 0            # address of words[0]


def _split_suffix(toks: list[Token], line: int):
    """-> (operand tokens, side tokens | None, delay tokens | None)."""
    k_side = next((i for i, t in enumerate(toks) if t.kind == "IDENT" and t.low == "side"), None)
    k_br = next((i for i, t in enumerate(toks) if t.text == "["), None)
    if k_side is not None and k_br is not None and k_br < k_side:
        raise AsmError("write 'side N' before '[delay]'", line, toks[k_br].col)
    delay = None
    if k_br is not None:
        if toks[-1].text != "]":
            raise AsmError("missing ']' after delay", line, toks[k_br].col)
        delay = toks[k_br + 1:-1]
        if not delay:
            raise AsmError("empty [delay]", line, toks[k_br].col)
    end_side = k_br if k_br is not None else len(toks)
    side = toks[k_side + 1:end_side] if k_side is not None else None
    if side is not None and not side:
        raise AsmError("'side' needs a value", line, toks[k_side].col)
    first = min(x for x in (k_side, k_br, len(toks)) if x is not None)
    return toks[:first], side, delay


def _instruction(st: Stmt, lookup, side_count: int) -> int:
    mn = st.mnemonic
    ops, side_t, delay_t = _split_suffix(st.toks, st.line)
    a = Args(ops, lookup, st.line, mn.low, mn.col)
    op, args = HANDLERS[mn.low](a)
    a.done()
    delay = side = 0
    if delay_t is not None:
        delay = evaluate(delay_t, lookup, st.line)
        if not 0 <= delay < 1 << DELAY_BITS:
            raise AsmError(f"delay {delay} out of range 0..{(1 << DELAY_BITS) - 1}",
                           st.line, delay_t[0].col)
    if side_t is not None:
        side = evaluate(side_t, lookup, st.line)
        limit = 1 << min(side_count, 4)
        if side_count == 0 and side:
            raise AsmError("side used but no side-set pins are configured: add "
                           "'.side_set n' (or side_count in .config)", st.line, side_t[0].col)
        if not 0 <= side < limit:
            raise AsmError(f"side {side} out of range 0..{limit - 1} "
                           f"(side_count={side_count})", st.line, side_t[0].col)
    try:
        return encode(Instr(op, delay=delay, side=side, args=args))
    except (ValueError, TypeError) as e:
        raise AsmError(str(e), st.line, mn.col) from None


def _word(st: Stmt, lookup) -> int:
    v = evaluate(st.toks, lookup, st.line)
    if not 0 <= v < 1 << 32:
        raise AsmError(f".word value {v:#x} is not a 32-bit word", st.line, st.toks[0].col)
    return v


def assemble(src: str, *, origin: int = 0, defines: dict[str, int] | None = None) -> Program:
    """Assemble pasm source. ``defines`` override same-named ``.define`` lines."""
    p: Parsed = parse(src, origin, dict(defines or {}))

    def lookup(t: Token) -> int:
        if t.text not in p.symbols:
            raise AsmError(f"undefined symbol {t.text!r}", t.line, t.col)
        return p.symbols[t.text]

    cfg = p.config.cfg
    words, smap = [], []
    for st in p.stmts:
        try:
            if st.kind == "word":
                words.append(_word(st, lookup))
            else:
                words.append(_instruction(st, lookup, cfg.side_count))
        except AsmError as e:
            raise e.with_note(st.ctx) from None
        smap.append(st.line)
    assert len(words) <= IMEM_DEPTH
    return Program(words, cfg, dict(p.labels), smap, p.origin)
