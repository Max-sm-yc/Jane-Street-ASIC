""".macro / .endm expansion. Works on text lines before tokenizing.

``\\arg`` is replaced by the call argument; ``\\@`` by a number unique to each
expansion (so ``\\@loop:`` is a local label). Expanded lines keep the line
number of the macro invocation.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .lexer import AsmError, strip_comment
from .tables import MNEMONIC_OPS

MAX_DEPTH = 16
DIRECTIVES = {".define", ".macro", ".endm", ".side_set", ".origin", ".word", ".config",
              ".wrap", ".wrap_target"}
_LINE = re.compile(r"^\s*((?:[A-Za-z_]\w*\s*:(?!:)\s*)*)(\.?[A-Za-z_]\w*)(.*)$")
_SUBST = re.compile(r"\\(@|[A-Za-z_]\w*)")


@dataclass
class _Macro:
    name: str
    params: list[str]
    body: list[tuple[int, str]]   # (source line, text)
    line: int


def _split_args(text: str) -> list[str]:
    args, depth, cur = [], 0, ""
    for ch in text:
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth -= 1
        if ch == "," and depth == 0:
            args.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip() or args:
        args.append(cur.strip())
    return args


class Expander:
    def __init__(self) -> None:
        self.macros: dict[str, _Macro] = {}
        self.counter = 0
        self.out: list[tuple[int, str, str]] = []

    def run(self, src: str) -> list[tuple[int, str, str]]:
        lines = src.splitlines()
        i = 0
        while i < len(lines):
            n, text = i + 1, strip_comment(lines[i])
            m = _LINE.match(text)
            word = m.group(2).lower() if m else ""
            if word == ".macro" and not m.group(1):
                i = self._define(lines, i, m.group(3))
                continue
            if word == ".endm":
                raise AsmError(".endm without .macro", n)
            self._emit(n, text, 0, [], "")
            i += 1
        return self.out

    def _define(self, lines: list[str], start: int, header: str) -> int:
        n = start + 1
        parts = [p for p in re.split(r"[\s,]+", header.strip()) if p]
        if not parts:
            raise AsmError(".macro needs a name", n)
        name, params = parts[0].lower(), parts[1:]
        if name in MNEMONIC_OPS:
            raise AsmError(f"macro name {name!r} collides with a mnemonic", n)
        if name in DIRECTIVES or name.startswith("."):
            raise AsmError(f"macro name {name!r} collides with a directive", n)
        if name in self.macros:
            raise AsmError(f"macro {name!r} already defined", n)
        body = []
        for j in range(start + 1, len(lines)):
            text = strip_comment(lines[j])
            m = _LINE.match(text)
            word = m.group(2).lower() if m else ""
            if word == ".endm":
                self.macros[name] = _Macro(name, params, body, n)
                return j + 1
            if word == ".macro":
                raise AsmError("nested .macro definitions are not supported", j + 1)
            body.append((j + 1, text))
        raise AsmError(f".macro {name} has no matching .endm", n)

    def _emit(self, n: int, text: str, depth: int, stack: list[str], ctx: str) -> None:
        m = _LINE.match(text)
        word = m.group(2).lower() if m else ""
        mac = self.macros.get(word)
        if mac is None:
            self.out.append((n, text, ctx))
            return
        if word in stack or depth >= MAX_DEPTH:
            raise AsmError(f"macro {word!r} is recursive ({' -> '.join(stack + [word])})", n)
        args = _split_args(m.group(3))
        if len(args) != len(mac.params):
            raise AsmError(f"macro {word!r} takes {len(mac.params)} argument(s), "
                           f"got {len(args)}", n)
        if m.group(1).strip():
            self.out.append((n, m.group(1), ctx))
        self.counter += 1
        uid = f"__{self.counter}_"
        subst = dict(zip(mac.params, args))

        def repl(mo: re.Match) -> str:
            key = mo.group(1)
            if key == "@":
                return uid
            if key not in subst:
                raise AsmError(f"macro {word!r}: unknown \\{key}", n)
            return subst[key]

        for bline, body_text in mac.body:
            note = f"[in macro {word!r}, body line {bline}, invoked at line {n}]"
            self._emit(n, _SUBST.sub(repl, body_text), depth + 1, stack + [word], note)
