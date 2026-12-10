"""Pass 2 operand parsing: one handler per mnemonic returns ``(Op, args)``."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from ..isa import Cond, Op
from .expr import evaluate_prefix
from .lexer import AsmError, Token
from .tables import (ALU_OPS, CFG_ALIASES, CFG_FIELDS, CFG_SELS, CFG_VALUE_NAMES,
                     COND_NAMES, CRC_OPS, EDGE_IDX, IN_SRC, MOV_REG, OUT_DST,
                     SET_DST, SETR_DST, WAIT_SRC)

Result = tuple[Op, dict[str, int]]


class Args:
    """Cursor over the operand tokens of one instruction."""

    def __init__(self, toks: Sequence[Token], lookup: Callable[[Token], int],
                 line: int, mnemonic: str, col: int):
        self.t, self.lookup, self.line, self.m, self.i = list(toks), lookup, line, mnemonic, 0
        self.col = col

    def peek(self, k: int = 0) -> Token | None:
        return self.t[self.i + k] if self.i + k < len(self.t) else None

    def err(self, msg: str, tok: Token | None = None) -> AsmError:
        tok = tok or self.peek()
        return AsmError(f"{self.m}: {msg}", self.line, tok.col if tok else self.col)

    def next(self, what: str) -> Token:
        t = self.peek()
        if t is None:
            raise self.err(f"missing {what}")
        self.i += 1
        return t

    def is_op(self, text: str, k: int = 0) -> bool:
        t = self.peek(k)
        return t is not None and t.kind == "OP" and t.text == text

    def comma(self, required: bool = False) -> None:
        if self.is_op(","):
            self.i += 1
        elif required:
            raise self.err("expected ','")

    def expr(self, what: str) -> int:
        if self.peek() is None:
            raise self.err(f"missing {what}")
        v, self.i = evaluate_prefix(self.t, self.i, self.lookup, self.line)
        return v

    def ranged(self, what: str, lo: int, hi: int) -> int:
        tok = self.peek()
        v = self.expr(what)
        if not lo <= v <= hi:
            raise self.err(f"{what} {v} out of range {lo}..{hi}", tok)
        return v

    def keyword(self, table: dict[str, int], what: str) -> int:
        t = self.next(what)
        if t.kind == "IDENT" and t.low in table:
            return table[t.low]
        raise self.err(f"expected {what} (one of: {', '.join(table)}), got {t.text!r}", t)

    def opt_keyword(self, table: dict[str, int]) -> int | None:
        t = self.peek()
        if t is not None and t.kind == "IDENT" and t.low in table:
            self.i += 1
            return table[t.low]
        return None

    def done(self) -> None:
        t = self.peek()
        if t is not None:
            raise self.err(f"unexpected {t.text!r}", t)


def h_jmp(a: Args) -> Result:
    t, n = a.peek(), 0
    spelled = None
    if t is not None and t.text == "!" and a.peek(1) and a.peek(1).kind == "IDENT":
        spelled, n = "!" + a.peek(1).low, 2
    elif t is not None and t.kind == "IDENT":
        spelled, n = t.low, 1
        if a.is_op("--", 1):
            spelled, n = t.low + "--", 2
        elif a.is_op("!=", 1) and a.peek(2) and a.peek(2).kind == "IDENT":
            spelled, n = f"{t.low}!={a.peek(2).low}", 3
    nxt = a.peek(n)
    # a bare word is a condition only if a target follows (not an operator
    # that continues an expression such as ``pin+1``)
    bare_ok = n > 1 or (nxt is not None and (nxt.kind != "OP" or nxt.text == ","))
    if spelled in COND_NAMES and bare_ok:
        a.i += n
        cond = COND_NAMES[spelled]
        a.comma()
    elif spelled is not None and (n > 1 or t.text == "!" or bare_ok):
        raise a.err(f"unknown condition {spelled!r}; valid: {', '.join(COND_NAMES)}", t)
    else:
        cond = Cond.ALWAYS
    target = a.expr("jump target")
    return Op.JMP, {"cond": int(cond), "target": target}


def h_wait(a: Args) -> Result:
    pol = a.ranged("polarity", 0, 1)
    src = a.keyword(WAIT_SRC, "wait source")
    if src == WAIT_SRC["edge"]:
        idx = a.opt_keyword(EDGE_IDX)
        if idx is None:
            idx = a.expr("edge index (any, rising, falling or 0..2)")
    elif src in (WAIT_SRC["pin"], WAIT_SRC["gpio"]):
        idx = a.ranged("index", 0, 15)      # 16 pins; 16-31 would alias 0-15
    else:
        idx = a.expr("index")
    args = {"pol": pol, "src": src, "idx": idx}
    t = a.peek()
    if t is not None and t.low == "timeout":
        a.i += 1
        args.update(timeout_en=1, alt=a.expr("timeout target"))
    return Op.WAIT, args


def _count(a: Args) -> int:
    v = a.ranged("count", 1, 32)
    return v & 31   # 32 is encoded as 0


def h_in(a: Args) -> Result:
    src = a.keyword(IN_SRC, "IN source")
    a.comma(required=True)
    return Op.IN, {"src": src, "count": _count(a)}


def h_out(a: Args) -> Result:
    dst = a.keyword(OUT_DST, "OUT destination")
    a.comma(required=True)
    return Op.OUT, {"dst": dst, "count": _count(a)}


def _pushpull(direction: int, a: Args) -> Result:
    flag = "ifempty" if direction else "iffull"
    other = "iffull" if direction else "ifempty"
    args = {"dir": direction, "if_fullempty": 0, "block": 1}
    seen: set[str] = set()
    while (t := a.peek()) is not None:
        w = t.low
        if w in seen:
            raise a.err(f"{w!r} given twice", t)
        if w == flag:
            args["if_fullempty"] = 1
        elif w == other:
            raise a.err(f"{w!r} is only valid for {'push' if direction else 'pull'}; "
                        f"use {flag!r}", t)
        elif w in ("block", "noblock"):
            args["block"] = int(w == "block")
            seen.update(("block", "noblock"))
        else:
            raise a.err(f"unexpected {t.text!r} (expected {flag}, block or noblock)", t)
        seen.add(w)
        a.i += 1
    return Op.PUSHPULL, args


def h_push(a: Args) -> Result:
    return _pushpull(0, a)


def h_pull(a: Args) -> Result:
    return _pushpull(1, a)


def h_mov(a: Args) -> Result:
    dst = a.keyword(MOV_REG, "MOV destination")
    a.comma(required=True)
    op = 0
    t = a.peek()
    if t is not None and t.kind == "OP" and t.text in ("!", "~", "::"):
        a.i += 1
        op = 2 if t.text == "::" else 1
    return Op.MOV, {"dst": dst, "op": op, "src": a.keyword(MOV_REG, "MOV source")}


def h_nop(a: Args) -> Result:
    return Op.MOV, {"dst": MOV_REG["y"], "src": MOV_REG["y"]}


def h_irq(a: Args) -> Result:
    mode = a.opt_keyword({"set": 0, "clear": 1, "wait": 2}) or 0
    idx = a.expr("IRQ index")
    return Op.IRQ, {"clr": int(mode == 1), "wait": int(mode == 2), "idx": idx}


def h_set(a: Args) -> Result:
    dst = a.keyword(SET_DST, "SET destination")
    a.comma(required=True)
    return Op.SET, {"dst": dst, "imm": a.expr("immediate")}


def h_setr(a: Args) -> Result:
    dst = a.keyword(SETR_DST, "SETR register")
    a.comma(required=True)
    return Op.SETR, {"dst": dst, "imm": a.expr("immediate")}


def h_crc(a: Args) -> Result:
    return Op.CRC, {"op": a.keyword(CRC_OPS, "CRC operation")}


def h_jtab(a: Args) -> Result:
    base = a.expr("table base")
    a.comma(required=True)
    lo = a.expr("low bit")
    a.comma(required=True)
    width = a.ranged("width", 1, 8)
    if lo + width > 32:
        raise a.err(f"lo+width = {lo + width} reads past ISR bit 31 (isa.md reads those "
                    "bits as 0, which is almost never intended); keep lo+width <= 32")
    return Op.JTAB, {"base": base, "lo": lo, "width": width & 7}


def _alu(op: Op) -> Callable[[Args], Result]:
    def handler(a: Args) -> Result:
        dst = a.keyword({"x": 0, "y": 1}, "destination register (x or y)")
        a.comma(required=True)
        t = a.peek()
        if t is not None and t.kind == "IDENT" and t.low in ("x", "y") and len(a.t) == a.i + 1:
            a.i += 1
            if (t.low == "y") != (dst == 0):
                raise a.err(f"operand must be the other register ({'y' if dst == 0 else 'x'})", t)
            return op, {"dst": dst, "use_reg": 1}
        return op, {"dst": dst, "imm": a.expr("immediate or register")}
    return handler


def _named_cfg(a: Args, sel: int) -> int:
    fields = CFG_FIELDS[sel]
    imm, seen = 0, set()
    while (t := a.peek()) is not None:
        if t.kind != "IDENT":
            raise a.err(f"expected a field name, got {t.text!r}", t)
        a.i += 1
        name = CFG_ALIASES.get(t.low, t.low)
        if name not in fields:
            raise a.err(f"unknown field {t.text!r} for CFG {CFG_SELS_REV[sel]}; "
                        f"valid: {', '.join(fields)}", t)
        if name in seen:
            raise a.err(f"field {name!r} given twice", t)
        seen.add(name)
        lsb, width = fields[name]
        if a.is_op("="):
            a.i += 1
            names = CFG_VALUE_NAMES.get((sel, name), {})
            v = a.opt_keyword(names)
            if v is None:
                v = a.expr(f"value for {name}")
        elif width == 1:
            v = 1
        else:
            raise a.err(f"field {name!r} needs a value ({name}=...)", t)
        if not 0 <= v < 1 << width:
            raise a.err(f"{name}={v} out of range 0..{(1 << width) - 1}", t)
        imm |= v << lsb
        a.comma()
    return imm


CFG_SELS_REV = {v: k for k, v in CFG_SELS.items()}


def h_cfg(a: Args) -> Result:
    sel = a.keyword(CFG_SELS, "CFG selector")
    a.comma()
    fields = CFG_FIELDS[sel]
    rest = a.t[a.i:]
    named = any(t.text == "=" for t in rest) or (
        bool(rest) and all(t.kind == "IDENT" or t.text == "," for t in rest)
        and CFG_ALIASES.get(rest[0].low, rest[0].low) in fields)
    imm = _named_cfg(a, sel) if named else a.expr("immediate")
    return Op.CFG, {"sel": sel, "imm": imm}


HANDLERS: dict[str, Callable[[Args], Result]] = {
    "jmp": h_jmp, "wait": h_wait, "in": h_in, "out": h_out, "push": h_push,
    "pull": h_pull, "mov": h_mov, "nop": h_nop, "irq": h_irq, "set": h_set,
    "setr": h_setr, "cfg": h_cfg, "crc": h_crc, "jtab": h_jtab,
    **{op.name.lower(): _alu(op) for op in ALU_OPS},
}
