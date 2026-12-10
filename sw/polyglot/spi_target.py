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
word is its own op; CTRL commits at its 4th byte. CS_n rising mid-frame drops
the partial byte/word/op and has no side effects. Reads: the result of word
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
        self.nbits = 0
        self.sh = 0         # MOSI shift register
        self.cmd = 0
        self.hdr: list[int] = []
        self.acc = 0        # data word assembly
        self.nwords = 0     # completed write words
        self.bad = False    # unknown command: rest of the frame ignored
        self.out_sr = 0     # word being shifted out
        self.cur = OK       # state of out_sr
        self.miso = 0

    def snapshot(self) -> tuple:
        return (self.active, self.nbits, self.sh, self.cmd, tuple(self.hdr), self.acc,
                self.nwords, self.bad, self.out_sr, self.cur, self.miso, self.sck_prev,
                self.outst, self.discard)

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
        self.nbits += 1
        if self.nbits % 8 == 0:
            self._byte(self.sh)
        if self.cmd in READS and not self.bad:
            hb = 8 * HDR[self.cmd][0]
            if self.nbits >= hb:
                self._launch(self.nbits - hb)

    # -- write side --------------------------------------------------------------
    def _byte(self, b: int) -> None:
        n = self.nbits // 8 - 1   # index of this byte in the frame
        if n == 0:
            self.cmd = b
            if b not in HDR:
                self.bad = True
                self.chip.wr_err = True
            return
        if self.bad:
            return
        hlen, maxw = HDR[self.cmd]
        if n < hlen:
            self.hdr.append(b)
            self._first_request()
            return
        if self.cmd in READS:
            return
        self.acc = (self.acc << 8 | b) & 0xFFFFFFFF
        if (n - hlen) % 4 == 3 and self.nwords < maxw:
            self._write_word(self.acc)
            self.nwords += 1

    def _first_request(self) -> None:
        """Request word 0: READ_DMEM when addr16 is complete (before the dummy
        byte), RX_POP when engine8 is complete."""
        if self.cmd == CMD_READ_DMEM and len(self.hdr) == 2:
            self._request_dmem(0)
        elif self.cmd == CMD_RX_POP and len(self.hdr) == 1 and self.hdr[0] < self.chip.n:
            self.chip.host_peek(self.hdr[0], 0)
            self.outst += 1

    def _addr16(self) -> int:
        return self.hdr[0] << 8 | self.hdr[1]

    def _write_word(self, w: int) -> None:
        c, h, k = self.chip, self.hdr, self.nwords
        if self.cmd == CMD_WRITE_REG:
            c.host_reg_write((self._addr16() + 4 * k) & 0xFFFC, w)
        elif self.cmd == CMD_CTRL:
            m = (1 << c.n) - 1
            c.ctrl(w >> 24 & m, w >> 16 & m, w >> 8 & m, w & m)
        elif self.cmd == CMD_WRITE_DMEM:
            a = self._addr16() + k
            if a < c.dmem_words:
                c.dmem_write(a, w)
            else:
                c.wr_err = True
        elif h[0] >= c.n:      # IMEM / TX_PUSH / EXEC engine byte
            c.wr_err = True
        elif self.cmd == CMD_WRITE_IMEM:
            c.write_imem(h[0], (h[1] + k) & 0xFF, w)
        elif self.cmd == CMD_TX_PUSH:
            c.push_tx(h[0], w)
        elif self.cmd == CMD_EXEC:
            c.exec(h[0], w)

    # -- read side ---------------------------------------------------------------
    def _request_dmem(self, k: int) -> None:
        self.chip.dmem_read((self._addr16() + k) & 0xFFFF)
        self.outst += 1

    def _launch(self, d: int) -> None:
        """Data-phase rising edge number d (d = 0 is the dummy byte's last bit)."""
        w, b = divmod(d, 32)
        if b == 0:
            if w and self.cmd == CMD_RX_POP and self.cur == OK:
                self.chip.host_commit(self.hdr[0])      # word w-1 fully clocked out
            self._latch(w)
        elif b == 1:                                     # word w's first pulse: delivered
            if self.cur == UNDERRUN:
                self.chip.wr_err = True
            elif self.cur == EMPTY:
                if self.cmd == CMD_RX_POP and self.hdr[0] < self.chip.n:
                    self.chip.host_unf[self.hdr[0]] = True
                else:
                    self.chip.wr_err = True              # READ_DMEM outside DMEM
        self.miso = self.out_sr >> (31 - b) & 1

    def _take(self) -> tuple[int, int]:
        c = self.chip
        if self.discard or not c.dmem.rq:
            return 0, UNDERRUN
        self.outst -= 1
        w, ok = c.dmem.host_result_ok()
        return w, OK if ok else EMPTY

    def _latch(self, w: int) -> None:
        c, cmd = self.chip, self.cmd
        if cmd == CMD_READ_REG:
            self.out_sr, self.cur = c.regmap.read((self._addr16() + 4 * w) & 0xFFFF), OK
        elif cmd == CMD_STATUS:
            self.out_sr, self.cur = c.regmap.status_word(), OK
        elif cmd == CMD_READ_DMEM:
            self.out_sr, self.cur = self._take()
            self._request_dmem(w + 1)
        else:   # RX_POP
            e = self.hdr[0]
            if e >= c.n:
                self.out_sr, self.cur = 0, EMPTY
                return
            self.out_sr, self.cur = self._take()
            c.host_peek(e, 1 if self.cur == OK else 0)
            self.outst += 1
