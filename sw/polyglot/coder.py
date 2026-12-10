"""Golden model of the programmable line coder (TX and RX).

Pin convention: a symbol slot is a (p, n) pair. With ``diff`` the pair is
(level, 1-level); without it n is always 0. Logical level L maps to
p = L ^ invert. The diff idle level is (1, 0), the non-idle level (0, 1), and both-low is (0, 0).
Example (USB mapping): J = idle, K = non-idle, SE0 = both-low.

Encodings: NRZ (level = bit), NRZI (USB: 0 = transition, 1 = no transition),
MANCH (2 slots per bit, IEEE 802.3: 1 = low->high, i.e. first half 0, second
half 1; manch_inv flips both halves). Bit stuffing (stuff_len > 0): after
stuff_len consecutive 1s a 0 is inserted before encoding the next bit.

TX handshake (engine side)
--------------------------
``tx.need_bit`` is valid *before* each ``step`` call and says whether that
call consumes a data bit:
* True : pass the next bit (or None to drive/force idle, resetting state).
* False: the call is mid-Manchester-bit (2nd half) or inserts a stuff bit; the
  ``bit`` argument is ignored and NOT consumed (hold the bit for the next call).
``step(None, force_both_low=True)`` drives both-low (0, 0) and then resets to idle;
``idle()`` forces idle without emitting a slot. Stuffing is decided right
after the stuff_len-th 1, so a trailing run of stuff_len 1s is followed by a
stuff slot (need_bit False) like USB hardware.

RX: ``step(p, n)`` returns the decoded bit, or None for: a stuffed bit, the
first Manchester half, an invalid Manchester pair, a both-low slot, a line error, idle
while hunting, or a stuff error.
Idle-hunt: after a both-low slot RX returns None for every slot equal to the idle level
and resumes decoding at the first slot that differs from idle; that slot's
NRZI reference is the idle level (so a both-low slot then idle gives no bits; e.g. USB EOP then J).
Diff mode: a non-complementary (1,1) pair returns None and sets sticky
``line_err`` (cleared by ``clear_line_err()``); (0,0) is both-low.
Manchester alignment (which slot is first) is the caller's job: the first
slot after reset/both-low is treated as the first half. ``both_low`` mirrors the latest
slot ((0,0) in diff mode, else False). ``stuff_err`` is set when stuff_len+1
consecutive 1s are seen and stays set until ``clear_stuff_err()``.

CFG layout (CODER_TX and CODER_RX share it; see docs/isa.md):
[3:0] mode 0 NRZ,1 NRZI,2 MANCH,3 MANCH_INV (4-15 reserved)
[4] invert, [5] idle level, [9:6] stuff_len (0 = off, any mode), [10] diff.

Manchester + stuffing: the stuff slot (a whole 0 bit, two half-slots) follows
the second half of the stuff_len-th 1.
"""

from dataclasses import dataclass
from enum import IntEnum

CFG_MASK = 0x7FF
MAX_MODE = 3


class Enc(IntEnum):
    NRZ = 0
    NRZI = 1
    MANCH = 2


@dataclass(frozen=True)
class CoderConfig:
    stuff_len: int = 0
    enc: Enc = Enc.NRZ
    manch_inv: bool = False
    diff: bool = False
    invert: bool = False
    idle: int = 0

    def __post_init__(self):
        if not 0 <= self.stuff_len <= 15:
            raise ValueError("stuff_len is 0..15")
        if self.idle not in (0, 1):
            raise ValueError("idle is 0 or 1")
        if self.manch_inv and self.enc is not Enc.MANCH:
            raise ValueError("manch_inv requires Enc.MANCH")

    @classmethod
    def from_cfg(cls, imm: int) -> "CoderConfig":
        if imm & ~CFG_MASK:
            raise ValueError(f"coder imm {imm:#x} has undefined bits")
        mode = imm & 15
        if mode > MAX_MODE:
            raise ValueError(f"coder mode {mode} reserved")
        sl = (imm >> 6) & 15
        if mode >= 2:
            enc, inv = Enc.MANCH, mode == 3
        else:
            enc, inv = Enc(mode), False
        return cls(sl, enc, inv, bool(imm >> 10 & 1), bool(imm >> 4 & 1), imm >> 5 & 1)

    def to_cfg(self) -> int:
        mode = 2 + int(self.manch_inv) if self.enc is Enc.MANCH else int(self.enc)
        sl = self.stuff_len
        return (mode | int(self.invert) << 4 | self.idle << 5 | sl << 6
                | int(self.diff) << 10)


class TxCoder:
    def __init__(self, cfg: CoderConfig):
        self.cfg = cfg
        self.idle()

    def idle(self) -> None:
        self.level = self.cfg.idle
        self.ones = 0
        self.slot = 0
        self.second = 0
        self.stuff_pending = False

    @property
    def need_bit(self) -> bool:
        return self.slot == 0 and not self.stuff_pending

    def _pins(self, level: int) -> tuple[int, int]:
        p = level ^ int(self.cfg.invert)
        return (p, 1 - p if self.cfg.diff else 0)

    def step(self, bit: int | None = None, force_both_low: bool = False) -> tuple[int, int]:
        c = self.cfg
        if force_both_low:
            self.idle()
            return (0, 0)
        if self.slot == 1:
            self.slot = 0
            return self._pins(self.second)
        if self.stuff_pending:
            eff = 0
            self.stuff_pending = False
            self.ones = 0
        elif bit is None:
            self.idle()
            return self._pins(self.level)
        else:
            eff = bit & 1
            self.ones = self.ones + 1 if eff else 0
            if c.stuff_len and self.ones == c.stuff_len:
                self.stuff_pending = True
        if c.enc is Enc.MANCH:
            first = (1 - eff) ^ int(c.manch_inv)
            self.second = 1 - first
            self.slot = 1
            return self._pins(first)
        if c.enc is Enc.NRZI:
            if eff == 0:
                self.level ^= 1
        else:
            self.level = eff
        return self._pins(self.level)


class RxCoder:
    def __init__(self, cfg: CoderConfig):
        self.cfg = cfg
        self.both_low = False
        self.stuff_err = False
        self.line_err = False
        self.hunting = False
        self._reset()

    def _reset(self) -> None:
        self.prev = self.cfg.idle
        self.ones = 0
        self.slot = 0
        self.first = 0

    def clear_stuff_err(self) -> None:
        self.stuff_err = False

    def clear_line_err(self) -> None:
        self.line_err = False

    def step(self, p: int, n: int) -> int | None:
        c = self.cfg
        self.both_low = c.diff and p == 0 and n == 0
        if self.both_low:
            self._reset()
            self.hunting = True
            return None
        if c.diff and p == n:
            self.line_err = True
            return None
        lg = (p & 1) ^ int(c.invert)
        if self.hunting:
            if lg == c.idle:
                return None
            self.hunting = False
        if c.enc is Enc.MANCH:
            if self.slot == 0:
                self.first, self.slot = lg, 1
                return None
            self.slot = 0
            if lg == self.first:
                return None
            bit = lg ^ int(c.manch_inv)
        elif c.enc is Enc.NRZI:
            bit = int(lg == self.prev)
            self.prev = lg
        else:
            bit = lg
        if c.stuff_len:
            if self.ones == c.stuff_len:
                self.ones = 0
                if bit:
                    self.stuff_err = True
                return None
            self.ones = self.ones + 1 if bit else 0
        return bit
