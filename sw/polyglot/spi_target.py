"""SPI target host interface (P7c), cycle exact. Normative: docs/host.md.

``SpiTarget.step`` runs once per chip clk, at the START of ``Chip.step``,
reading the stage-2 synchronizer flops (SCK, CS_n, MOSI) and its own state as
left by the previous clk (like the engines). Ops it issues are queued and
applied at the end of the same clk, in the usual host-op order.

Pins: mode 0, MSB first, big-endian fields. SCK rising edge = synced SCK
(stage 2) high now and low in ``sck_prev``. MOSI is sampled at that edge.
MISO is launched at the same synced rising edge, one bit ahead (see
host.md: this gives clk/4 a 1 clk margin; a falling-edge launch cannot work
at clk/4). CS_n high (synced) resets the frame and drives MISO 0.

Ops commit when their final bit's rising edge is seen: every auto-increment
word is its own op (an op aborted after word k keeps words 0..k; a partial word
has no effect); CTRL commits at its 4th byte. CS_n must stay low >= 2 clks after
the last SCK rise is driven, else the edge is dropped (same sync delay).
Counters are narrow (RTL): bit 0..7, header byte, byte-in-word 0..3, data bit
0..31; address registers auto-increment instead of base + word index. Reads: the result of word
k+1 is requested when word k is latched (prefetch); RX_POP uses non-destructive
peeks and commits (consumes) a word only when its last bit's edge is seen.
"""

from __future__ import annotations

CMD_WRITE_REG, CMD_READ_REG, CMD_WRITE_IMEM, CMD_WRITE_DMEM, CMD_READ_DMEM = 1, 2, 3, 4, 5
CMD_TX_PUSH, CMD_RX_POP, CMD_STATUS, CMD_EXEC, CMD_CTRL = 6, 7, 8, 9, 10
# command -> (header bytes incl. command and dummy, max words written; 0 = reads)
HDR = {CMD_WRITE_REG: (3, 1 << 30), CMD_READ_REG: (4, 0), CMD_WRITE_IMEM: (3, 1 << 30),
       CMD_WRITE_DMEM: (3, 1 << 30), CMD_READ_DMEM: (4, 0), CMD_TX_PUSH: (2, 1 << 30),
       CMD_RX_POP: (3, 0), CMD_STATUS: (2, 0), CMD_EXEC: (2, 1), CMD_CTRL: (1, 1)}
READS = (CMD_READ_REG, CMD_READ_DMEM, CMD_RX_POP, CMD_STATUS)
ADDR16 = (CMD_WRITE_REG, CMD_READ_REG, CMD_WRITE_DMEM, CMD_READ_DMEM)
OK, EMPTY, UNDERRUN = 0, 1, 2   # state of the word latched into the shift register


