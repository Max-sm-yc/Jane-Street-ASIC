# Polyglot ISA v1

Executable spec. Source of truth for values: `sw/polyglot/isa.py`. Revisable only at the Dec 12 gate.

## Word format (32 bits)

| Bits | Field |
|---|---|
| 31:27 | op (5) |
| 26:22 | delay (0-31 extra ticks) |
| 21:18 | side (4); low `side_count` bits drive side pins per EngineConfig |
| 17:0 | operand |

Operand fields are packed MSB-first, in the order listed below, left-justified in bits 17:0. Unused low operand bits are encoded as 0. `decode` ignores nonzero unused bits. `decode` raises `ValueError` for op > 15 or a word >= 2^32.

Constants: `IMEM_DEPTH = 256`, `TARGET_BITS = 9`.

### Python API validation

- `Instr(...)` raises `ValueError` on an unknown arg name. Missing args default to 0.
- `encode` raises `TypeError` for non-int or bool values. `encode` raises `ValueError` for: any value outside its field width; `delay` > 31; `side` > 15; an address field (`target`, `base`, `alt`) >= `IMEM_DEPTH` (256) although 9 bits could hold up to 511; and any reserved encoding (see Reserved encodings).
- `decode` returns reserved encodings as-is without raising (except op > 15).

## Timing

Every instruction takes 1 tick plus `delay` extra ticks. A stalled instruction (blocking WAIT, blocking PUSH/PULL, IRQ wait, IN/OUT stalls) repeats its tick without consuming `delay`; `delay` starts counting only after the instruction completes.

Side-set: side pins are registered outputs. They take the `side` value on the instruction's first tick and hold it through stalls and delay ticks until a later instruction sets them. They are not re-driven per tick. When EngineConfig `side_count` = 0 the side field is ignored and must be encoded as 0 (encode has no config, so this is a rule for the assembler, not enforced by `encode`).

## Engine configuration (host-loaded, not instruction fields)

Per-engine `EngineConfig` fields used by instructions:

- `jmp_pin`: input pin tested by JMP PIN / NOT_PIN.
- `push_thresh`, `pull_thresh` (each 1..32): ISRF is `isr_cnt >= push_thresh`; OSRE is `osr_cnt >= pull_thresh`.
- `in_shift_right`, `out_shift_right`: shift directions (see IN / OUT).
- `side_count`: number of side-set pins.
- Two host-loaded CRC register banks, `crc_a` and `crc_b`. Each has `width`, `poly`, `init`, `refin`, `refout`, `xorout`, `residue`. This lets one program switch CRC parameters (for example USB CRC5 for tokens and CRC16 for data) with no protocol-named hardware. CFG CRC_CTL selects the active bank. CRC_OK is true when the raw CRC register equals the active bank's `residue`.

## Reserved encodings

Reserved: JMP cond >= 18; WAIT src=EDGE with idx > 2; WAIT src=IRQ with idx > 7; MOV op=3; IRQ with clr=1 and wait=1; CFG sel 5-15; CFG coder mode 5-15 (CODER_TX/CODER_RX); any CFG imm bit not defined for its sel.

Golden model raises IllegalInstruction; hardware behavior undefined; the assembler never emits them. `encode` raises `ValueError`; `decode` returns them as-is.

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

### JMP
If `cond` holds, `pc = target`; else `pc += 1`. Cond side effects (X_DEC, Y_DEC) happen whether or not the jump is taken.

Conditions (`Cond`):

| Val | Name | True when |
|---|---|---|
| 0 | ALWAYS | always |
| 1 | NOT_X | X == 0 |
| 2 | X_DEC | X != 0 (tested before decrement); X is then decremented (mod 2^32) always |
| 3 | NOT_Y | Y == 0 |
| 4 | Y_DEC | Y != 0 (tested before decrement); Y then decremented always |
| 5 | X_NE_Y | X != Y |
| 6 | PIN | `jmp_pin` input is 1 |
| 7 | NOT_PIN | `jmp_pin` input is 0 |
| 8 | OSRE | `osr_cnt >= pull_thresh` |
| 9 | ISRF | `isr_cnt >= push_thresh` |
| 10 | MATCH | `(ISR & MATCHM) == MATCHV` (see SET: only ISR[14:0] is tested) |
| 11 | NOT_MATCH | `(ISR & MATCHM) != MATCHV` |
| 12 | CRC_OK | raw CRC register == active bank's `residue` |
| 13 | NOT_CRC_OK | not CRC_OK |
| 14 | SE0 | line decoder reports SE0 (both differential lines low) |
| 15 | STUFF_ERR | RX decoder flagged a bit-stuff violation (sticky until read by this cond) |
| 16 | TMR_Z | TMR == 0 |
| 17 | IRQ_SET | any IRQ flag set |

