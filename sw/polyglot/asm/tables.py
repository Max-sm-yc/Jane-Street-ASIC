"""Mnemonic and operand-keyword tables, derived from ``polyglot.isa`` enums so a
new enum value is accepted automatically (lowercase enum name)."""

from __future__ import annotations

from enum import IntEnum

from ..isa import (CfgSel, Cond, CrcOp, InSrc, MovReg, Op, OutDst, SetDst,
                   SetrDst, WaitSrc)

# mnemonic -> Op. PUSH and PULL share Op.PUSHPULL (dir differs); NOP is a
# pseudo-op for MOV Y, Y.
MNEMONIC_OPS: dict[str, Op] = {op.name.lower(): op for op in Op if op is not Op.PUSHPULL}
MNEMONIC_OPS.update(push=Op.PUSHPULL, pull=Op.PUSHPULL, nop=Op.MOV)
ALU_OPS = (Op.ADD, Op.SUB, Op.AND, Op.OR, Op.XOR)


def enum_names(e: type[IntEnum]) -> dict[str, int]:
    return {m.name.lower(): int(m) for m in e}


IN_SRC, OUT_DST, MOV_REG = enum_names(InSrc), enum_names(OutDst), enum_names(MovReg)
SET_DST, SETR_DST = enum_names(SetDst), enum_names(SetrDst)
WAIT_SRC, CRC_OPS, CFG_SELS = enum_names(WaitSrc), enum_names(CrcOp), enum_names(CfgSel)
EDGE_IDX = {"any": 0, "rising": 1, "falling": 2}


def _cond_spelling(c: Cond) -> str:
    n = c.name.lower()
    if c.name.startswith("NOT_"):
        return "!" + n[4:]
    if c.name == "X_NE_Y":
        return "x!=y"
    if c.name.endswith("_DEC"):
        return n[:-4] + "--"
    return n


COND_CANON: dict[int, str] = {int(c): _cond_spelling(c) for c in Cond}
# every accepted spelling: symbolic (``x--``, ``!x``) and the enum name (``x_dec``)
COND_NAMES: dict[str, int] = {v: k for k, v in COND_CANON.items()}
COND_NAMES.update({c.name.lower(): int(c) for c in Cond})

# CFG imm fields: sel -> name -> (lsb, width). Layout per docs/isa.md.
_CODER = {"mode": (0, 4), "invert": (4, 1), "idle": (5, 1), "stuff": (6, 4),
          "diff": (10, 1), "en": (11, 1)}
CFG_FIELDS: dict[int, dict[str, tuple[int, int]]] = {
    CfgSel.CODER_TX: _CODER,
    CfgSel.CODER_RX: _CODER,
    CfgSel.CRC_CTL: {"bank": (0, 1)},
    CfgSel.RESYNC: {"max_corr": (0, 4), "hard_sync_on_first_edge": (4, 1)},
    CfgSel.DIV_FRAC: {"frac": (0, 8)},
    CfgSel.LINE_FORCE: {"en": (0, 1), "p": (1, 1), "n": (2, 1), "release_oe": (3, 1)},
}
CFG_ALIASES = {"line_en": "en", "stuff_len": "stuff"}
# keyword values accepted for a field (CFG mode, CRC bank)
CODER_MODES = {"nrz": 0, "nrzi": 1, "manchester": 2, "manch": 2,
               "manchester_inv": 3, "manch_inv": 3}
CFG_VALUE_NAMES = {(CfgSel.CODER_TX, "mode"): CODER_MODES,
                   (CfgSel.CODER_RX, "mode"): CODER_MODES,
                   (CfgSel.CRC_CTL, "bank"): {"a": 0, "b": 1}}
CODER_MODE_CANON = {0: "nrz", 1: "nrzi", 2: "manchester", 3: "manchester_inv"}
