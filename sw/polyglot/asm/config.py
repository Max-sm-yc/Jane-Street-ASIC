""".config directive: builds an EngineConfig from key=value pairs."""

from __future__ import annotations

import dataclasses
from collections.abc import Callable, Sequence

from .. import crc as crc_mod
from ..coder import CoderConfig, Enc
from ..crc import CrcConfig
from ..divider import INT_MAX
from ..engine import EngineConfig
from .expr import evaluate
from .lexer import AsmError, Token, number

F_CLK_DEFAULT = 60_000_000
_BOOLS = {"true": 1, "yes": 1, "on": 1, "false": 0, "no": 0, "off": 0}
_BOOL_FIELDS = {f.name for f in dataclasses.fields(EngineConfig) if f.type in (bool, "bool")}
_PLAIN_SKIP = {"coder_tx", "coder_rx", "crc_a", "crc_b"}
_CODER_ENC = {"nrz": Enc.NRZ, "nrzi": Enc.NRZI, "manch": Enc.MANCH, "manchester": Enc.MANCH}
CRC_PRESETS = {k.lower(): v for k, v in vars(crc_mod).items()
               if isinstance(v, CrcConfig)}


def _fields() -> list[str]:
    return [f.name for f in dataclasses.fields(EngineConfig) if f.name not in _PLAIN_SKIP]


def valid_keys() -> list[str]:
    coder = [f"{c}.{f.name}" for c in ("coder_tx", "coder_rx")
             for f in dataclasses.fields(CoderConfig)]
    return sorted(_fields() + ["crc_a", "crc_b", "div", "baud", "fclk", "ticks_per_bit"] + coder)


