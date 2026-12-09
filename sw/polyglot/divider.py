"""Golden model of the fractional clock divider with edge resync.

period = int_part*256 + frac (8.8 fixed point). Each clk: acc += 256; if
acc >= period, tick and acc -= period. period < 256 acts as 256 (tick every
clk). Reset state: acc = 0, so the first tick comes after ceil(period/256) clks.

Resync: ``step(resync_edge=True)`` *replaces* the accumulate on that clk:
acc = period//2, and that clk never ticks. The next tick then lands about
half a period later (mid-bit).

ISA mapping: SET DIV writes the 15-bit integer part (``set_int``). CFG
DIV_FRAC carries a 14-bit fraction (imm/2^14); the divider keeps only the top
8 bits (``set_frac``: frac8 = imm >> 6). Setters do not touch ``acc``; if a
smaller period leaves acc >= period, the following clks tick until acc drops
below period (one tick per clk).
"""

INT_MAX = 0x7FFF
FRAC_IMM_MAX = 0x3FFF


class Divider:
    def __init__(self, int_part: int = 0, frac: int = 0):
        if not 0 <= int_part <= 0xFFFF:
            raise ValueError("int_part is 16 bits")
        if not 0 <= frac <= 0xFF:
            raise ValueError("frac is 8 bits")
        self.int_part = int_part
        self.frac = frac
        self.acc = 0

    def set_int(self, v: int) -> None:
        """SET DIV: 15-bit integer part."""
        if not 0 <= v <= INT_MAX:
            raise ValueError("SET DIV is 15 bits")
        self.int_part = v

    def set_frac(self, v: int) -> None:
        """CFG DIV_FRAC: 14-bit imm (v/2^14); top 8 bits are kept."""
        if not 0 <= v <= FRAC_IMM_MAX:
            raise ValueError("DIV_FRAC is 14 bits")
        self.frac = v >> 6

    @property
    def period(self) -> int:
        return max(self.int_part * 256 + self.frac, 256)

    def step(self, resync_edge: bool = False) -> bool:
        p = self.period
        if resync_edge:
            self.acc = p // 2
            return False
        self.acc += 256
        if self.acc >= p:
            self.acc -= p
            return True
        return False
