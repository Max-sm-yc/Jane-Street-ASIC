"""Cycle-exact chip model core (P7a): N engines, pins, sync, IRQ, host control.

Semantics: docs/isa.md ("Chip model") and docs/host.md (pin map). The Phase 2
RTL is co-simulated against ``Chip.snapshot()`` every clk.

``step(ui_in, uio_in)`` advances one clk and returns the outputs
``(uo_out, uio_out, uio_oe)`` as driven after that clk. Host actions called
between steps (``write_imem``, ``push_tx``, ``pop_rx``, ``exec``) act
immediately on the state the next ``step`` sees; ``ctrl`` is queued and applied
at the end of the next ``step`` (a register write takes effect at the clock
edge). These methods are back-door helpers for unit tests; the SPI path (P7c)
reaches the same state through the host interface.
"""

from __future__ import annotations

from .engine import Engine, EngineConfig

MAX_ENGINES = 4
F_CLK_DEFAULT = 60_000_000
_P_IN_ONLY = 0x1F00   # P8-P12 = ui_in[0..4]: output writes ignored
_P_OUT_ONLY = 0xE000  # P13-P15 = uo_out[3..5]: reads return the driven value


class Chip:
    def __init__(self, cfgs: list[EngineConfig] | None = None,
                 imems: list[list[int]] | None = None,
                 n_engines: int = 2, f_clk: int = F_CLK_DEFAULT):
        if not 1 <= n_engines <= MAX_ENGINES:
            raise ValueError("n_engines must be 1..4")
        cfgs = list(cfgs) if cfgs is not None else []
        imems = list(imems) if imems is not None else []
        if len(cfgs) > n_engines or len(imems) > n_engines:
            raise ValueError("more configs/imems than engines")
        self.n = n_engines
        self.f_clk = f_clk
        cfgs += [EngineConfig() for _ in range(n_engines - len(cfgs))]
        imems += [[] for _ in range(n_engines - len(imems))]
        self.engines = [Engine(c, m, running=False) for c, m in zip(cfgs, imems)]
        self.irq_out_mask = 0  # host register
        self.reset_state()

    def reset_state(self) -> None:
        """Chip-level reset values (engines are built halted by __init__)."""
        self.cycle = 0
        self.irq_flags = 0
        self.wr_err = False
        self.host_ovf = [False] * self.n
        self.host_unf = [False] * self.n
        self._sync_ui = [0, 0]   # [stage 1, stage 2]
        self._sync_uio = [0, 0]
        self._ctrl: tuple[int, int, int, int] | None = None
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
        # uo_out[7] MISO = 0 (SPI idle, P7c), [6] IRQ_OUT, [5:3] = P15..P13
        # (value of the winning driver, 0 when undriven), [2:0] reserved = 0
        return ((self._val & self._oe) >> 13 & 7) << 3 | self.irq_out << 6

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
        self._apply_ctrl()
        self.cycle += 1
        return self.uo_out, self.uio_out, self.uio_oe

    # -- host control (back door) ------------------------------------------
    def ctrl(self, run: int = 0, halt: int = 0, step: int = 0, restart: int = 0) -> None:
        """Queue masks (bit e = engine e); applied at the end of the next step.
        Order: restart, run, halt (halt wins over run), then step."""
        self._ctrl = (run, halt, step, restart)

    def _apply_ctrl(self) -> None:
        if self._ctrl is None:
            return
        run, halt, step, restart = self._ctrl
        self._ctrl = None
        for k, e in enumerate(self.engines):
            b = 1 << k
            if restart & b:
                e.restart()
            if run & b:
                e.running = True
            if halt & b:
                e.running = False
            if step & b and not e.running:
                e.request_tick()

    def exec(self, engine: int, word: int) -> None:
        """Inject ``word``; a second EXEC while one is pending is ignored and
        sets wr_err. A halted engine retries it every clk until it completes."""
        if not self.engines[engine].inject(word):
            self.wr_err = True

    def write_imem(self, engine: int, addr: int, word: int) -> None:
        e = self.engines[engine]
        if e.running:
            self.wr_err = True
            return
        e.imem[addr] = word & 0xFFFFFFFF

    def push_tx(self, engine: int, word: int) -> None:
        """Host TX push. Full TX FIFO: word dropped, sticky host_ovf[engine]."""
        e = self.engines[engine]
        if len(e.tx_fifo) >= e.cfg.fifo_depth:
            self.host_ovf[engine] = True
        else:
            e.tx_fifo.append(word & 0xFFFFFFFF)

    def pop_rx(self, engine: int) -> int:
        """Host RX pop. Empty RX FIFO: returns 0, sticky host_unf[engine]."""
        e = self.engines[engine]
        if not e.rx_fifo:
            self.host_unf[engine] = True
            return 0
        return e.rx_fifo.popleft()

    # -- co-sim contract -------------------------------------------------
    def snapshot(self) -> dict:
        return dict(
            cycle=self.cycle, flags=self.irq_flags, wr_err=self.wr_err,
            host_ovf=tuple(self.host_ovf), host_unf=tuple(self.host_unf),
            running=sum(1 << k for k, e in enumerate(self.engines) if e.running),
            sync_ui=tuple(self._sync_ui), sync_uio=tuple(self._sync_uio),
            engines=[e.snapshot() for e in self.engines],
        )