class SpiTarget:
    def __init__(self, chip):
        self.chip = chip
        self.sck_prev = 0
        self.outst = 0      # read results requested and not yet taken
        self.discard = 0    # results of an ended frame still to be thrown away
        self.miso = 0
        self._frame_reset()

    def _frame_reset(self) -> None:
        self.active = False
        self.bitc = 0       # bits of the current byte, 0..7
        self.nbyte = 0      # bytes seen, saturates at the header length (<= 4)
        self.sh = 0         # MOSI shift register
        self.cmd = 0
        self.hdr: list[int] = []
        self.addr = 0       # 16-bit address register (auto-increments)
        self.acc = 0        # data word assembly
        self.wb = 0         # bytes of the current data word, 0..3
        self.wdone = False  # one-word command (EXEC/CTRL) already committed
        self.hdone = False  # read header complete (data phase started)
        self.dbit = 0       # data-phase bit, 0..31 (0 = last dummy bit / word start)
        self.dstart = False  # first word latched: later word starts commit the previous
        self.bad = False    # unknown command: rest of the frame ignored
        self.out_sr = 0     # word being shifted out
        self.cur = OK       # state of out_sr
        self.miso = 0

    def snapshot(self) -> dict:
        return dict(active=self.active, bitc=self.bitc, nbyte=self.nbyte, sh=self.sh,
                    cmd=self.cmd, hdr=tuple(self.hdr), addr=self.addr, acc=self.acc,
                    wb=self.wb, wdone=self.wdone, hdone=self.hdone, dbit=self.dbit,
                    dstart=self.dstart, bad=self.bad, out_sr=self.out_sr, cur=self.cur,
                    miso=self.miso, sck_prev=self.sck_prev, outst=self.outst,
                    discard=self.discard)

    # -- clock -----------------------------------------------------------------
    def step(self, sck: int, csn: int, mosi: int) -> None:
        rise = bool(sck) and not self.sck_prev
        self.sck_prev = sck
        if self.discard and self.chip.dmem.rq:   # stale result of an ended frame
            self.chip.dmem.host_result()
            self.discard -= 1
        if csn:
            self.discard += self.outst
            self.outst = 0
            self._frame_reset()
            return
        self.active = True
        if rise:
            self._rise(mosi & 1)

    def _rise(self, mosi: int) -> None:
        self.sh = (self.sh << 1 | mosi) & 0xFF
        if self.hdone:                       # data phase of a read: one bit per edge
            self.dbit = (self.dbit + 1) % 32
            self._launch()
        self.bitc = (self.bitc + 1) % 8
        if self.bitc == 0:
            self._byte(self.sh)
            if self.cmd in READS and not self.bad and self.hdone and not self.dstart:
                self._launch()               # d = 0: the dummy byte's last edge

    # -- write side --------------------------------------------------------------
    def _byte(self, b: int) -> None:
        if self.nbyte == 0:
            self.nbyte = 1
            self.cmd = b
            if b not in HDR:
                self.bad = True
                self.chip.wr_err = True
            return
        if self.bad:
            return
        hlen, _ = HDR[self.cmd]
        if self.nbyte < hlen:
            self.hdr.append(b)
            self.nbyte += 1
            if len(self.hdr) == 2 and self.cmd in ADDR16:
                self.addr = self.hdr[0] << 8 | self.hdr[1]
            elif self.cmd == CMD_WRITE_IMEM and len(self.hdr) == 2:
                self.addr = self.hdr[1]
            self._hdr_byte()
            return
        if self.cmd in READS:
            return
        self.acc = (self.acc << 8 | b) & 0xFFFFFFFF
        self.wb = (self.wb + 1) % 4
        if self.wb == 0 and not self.wdone:
            self._write_word(self.acc)
            if HDR[self.cmd][1] == 1:
                self.wdone = True

    def _hdr_byte(self) -> None:
        """Header byte stored. Read headers end with the dummy byte; word 0 is
        requested early (READ_DMEM after addr16, RX_POP after engine8)."""
        c, n = self.cmd, len(self.hdr)
        if c in READS and self.nbyte == HDR[c][0]:
            self.hdone = True
        if c == CMD_READ_DMEM and n == 2:
            self._request_dmem(self.addr)
        elif c == CMD_RX_POP and n == 1 and self.hdr[0] < self.chip.n:
            self.chip.host_peek(self.hdr[0], 0)
            self.outst += 1

    def _write_word(self, w: int) -> None:
        c, h = self.chip, self.hdr
        if self.cmd == CMD_WRITE_REG:
            c.host_reg_write(self.addr & 0xFFFC, w)
            self.addr = (self.addr + 4) & 0xFFFF
        elif self.cmd == CMD_CTRL:
            c.ctrl(w >> 24 & 255, w >> 16 & 255, w >> 8 & 255, w & 255)  # masked to N by ctrl
        elif self.cmd == CMD_WRITE_DMEM:
            c.dmem_write(self.addr % c.dmem_words, w)   # 16-bit address, mod DMEM on access
            self.addr = (self.addr + 1) & 0xFFFF
        elif h[0] >= c.n:      # IMEM / TX_PUSH / EXEC engine byte
            c.wr_err = True
        elif self.cmd == CMD_WRITE_IMEM:
            c.write_imem(h[0], self.addr, w)
            self.addr = (self.addr + 1) & 0xFF
        elif self.cmd == CMD_TX_PUSH:
            c.push_tx(h[0], w)
        elif self.cmd == CMD_EXEC:
            c.exec(h[0], w)

    # -- read side ---------------------------------------------------------------
    def _request_dmem(self, addr: int) -> None:
        self.chip.dmem_read(addr % self.chip.dmem_words)
        self.outst += 1

    def _launch(self) -> None:
        """One data-phase rising edge. ``dbit`` 0 starts a word (the first one is the
        dummy byte's last edge), and bit 1 is the first pulse the master reads."""
        b = self.dbit
        if b == 0:
            if self.dstart and self.cmd == CMD_RX_POP and self.cur == OK:
                self.chip.host_commit(self.hdr[0])      # previous word fully clocked out
            self._latch()
            self.dstart = True
        elif b == 1:                                     # first pulse: word delivered
            if self.cur == UNDERRUN:
                self.chip.wr_err = True
            elif self.cur == EMPTY:
                if self.cmd == CMD_RX_POP and self.hdr[0] < self.chip.n:
                    self.chip.host_unf[self.hdr[0]] = True
                else:
                    self.chip.wr_err = True              # invalid RX_POP engine
        self.miso = self.out_sr >> (31 - b) & 1

    def _take(self) -> tuple[int, int]:
        c = self.chip
        if self.discard or not c.dmem.rq:
            return 0, UNDERRUN
        self.outst -= 1
        w, ok = c.dmem.host_result_ok()
        return w, OK if ok else EMPTY

    def _latch(self) -> None:
        c, cmd = self.chip, self.cmd
        if cmd == CMD_READ_REG:
            self.out_sr, self.cur = c.regmap.read(self.addr), OK
            self.addr = (self.addr + 4) & 0xFFFF
        elif cmd == CMD_STATUS:
            self.out_sr, self.cur = c.regmap.status_word(), OK
        elif cmd == CMD_READ_DMEM:
            self.out_sr, self.cur = self._take()
            self.addr = (self.addr + 1) & 0xFFFF
            self._request_dmem(self.addr)
        else:   # RX_POP
            e = self.hdr[0]
            if e >= c.n:
                self.out_sr, self.cur = 0, EMPTY
                return
            self.out_sr, self.cur = self._take()
            c.host_peek(e, 1 if self.cur == OK else 0)
            self.outst += 1
