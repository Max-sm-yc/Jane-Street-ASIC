"""Minimal in-repo reference decoders and stimulus generators (P9).

These are the fast cross-check next to the sigrok oracle (``trace.sigrok``).
All decoders take a net as ``changes``: a sorted list of ``(clk, level)`` value
changes (``Recorder.changes[name]``) and work in clks.
"""

from __future__ import annotations

from bisect import bisect_right


def level(changes: list[tuple[int, int]], clk: float) -> int:
    """Net level at ``clk`` (0 before the first change)."""
    i = bisect_right(changes, (int(clk), 2)) - 1
    return changes[i][1] if i >= 0 else 0


# -- UART ---------------------------------------------------------------------
def uart_wave(data: list[int], bit_clks: float, start: int, data_bits: int = 8,
              parity: str | None = None, stop: int = 1, gap_bits: float = 0.0,
              lsb_first: bool = True) -> tuple[list[tuple[int, int]], int]:
    """Line events ``[(clk, level)]`` for back-to-back frames starting at clk
    ``start`` (idle high before and after). ``bit_clks`` may be fractional, which
    models a baud mismatch. Returns ``(events, end_clk)``."""
    ev: list[tuple[int, int]] = [(0, 1)]
    t = float(start)
    cur = 1

    def put(v: int, dur: float) -> None:
        nonlocal t, cur
        if v != cur:
            ev.append((round(t), v))
            cur = v
        t += dur

    for b in data:
        bits = [0] + [(b >> (i if lsb_first else data_bits - 1 - i)) & 1
                      for i in range(data_bits)]
        if parity:
            ones = bin(b & ((1 << data_bits) - 1)).count("1")
            bits.append(ones & 1 if parity == "even" else 1 - (ones & 1))
        bits += [1] * stop
        for v in bits:
            put(v, bit_clks)
        t += gap_bits * bit_clks
    put(1, 0)
    return ev, round(t)


def uart_decode(changes: list[tuple[int, int]], bit_clks: float, end: int,
                data_bits: int = 8, parity: str | None = None, stop: int = 1
                ) -> list[tuple[int, bool]]:
    """Decode 8N1-style frames from a line trace. Returns ``[(byte, ok)]`` where
    ok means start, parity and stop bits were all correct."""
    out = []
    first = next((c for c, v in changes if v == 1), end)   # skip the pre-init low
    edges = [c for c, v in changes if v == 0 and c > first]
    t = 0.0
    for e in edges:
        if e < t:
            continue
        mid = e + bit_clks / 2
        if level(changes, mid) != 0:
            continue
        val = 0
        for i in range(data_bits):
            val |= level(changes, e + bit_clks * (1.5 + i)) << i
        k = 1 + data_bits
        ok = True
        if parity:
            p = level(changes, e + bit_clks * (k + .5))
            k += 1
            ones = bin(val).count("1")
            ok &= p == (ones & 1 if parity == "even" else 1 - (ones & 1))
        for s in range(stop):
            ok &= level(changes, e + bit_clks * (k + .5 + s)) == 1
        k += stop
        out.append((val, ok))
        t = e + bit_clks * (k - .25)
        if t > end:
            break
    return out


# -- WS2812 -------------------------------------------------------------------
def ws2812_pulses(changes: list[tuple[int, int]], f_clk: int, start: int = 0
                  ) -> list[tuple[float, float]]:
    """``[(t_high_ns, t_low_ns)]`` for every high pulse from clk ``start`` on; the
    low time is the gap until the next rising edge (``inf`` after the last one)."""
    ns = 1e9 / f_clk
    ch = [(c, v) for c, v in changes if c >= start]
    rises = [c for c, v in ch if v == 1]
    falls = [c for c, v in ch if v == 0]
    out = []
    for i, r in enumerate(rises):
        f = next((x for x in falls if x > r), None)
        if f is None:
            break
        nxt = rises[i + 1] if i + 1 < len(rises) else None
        out.append(((f - r) * ns, (nxt - f) * ns if nxt is not None else float("inf")))
    return out


def ws2812_decode(pulses: list[tuple[float, float]], reset_ns: float = 280_000
                  ) -> list[list[int]]:
    """Split pulses into latched frames (low > ``reset_ns``; the WS2812B datasheet asks for >= 280 us) of 24-bit pixels.
    A pulse is a 1 if it is high for more than 0.6 us (midway between T0H and T1H)."""
    frames: list[list[int]] = [[]]
    bits: list[int] = []
    for hi, lo in pulses:
        bits.append(int(hi > 600))
        if len(bits) == 24:
            frames[-1].append(int("".join(map(str, bits)), 2))
            bits = []
        if lo > reset_ns:
            frames.append([])
    return [f for f in frames if f]
