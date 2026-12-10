"""pasm disassembler. Output re-assembles to the identical words: anything that
has no canonical spelling (reserved or non-zero unused bits) becomes ``.word``."""

from __future__ import annotations

from ..isa import CfgSel, Instr, Op, decode, encode
from .tables import (ALU_OPS, CFG_FIELDS, CFG_VALUE_NAMES, COND_CANON, CRC_OPS,
                     EDGE_IDX, IN_SRC, MOV_REG, OUT_DST, SET_DST, SETR_DST,
                     WAIT_SRC)


class _NotCanonical(Exception):
    pass


def _name(table: dict[str, int], value: int) -> str:
    """Shortest keyword for ``value`` (first one listed)."""
    for k, v in table.items():
        if v == value:
            return k
    raise _NotCanonical


def _imm(v: int) -> str:
    return f"{v:#x}" if v > 255 else str(v)


def _cfg(a) -> str:
    sel = a["sel"]
    name = CfgSel(sel).name.lower()
    if a["imm"] == 0:
        return f"cfg {name}, 0"
    parts = []
    for fname, (lsb, width) in CFG_FIELDS[sel].items():
        v = a["imm"] >> lsb & ((1 << width) - 1)
        if not v:
            continue
        names = CFG_VALUE_NAMES.get((sel, fname))
        if names:
            canon = {}
            for k, x in names.items():
                canon.setdefault(x, k)
            parts.append(f"{fname}={canon[v]}")
        else:
            parts.append(fname if width == 1 else f"{fname}={v}")
    return f"cfg {name} " + " ".join(parts)


def _format(i: Instr, tgt) -> str:
    a, op = i.args, i.op
    if op is Op.JMP:
        cond = COND_CANON[a["cond"]]
        return f"jmp {tgt(a['target'])}" if a["cond"] == 0 else f"jmp {cond} {tgt(a['target'])}"
    if op is Op.WAIT:
        if not a["timeout_en"] and a["alt"]:
            raise _NotCanonical
        if a["src"] in (WAIT_SRC["pin"], WAIT_SRC["gpio"]) and a["idx"] > 15:
            raise _NotCanonical      # aliases pin idx-16; the assembler rejects it
        idx = str(a["idx"])
        if a["src"] == WAIT_SRC["edge"]:
            idx = _name(EDGE_IDX, a["idx"])
        s = f"wait {a['pol']} {_name(WAIT_SRC, a['src'])} {idx}"
        return s + (f" timeout {tgt(a['alt'])}" if a["timeout_en"] else "")
    if op is Op.IN:
        return f"in {_name(IN_SRC, a['src'])}, {a['count'] or 32}"
    if op is Op.OUT:
        return f"out {_name(OUT_DST, a['dst'])}, {a['count'] or 32}"
    if op is Op.PUSHPULL:
        s = ("pull" if a["dir"] else "push") + (" ifempty" if a["dir"] and a["if_fullempty"]
                                                else " iffull" if a["if_fullempty"] else "")
        return s + ("" if a["block"] else " noblock")
    if op is Op.MOV:
        if a["dst"] == a["src"] == MOV_REG["y"] and a["op"] == 0:
            return "nop"
        pre = ("", "~", "::")[a["op"]]
        return f"mov {_name(MOV_REG, a['dst'])}, {pre}{_name(MOV_REG, a['src'])}"
    if op is Op.IRQ:
        mode = "clear" if a["clr"] else "wait" if a["wait"] else "set"
        return f"irq {mode} {a['idx']}"
    if op is Op.SET:
        return f"set {_name(SET_DST, a['dst'])}, {_imm(a['imm'])}"
    if op is Op.SETR:
        return f"setr {_name(SETR_DST, a['dst'])}, {_imm(a['imm'])}"
    if op is Op.CFG:
        return _cfg(a)
    if op is Op.CRC:
        return f"crc {_name(CRC_OPS, a['op'])}"
    if op is Op.JTAB:
        if a["lo"] + (a["width"] or 8) > 32:
            raise _NotCanonical      # the assembler rejects windows past ISR bit 31
        return f"jtab {tgt(a['base'])}, {a['lo']}, {a['width'] or 8}"
    if op in ALU_OPS:
        d = "y" if a["dst"] else "x"
        if a["use_reg"]:
            if a["imm"]:
                raise _NotCanonical
            return f"{op.name.lower()} {d}, {'x' if a['dst'] else 'y'}"
        return f"{op.name.lower()} {d}, {_imm(a['imm'])}"
    raise _NotCanonical


def _targets(instrs: list[Instr | None]) -> set[int]:
    out = set()
    for i in instrs:
        if i is None:
            continue
        a = i.args
        if i.op is Op.JMP:
            out.add(a["target"])
        elif i.op is Op.WAIT and a["timeout_en"]:
            out.add(a["alt"])
        elif i.op is Op.JTAB:
            out.add(a["base"])
    return out


def disassemble(words: list[int], *, labels: dict[str, int] | None = None) -> str:
    """Text that assembles back to ``words``. ``labels`` names addresses;
    other jump targets inside the program get ``L<addr>`` labels."""
    instrs: list[Instr | None] = []
    for w in words:
        try:
            i = decode(w)
            if encode(i) != w:
                raise ValueError
            instrs.append(i)
        except ValueError:
            instrs.append(None)
    names: dict[int, str] = {}
    for n, addr in (labels or {}).items():
        names.setdefault(addr, n)
    taken = set(labels or {})
    for addr in sorted(_targets(instrs)):
        if addr < len(words) and addr not in names:
            n = f"L{addr}"
            while n in taken:
                n += "_"
            names[addr] = n
            taken.add(n)

    def tgt(addr: int) -> str:
        return names.get(addr, str(addr)) if addr < len(words) else str(addr)

    body: list[str] = []
    max_side = 0
    for addr, (w, i) in enumerate(zip(words, instrs)):
        if addr in names:
            body.append(f"{names[addr]}:")
        try:
            if i is None:
                raise _NotCanonical
            text = _format(i, tgt)
            if i.side:
                text += f" side {i.side}"
                max_side = max(max_side, i.side)
            if i.delay:
                text += f" [{i.delay}]"
        except (_NotCanonical, KeyError):
            text = f".word {w:#010x}"
        body.append("    " + text)
    head = [f".side_set {max_side.bit_length()}"] if max_side else []
    return "\n".join(head + body) + "\n"
