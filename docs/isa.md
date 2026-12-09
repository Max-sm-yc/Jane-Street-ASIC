# Polyglot ISA v1

Executable spec. Source of truth for values: `sw/polyglot/isa.py`. Revisable only at the Dec 12 gate.

## Word format (32 bits)

| Bits | Field |
|---|---|
| 31:27 | op (5) |
| 26:22 | delay (0-31 extra ticks) |
| 21:18 | side (4); low `side_count` bits drive side pins per engine config |
| 17:0 | operand |

Operand fields are packed MSB-first, in the order listed below, left-justified in bits 17:0. Unused low operand bits are encoded as 0. `decode` ignores nonzero unused bits. `decode` raises `ValueError` for op > 15 (word >= 2^32 also raises). `encode` raises `ValueError` for any out-of-range field, unknown arg name, `delay` > 31, `side` > 15, or an address field (`target`, `base`) >= `IMEM_DEPTH` (256), even though 9 bits could hold up to 511. Missing args default to 0.

Constants: `IMEM_DEPTH = 256`, `TARGET_BITS = 9`.

## Timing

Every instruction takes 1 tick plus `delay` extra ticks. A stalled instruction (blocking WAIT, PUSH/PULL block, IRQ wait, OUT/IN stalls) repeats its tick without consuming `delay`; `delay` starts counting only after the instruction completes. Side-set drives the side pins on the first tick of the instruction, including while stalled.

## Instructions

| Op | Value | Operand fields (width) |
|---|---|---|
| JMP | 0 | cond(5) target(9) |
| WAIT | 1 | pol(1) src(2) idx(5) timeout_en(1) alt(9) |
| IN | 2 | src(3) count(5) |
| OUT | 3 | dst(3) count(5) |
| PUSHPULL | 4 | dir(1) if_fullempty(1) block(1) |
| MOV | 5 | dst(3) op(2) src(3) |
| IRQ | 6 | clr(1) wait(1) idx(3) |
| SET | 7 | dst(3) imm(15) |
| CFG | 8 | sel(4) imm(14) |
| CRC | 9 | op(2) |
| JTAB | 10 | base(9) lo(5) width(3) |
| ADD | 11 | dst(1) use_reg(1) imm(16) |
| SUB | 12 | dst(1) use_reg(1) imm(16) |
| AND | 13 | dst(1) use_reg(1) imm(16) |
| OR | 14 | dst(1) use_reg(1) imm(16) |
| XOR | 15 | dst(1) use_reg(1) imm(16) |

Note: the brief gave SET `imm(16)`, but dst(3)+imm(16) = 19 bits exceeds the 18-bit operand. v1 uses `imm(15)`. TMR, MATCHV, MATCHM and DIV are therefore loaded with 15-bit immediates (bit 15 is 0); use ADD/OR on X/Y plus MOV where a full 16 bits is needed. Concern raised to the gate.

### JMP
If `cond` holds, `pc = target`; else `pc += 1`. Side effects of cond (X_DEC, Y_DEC) happen whether or not the jump is taken.

Conditions (`Cond`):

| Val | Name | True when |
|---|---|---|
| 0 | ALWAYS | always |
| 1 | NOT_X | X == 0 |
| 2 | X_DEC | X != 0 (tested before decrement); X is then decremented (mod 2^32) always |
| 3 | NOT_Y | Y == 0 |
| 4 | Y_DEC | Y != 0 (tested before decrement); Y then decremented always |
| 5 | X_NE_Y | X != Y |
| 6 | PIN | selected input pin is 1 |
| 7 | NOT_PIN | selected input pin is 0 |
| 8 | OSRE | OSR empty (shift counter at threshold) |
| 9 | ISRF | ISR full (shift counter at threshold) |
| 10 | MATCH | `(ISR & MATCHM) == MATCHV` |
| 11 | NOT_MATCH | `(ISR & MATCHM) != MATCHV` |
| 12 | CRC_OK | CRC residue register equals the configured good residue |
| 13 | NOT_CRC_OK | not CRC_OK |
| 14 | SE0 | line decoder reports SE0 (both differential lines low) |
| 15 | STUFF_ERR | RX decoder flagged a bit-stuff violation (sticky until read by this cond) |
| 16 | TMR_Z | TMR == 0 |
| 17 | IRQ_SET | any IRQ flag set |

Values 18-31 are reserved (golden model: raise on execution).

### WAIT
Stalls until the selected source equals `pol`. `src` (`WaitSrc`): 0 PIN (input pin `idx`), 1 GPIO (absolute GPIO `idx`), 2 IRQ (IRQ flag `idx`; clears the flag when `pol`=1 and satisfied), 3 EDGE (line-decoder edge event: `idx` 0 any, 1 rising, 2 falling). Timeout: when `timeout_en`=1, the 16-bit `TMR` register counts down by 1 per stalled tick (set it with SET TMR first). If TMR reaches 0 before the condition is met, WAIT ends and `pc = alt` (alt < `IMEM_DEPTH` required by the model; encode does not range-check `alt` beyond 9 bits). If `timeout_en`=0, `alt` is ignored and WAIT stalls indefinitely.

