import pytest

from polyglot.divider import Divider


def ticks(d, n, resync_at=()):
    return [d.step(i in resync_at) for i in range(n)]


def test_integer_div():
    d = Divider(5, 0)
    t = ticks(d, 20)
    assert [i for i, x in enumerate(t) if x] == [4, 9, 14, 19]


def test_fractional_mean():
    # UART 115200 at 60 MHz: 520.8333 -> 520 + 213/256
    d = Divider(520, 213)
    n = 10**6
    idx = [i for i, x in enumerate(ticks(d, n)) if x]
    mean = (idx[-1] - idx[0]) / (len(idx) - 1)
    ideal = 60e6 / 115200
    assert abs(mean - ideal) / ideal < 1e-4
    assert abs(mean - (520 * 256 + 213) / 256) < 1e-3


def test_zero_and_sub1_tick_every_clk():
    for ip, fr in [(0, 0), (0, 255), (1, 0)]:
        d = Divider(ip, fr)
        assert all(ticks(d, 50)), (ip, fr)


def test_resync_sets_half_period():
    d = Divider(10, 0)
    for _ in range(3):
        d.step(False)
    # resync replaces accumulate on its clk: no tick, acc = period//2
    assert d.step(True) is False
    assert d.acc == 10 * 256 // 2
    # needs ceil(5*256/256) = 5 more clks
    t = [d.step(False) for _ in range(5)]
    assert t == [False] * 4 + [True]


def test_resync_clk_never_ticks():
    d = Divider(0, 0)  # would tick every clk
    assert d.step(True) is False
    assert d.step(False) is True


def test_reset_first_tick_after_ceil():
    d = Divider(3, 1)  # period 769 -> ceil(769/256)=4
    assert ticks(d, 4) == [False] * 3 + [True]


def test_setters_isa_widths():
    d = Divider()
    d.set_int(520)
    d.set_frac(255)
    assert d.period == 520 * 256 + 255
    d.set_frac(213)
    assert d.period == 520 * 256 + 213
    d.set_int(0xFFFF)
    d.set_frac(255)
    assert d.period == 0xFFFF * 256 + 255
    with pytest.raises(ValueError):
        d.set_int(0x10000)
    with pytest.raises(ValueError):
        d.set_frac(0x100)


def test_setters_keep_acc_then_tick_every_clk():
    d = Divider(100, 0)
    for _ in range(99):
        assert d.step() is False
    d.set_int(2)  # acc=99*256 >= new period 512
    t = ticks(d, 120)
    assert all(t[:98]) and not t[-1] and d.acc < d.period
