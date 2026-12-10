"""Cycle-exact chip model core (P7a): N engines, pins, sync, IRQ, host control.

Semantics: docs/isa.md ("Chip model") and docs/host.md (pin map). The Phase 2
RTL is co-simulated against ``Chip.snapshot()`` every clk.

``step(ui_in, uio_in)`` advances one clk and returns the outputs
``(uo_out, uio_out, uio_oe)`` as driven after that clk. Host actions called
between steps (``write_imem``, ``push_tx``, ``pop_rx``, ``exec``, ``ctrl``) are
queued and applied at the end of the next ``step`` in a fixed order (a host
write takes effect at the clock edge); engines see them one step later. These methods are back-door helpers for unit tests; the SPI path (P7c)
reaches the same state through the host interface.
"""

from __future__ import annotations

from .dmem import DMEM_WORDS, Dmem
from .engine import Engine, EngineConfig
from .regmap import Regmap
from .spi_target import SpiTarget
from .isa import IMEM_DEPTH

MAX_ENGINES = 4
F_CLK_DEFAULT = 60_000_000
M32 = 0xFFFFFFFF
_P_IN_ONLY = 0x1F00   # P8-P12 = ui_in[0..4]: output writes ignored
_P_OUT_ONLY = 0xE000  # P13-P15 = uo_out[3..5]: reads return the driven value


