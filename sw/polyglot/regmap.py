"""Host register map (P7c). Normative table: docs/host.md.

Address = ``addr[15:12]`` (must be 0) | ``addr[11:8]`` block | ``addr[7:0]`` offset.
Block 0 is global, block e+1 is engine e's. Registers are 32 bit, word
aligned (``addr[1:0]`` ignored).

Readback structure (the RTL uses the same one, for routing): every engine has
a local mux selected by ``addr[7:0]``; the chip then does one (N+1):1 select
on ``addr[11:8]`` (global block + N engine blocks). No other path.

Config registers are state in the model: the ``EngineConfig`` of the engine
(plus raw CRC parameter registers). A write while the engine is halted builds
a new config, validates it (``EngineConfig.__post_init__`` etc.) and calls
``Engine.reconfigure``; a bad value or a running engine ignores the write and
sets ``wr_err``.
"""

from __future__ import annotations

from dataclasses import replace

from .coder import CoderConfig
from .crc import CrcConfig

ID = 0x504C5947      # "PLYG"
VERSION = 0x00010200  # ISA 1.2, host 0
M32 = 0xFFFFFFFF

# global offsets
G_ID, G_VERSION, G_CTRL_STATUS, G_IRQ_FLAGS, G_IRQ_OUT_MASK, G_ERR_FLAGS, G_STATUS, G_CTRL = \
    0x00, 0x04, 0x08, 0x0C, 0x10, 0x14, 0x18, 0x1C

# STATUS / ERR_FLAGS bit layout
ST_RUNNING, ST_HOST_OVF, ST_HOST_UNF, ST_ENG_OVF = 0, 4, 8, 12   # 4-bit fields
ST_IRQ_FLAGS, ST_WR_ERR, ST_HOSTQ_OVF, ST_IRQ_OUT = 16, 24, 25, 26
ERR_W1C = 0x0FF0 | 1 << ST_WR_ERR | 1 << ST_HOSTQ_OVF  # eng_ovf[15:12] is read-only
ERR_BITS = 0xFFF0 | 1 << ST_WR_ERR | 1 << ST_HOSTQ_OVF

# engine register offsets (name -> offset); each is 32 bits wide
E_REGS = {
    "DIV": 0x00, "PIN_IN": 0x04, "PIN_OUT": 0x08, "PIN_SET": 0x0C, "PIN_SIDE": 0x10,
    "SHIFT": 0x14, "FIFO": 0x18, "RESYNC": 0x1C, "CODER_TX": 0x20, "CODER_RX": 0x24,
    "CRC_A_CTL": 0x28, "CRC_A_POLY": 0x2C, "CRC_A_INIT": 0x30, "CRC_A_XOROUT": 0x34,
    "CRC_A_RESIDUE": 0x38,
    "CRC_B_CTL": 0x3C, "CRC_B_POLY": 0x40, "CRC_B_INIT": 0x44, "CRC_B_XOROUT": 0x48,
    "CRC_B_RESIDUE": 0x4C,
    "WRAP": 0x50,
    "TX_RING_BASE": 0x54, "TX_RING_SIZE": 0x58, "TX_RING_HEAD": 0x5C, "TX_RING_TAIL": 0x60,
    "RX_RING_BASE": 0x64, "RX_RING_SIZE": 0x68, "RX_RING_HEAD": 0x6C, "RX_RING_TAIL": 0x70,
    "RX_DEST": 0x74, "PC": 0x78, "FLAGS": 0x7C, "STATE": 0x80,
    "TX_RING_COUNT": 0x84, "RX_RING_COUNT": 0x88,
}
RO = {"TX_RING_HEAD", "TX_RING_TAIL", "RX_RING_HEAD", "RX_RING_TAIL", "PC", "STATE",
      "TX_RING_COUNT", "RX_RING_COUNT"}
FLAG_BITS = ("line_ovf", "line_unf", "stuff_err", "line_err", "overflow", "illegal")

