"""Shared DMEM, TDM slots, TX/RX rings, engine chaining (P7b).

Semantics: docs/isa.md ("DMEM, rings and chaining") and docs/host.md. The chip
calls ``Dmem.serve`` once per clk, after the engines stepped and before the
queued host ops are applied (so a host op queued in clk k is served in clk k+1
at the earliest).

TDM: slot = ``cycle mod (N+1)`` where cycle is the value during the clk being
served. Slot e < N belongs to engine e, slot N is the host slot. Only the slot
owner touches DMEM; one access per clk; read latency 1 clk.
"""

from __future__ import annotations

import struct
import zlib
from collections import deque
from dataclasses import dataclass

DMEM_WORDS = 512
HOSTQ_DEPTH = 4     # global host request queue
HOSTRQ_DEPTH = 4    # global host read-result queue
RX_DEST_NORMAL = 0xF
M32 = 0xFFFFFFFF


@dataclass
class Ring:
    base: int = 0
    size: int = 0  # words; 0 = disabled
    head: int = 0  # next word to read (consumer)
    tail: int = 0  # next word to write (producer)
    count: int = 0

    @property
    def enabled(self) -> bool:
        return self.size > 0

    @property
    def full(self) -> bool:
        return self.count >= self.size

    def snap(self) -> tuple:
        return (self.base, self.size, self.head, self.tail, self.count)