class Chip:
    def __init__(self, cfgs: list[EngineConfig] | None = None,
                 imems: list[list[int]] | None = None,
                 n_engines: int = 2, f_clk: int = F_CLK_DEFAULT,
                 dmem_words: int = DMEM_WORDS):
        if not 1 <= n_engines <= MAX_ENGINES:
            raise ValueError("n_engines must be 1..4")
        cfgs = list(cfgs) if cfgs is not None else []
        imems = list(imems) if imems is not None else []
        if len(cfgs) > n_engines or len(imems) > n_engines:
            raise ValueError("more configs/imems than engines")
        self.n = n_engines
        self.f_clk = f_clk
        self.dmem_words = dmem_words
        cfgs += [EngineConfig() for _ in range(n_engines - len(cfgs))]
        imems += [[] for _ in range(n_engines - len(imems))]
        self.engines = [Engine(c, m, running=False) for c, m in zip(cfgs, imems)]
        self.irq_out_mask = 0  # host register
        self.regmap = Regmap(self)
        self.reset_state()

    def reset_state(self) -> None:
        """Reset chip-level state and the host-op queues. Engines are not rebuilt:
        they are constructed halted by __init__ and keep their own state."""
        self.cycle = 0
        self.irq_flags = 0
        self.wr_err = False
        self.host_ovf = [False] * self.n
        self.host_unf = [False] * self.n
        self.hostq_ovf = False  # sticky: request queue full, pop request dropped
        self._sync_ui = [0, 0]   # [stage 1, stage 2]
        self._sync_uio = [0, 0]
        self._q_imem: list[tuple[int, int, int]] = []
        self._q_fifo: list[tuple[str, int, int]] = []
        self._q_exec: list[tuple[int, int]] = []
        self._q_cfg: list[tuple] = []
        self.dmem = Dmem(self, self.dmem_words)
        self._ctrl = [0, 0, 0, 0]  # run, halt, step, restart (OR-accumulated)
        self.spi = SpiTarget(self)
        self._val, self._oe = self._merge()

    # -- pins ------------------------------------------------------------
    def _merge(self) -> tuple[int, int]:
        """Per logical pin the lowest-numbered engine with OE=1 drives value
        and OE; with no driver both are 0. Input-only pins never drive."""
        val = oe = 0
        for e in self.engines:
            d = e.pins_oe & ~oe & ~_P_IN_ONLY & 0xFFFF
            val |= e.pins_out & d
            oe |= d
        return val, oe

    @property
    def irq_out(self) -> int:
        return int(bool(self.irq_flags & self.irq_out_mask))

    @property
    def uo_out(self) -> int:
        # [7] MISO (SPI register, 0 outside a read), [6] IRQ_OUT, [5:3] = P15..P13
        # (value of the winning driver, 0 when undriven), [2:0] reserved = 0
        return (((self._val & self._oe) >> 13 & 7) << 3 | self.irq_out << 6
                | self.spi.miso << 7)

    @property
    def uio_out(self) -> int:
        return self._val & self._oe & 0xFF

    @property
    def uio_oe(self) -> int:
        return self._oe & 0xFF

    # -- clock -----------------------------------------------------------
    def step(self, ui_in: int = 0, uio_in: int = 0) -> tuple[int, int, int]:
        ui_in &= 0xFF
        uio_in &= 0xFF
        # SPI target: synced SCK/CS_n/MOSI (stage 2), state as of the previous clk
        s2 = self._sync_ui[1]
        self.spi.step(s2 >> 7 & 1, s2 >> 6 & 1, s2 >> 5 & 1)
        # engines see the stage-2 sync flops (2-clk input latency) and, for
        # the output-only pins, the value driven during the previous clk
        pins = ((self._sync_uio[1] & 0xFF)
                | (self._sync_ui[1] & 0x1F) << 8
                | (self._val & self._oe & _P_OUT_ONLY))
        flags, irq_set, irq_clr = self.irq_flags, 0, 0
        for e in self.engines:
            e.step(pins, flags)
            irq_set |= e.irq_set
            irq_clr |= e.irq_clr
        self.irq_flags = (flags | irq_set) & ~irq_clr & 0xFF  # clear wins
        self._sync_ui = [ui_in, self._sync_ui[0]]
        self._sync_uio = [uio_in, self._sync_uio[0]]
        self._val, self._oe = self._merge()
        self.dmem.serve(self.cycle)
        self._apply_host()
        self.cycle += 1
        return self.uo_out, self.uio_out, self.uio_oe

    # -- host control (back door) ------------------------------------------
    # Every host op is queued and applied at the END of the next step, in this
    # fixed order: write_imem, FIFO ops (call order), exec, ctrl. Engines see
    # the effect in the following step.
    def ctrl(self, run: int = 0, halt: int = 0, step: int = 0, restart: int = 0) -> None:
        """Masks (bit e = engine e); several calls before a step are OR'd.
        Applied in order restart, run, halt (halt wins over run), step."""
        full = (1 << self.n) - 1       # masks are cut to N engines (register and SPI paths)
        for k, m in enumerate((run, halt, step, restart)):
            self._ctrl[k] |= m & full

    def _apply_host(self) -> None:
        for engine, addr, word in self._q_imem:
            e = self.engines[engine]
            if e.running:
                self.wr_err = True
            else:
                e.imem[addr % IMEM_DEPTH] = word & 0xFFFFFFFF
        for cfg in self._q_cfg:
            if cfg[0] == "reg":     # register write (SPI WRITE_REG): rules in regmap
                self.regmap.write(cfg[1], cfg[2])
            elif self.engines[cfg[1]].running:  # config only while halted
                self.wr_err = True
            elif cfg[0] == "ring":
                self.dmem.set_ring(*cfg[1:])
            else:
                self.dmem.rx_dest[cfg[1]] = cfg[2]
        for op, engine, word in self._q_fifo:
            e = self.engines[engine] if op not in ("drd", "dwr") else None
            if op in ("drd", "dwr"):      # SPI READ_DMEM / WRITE_DMEM (engine = addr)
                if op == "drd":    # read: a full queue is a no-op returning 0 (no flags)
                    if not self.dmem.enqueue(("drd", engine)):
                        self._read_dropped()
                elif not self.dmem.enqueue(("dwr", engine, word & M32)):
                    self.hostq_ovf = True
            elif op == "commit":          # SPI RX_POP: consume the peeked head word
                if self.dmem.rx[engine].enabled:
                    self.dmem.commit_rx(engine)
                elif e.rx_fifo:
                    e.rx_fifo.popleft()
            elif op == "peek":            # SPI RX_POP: read head (+word) without consuming
                if self.dmem.rx[engine].enabled:
                    if not self.dmem.enqueue(("peek", engine, word)):
                        self._read_dropped()
                elif not self.dmem.rq_room():
                    pass                  # SPI lookahead with no room: no-op, no flag
                elif word < len(e.rx_fifo):
                    self.dmem.rq_push(e.rx_fifo[word])
                else:
                    self.dmem.rq_push(0, False)
            elif op == "push":
                if self.dmem.tx[engine].enabled:  # served in the host slot
                    if not self.dmem.enqueue(("push", engine, word & 0xFFFFFFFF)):
                        self.host_ovf[engine] = True
                elif not self.dmem.tx_room(engine):
                    self.host_ovf[engine] = True
                else:
                    e.tx_fifo.append(word & 0xFFFFFFFF)
            elif self.dmem.rx[engine].enabled:  # result arrives via the host slot
                if not self.dmem.enqueue(("pop", engine)):
                    self.hostq_ovf = True
            elif not e.rx_fifo:
                self.host_unf[engine] = True
            elif not self.dmem.rq_room():
                self.hostq_ovf = True  # word stays in the FIFO
            else:
                self.dmem.rq_push(e.rx_fifo.popleft())
        for engine, word in self._q_exec:
            if not self.engines[engine].inject(word):
                self.wr_err = True
        self._q_imem, self._q_fifo, self._q_exec, self._q_cfg = [], [], [], []
        run, halt, step, restart = self._ctrl
        self._ctrl = [0, 0, 0, 0]
        for k, e in enumerate(self.engines):
            b = 1 << k
            if restart & b:
                e.restart()
                self.dmem.flush_tx(k)
            if run & b:
                e.running = True
            if halt & b:
                e.running = False
            if step & b and not e.running:
                e.request_tick()

    def exec(self, engine: int, word: int) -> None:
        """Inject ``word``; a second EXEC while one is pending is ignored and
        sets wr_err. A halted engine retries it every clk until it completes."""
        self._q_exec.append((engine, word))

    def write_imem(self, engine: int, addr: int, word: int) -> None:
        """Address wraps mod IMEM_DEPTH (8-bit). Ignored with wr_err if the
        engine runs when the write is applied."""
        self._q_imem.append((engine, addr, word))

    def set_ring(self, engine: int, kind: str, base: int, size: int) -> None:
        """Back door (P7c: registers). kind 'tx' or 'rx'; size 0 disables.
        Resets head, tail and count. Applied with the host ops (after IMEM)."""
        self.dmem.check_ring(engine, kind, base, size)
        self._q_cfg.append(("ring", engine, kind, base, size))

    def set_rx_dest(self, engine: int, dest: int) -> None:
        """0xF = normal; j = chain this engine's RX words to engine j's TX path."""
        self.dmem.check_dest(engine, dest)
        self._q_cfg.append(("dest", engine, dest))

    def dmem_dump(self) -> list[int]:
        return self.dmem.dump()

    def push_tx(self, engine: int, word: int) -> None:
        """Host TX push. With a TX ring: queued for the host DMEM slot (one word
        per host slot); a full ring drops the word and sets host_ovf when served.
        Without: full TX FIFO at apply time drops the word, sticky host_ovf."""
        self._q_fifo.append(("push", engine, word))

    def pop_rx(self, engine: int) -> None:
        """Host RX pop request (RX ring if enabled, else FIFO). Returns nothing:
        the word arrives in the host read-result queue (``host_read_result``).
        FIFO mode: popped at apply (end of clk), result visible right away. Ring
        mode: queued for the host slot; the word lands one clk after the slot.
        Empty source: sticky host_unf[engine], no result. Request queue full:
        sticky hostq_ovf. Result queue full: FIFO mode leaves the word (hostq_ovf),
        ring mode keeps the request waiting."""
        self._q_fifo.append(("pop", engine, 0))

    # -- SPI host-bus ops (same queue and apply order as the helpers above) ----------
    def host_reg_write(self, addr: int, val: int) -> None:
        self._q_cfg.append(("reg", addr, val))

    def host_peek(self, engine: int, off: int) -> None:
        self._q_fifo.append(("peek", engine, off))

    def host_commit(self, engine: int) -> None:
        self._q_fifo.append(("commit", engine, 0))

    def dmem_read(self, addr: int) -> None:
        self._q_fifo.append(("drd", addr, 0))

    def dmem_write(self, addr: int, word: int) -> None:
        self._q_fifo.append(("dwr", addr, word))

    def _read_dropped(self) -> None:
        """SPI read request that finds hostq full: no side effect and no flag (an
        aborted read must leave no trace). It returns an invalid 0 word instead."""
        if self.dmem.rq_room():
            self.dmem.rq_push(0, False)

    def clear_err(self, mask: int) -> None:
        """W1C of the ERR_FLAGS bits (STATUS bit positions)."""
        from . import regmap as r
        if mask >> r.ST_WR_ERR & 1:
            self.wr_err = False
        if mask >> r.ST_HOSTQ_OVF & 1:
            self.hostq_ovf = False
        for k in range(self.n):
            if mask >> (r.ST_HOST_OVF + k) & 1:
                self.host_ovf[k] = False
            if mask >> (r.ST_HOST_UNF + k) & 1:
                self.host_unf[k] = False

    def host_read_result(self) -> int | None:
        """Drain one word from the host read-result queue now (a register read:
        takes effect immediately). None if empty."""
        return self.dmem.host_result()

    # -- co-sim contract -------------------------------------------------
    def snapshot(self) -> dict:
        return dict(
            cycle=self.cycle, flags=self.irq_flags, wr_err=self.wr_err,
            host_ovf=tuple(self.host_ovf), host_unf=tuple(self.host_unf),
            hostq_ovf=self.hostq_ovf,
            running=sum(1 << k for k, e in enumerate(self.engines) if e.running),
            sync_ui=tuple(self._sync_ui), sync_uio=tuple(self._sync_uio),
            engines=[e.snapshot() for e in self.engines],
            irq_out_mask=self.irq_out_mask, spi=self.spi.snapshot(),
            **self.dmem.snapshot(),
        )
