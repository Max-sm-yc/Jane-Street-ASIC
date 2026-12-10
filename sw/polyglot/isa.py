"""Polyglot ISA v1.1: single source of truth for the instruction encoding.

32-bit word: [31:27] op, [26:22] delay, [21:18] side, [17:0] operand.
Operand fields are packed MSB-first in FIELDS order, left-justified in the
18-bit operand; unused low bits are 0 on encode and ignored on decode.
See docs/isa.md for semantics.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from enum import IntEnum

IMEM_DEPTH = 256
TARGET_BITS = 9

OP_BITS, DELAY_BITS, SIDE_BITS, OPERAND_BITS = 5, 5, 4, 18


class Op(IntEnum):
    JMP = 0
    WAIT = 1
    IN = 2
    OUT = 3
    PUSHPULL = 4
    MOV = 5
    IRQ = 6
    SET = 7
    CFG = 8
    CRC = 9
    JTAB = 10
    ADD = 11
    SUB = 12
    AND = 13
    OR = 14
    XOR = 15
    SETR = 16


class Cond(IntEnum):
    ALWAYS = 0
    NOT_X = 1
    X_DEC = 2
    NOT_Y = 3
    Y_DEC = 4
    X_NE_Y = 5
    PIN = 6
    NOT_PIN = 7
    OSRE = 8
    ISRF = 9
    MATCH = 10
    NOT_MATCH = 11
    CRC_OK = 12
    NOT_CRC_OK = 13
    RX_BOTH_LOW = 14
    STUFF_ERR = 15
    TMR_Z = 16
    IRQ_SET = 17
    LTX_EMPTY = 18
    LRX_AVAIL = 19
    NOT_LTX_EMPTY = 20


class WaitSrc(IntEnum):
    PIN = 0
    GPIO = 1
    IRQ = 2
    EDGE = 3


class InSrc(IntEnum):
    PINS = 0
    X = 1
    Y = 2
    NULL = 3
    ISR = 4
    OSR = 5
    LINE = 6
    CRC = 7


class OutDst(IntEnum):
    PINS = 0
    X = 1
    Y = 2
    NULL = 3
    PINDIRS = 4
    PC = 5
    ISR = 6
    LINE = 7


class MovReg(IntEnum):
    """MOV dst and src register selector."""

    PINS = 0
    X = 1
    Y = 2
    NULL = 3
    ISR = 4
    OSR = 5
    PINDIRS = 6
    PC = 7


class MovOp(IntEnum):
    NONE = 0
    INV = 1
    REV = 2


class SetDst(IntEnum):
    PINS = 0
    PINDIRS = 1
    X = 2
    Y = 3


class SetrDst(IntEnum):
    """SETR destinations: the 16-bit control registers."""

    TMR = 0
    MATCHV = 1
    MATCHM = 2
    DIV = 3


class CrcOp(IntEnum):
    RESET = 0
    ENABLE = 1
    DISABLE = 2
    EMIT = 3


class CfgSel(IntEnum):
    CODER_TX = 0
    CODER_RX = 1
    CRC_CTL = 2
    RESYNC = 3
    DIV_FRAC = 4
    LINE_FORCE = 5


# PUSHPULL dir values.
PUSH, PULL = 0, 1

_ALU = (("dst", 1), ("use_reg", 1), ("imm", 16))

FIELDS: dict[Op, tuple[tuple[str, int], ...]] = {
    Op.JMP: (("cond", 5), ("target", TARGET_BITS)),
    Op.WAIT: (("pol", 1), ("src", 2), ("idx", 5), ("timeout_en", 1), ("alt", 9)),
    Op.IN: (("src", 3), ("count", 5)),
    Op.OUT: (("dst", 3), ("count", 5)),
    Op.PUSHPULL: (("dir", 1), ("if_fullempty", 1), ("block", 1)),
    Op.MOV: (("dst", 3), ("op", 2), ("src", 3)),
    Op.IRQ: (("clr", 1), ("wait", 1), ("idx", 3)),
    Op.SET: (("dst", 2), ("imm", 16)),
    Op.SETR: (("dst", 2), ("imm", 16)),
    Op.CFG: (("sel", 4), ("imm", 14)),
    Op.CRC: (("op", 2),),
    Op.JTAB: (("base", TARGET_BITS), ("lo", 5), ("width", 3)),
    Op.ADD: _ALU,
    Op.SUB: _ALU,
    Op.AND: _ALU,
    Op.OR: _ALU,
    Op.XOR: _ALU,
}

# Fields that are instruction addresses: must be < IMEM_DEPTH.
_ADDR_FIELDS = {"target", "base", "alt"}


class FrozenArgs(Mapping):
    """Immutable, hashable mapping; equality is by contents."""

    __slots__ = ("_items",)

    def __init__(self, data: Mapping[str, int] | None = None):
        self._items = tuple(sorted(dict(data or {}).items()))

    def __getitem__(self, key: str) -> int:
        for k, v in self._items:
            if k == key:
                return v
        raise KeyError(key)

    def __iter__(self) -> Iterator[str]:
        return (k for k, _ in self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __hash__(self) -> int:
        return hash(self._items)

    def __eq__(self, other: object) -> bool:
        if isinstance(other, FrozenArgs):
            return self._items == other._items
        if isinstance(other, Mapping):
            return self._items == tuple(sorted(dict(other).items()))
        return NotImplemented

    def __repr__(self) -> str:
        return repr(dict(self._items))


@dataclass(frozen=True)
class Instr:
    op: Op
    delay: int = 0
    side: int = 0
    args: Mapping[str, int] = field(default_factory=dict)

    def __post_init__(self):
        op = Op(self.op)
        names = {n for n, _ in FIELDS[op]}
        given = dict(self.args)
        extra = set(given) - names
        if extra:
            raise ValueError(f"{op.name}: unknown args {sorted(extra)}")
        full = {n: given.get(n, 0) for n in sorted(names)}
        object.__setattr__(self, "op", op)
        object.__setattr__(self, "args", FrozenArgs(full))


def _check(name: str, value: int, width: int, limit: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name}={value!r} must be int")
    top = (1 << width) if limit is None else limit
    if not 0 <= value < top:
        raise ValueError(f"{name}={value} out of range [0, {top})")
    return value


# WAIT EDGE idx: 0 any, 1 rising, 2 falling.
EDGE_IDX_MAX = 2
MAX_COND = Cond.NOT_LTX_EMPTY
MAX_CODER_MODE = 3
# CfgSel -> mask of defined imm bits (all other bits must be 0).
CFG_IMM_MASK = {
    CfgSel.CODER_TX: 0x0FFF,
    CfgSel.CODER_RX: 0x0FFF,
    CfgSel.CRC_CTL: 0x0001,
    CfgSel.RESYNC: 0x001F,
    CfgSel.DIV_FRAC: 0x00FF,
    CfgSel.LINE_FORCE: 0x000F,
}


def check_reserved(i: Instr) -> None:
    """Raise ValueError for reserved encodings (decode returns them as-is)."""
    a = i.args
    if i.op is Op.JMP and a["cond"] > MAX_COND:
        raise ValueError(f"JMP cond {a['cond']} reserved")
    elif i.op is Op.WAIT:
        if a["src"] == WaitSrc.EDGE and a["idx"] > EDGE_IDX_MAX:
            raise ValueError(f"WAIT EDGE idx {a['idx']} reserved")
        if a["src"] == WaitSrc.IRQ and a["idx"] > 7:
            raise ValueError(f"WAIT IRQ idx {a['idx']} > 7")
    elif i.op is Op.MOV and a["op"] == 3:
        raise ValueError("MOV op=3 reserved")
    elif i.op is Op.IRQ and a["clr"] and a["wait"]:
        raise ValueError("IRQ clr=1 wait=1 reserved")
    elif i.op is Op.CFG:
        sel, imm = a["sel"], a["imm"]
        if sel not in CFG_IMM_MASK:
            raise ValueError(f"CFG sel {sel} reserved")
        if imm & ~CFG_IMM_MASK[sel]:
            raise ValueError(f"CFG {CfgSel(sel).name} imm {imm:#x} has undefined bits set")
        if sel in (CfgSel.CODER_TX, CfgSel.CODER_RX) and (imm & 15) > MAX_CODER_MODE:
            raise ValueError(f"CFG coder mode {imm & 15} reserved")


def encode(i: Instr) -> int:
    fields = FIELDS[i.op]
    _check("delay", i.delay, DELAY_BITS)
    _check("side", i.side, SIDE_BITS)
    operand = 0
    total = 0
    for name, width in fields:
        limit = IMEM_DEPTH if name in _ADDR_FIELDS else None
        v = _check(f"{i.op.name}.{name}", i.args[name], width, limit)
        operand = (operand << width) | v
        total += width
    check_reserved(i)
    operand <<= OPERAND_BITS - total
    return (int(i.op) << 27) | (i.delay << 22) | (i.side << 18) | operand


def decode(w: int) -> Instr:
    if not 0 <= w < 1 << 32:
        raise ValueError(f"word {w:#x} is not 32-bit")
    opv = w >> 27
    try:
        op = Op(opv)
    except ValueError:
        raise ValueError(f"invalid opcode {opv}") from None
    fields = FIELDS[op]
    pos = OPERAND_BITS
    args = {}
    for name, width in fields:
        pos -= width
        args[name] = (w >> pos) & ((1 << width) - 1)
    return Instr(op, delay=(w >> 22) & 31, side=(w >> 18) & 15, args=args)