class ConfigBuilder:
    def __init__(self) -> None:
        self.cfg = EngineConfig()
        self.seen: set[str] = set()
        self.div: float | None = None
        self.baud: int | None = None
        self.ticks_per_bit: int | None = None
        self.fclk: int | None = None

    def set(self, key: str, value, line: int, col: int = 0) -> None:
        """Set one key; ``value`` is an int, float or str (a name)."""
        if key in self.seen:
            raise AsmError(f"config key {key!r} set twice", line, col)
        self.seen.add(key)
        try:
            self._set(key, value, line, col)
        except ValueError as e:
            raise AsmError(f"{key}: {e}", line, col) from None

    def _int(self, key: str, v, line: int, col: int) -> int:
        if isinstance(v, str):
            if v.lower() in _BOOLS:
                return _BOOLS[v.lower()]
            raise AsmError(f"{key}: expected a number, got {v!r}", line, col)
        if isinstance(v, float):
            raise AsmError(f"{key}: expected an integer, got {v}", line, col)
        return v

    def _set(self, key: str, v, line: int, col: int) -> None:
        if key in ("crc_a", "crc_b"):
            name = str(v).lower()
            if name not in CRC_PRESETS:
                opts = ", ".join(sorted(k.upper() for k in CRC_PRESETS))
                raise AsmError(f"{key}: unknown CRC preset {v!r} (known: {opts})", line, col)
            self.cfg = dataclasses.replace(self.cfg, **{key: CRC_PRESETS[name]})
        elif key in ("div", "baud", "fclk", "ticks_per_bit"):
            if key == "div":
                if isinstance(v, str):
                    raise AsmError(f"div: expected a number, got {v!r}", line, col)
                self.div = float(v)
            else:
                n = self._int(key, v, line, col)
                if n <= 0:
                    raise AsmError(f"{key} must be positive", line, col)
                setattr(self, key, n)
            self._resolve_div(line, col)
        elif key.startswith(("coder_tx.", "coder_rx.")):
            which, fld = key.split(".", 1)
            self._coder(which, fld, v, line, col)
        elif key in _fields():
            if key in _BOOL_FIELDS:
                v = bool(self._int(key, v, line, col))
            else:
                v = self._int(key, v, line, col)
            self.cfg = dataclasses.replace(self.cfg, **{key: v})
        else:
            raise AsmError(f"unknown config key {key!r}; valid keys: "
                           + ", ".join(valid_keys()), line, col)

    def _coder(self, which: str, fld: str, v, line: int, col: int) -> None:
        cur: CoderConfig = getattr(self.cfg, which)
        names = [f.name for f in dataclasses.fields(CoderConfig)]
        if fld not in names:
            raise AsmError(f"unknown config key '{which}.{fld}'; valid keys: "
                           + ", ".join(valid_keys()), line, col)
        if fld == "enc":
            if not isinstance(v, str) or v.lower() not in _CODER_ENC:
                raise AsmError(f"{which}.enc must be one of {sorted(_CODER_ENC)}", line, col)
            v = _CODER_ENC[v.lower()]
        else:
            v = self._int(f"{which}.{fld}", v, line, col)
            if fld in ("manch_inv", "diff", "invert"):
                v = bool(v)
        self.cfg = dataclasses.replace(self.cfg, **{which: dataclasses.replace(cur, **{fld: v})})

    def _resolve_div(self, line: int, col: int) -> None:
        """div=<clks per tick> or baud (+fclk, ticks_per_bit): period in 16.8
        fixed point (int*256 + frac), rounded half up."""
        if self.div is not None and self.baud is not None:
            raise AsmError("div and baud are mutually exclusive", line, col)
        if self.div is not None and self.ticks_per_bit is not None:
            raise AsmError("ticks_per_bit only applies together with baud", line, col)
        if self.div is not None:
            total = int(self.div * 256 + 0.5)
        elif self.baud is not None:
            fclk = self.fclk or F_CLK_DEFAULT
            den = self.baud * (self.ticks_per_bit or 1)
            total = (fclk * 512 + den) // (2 * den)
        else:
            return
        if total < 256:
            raise AsmError(f"div={total / 256:.4g} clks per tick is below 1.0 (the divider "
                           "cannot tick faster than every clk); lower baud or ticks_per_bit",
                           line, col)
        if total >> 8 > INT_MAX:
            raise AsmError(f"div={total / 256:g} clks per tick is above the maximum "
                           f"{INT_MAX}.99", line, col)
        self.cfg = dataclasses.replace(self.cfg, div_int=total >> 8, div_frac=total & 255)

    def apply(self, toks: Sequence[Token], lookup: Callable[[Token], int], line: int) -> None:
        """Apply the tokens after ``.config``: ``{ key=value ... }``."""
        if not toks or toks[0].text != "{":
            raise AsmError(".config needs '{ key=value ... }'", line)
        if toks[-1].text != "}":
            raise AsmError(".config is missing its closing '}'", line, toks[0].col)
        body = toks[1:-1]
        starts = [i for i, t in enumerate(body) if t.kind == "IDENT"
                  and i + 1 < len(body) and body[i + 1].text == "="]
        if body and (not starts or starts[0] != 0):
            raise AsmError(f"expected key=value, got {body[0].text!r}", line, body[0].col)
        for n, s in enumerate(starts):
            end = starts[n + 1] if n + 1 < len(starts) else len(body)
            self._entry(body[s], body[s + 2:end], lookup, line)

    def _entry(self, key: Token, val: Sequence[Token], lookup, line: int) -> None:
        if not val:
            raise AsmError(f"{key.text}: missing value after '='", line, key.col)
        if len(val) == 1 and val[0].kind == "FLOAT":
            v: int | float | str = float(val[0].text)
        elif len(val) == 1 and val[0].kind == "IDENT":
            try:
                v = lookup(val[0])
            except AsmError:
                v = val[0].text           # a name: CRC5_USB, nrzi, true ...
        elif len(val) == 1 and val[0].kind == "NUM":
            v = number(val[0])
        else:
            v = evaluate(val, lookup, line)
        self.set(key.text, v, line, key.col)