### TMR
TMR is a 15-bit down-counter. On every engine tick (divider tick) it decrements by 1 if nonzero, regardless of the current instruction, and saturates at 0. Written by SET TMR. If SET TMR executes on the same tick as the per-tick decrement, the SET wins: TMR equals `imm` after that tick, with no decrement applied.

### WAIT
`src` (`WaitSrc`): 0 PIN (input pin `idx`), 1 GPIO (absolute GPIO `idx`), 2 IRQ (IRQ flag `idx`, 0-7; clears the flag when `pol`=1 and satisfied), 3 EDGE (line-decoder edge event; `idx` 0 any edge, 1 rising, 2 falling; idx > 2 reserved). The wait condition is true when the source equals `pol`.

With `timeout_en`=1, each tick of WAIT does, in order:
1. If the wait condition is true, WAIT completes and its delay starts.
2. Otherwise, if TMR == 0 (sampled before this tick's decrement), branch to `alt`. This counts as completion: the delay applies, then execution continues at `alt`.
3. Otherwise stall. TMR decrements as usual.

Entering a WAIT with TMR == 0 and a false condition therefore branches to `alt` on the first tick. With `timeout_en`=0, `alt` is ignored (but must still be < `IMEM_DEPTH`) and WAIT never times out.

### IN / OUT
`count` is raw 0-31; 0 means 32 bits. `isr_cnt` and `osr_cnt` saturate at 32.

IN shifts `count` bits from `src` (`InSrc`: PINS, X, Y, NULL, ISR, OSR, LINE, CRC) into ISR and adds `count` to `isr_cnt`. The source bits are the low `count` bits of the source's current value (legal for ISR and OSR as sources). With `in_shift_right`=1: `ISR = (ISR >> count) | (src_bits << (32 - count))`; the low bits of ISR leave, the new bits enter at the top. With `in_shift_right`=0: `ISR = ((ISR << count) | src_bits) mod 2^32`; the top bits of ISR leave, the new bits enter at the bottom. For `count`=32 ISR becomes src_bits.

OUT shifts `count` bits out of OSR to `dst` (`OutDst`: PINS, X, Y, NULL, PINDIRS, PC, ISR, LINE) and adds `count` to `osr_cnt`. With `out_shift_right`=1 the value output is OSR[count-1:0] (low bits) and `OSR >>= count` (zeros enter at the top). With `out_shift_right`=0 the value output is OSR[31:32-count] (top bits, right-aligned) and `OSR = (OSR << count) mod 2^32` (zeros enter at the bottom). OUT to PC sets `pc = value mod IMEM_DEPTH`; that is a jump. OUT to X/Y/ISR writes the value zero-extended. OUT ISR with count n sets `isr_cnt = n` (PIO semantics). There is no OUT OSR. IN ISR is a normal shift and `isr_cnt += n`, saturating at 32. OUT to NULL discards.

LINE is the line-coder bit port.

CRC updates only on bits passing through LINE (IN LINE / OUT LINE), never on other IN/OUT, and only while CRC is enabled.

### PUSHPULL
`dir`=0 PUSH, `dir`=1 PULL. `if_fullempty`: PUSH only if `isr_cnt >= push_thresh` / PULL only if `osr_cnt >= pull_thresh`; otherwise no-op. `block`: stall until the FIFO has room (PUSH) or data (PULL).
- PUSH: `rx_fifo.append(ISR)`, then `ISR = 0`, `isr_cnt = 0`.
- PULL: `OSR = tx_fifo.popleft()`, then `osr_cnt = 0`.
- Non-blocking PULL on empty tx_fifo: `OSR = X`, `osr_cnt = 0`.
- Non-blocking PUSH on full rx_fifo: data dropped, sticky `overflow` set, then `ISR = 0`, `isr_cnt = 0`.

### MOV
`dst = op(src)` with `op` (`MovOp`): 0 NONE, 1 INV (bitwise not), 2 REV (bit-reverse 32 bits); 3 reserved. `dst`/`src` use `MovReg`: PINS, X, Y, NULL, ISR, OSR, PINDIRS, PC. NULL as src reads 0; as dst discards.

### IRQ
`idx` selects flag 0-7. `clr`=1 clears the flag; else sets it. `wait`=1 (with clr=0) stalls after setting until the flag is cleared by another agent. clr=1 with wait=1 is reserved.

### SET
`dst = imm` (zero-extended 15 bits). `dst` (`SetDst`): PINS, PINDIRS, X, Y, TMR, MATCHV, MATCHM, DIV.

TMR, MATCHV, MATCHM and DIV are written only by SET, so their effective width is 15 bits: TMR is 15-bit; MATCHV and MATCHM are 15-bit, zero-extended, so MATCH compares ISR[14:0] only and ISR bits 31:15 can never be tested by MATCH. SET DIV writes the 15-bit integer part of the clock divider; CFG DIV_FRAC writes the fraction. v1; revisit at Dec 12 gate.

### CFG
Runtime mode switch. `sel` (`CfgSel`) selects the unit; `imm` is 14 bits. Layouts are provisional but binding for the line-coder, CRC and divider tasks. Bits not listed must be 0 (`encode` raises otherwise).

| sel | Name | imm layout |
|---|---|---|
| 0 | CODER_TX | [3:0] mode: 0 NRZ, 1 NRZI, 2 MANCHESTER, 3 MANCHESTER_INV; 4-15 reserved. [4] invert output. [5] idle level. [9:6] stuff_len (0 = off; any mode; after stuff_len consecutive 1s a 0 is inserted). [10] diff (n = ~p; SE0 = both low). [13:11] 0 |
| 1 | CODER_RX | [3:0] mode (same codes as CODER_TX). [4] invert input. [5] idle level (NRZI start). [9:6] stuff_len. [10] diff. [13:11] 0. After SE0 RX hunts: slots equal to idle give no bits; decoding resumes at the first slot differing from idle (NRZI reference = idle). In diff mode (1,1) is a line error (no bit, sticky line_err). |
| 2 | CRC_CTL | [0] bank: 0 = `crc_a`, 1 = `crc_b`. [13:1] reserved, must be 0 |
| 3 | RESYNC | [3:0] max phase correction per edge in ticks (0 disables). [4] hard_sync_on_first_edge. [13:5] 0 |
| 4 | DIV_FRAC | [7:0] fraction = imm / 256 (added to SET DIV integer part). [13:8] reserved, must be 0. Setters do not reset the accumulator: after lowering the period the divider ticks every clk until acc < period (acc falls by period-256 per clk) |

CRC_CTL only selects the active bank. The bank switch takes effect on the next bit. It does not reset the CRC register; CRC RESET loads the active bank's `init`. Width, poly, refin, refout, xorout and residue come only from the host-loaded bank and cannot be changed at runtime.

### CRC
`op` (`CrcOp`): 0 RESET (load the active bank's `init`), 1 ENABLE (CRC register updates, with the active bank's parameters, on each bit passing through LINE), 2 DISABLE, 3 EMIT (shift the CRC register out via the line port as the next bits to transmit).

### JTAB
`pc = (base + ISR[lo+width-1:lo]) mod IMEM_DEPTH`. `width` raw 0-7; 0 means 8. `lo` 0-31; bits beyond ISR bit 31 read as 0. Used for table dispatch on a received symbol.

### ADD / SUB / AND / OR / XOR
`dst` 0=X, 1=Y. Operand is `imm` (zero-extended 16 bits) if `use_reg`=0, else the other register (Y if dst=X, X if dst=Y) and `imm` is ignored. `dst = dst OP operand`, 32-bit wrap for ADD/SUB.

## Enums (all in `polyglot.isa`)

- `Op`: JMP=0 ... XOR=15.
- `Cond`: ALWAYS=0 ... IRQ_SET=17.
- `WaitSrc`: PIN=0, GPIO=1, IRQ=2, EDGE=3.
- `InSrc` (IN src): PINS=0, X=1, Y=2, NULL=3, ISR=4, OSR=5, LINE=6, CRC=7.
- `OutDst` (OUT dst): PINS=0, X=1, Y=2, NULL=3, PINDIRS=4, PC=5, ISR=6, LINE=7.
- `MovReg` (MOV dst/src): PINS=0, X=1, Y=2, NULL=3, ISR=4, OSR=5, PINDIRS=6, PC=7.
- `MovOp`: NONE=0, INV=1, REV=2.
- `SetDst`: PINS=0, PINDIRS=1, X=2, Y=3, TMR=4, MATCHV=5, MATCHM=6, DIV=7.
- `CrcOp`: RESET=0, ENABLE=1, DISABLE=2, EMIT=3.
- `CfgSel`: CODER_TX=0, CODER_RX=1, CRC_CTL=2, RESYNC=3, DIV_FRAC=4.

There are no generic `Src`/`Dst` enums.

## Changelog / open questions

- v1: the original brief gave SET `imm(16)`, but dst(3)+imm(16) = 19 bits exceeds the 18-bit operand, so SET uses `imm(15)`. Open for the Dec 12 gate.
- Provisional semantics (SE0, STUFF_ERR, CFG layouts) await the line-coder, CRC and divider tasks.
- Round 2: CRC_CTL is now only a bank select between host-loaded `crc_a` and `crc_b`; the poly-select, reflect, init_ones and xorout_ones fields were removed.