class Dmem:
    def __init__(self, chip, words: int = DMEM_WORDS):
        self.chip = chip
        self.n = chip.n
        self.words = words
        self.mem = [0] * words
        self.tx = [Ring() for _ in range(self.n)]
        self.rx = [Ring() for _ in range(self.n)]
        self.rx_dest = [RX_DEST_NORMAL] * self.n
        self.prio = [0] * self.n          # 0: RX action first on the next conflict
        self.rd_pend: tuple[int, int] | None = None  # (engine, word) lands next clk
        self.hostq: deque[tuple] = deque()  # ("push", e, word) | ("pop", e)
        self.wr: tuple[int, int] | None = None       # (addr, data) written this clk
        self.whash = 0                                # CRC32 chain over all writes
        self.host_pend: int | None = None            # host read data, lands next clk
        self.host_pend_ok = True                     # False: no valid data (empty/out of range)
        self.rq: deque[int] = deque()                # host read-result queue
        self.rqok: deque[bool] = deque()             # parallel valid flags

    # -- configuration (applied as host ops by the chip) ----------------------
    def check_ring(self, engine: int, kind: str, base: int, size: int) -> None:
        if not 0 <= engine < self.n or kind not in ("tx", "rx"):
            raise ValueError("bad ring engine/kind")
        if size < 0 or base < 0 or base + size > self.words:
            raise ValueError("ring does not fit in DMEM")

    def set_ring(self, engine: int, kind: str, base: int, size: int) -> None:
        """Reconfigure: pointers and count reset to 0."""
        (self.tx if kind == "tx" else self.rx)[engine] = Ring(base, size)
        self.drop_inflight(engine)

    def flush_tx(self, engine: int) -> None:
        """Engine restart: empty its own TX ring and drop an in-flight read.
        The RX ring is untouched (sniffer data survives)."""
        r = self.tx[engine]
        r.head = r.tail = r.count = 0
        self.drop_inflight(engine)

    def check_dest(self, engine: int, dest: int) -> None:
        if not 0 <= engine < self.n:
            raise ValueError("bad engine")
        if dest != RX_DEST_NORMAL and not (0 <= dest < self.n and dest != engine):
            raise ValueError("rx_dest must be 0xF or another valid engine")

    def drop_inflight(self, engine: int) -> None:
        if self.rd_pend and self.rd_pend[0] == engine:
            self.rd_pend = None

    # -- helpers -----------------------------------------------------------
    def tx_room(self, j: int) -> bool:
        """tx_fifo of engine j can take a word, counting an in-flight read."""
        inflight = 1 if self.rd_pend and self.rd_pend[0] == j else 0
        return len(self.chip.engines[j].tx_fifo) + inflight < self.chip.engines[j].cfg.fifo_depth

    def _store(self, addr: int, data: int) -> None:
        """The only DMEM write path (rings, chaining, host)."""
        data &= M32
        self.mem[addr] = data
        self.wr = (addr, data)
        self.whash = zlib.crc32(struct.pack("<HI", addr, data), self.whash)

    def _write(self, ring: Ring, word: int) -> None:
        self._store(ring.base + ring.tail, word)
        ring.tail = (ring.tail + 1) % ring.size
        ring.count += 1

    def _read(self, ring: Ring) -> int:
        w = self.mem[ring.base + ring.head]
        ring.head = (ring.head + 1) % ring.size
        ring.count -= 1
        return w

    def rq_room(self) -> bool:
        """Result queue can take another word, counting a pending host read."""
        return len(self.rq) + (self.host_pend is not None) < HOSTRQ_DEPTH

    def host_result(self) -> int | None:
        if not self.rq:
            return None
        self.rqok.popleft()
        return self.rq.popleft()

    def host_result_ok(self) -> tuple[int, bool] | None:
        """Drain one (word, valid) pair. valid is False for a peek of an empty
        source or a read outside DMEM (word 0)."""
        ok = self.rqok[0] if self.rq else True
        w = self.host_result()
        return None if w is None else (w, ok)

    def rq_push(self, word: int, ok: bool = True) -> None:
        self.rq.append(word)
        self.rqok.append(ok)

    def commit_rx(self, e: int) -> None:
        """Host RX commit (ring mode): consume the head word without a DMEM
        access (pointer update only). No-op on an empty ring."""
        r = self.rx[e]
        if r.count:
            r.head = (r.head + 1) % r.size
            r.count -= 1

    def enqueue(self, req: tuple) -> bool:
        if len(self.hostq) >= HOSTQ_DEPTH:
            return False
        self.hostq.append(req)
        return True

    # -- per-clk service ------------------------------------------------------
    def serve(self, cycle: int) -> None:
        self.wr = None
        if self.host_pend is not None:  # host read data register lands
            self.rq_push(self.host_pend, self.host_pend_ok)
            self.host_pend = None
            self.host_pend_ok = True
        if self.rd_pend:  # registered read lands at the end of this clk
            e, w = self.rd_pend
            self.chip.engines[e].tx_fifo.append(w)
            self.rd_pend = None
        slot = cycle % (self.n + 1)
        if slot == self.n:
            self._host_slot()
        else:
            self._engine_slot(slot)

    def _host_slot(self) -> None:
        if not self.hostq:
            return
        req = self.hostq[0]
        if req[0] in ("pop", "peek", "drd") and not self.rq_room():
            return  # no room for the result: the request waits
        self.hostq.popleft()
        if req[0] == "dwr":     # SPI WRITE_DMEM word
            self._store(req[1], req[2])
            return
        if req[0] == "drd":     # SPI READ_DMEM word: always produces one result
            ok = req[1] < self.words
            self.host_pend, self.host_pend_ok = (self.mem[req[1]] if ok else 0), ok
            return
        e = req[1]
        if req[0] == "peek":    # SPI RX_POP lookahead: always one result, no pointer change
            ring = self.rx[e]
            ok = ring.count > req[2]
            self.host_pend_ok = ok
            self.host_pend = self.mem[ring.base + (ring.head + req[2]) % ring.size] if ok else 0
            return
        if req[0] == "push":
            ring = self.tx[e]
            if ring.enabled and not ring.full:
                self._write(ring, req[2])
            else:
                self.chip.host_ovf[e] = True
        else:
            ring = self.rx[e]
            if ring.enabled and ring.count:
                self.host_pend = self._read(ring)
            else:
                self.chip.host_unf[e] = True

    def _rx_action(self, e: int) -> str | None:
        if not self.chip.engines[e].rx_fifo:
            return None
        d = self.rx_dest[e]
        if d == RX_DEST_NORMAL:
            r = self.rx[e]
            return "rx_ring" if r.enabled and not r.full else None
        if self.tx[d].enabled:
            return "chain_ring" if not self.tx[d].full else None
        return "chain_fifo" if self.tx_room(d) else None

    def _tx_action(self, e: int) -> str | None:
        r = self.tx[e]
        return "tx_read" if r.enabled and r.count and self.tx_room(e) else None

    def _engine_slot(self, e: int) -> None:
        rxa, txa = self._rx_action(e), self._tx_action(e)
        if rxa and txa:  # one action per slot; alternate, RX first
            act = rxa if self.prio[e] == 0 else txa
            self.prio[e] ^= 1
        else:
            act = rxa or txa
        eng = self.chip.engines[e]
        if act == "rx_ring":
            self._write(self.rx[e], eng.rx_fifo.popleft())
        elif act == "chain_ring":
            self._write(self.tx[self.rx_dest[e]], eng.rx_fifo.popleft())
        elif act == "chain_fifo":
            self.chip.engines[self.rx_dest[e]].tx_fifo.append(eng.rx_fifo.popleft())
        elif act == "tx_read":
            self.rd_pend = (e, self._read(self.tx[e]))

    # -- co-sim contract ------------------------------------------------------
    def dump(self) -> list[int]:
        return list(self.mem)

    def snapshot(self) -> dict:
        return dict(
            slot=self.chip.cycle % (self.n + 1),
            rings=tuple((self.tx[e].snap(), self.rx[e].snap()) for e in range(self.n)),
            rx_dest=tuple(self.rx_dest), slot_prio=tuple(self.prio),
            dmem_rd_pend=self.rd_pend, dmem_wr=self.wr, dmem_hash=self.whash,
            hostq=tuple(self.hostq), host_rdata=self.rq[0] if self.rq else 0,
            host_rvalid=bool(self.rq), host_rq=tuple(self.rq), host_rq_ok=tuple(self.rqok),
            host_rd_pend=self.host_pend,
        )