# plain bit-field registers: offset -> [(EngineConfig field, lsb, width)]
SIMPLE = {
    0x00: [("div_int", 0, 16), ("div_frac", 16, 8)],
    0x04: [("in_base", 0, 4), ("jmp_pin", 8, 4)],
    0x08: [("out_base", 0, 4), ("out_count", 8, 5)],
    0x0C: [("set_base", 0, 4), ("set_count", 8, 5)],
    0x10: [("side_base", 0, 4), ("side_count", 8, 5)],
    0x14: [("in_shift_right", 0, 1), ("out_shift_right", 1, 1), ("autopush", 2, 1),
           ("autopull", 3, 1), ("push_thresh", 8, 6), ("pull_thresh", 16, 6)],
    0x18: [("fifo_depth", 0, 3)],
    0x1C: [("resync", 0, 5)],
    0x50: [("wrap_bottom", 0, 8), ("wrap_top", 8, 8), ("wrap_en", 16, 1)],
}
BOOLS = {"in_shift_right", "out_shift_right", "autopush", "autopull", "wrap_en"}
CRC_FIELDS = ("ctl", "poly", "init", "xorout", "residue")


def crc_raw(c: CrcConfig) -> dict[str, int]:
    return dict(ctl=c.width | int(c.refin) << 8 | int(c.refout) << 9, poly=c.poly,
                init=c.init, xorout=c.xorout, residue=c.residue)


def crc_cfg(raw: dict[str, int]) -> CrcConfig:
    """Raw registers -> CrcConfig (parameters masked to the width)."""
    w = raw["ctl"] & 63
    if not 1 <= w <= 32:
        raise ValueError("CRC width must be 1..32")
    m = (1 << w) - 1
    return CrcConfig(w, raw["poly"] & m, raw["init"] & m, bool(raw["ctl"] >> 8 & 1),
                     bool(raw["ctl"] >> 9 & 1), raw["xorout"] & m, raw["residue"] & m)


def pack(cfg, fields) -> int:
    v = 0
    for name, lsb, w in fields:
        v |= (int(getattr(cfg, name)) & ((1 << w) - 1)) << lsb
    return v


def config_words(cfg, rings=None) -> list[tuple[int, int]]:
    """EngineConfig -> [(offset, value)] in a safe write order (CRC width first)."""
    out = [(off, pack(cfg, f)) for off, f in SIMPLE.items()]
    out += [(E_REGS["CODER_TX"], cfg.coder_tx.to_cfg()), (E_REGS["CODER_RX"], cfg.coder_rx.to_cfg())]
    for bank, c in (("A", cfg.crc_a), ("B", cfg.crc_b)):
        raw = crc_raw(c)
        out += [(E_REGS[f"CRC_{bank}_{f.upper()}"], raw[f]) for f in CRC_FIELDS]
    return sorted(out)


