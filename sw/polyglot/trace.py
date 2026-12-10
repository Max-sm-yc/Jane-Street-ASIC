"""Pin-trace capture, VCD export and sigrok-cli oracle wrapper (P9).

``Recorder`` stores only value changes of named 1-bit nets, so a multi-million
clk run stays small. ``write_vcd`` exports them. Two time bases:

* ``real=False`` (default): one VCD time unit (1 ns) per clk. The waveform is
  identical to the real one, only dilated by ``f_clk / 1e9``. Protocol decoders
  that work from edges and a baud rate (uart, spi, i2c) then see exactly one
  sample per clk and no rounding jitter; scale baud with ``scaled_rate``.
* ``real=True``: real time, ``round(cycle * 1e9 / f_clk)`` ns. Needed by
  decoders with absolute timings (onewire_link, rgb_led_ws281x).

``sigrok`` runs ``sigrok-cli -i x.vcd -I vcd -P <decoder:opts>`` and returns the
annotations as ``(decoder, text)`` pairs, in output order.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

F_CLK = 60_000_000


class Recorder:
    """Value-change log of named 1-bit nets. ``log`` is called once per clk."""

    def __init__(self, names: list[str]):
        self.names = list(names)
        self.changes: dict[str, list[tuple[int, int]]] = {n: [] for n in self.names}
        self._last: dict[str, int | None] = {n: None for n in self.names}
        self.end = 0

    def log(self, cycle: int, **levels: int) -> None:
        for n, v in levels.items():
            v &= 1
            if self._last[n] != v:
                self._last[n] = v
                self.changes[n].append((cycle, v))
        self.end = cycle + 1

    def level_at(self, name: str, cycle: int) -> int:
        v = 0
        for c, x in self.changes[name]:
            if c > cycle:
                break
            v = x
        return v


def scaled_rate(rate: float, f_clk: int = F_CLK) -> float:
    """Rate in Hz as seen by a decoder when one clk is drawn as 1 ns."""
    return rate * 1e9 / f_clk


def write_vcd(path: Path | str, rec: Recorder, names: list[str] | None = None,
              f_clk: int = F_CLK, real: bool = False, start: int = 0) -> None:
    """``start``: first clk written; earlier changes collapse into the initial
    value (used to skip the pre-init phase where output-only pins read 0)."""
    names = names or rec.names
    ident = {n: chr(33 + i) for i, n in enumerate(names)}
    t = (lambda c: round(c * 1e9 / f_clk)) if real else (lambda c: c)
    out = ["$timescale 1 ns $end", "$scope module chip $end"]
    out += [f"$var wire 1 {ident[n]} {n} $end" for n in names]
    out += ["$upscope $end", "$enddefinitions $end"]
    events: dict[int, list[str]] = {}
    for n in names:
        v0 = rec.level_at(n, start)
        events.setdefault(0, []).append(f"{v0}{ident[n]}")
        for c, v in rec.changes[n]:
            if c > start:
                events.setdefault(t(c - start), []).append(f"{v}{ident[n]}")
    for ts in sorted(events):
        out.append(f"#{ts}")
        out += events[ts]
    out.append(f"#{t(rec.end - start) + 1}")
    Path(path).write_text("\n".join(out) + "\n")


def have_sigrok() -> bool:
    return shutil.which("sigrok-cli") is not None


def sigrok(vcd: Path | str, decoder: str, annotation: str, downsample: int = 1,
           timeout: int = 600) -> list[tuple[str, str]]:
    """Run one protocol decoder over ``vcd``.

    decoder: e.g. ``uart:rx=rx:baudrate=1920000`` (the ``-P`` argument).
    annotation: ``-A`` argument, e.g. ``uart=rx-data``.
    Returns ``[(decoder_instance, text), ...]`` (lines are ``name: text``)."""
    cmd = ["sigrok-cli", "-i", str(vcd), "-I", f"vcd:downsample={downsample}",
           "-P", decoder, "-A", annotation]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"sigrok-cli failed ({r.returncode}): {r.stderr[-500:]}")
    res = []
    for line in r.stdout.splitlines():
        m = re.match(r"^([\w.-]+): (.*)$", line)
        if m:
            res.append((m.group(1), m.group(2)))
    return res
