import random

import crcmod
import pytest

from polyglot.crc import (
    CRC5_USB, CRC8_MAXIM, CRC15_CAN, CRC16_USB, CRC32_ETH, Crc, CrcConfig, crc_bytes,
)

CHECK = b"123456789"


@pytest.mark.parametrize("cfg,exp", [
    (CRC32_ETH, 0xCBF43926), (CRC16_USB, 0xB4C8), (CRC5_USB, 0x19),
    (CRC15_CAN, 0x059E), (CRC8_MAXIM, 0xA1),
])
def test_check_values(cfg, exp):
    assert crc_bytes(cfg, CHECK) == exp


def _crcmod_fn(cfg):
    # crcmod's initCrc is the CRC of empty data (xorOut is xored in internally)
    # and, when rev, is in the reflected domain.
    init = cfg.init
    if cfg.refin:
        init = int(format(init, f"0{cfg.width}b")[::-1], 2)
    return crcmod.mkCrcFun(cfg.poly | (1 << cfg.width), initCrc=init ^ cfg.xorout,
                           rev=cfg.refin, xorOut=cfg.xorout)


def test_random_vs_crcmod():
    rng = random.Random(1234)
    for _ in range(1000):
        w = rng.choice([8, 16, 32])
        rev = rng.choice([False, True])
        cfg = CrcConfig(w, rng.getrandbits(w) | 1, rng.getrandbits(w), rev, rev,
                        rng.getrandbits(w), 0)
        data = bytes(rng.getrandbits(8) for _ in range(rng.randint(0, 40)))
        assert crc_bytes(cfg, data) == _crcmod_fn(cfg)(data), cfg


def _wire_crc(cfg, crc):
    n = (cfg.width + 7) // 8
    return crc.to_bytes(n, "little" if cfg.refin else "big")


@pytest.mark.parametrize("cfg", [CRC16_USB, CRC32_ETH])
def test_ok_and_residue_constant(cfg):
    rng = random.Random(7)
    raws = set()
    for _ in range(100):
        data = bytes(rng.getrandbits(8) for _ in range(rng.randint(1, 64)))
        c = Crc(cfg)
        c.feed_bytes(data)
        c.feed_bytes(_wire_crc(cfg, c.value()))
        assert c.ok()
        raws.add(c.raw)
    assert raws == {cfg.residue}


def test_crc5_usb_residue_bitwise():
    rng = random.Random(9)
    for _ in range(100):
        tok = rng.getrandbits(11)
        c = Crc(CRC5_USB)
        for i in range(11):
            c.feed_bit((tok >> i) & 1)  # wire order: LSB first
        v = c.value()
        for i in range(5):
            c.feed_bit((v >> i) & 1)  # refout CRC sent LSB first
        assert c.raw == CRC5_USB.residue
        assert c.ok()


def test_ok_false_on_corruption():
    c = Crc(CRC32_ETH)
    c.feed_bytes(CHECK)
    c.feed_bytes(_wire_crc(CRC32_ETH, c.value() ^ 1))
    assert not c.ok()


def test_reset_loads_init():
    c = Crc(CRC32_ETH)
    c.feed_bit(1)
    c.reset()
    assert c.raw == CRC32_ETH.init


def test_crc15_can_residue_bitwise():
    rng = random.Random(3)
    for _ in range(50):
        c = Crc(CRC15_CAN)
        c.feed_bytes(bytes(rng.getrandbits(8) for _ in range(9)))
        v = c.value()
        for i in range(14, -1, -1):
            c.feed_bit((v >> i) & 1)
        assert c.ok()