class Regmap:
    def __init__(self, chip):
        self.chip = chip
        self.crc = [[crc_raw(e.cfg.crc_a), crc_raw(e.cfg.crc_b)] for e in chip.engines]

    # -- reads ---------------------------------------------------------------
    def read(self, addr: int) -> int:
        """Per-engine local mux on addr[7:0], then (N+1):1 on addr[11:8]."""
        off, sel = addr & 0xFC, addr >> 8 & 15
        cands = [self._g_read(off)] + [self._e_read(e, off) for e in range(self.chip.n)]
        return cands[sel] if sel <= self.chip.n and addr >> 12 == 0 else 0

    def status_word(self) -> int:
        c = self.chip
        e_ovf = sum(int(e.flags["line_ovf"] or e.flags["overflow"]) << k
                    for k, e in enumerate(c.engines))
        run = sum(int(e.running) << k for k, e in enumerate(c.engines))
        return (run << ST_RUNNING | _bits(c.host_ovf) << ST_HOST_OVF
                | _bits(c.host_unf) << ST_HOST_UNF | e_ovf << ST_ENG_OVF
                | c.irq_flags << ST_IRQ_FLAGS | int(c.wr_err) << ST_WR_ERR
                | int(c.hostq_ovf) << ST_HOSTQ_OVF | c.irq_out << ST_IRQ_OUT)

    def _g_read(self, off: int) -> int:
        c = self.chip
        st = self.status_word()
        return {
            G_ID: ID, G_VERSION: VERSION,
            G_CTRL_STATUS: st & 0xF | c.n << 8 | _bits(e.exec_pending for e in c.engines) << 16,
            G_IRQ_FLAGS: c.irq_flags, G_IRQ_OUT_MASK: c.irq_out_mask,
            G_ERR_FLAGS: st & ERR_BITS, G_STATUS: st,
        }.get(off, 0)

    def _e_read(self, e: int, off: int) -> int:
        eng, d = self.chip.engines[e], self.chip.dmem
        cfg = eng.cfg
        if off in SIMPLE:
            return pack(cfg, SIMPLE[off])
        if off in (0x20, 0x24):
            return (cfg.coder_tx if off == 0x20 else cfg.coder_rx).to_cfg()
        if 0x28 <= off <= 0x4C:
            bank, f = divmod(off - 0x28, 0x14)
            return self.crc[e][bank][CRC_FIELDS[f // 4]]
        tx, rx = d.tx[e], d.rx[e]
        return {
            0x54: tx.base, 0x58: tx.size, 0x5C: tx.head, 0x60: tx.tail,
            0x64: rx.base, 0x68: rx.size, 0x6C: rx.head, 0x70: rx.tail,
            0x74: d.rx_dest[e], 0x78: eng.pc,
            0x7C: sum(int(eng.flags[k]) << i for i, k in enumerate(FLAG_BITS)),
            0x80: int(eng.running) | int(eng.stalled) << 1 | int(eng.exec_pending) << 2,
            0x84: tx.count, 0x88: rx.count,
        }.get(off, 0)

    # -- writes (called when the host op is applied, end of clk) -----------------
    def write(self, addr: int, val: int) -> None:
        c, val = self.chip, val & M32
        off, sel = addr & 0xFC, addr >> 8 & 15
        if addr >> 12 or sel > c.n:
            c.wr_err = True
        elif sel == 0:
            self._g_write(off, val)
        else:
            self._e_write(sel - 1, off, val)

    def _g_write(self, off: int, val: int) -> None:
        c = self.chip
        if off == G_IRQ_FLAGS:
            c.irq_flags &= ~val & 0xFF
        elif off == G_IRQ_OUT_MASK:
            c.irq_out_mask = val & 0xFF
        elif off == G_ERR_FLAGS:
            c.clear_err(val & ERR_W1C)
        elif off == G_CTRL:
            c.ctrl(val >> 24 & 255, val >> 16 & 255, val >> 8 & 255, val & 255)  # ctrl masks to N
        else:
            c.wr_err = True    # read-only or unmapped

    def _e_write(self, e: int, off: int, val: int) -> None:
        c = self.chip
        eng = c.engines[e]
        names = {v: k for k, v in E_REGS.items()}
        name = names.get(off)
        if name is None or name in RO:
            c.wr_err = True
        elif name == "FLAGS":
            for i, k in enumerate(FLAG_BITS):   # W1C, allowed while running
                if val >> i & 1:
                    eng.flags[k] = False
        elif eng.running:
            c.wr_err = True    # config only while halted
        else:
            try:
                self._cfg_write(e, off, name, val)
            except ValueError:
                c.wr_err = True

    def _cfg_write(self, e: int, off: int, name: str, val: int) -> None:
        eng, d = self.chip.engines[e], self.chip.dmem
        cfg = eng.cfg
        if off in SIMPLE:
            kw = {}
            for f, lsb, w in SIMPLE[off]:
                v = val >> lsb & ((1 << w) - 1)
                kw[f] = bool(v) if f in BOOLS else v
            eng.reconfigure(replace(cfg, **kw))
        elif name in ("CODER_TX", "CODER_RX"):
            f = "coder_tx" if name == "CODER_TX" else "coder_rx"
            eng.reconfigure(replace(cfg, **{f: CoderConfig.from_cfg(val)}))
        elif name.startswith("CRC_"):
            bank = 0 if name[4] == "A" else 1
            raw = dict(self.crc[e][bank])
            raw[name.split("_", 2)[2].lower()] = val & (0x33F if name.endswith("CTL") else M32)
            new = crc_cfg(raw)
            eng.reconfigure(replace(cfg, **{"crc_a" if bank == 0 else "crc_b": new}))
            self.crc[e][bank] = raw
        elif name == "RX_DEST":
            d.check_dest(e, val & 15)
            d.rx_dest[e] = val & 15
        else:  # ring base/size
            kind = "tx" if name.startswith("TX") else "rx"
            ring = (d.tx if kind == "tx" else d.rx)[e]
            base, size = (val & 0xFFFF, ring.size) if name.endswith("BASE") else (ring.base, val & 0xFFFF)
            d.check_ring(e, kind, base, size)
            d.set_ring(e, kind, base, size)


def _bits(seq) -> int:
    return sum(int(bool(x)) << k for k, x in enumerate(seq))
