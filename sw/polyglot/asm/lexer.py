"""pasm lexer: one source line -> tokens. Comments are ``;`` and ``//``."""

from __future__ import annotations

import re
from dataclasses import dataclass


class AsmError(Exception):
    """Assembler error. ``line`` is the 1-based source line, ``col`` the
    1-based column (0 when the error is about the whole line)."""

    def __init__(self, msg: str, line: int, col: int = 0):
        self.msg, self.line, self.col = msg, line, col
        super().__init__(msg)

    def with_note(self, note: str) -> "AsmError":
        return AsmError(f"{self.msg} {note}", self.line, self.col) if note else self

    def __str__(self) -> str:
        where = f"line {self.line}" + (f", col {self.col}" if self.col else "")
        return f"{where}: {self.msg}"


@dataclass(frozen=True)
class Token:
    kind: str   # NUM, FLOAT, IDENT, OP
    text: str
    col: int
    line: int = 0

    @property
    def low(self) -> str:
        return self.text.lower()


_TOKEN = re.compile(r"""
    (?P<ws>\s+)
  | (?P<FLOAT>\d+\.\d+)
  | (?P<NUM>0[xX][0-9a-fA-F_]+|0[bB][01_]+|\d[\d_]*)
  | (?P<IDENT>\.?[A-Za-z_][A-Za-z_0-9]*(?:\.[A-Za-z_][A-Za-z_0-9]*)*)
  | (?P<OP><<|>>|!=|--|::|[-+*/&|^~()\[\]{},=:!])
""", re.VERBOSE)


def strip_comment(text: str) -> str:
    cut = len(text)
    for mark in (";", "//"):
        k = text.find(mark)
        if k != -1:
            cut = min(cut, k)
    return text[:cut]


def tokenize(text: str, line: int) -> list[Token]:
    text = strip_comment(text)
    out: list[Token] = []
    pos = 0
    while pos < len(text):
        m = _TOKEN.match(text, pos)
        if not m:
            raise AsmError(f"unexpected character {text[pos]!r}", line, pos + 1)
        pos = m.end()
        if m.lastgroup != "ws":
            out.append(Token(m.lastgroup, m.group(), m.start() + 1, line))
    return out


def number(tok: Token) -> int:
    t = tok.text.replace("_", "")
    if t[:2] in ("0x", "0X"):
        return int(t, 16)
    if t[:2] in ("0b", "0B"):
        return int(t, 2)
    return int(t)