### IN / OUT
`count` is raw 0-31; 0 means 32 bits. IN shifts `count` bits from `src` into ISR (`InSrc`: PINS, X, Y, NULL, ISR, OSR, LINE, CRC). OUT shifts `count` bits out of OSR into `dst` (`OutDst`: PINS, X, Y, NULL, PINDIRS, PC, ISR, LINE). Shift direction and autopush/pull thresholds come from engine config. LINE is the line-coder bit port; CRC is the CRC register.

### PUSHPULL
`dir`=0 PUSH, `dir`=1 PULL. `if_fullempty`: PUSH only if ISR full / PULL only if OSR empty (otherwise no-op). `block`: stall until FIFO has room (PUSH) or data (PULL); without block, a PULL on empty FIFO copies X into OSR and PUSH on full FIFO drops the data.

### MOV
`dst = op(src)` with `op` (`MovOp`): 0 NONE, 1 INV (bitwise not), 2 REV (bit-reverse 32 bits). `dst`/`src` use `MovReg`: PINS, X, Y, NULL, ISR, OSR, PINDIRS, PC. NULL as src reads 0; as dst discards.

### IRQ
`idx` selects flag 0-7. `clr`=1 clears the flag; else sets it. `wait`=1 (with set) stalls until the flag is cleared by another agent.

### SET
`dst = imm` (zero-extended 15 bits). `dst` (`SetDst`): PINS, PINDIRS, X, Y, TMR, MATCHV, MATCHM, DIV (integer part of clock divider; fraction via CFG DIV_FRAC).

### CFG
Runtime mode switch. `sel` (`CfgSel`) selects the unit; `imm` is 14 bits. Layouts below are provisional-but-binding for the line-coder, CRC and divider tasks. Unlisted bits must be 0.

| sel | Name | imm layout |
|---|---|---|
| 0 | CODER_TX | [3:0] mode: 0 NRZ, 1 NRZI, 2 MANCHESTER, 3 MANCHESTER_INV, 4 NRZI_STUFF (NRZI + 6-ones bit stuffing); 5-15 reserved. [4] invert output. [5] idle level. [13:6] 0 |
| 1 | CODER_RX | [3:0] mode (same codes as CODER_TX). [4] invert input. [13:5] 0 |
| 2 | CRC_CTL | [2:0] poly: 0 CRC5_USB, 1 CRC16_USB, 2 CRC16_CCITT, 3 CRC32, 4 CRC8; 5-7 reserved. [3] reflect_in. [4] reflect_out. [5] init_ones. [6] xorout_ones. [13:7] 0 |
| 3 | RESYNC | [3:0] max phase correction per edge in ticks (0 disables). [4] hard_sync_on_first_edge. [13:5] 0 |
| 4 | DIV_FRAC | [13:0] fractional clock divider = imm / 2^14 (added to SET DIV integer part) |

### CRC
`op` (`CrcOp`): 0 RESET (load init value), 1 ENABLE (CRC register updates on every IN/OUT bit through LINE), 2 DISABLE, 3 EMIT (shift CRC register out via the line port as the next bits to transmit).

### JTAB
`pc = (base + ISR[lo+width-1:lo]) mod IMEM_DEPTH`. `width` raw 0-7; 0 means 8. `lo` 0-31; bits beyond ISR bit 31 read as 0. Used for table dispatch on a received symbol.

### ADD / SUB / AND / OR / XOR
`dst` 0=X, 1=Y. Operand is `imm` (zero-extended 16 bits) if `use_reg`=0, else the other register (Y if dst=X, X if dst=Y) and `imm` is ignored. `dst = dst OP operand`, 32-bit wrap for ADD/SUB.

## Enums (all in `polyglot.isa`)

- `Op`: JMP=0 ... XOR=15 (above).
- `Cond`: ALWAYS=0 ... IRQ_SET=17 (above).
- `WaitSrc`: PIN=0, GPIO=1, IRQ=2, EDGE=3.
- `InSrc` (IN src): PINS=0, X=1, Y=2, NULL=3, ISR=4, OSR=5, LINE=6, CRC=7.
- `OutDst` (OUT dst): PINS=0, X=1, Y=2, NULL=3, PINDIRS=4, PC=5, ISR=6, LINE=7.
- `MovReg` (MOV dst/src): PINS=0, X=1, Y=2, NULL=3, ISR=4, OSR=5, PINDIRS=6, PC=7.
- `MovOp`: NONE=0, INV=1, REV=2.
- `SetDst`: PINS=0, PINDIRS=1, X=2, Y=3, TMR=4, MATCHV=5, MATCHM=6, DIV=7.
- `CrcOp`: RESET=0, ENABLE=1, DISABLE=2, EMIT=3.
- `CfgSel`: CODER_TX=0, CODER_RX=1, CRC_CTL=2, RESYNC=3, DIV_FRAC=4.

The brief's generic `Src`/`Dst` names are not defined; use `InSrc`, `OutDst`, `MovReg`, `SetDst`, `WaitSrc`.
