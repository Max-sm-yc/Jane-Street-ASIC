"""Shared helpers for the P7c SPI tests."""
import pytest

from polyglot.chip import Chip
from polyglot.engine import EngineConfig
from polyglot.host import SpiHost

NS = pytest.mark.parametrize("n", [2, 3])
DIVS = pytest.mark.parametrize("div", [4, 8])


def make(n=2, div=4, cfgs=None, imems=None, **kw):
    chip = Chip(cfgs, imems, n_engines=n, **kw)
    return chip, SpiHost(chip, sck_div=div)


def eng_base(e):
    return 0x100 * (e + 1)
