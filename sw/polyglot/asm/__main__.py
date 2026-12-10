"""CLI: ``python -m polyglot.asm in.pasm -o out.json`` and ``--disasm in.json``."""

from __future__ import annotations

import argparse
import dataclasses
import json
import sys
from pathlib import Path

from . import AsmError, assemble, disassemble


def _define(text: str) -> tuple[str, int]:
    name, _, val = text.partition("=")
    try:
        return name, int(val, 0)
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected NAME=INT, got {text!r}") from None


def _bad_word(w):
    raise ValueError(f"word {w!r} must be a hex string")


def _report(path: Path, src: str, e: AsmError) -> None:
    print(f"{path}: {e}", file=sys.stderr)
    lines = src.splitlines()
    if 1 <= e.line <= len(lines):
        print(f"    {lines[e.line - 1].strip()}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m polyglot.asm",
                                 description="Polyglot pasm assembler / disassembler")
    ap.add_argument("input", type=Path, help="source .pasm (or .json with --disasm)")
    ap.add_argument("-o", "--output", type=Path, help="output file (default: stdout)")
    ap.add_argument("--disasm", action="store_true", help="disassemble a JSON image")
    ap.add_argument("-D", dest="defines", action="append", type=_define, default=[],
                    metavar="NAME=INT", help="define a symbol (overrides .define)")
    ap.add_argument("--origin", type=int, default=0, help="load address (default 0)")
    ns = ap.parse_args(argv)
    try:
        src = ns.input.read_text(encoding="utf-8")
    except OSError as e:
        print(f"{ns.input}: cannot read file: {e.strerror}", file=sys.stderr)
        return 1
    if ns.disasm:
        try:
            img = json.loads(src)
            words = [int(w, 16) if isinstance(w, str) else _bad_word(w) for w in img["words"]]
            text = disassemble(words, labels=img.get("labels"))
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            print(f"{ns.input}: not a pasm JSON image ({type(e).__name__}: {e}); expected "
                  '{"words": ["0x..."], "labels": {...}}', file=sys.stderr)
            return 1
        (ns.output.write_text(text, encoding="utf-8") if ns.output else sys.stdout.write(text))
        return 0
    try:
        prog = assemble(src, origin=ns.origin, defines=dict(ns.defines))
    except AsmError as e:
        _report(ns.input, src, e)
        return 1
    img = {"words": [f"0x{w:08x}" for w in prog.words],
           "config": dataclasses.asdict(prog.config),
           "labels": prog.labels, "origin": prog.origin}
    text = json.dumps(img, indent=2) + "\n"
    (ns.output.write_text(text, encoding="utf-8") if ns.output else sys.stdout.write(text))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
