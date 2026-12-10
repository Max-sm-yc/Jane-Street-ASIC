"""Golden model of one programmable bit-serial CRC bank (crc_a or crc_b).

Structure mirrors the RTL: an MSB-first Galois LFSR, one ``feed_bit`` per
clock. Bank switching lives in the engine, not here.

Bit-order contract (refin vs feed_bit)
--------------------------------------
``feed_bit`` always shifts the bit it is given straight into the MSB-first
LFSR; it never reflects. The *caller* feeds bits in wire order, and the
protocol's wire order is what ``refin`` describes:

* refin=False: wire order is MSB-first within each byte, so the first bit on
  the wire is the first bit fed.
* refin=True: wire order is LSB-first within each byte (the first bit on the
  wire is bit 0 of the byte). Feeding bits in wire order into the MSB-first
  LFSR is exactly the reflected-input CRC. No reflection hardware is needed.

The engine model therefore feeds LINE bits in the order they appear on the
line, regardless of refin. ``crc_bytes`` applies this rule to byte data.

``value()`` applies refout (bit-reverse of the register) then xorout.
``ok()`` compares the RAW register (before refout/xorout) to ``residue``.

Residue: raw register after feeding a message followed by its transmitted
CRC in wire order (for byte protocols: ``value()`` as little-endian bytes if
refin else big-endian bytes; for CRC5_USB: the 5 bits of ``value()``
LSB-first). It is a constant per preset, hardcoded below.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class CrcConfig:
    width: int
    poly: int      # without the implicit top bit
    init: int
    refin: bool
    refout: bool
    xorout: int
    residue: int   # expected RAW register after message + transmitted CRC


class Crc:
    def __init__(self, cfg: CrcConfig):
        self.cfg = cfg
        self.mask = (1 << cfg.width) - 1
        self.raw = cfg.init & self.mask

    def reset(self) -> None:
        self.raw = self.cfg.init & self.mask

    def feed_bit(self, b: int) -> None:
        w = self.cfg.width
        fb = ((self.raw >> (w - 1)) & 1) ^ (b & 1)
        self.raw = (self.raw << 1) & self.mask
        if fb:
            self.raw ^= self.cfg.poly

    def feed_bytes(self, data: bytes) -> None:
        for byte in data:
            for i in range(8):
                self.feed_bit((byte >> i) & 1 if self.cfg.refin else (byte >> (7 - i)) & 1)

    def value(self) -> int:
        v = self.raw
        if self.cfg.refout:
            v = int(format(v, f"0{self.cfg.width}b")[::-1], 2)
        return (v ^ self.cfg.xorout) & self.mask

    def ok(self) -> bool:
        # an inert bank (poly == 0) never reports OK
        return self.cfg.poly != 0 and self.raw == self.cfg.residue


def crc_bytes(cfg: CrcConfig, data: bytes) -> int:
    c = Crc(cfg)
    c.feed_bytes(data)
    return c.value()


# Library presets: used by tests and firmware (host-loaded into a bank). They are
# NOT the EngineConfig defaults; the default banks are INERT_CRC.
INERT_CRC = CrcConfig(32, 0, 0, False, False, 0, 0)
CRC5_USB = CrcConfig(5, 0x05, 0x1F, True, True, 0x1F, 0x0C)
CRC16_USB = CrcConfig(16, 0x8005, 0xFFFF, True, True, 0xFFFF, 0x800D)
CRC32_ETH = CrcConfig(32, 0x04C11DB7, 0xFFFFFFFF, True, True, 0xFFFFFFFF, 0xC704DD7B)
CRC15_CAN = CrcConfig(15, 0x4599, 0x0000, False, False, 0x0000, 0x0000)
CRC8_MAXIM = CrcConfig(8, 0x31, 0x00, True, True, 0x00, 0x00)
# 1-bit CRC with poly x+1 over a bit stream = even parity (UART 8E1 firmware).
CRC1_PARITY = CrcConfig(1, 1, 0, False, False, 0, 0)
