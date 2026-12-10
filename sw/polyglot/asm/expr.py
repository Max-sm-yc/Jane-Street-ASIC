"""Constant expressions: + - * / << >> & | ^ ~ ( ), numbers, defines, labels."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from .lexer import AsmError, Token, number

# binary operator levels, loosest first
_LEVELS = (("|",), ("^",), ("&",), ("<<", ">>"), ("+", "-"), ("*", "/"))


def _apply(op: str, a: int, b: int, tok: Token) -> int:
    if op == "|":
        return a | b
    if op == "^":
        return a ^ b
    if op == "&":
        return a & b
    if op == "<<" or op == ">>":
        if b < 0 or b > 64:
            raise AsmError(f"shift count {b} out of range 0..64", tok.line, tok.col)
        return a << b if op == "<<" else a >> b
    if op == "+":
        return a + b
    if op == "-":
        return a - b
    if op == "*":
        return a * b
    if b == 0:
        raise AsmError("division by zero", tok.line, tok.col)
    return a // b


class _Parser:
    def __init__(self, toks: Sequence[Token], lookup: Callable[[Token], int], line: int):
        self.t, self.lookup, self.line, self.i = toks, lookup, line, 0

    def peek(self) -> Token | None:
        return self.t[self.i] if self.i < len(self.t) else None

    def binary(self, level: int) -> int:
        if level == len(_LEVELS):
            return self.unary()
        v = self.binary(level + 1)
        while (t := self.peek()) and t.kind == "OP" and t.text in _LEVELS[level]:
            self.i += 1
            v = _apply(t.text, v, self.binary(level + 1), t)
        return v

    def unary(self) -> int:
        t = self.peek()
        if t is None:
            col = self.t[-1].col if self.t else 0
            raise AsmError("expression ends too early", self.line, col)
        self.i += 1
        if t.kind == "OP" and t.text in ("-", "+", "~"):
            v = self.unary()
            return -v if t.text == "-" else ~v if t.text == "~" else v
        if t.kind == "OP" and t.text == "(":
            v = self.binary(0)
            c = self.peek()
            if not (c and c.kind == "OP" and c.text == ")"):
                raise AsmError("missing ')'", t.line, t.col)
            self.i += 1
            return v
        if t.kind == "NUM":
            return number(t)
        if t.kind == "FLOAT":
            raise AsmError(f"fractional number {t.text} not allowed here", t.line, t.col)
        if t.kind == "IDENT":
            return self.lookup(t)
        raise AsmError(f"unexpected {t.text!r} in expression", t.line, t.col)


def evaluate_prefix(toks: Sequence[Token], start: int,
                    lookup: Callable[[Token], int], line: int) -> tuple[int, int]:
    """Evaluate the longest expression starting at toks[start].
    Returns (value, index of the first token not consumed)."""
    if start >= len(toks):
        raise AsmError("missing value", line, toks[-1].col if toks else 0)
    p = _Parser(toks, lookup, line)
    p.i = start
    v = p.binary(0)
    return v, p.i


def evaluate(toks: Sequence[Token], lookup: Callable[[Token], int], line: int) -> int:
    """Evaluate all of ``toks`` as one expression."""
    if not toks:
        raise AsmError("missing value", line)
    v, end = evaluate_prefix(toks, 0, lookup, line)
    if end != len(toks):
        t = toks[end]
        raise AsmError(f"unexpected {t.text!r} in expression", t.line, t.col)
    return v
