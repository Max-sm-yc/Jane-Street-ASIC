# Polyglot ISA v1.1

Executable spec. Source of truth for values: `sw/polyglot/isa.py`. Revisable only at the Dec 12 gate. v1.1 is the Dec 12 gate revision; v1.2 adds hardware wrap (see Changelog).

## Word format (32 bits)

| Bits | Field |
|---|---|
| 31:27 | op (5) |
| 26:22 | delay (0-31 extra ticks) |
| 21:18 | side (4); low `side_count` bits drive side pins per EngineConfig |
| 17:0 | operand |

Operand fields are packed MSB-first, in the order listed below, left-justified in bits 17:0. Unused low operand bits are encoded as 0. `decode` ignores nonzero unused bits. `decode` raises `ValueError` for op > 16 or a word >= 2^32.

Constants: `IMEM_DEPTH = 256`, `TARGET_BITS = 9`.

### Python API validation

- `Instr(...)` raises `ValueError` on an unknown arg name. Missing args default to 0.
- `encode` raises `TypeError` for non-int or bool values. `encode` raises `ValueError` for: any value outside its field width; `delay` > 31; `side` > 15; an address field (`target`, `base`, `alt`) >= `IMEM_DEPTH` (256) although 9 bits could hold up to 511; and any reserved encoding (see Reserved encodings).
- `decode` returns reserved encodings as-is without raising (except op > 16, i.e. opcodes 17-31).

## Timing

Every instruction takes 1 tick plus `delay` extra ticks. A stalled instruction (blocking WAIT, blocking PUSH/PULL, IRQ wait, IN/OUT stalls) repeats its tick without consuming `delay`; `delay` starts counting only after the instruction completes.

Side-set: side pins are registered outputs. They take the `side` value on the instruction's first tick and hold it through stalls and delay ticks until a later instruction sets them. They are not re-driven per tick. When EngineConfig `side_count` = 0 the side field is ignored and must be encoded as 0 (encode has no config, so this is a rule for the assembler, not enforced by `encode`).

## Engine configuration (host-loaded, not instruction fields)

Per-engine `EngineConfig` fields used by instructions:

- `jmp_pin`: input pin tested by JMP PIN / NOT_PIN.
- `push_thresh`, `pull_thresh` (each 1..32): ISRF is `isr_cnt >= push_thresh`; OSRE is `osr_cnt >= pull_thresh`.
- `in_shift_right`, `out_shift_right`: shift directions (see IN / OUT).
- `side_count`: number of side-set pins.
- `fifo_depth` (2 or 4, default 2): words held by each of `tx_fifo` and `rx_fifo`. It mirrors a build-time hardware parameter (default 2 after the R0 area ruling; DMEM rings provide the buffering). Any other value raises `ValueError`.
- Two host-loaded CRC banks, `crc_a` and `crc_b`. Each bank has its own parameters (`width`, `poly`, `init`, `refin`, `refout`, `xorout`, `residue`) AND its own CRC register (`crc_reg_a`, `crc_reg_b`). This lets one program switch CRC parameters (for example USB CRC5 for tokens and CRC16 for data) with no protocol-named hardware and no lossy state sharing. CFG CRC_CTL selects the active bank. CRC ops and CRC_OK act on the active bank. CRC_OK is true when the active bank's `poly` is nonzero and its raw register equals its `residue`; an inert bank (`poly` == 0) never reports CRC_OK. The default `EngineConfig` banks are inert: width 32, poly 0, init 0, xorout 0, residue 0, refin and refout false. The protocol presets (`CRC5_USB`, `CRC16_USB`, `CRC32_ETH`, `CRC15_CAN`, `CRC8_MAXIM`) live in `sw/polyglot/crc.py` as library constants for tests and firmware; they are not defaults.

## Reserved encodings

Reserved: opcodes 17-31; JMP cond >= 21; WAIT src=EDGE with idx > 2; WAIT src=IRQ with idx > 7; MOV op=3; IRQ with clr=1 and wait=1; CFG sel 6-15; CFG coder mode 4-15 (CODER_TX/CODER_RX); any CFG imm bit not defined for its sel.

Executing a reserved encoding sets the sticky engine flag `illegal` and the word then runs as `MOV Y,Y`: it has no other effect, but its own `delay` and `side` fields (bits [26:22] and [21:18] of the raw word) apply, so delay, side-set and the pc step (hardware wrap included) are exactly those of a NOP. The assembler never emits them. `encode` raises `ValueError`; `decode` returns them as-is (opcodes 17-31 raise).

## Instructions

<!-- gen:begin -->
| Op | Value | Operand fields (width) |
|---|---|---|
| JMP | 0 | cond(5) target(9) |
| WAIT | 1 | pol(1) src(2) idx(5) timeout_en(1) alt(9) |
| IN | 2 | src(3) count(5) |
| OUT | 3 | dst(3) count(5) |
| PUSHPULL | 4 | dir(1) if_fullempty(1) block(1) |
| MOV | 5 | dst(3) op(2) src(3) |
| IRQ | 6 | clr(1) wait(1) idx(3) |
| SET | 7 | dst(2) imm(16) |
| CFG | 8 | sel(4) imm(14) |
| CRC | 9 | op(2) |
| JTAB | 10 | base(9) lo(5) width(3) |
| ADD | 11 | dst(1) use_reg(1) imm(16) |
| SUB | 12 | dst(1) use_reg(1) imm(16) |
| AND | 13 | dst(1) use_reg(1) imm(16) |
| OR | 14 | dst(1) use_reg(1) imm(16) |
| XOR | 15 | dst(1) use_reg(1) imm(16) |
| SETR | 16 | dst(2) imm(16) |

Bit positions in the 32-bit word (generated; operand fields are left-justified in bits 17:0, the op is bits 31:27, delay 26:22, side 21:18):

| Op | Field | Bits |
|---|---|---|
| JMP | cond | 17:13 |
| JMP | target | 12:4 |
| WAIT | pol | 17:17 |
| WAIT | src | 16:15 |
| WAIT | idx | 14:10 |
| WAIT | timeout_en | 9:9 |
| WAIT | alt | 8:0 |
| IN | src | 17:15 |
| IN | count | 14:10 |
| OUT | dst | 17:15 |
| OUT | count | 14:10 |
| PUSHPULL | dir | 17:17 |
| PUSHPULL | if_fullempty | 16:16 |
| PUSHPULL | block | 15:15 |
| MOV | dst | 17:15 |
| MOV | op | 14:13 |
| MOV | src | 12:10 |
| IRQ | clr | 17:17 |
| IRQ | wait | 16:16 |
| IRQ | idx | 15:13 |
| SET | dst | 17:16 |
| SET | imm | 15:0 |
| CFG | sel | 17:14 |
| CFG | imm | 13:0 |
| CRC | op | 17:16 |
| JTAB | base | 17:9 |
| JTAB | lo | 8:4 |
| JTAB | width | 3:1 |
| ADD | dst | 17:17 |
| ADD | use_reg | 16:16 |
| ADD | imm | 15:0 |
| SUB | dst | 17:17 |
| SUB | use_reg | 16:16 |
| SUB | imm | 15:0 |
| AND | dst | 17:17 |
| AND | use_reg | 16:16 |
| AND | imm | 15:0 |
| OR | dst | 17:17 |
| OR | use_reg | 16:16 |
| OR | imm | 15:0 |
| XOR | dst | 17:17 |
| XOR | use_reg | 16:16 |
| XOR | imm | 15:0 |
| SETR | dst | 17:16 |
| SETR | imm | 15:0 |

Defined `imm` bits per CFG `sel` (generated):

| sel | Name | imm mask |
|---|---|---|
| 0 | CODER_TX | `0x0FFF` |
| 1 | CODER_RX | `0x0FFF` |
| 2 | CRC_CTL | `0x0001` |
| 3 | RESYNC | `0x001F` |
| 4 | DIV_FRAC | `0x00FF` |
| 5 | LINE_FORCE | `0x000F` |
<!-- gen:end -->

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
| 10 | MATCH | `(W & MATCHM) == MATCHV`, where W is the newest 16 ISR bits: `ISR[31:16]` if `in_shift_right`=1, `ISR[15:0]` if `in_shift_right`=0 (see SETR) |
| 11 | NOT_MATCH | `(W & MATCHM) != MATCHV` |
| 12 | CRC_OK | the active bank's `poly` != 0 and its raw CRC register == its `residue` |
| 13 | NOT_CRC_OK | not CRC_OK |
| 14 | RX_BOTH_LOW | the RX coder saw p=0 and n=0 in diff mode in the current slot (pre-slot state, like the other RX conds) |
| 15 | STUFF_ERR | RX decoder flagged a bit-stuff violation (sticky; cleared by any CFG CODER_RX write, not by reading it) |
| 16 | TMR_Z | TMR == 0 |
| 17 | IRQ_SET | any IRQ flag set (the `irq` snapshot passed to this clk's `step`) |
| 18 | LTX_EMPTY | `ltx_cnt == 0`, the TX coder is not mid-bit (Manchester second half pending) and has no stuff slot pending, and no queued line force is pending (`force_pending` false); reads the state before this tick's slot |
| 19 | LRX_AVAIL | `lrx_cnt > 0` |
| 20 | NOT_LTX_EMPTY | not LTX_EMPTY |

### TMR
TMR is a 16-bit down-counter. On every engine tick (divider tick) it decrements by 1 if nonzero, regardless of the current instruction, and saturates at 0. Written by SETR TMR. If SETR TMR executes on the same tick as the per-tick decrement, the SETR wins: TMR equals `imm` after that tick, with no decrement applied.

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

CRC updates only while CRC is enabled and only on line data bits, never on other IN/OUT: TX bits as they enter the TX line buffer at OUT LINE, RX bits as the RX coder decodes them (not at IN LINE). See "Engine model: LINE port" for the exact tap points.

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

### SET / SETR
`SET`: `dst = imm` (zero-extended 16 bits). `dst` (`SetDst`): PINS=0, PINDIRS=1, X=2, Y=3. PINS and PINDIRS use the low `set_count` bits of `imm`.

`SETR` (op 16): `dst = imm` (16 bits) for the control registers. `dst` (`SetrDst`): TMR=0, MATCHV=1, MATCHM=2, DIV=3. Opcodes 17-31 are reserved.

TMR, MATCHV, MATCHM and DIV are written only by SETR, and all are 16 bits wide. MATCHV and MATCHM are compared against the newest 16 ISR bits (see Cond MATCH). For LSB-first wire streams on a shift-right ISR the last byte received sits in ISR[31:24], so a sync word or PID is matched directly with no bit reversal. SETR DIV writes the 16-bit integer part of the clock divider; CFG DIV_FRAC writes the fraction. The period is `int*256 + frac`, up to 65535 + 255/256 clks, and a period below 256 (SETR DIV 0 with a zero fraction) acts as 256: the divider ticks every clk. Example: 1200 baud at 60 MHz is `SETR DIV 50000`, an exact 50000-clk period.

### CFG
Runtime mode switch. `sel` (`CfgSel`) selects the unit; `imm` is 14 bits. Layouts are provisional but binding for the line-coder, CRC and divider tasks. Bits not listed must be 0 (`encode` raises otherwise).

| sel | Name | imm layout |
|---|---|---|
| 0 | CODER_TX | [3:0] mode: 0 NRZ, 1 NRZI, 2 MANCHESTER, 3 MANCHESTER_INV; 4-15 reserved. [4] invert output. [5] idle level. [9:6] stuff_len (0 = off; any mode; after stuff_len consecutive 1s a 0 is inserted). [10] diff (n = ~p except in a forced slot; the RX decoder reports p=0,n=0 as RX_BOTH_LOW). [11] line_tx_en (coder drives `out_base`, and `out_base+1` in diff mode, with OE forced to 1, except while a line force with `release_oe`=1 is active). [13:12] 0 (bit 12 was force_se0 in v1; see LINE_FORCE) |
| 1 | CODER_RX | [3:0] mode (same codes as CODER_TX). [4] invert input. [5] idle level (NRZI start). [9:6] stuff_len. [10] diff. [11] line_rx_en (RX coder samples `in_base`, and `in_base+1` in diff mode, once per tick). [13:12] 0. After a both-low slot (RX_BOTH_LOW) RX hunts: slots equal to idle give no bits; decoding resumes at the first slot differing from idle (NRZI reference = idle). In diff mode (1,1) is a line error (no bit, sticky line_err). |
| 2 | CRC_CTL | [0] bank: 0 = `crc_a`, 1 = `crc_b`. [13:1] reserved, must be 0 |
| 3 | RESYNC | [3:0] max_corr (0 disables resync; magnitude reserved for v2 soft-sync, any nonzero value = hard resync on every edge). [4] hard_sync_on_first_edge (v1: ignored, every edge is a hard resync). [13:5] 0 |
| 4 | DIV_FRAC | [7:0] fraction = imm / 256 (added to SETR DIV integer part). [13:8] reserved, must be 0. Setters do not reset the accumulator: after lowering the period the divider ticks every clk until acc < period (acc falls by period-256 per clk) |
| 5 | LINE_FORCE | [0] en, [1] p, [2] n, [3] release_oe, [13:4] 0. Queued generic line force (see LINE port). |

CRC_CTL only selects the active bank. The bank switch takes effect on the next bit. It touches neither register (`crc_reg_a`, `crc_reg_b`); CRC RESET loads the active bank's `init` into the active bank's register only. Width, poly, refin, refout, xorout and residue come only from the host-loaded bank and cannot be changed at runtime.

### CRC
`op` (`CrcOp`): 0 RESET (load the active bank's `init` into the active bank's register), 1 ENABLE (the active bank's register updates, with the active bank's parameters, on each line data bit at the tap points in "Engine model: LINE port"), 2 DISABLE, 3 EMIT (shift the active bank's CRC value out via the line port as the next bits to transmit).

### JTAB
`pc = (base + ISR[lo+width-1:lo]) mod IMEM_DEPTH`. `width` raw 0-7; 0 means 8. `lo` 0-31; bits beyond ISR bit 31 read as 0. Used for table dispatch on a received symbol.

### ADD / SUB / AND / OR / XOR
`dst` 0=X, 1=Y. Operand is `imm` (zero-extended 16 bits) if `use_reg`=0, else the other register (Y if dst=X, X if dst=Y) and `imm` is ignored. `dst = dst OP operand`, 32-bit wrap for ADD/SUB.

## Enums (all in `polyglot.isa`)

- `Op`: JMP=0 ... XOR=15, SETR=16.
- `Cond`: ALWAYS=0 ... RX_BOTH_LOW=14 ... IRQ_SET=17, LTX_EMPTY=18, LRX_AVAIL=19, NOT_LTX_EMPTY=20.
- `WaitSrc`: PIN=0, GPIO=1, IRQ=2, EDGE=3.
- `InSrc` (IN src): PINS=0, X=1, Y=2, NULL=3, ISR=4, OSR=5, LINE=6, CRC=7.
- `OutDst` (OUT dst): PINS=0, X=1, Y=2, NULL=3, PINDIRS=4, PC=5, ISR=6, LINE=7.
- `MovReg` (MOV dst/src): PINS=0, X=1, Y=2, NULL=3, ISR=4, OSR=5, PINDIRS=6, PC=7.
- `MovOp`: NONE=0, INV=1, REV=2.
- `SetDst`: PINS=0, PINDIRS=1, X=2, Y=3.
- `SetrDst`: TMR=0, MATCHV=1, MATCHM=2, DIV=3.
- `CrcOp`: RESET=0, ENABLE=1, DISABLE=2, EMIT=3.
- `CfgSel`: CODER_TX=0, CODER_RX=1, CRC_CTL=2, RESYNC=3, DIV_FRAC=4, LINE_FORCE=5.

There are no generic `Src`/`Dst` enums.

## Changelog / open questions

- **R3 (illegal flag, FIFO depth default 2).** Two model changes made with the first RTL engine core:
  - Illegal instruction: a reserved encoding no longer raises `IllegalInstruction` (the exception is removed). It sets the sticky per-engine flag `illegal` (new key in `flags`, new `FLAGS` register bit 5, W1C) and executes as `MOV Y,Y` carrying the word's own delay and side fields. Reason: hardware cannot raise an exception; the RTL needs one defined, cheap behaviour that the co-sim can check.
  - FIFO depth default 2 (R0 area ruling; DMEM rings provide buffering). Keep 4 supported (`fifo_depth=4`).

- **ISA v1.1 (Dec 12 gate).** Judge review #1, action 1. No RTL existed yet. Changes and reasons:
  - MATCH tests the newest bits. MATCHV and MATCHM are 16 bits. With `in_shift_right`=1 it compares `(ISR[31:16] & MATCHM) == MATCHV`; with `in_shift_right`=0 it compares `(ISR[15:0] & MATCHM) == MATCHV`. Reason: in v1 MATCH looked at the oldest ISR bits (ISR[14:0]), so a sync word or PID received LSB-first needed bit reversal. Now the last byte received sits in ISR[31:24] and is matched directly.
  - Full 16-bit immediates. SET becomes `dst(2: PINS, PINDIRS, X, Y) imm(16)`. New op `SETR = 16` is `dst(2: TMR, MATCHV, MATCHM, DIV) imm(16)`. TMR is 16 bits. The DIV integer part is 16 bits, so the period is up to 65535 + 255/256. Reason: the 15-bit SET could not load a 16-bit sync pattern or a 1200 baud divider at 60 MHz (50000 > 32767). Ops 17-31 are reserved.
  - Generic queued line force replaces the USB-named SE0. CODER_TX bit [12] `force_se0` is removed. New `CfgSel 5 = LINE_FORCE` (imm [0] en, [1] p, [2] n, [3] release_oe, [13:4] 0). Cond 14 `SE0` is renamed `RX_BOTH_LOW` (same index). Snapshot `se0_pending` and `se0_active` become `force_pending` and `force_active`; snapshot `force_se0` becomes `force_imm`. Reason: no protocol-named hardware; the same force serves USB EOP, Hi-Z bus turnaround, and any other forced line state. "J/K" wording is removed from the normative text.
  - Per-bank CRC registers. `crc_reg_a` and `crc_reg_b` replace the single shared `crc_reg`. Reason: the shared register was masked to the active width on a bank switch, which lost bits. The default `EngineConfig` banks are inert (width 32, all-zero parameters); the presets stay in `crc.py` as library constants.
  - Model decisions confirmed: `IN PINS` wraps the 16-pin ring and `MOV src=PC` reads the current address (see Model decisions).
- **ISA v1.2 (hardware wrap, P7c).** `EngineConfig` gains `wrap_bottom`, `wrap_top`, `wrap_en` (PIO parity, zero-cycle loops); rule in "Model decisions". pasm accepts `.wrap_target`/`.wrap`. `VERSION` register = 0x00010200. No encoding change.
- **P7c (SPI host interface, register map, host driver).** `spi_target.py`, `regmap.py`, `host.py` added; contract in `docs/host.md`. Engine: `reconfigure()` (host config writes reload derived live state), `exec_pending`. DMEM: `hostq` gains `peek`, `drd`, `dwr` requests and `commit_rx`; the result queue carries a valid flag per word (`host_rq_ok`). Chip snapshot gains `irq_out_mask`, `host_rq_ok`, `spi`. MISO launches on the synced rising edge, one bit ahead (clk/4 needs it); see host.md.
- **P7a (chip model core).** `sw/polyglot/chip.py` added. Engine changes: CRC_OK is false for an inert bank (`poly` == 0); the "CRC_OK true at reset" model decision is removed; `restart()`, `inject()` (host EXEC) and `request_tick()` (host step) added; snapshot gains `exec_valid` and `exec_word`. Host TX FIFO bound lives in the chip layer (see FIFOs). Chip snapshot contract added under "Chip model". Pin map is in `docs/host.md`.
- **P7b (DMEM, rings, TDM, chaining).** `sw/polyglot/dmem.py` added; chip snapshot gains `slot`, `rings`, `rx_dest`, `slot_prio`, `dmem_rd_pend`, `dmem_wr`, `hostq`. Slot rule is `cycle mod (N+1)` (slot N = host; P7c ruling). Host FIFO ops now check room including an in-flight DMEM read. Host op order gains a config step (ring, `rx_dest`) after IMEM writes. See "DMEM, rings and chaining".
- **P7b fix round 1.** Host read path made RTL-reproducible: no call-time peek; `pop_rx` returns nothing and all host reads go through a global result queue (`host_rq`, `host_rdata`, `host_rvalid`, `host_rd_pend`, `Chip.host_read_result()`). `restart` now flushes the engine's own TX ring (RX ring kept). `set_ring`/`set_rx_dest` ignored with `wr_err` while the engine runs; `set_ring` drops in-flight reads. New sticky `hostq_ovf` for a pop dropped because the global request queue is full. `dmem_hash` (CRC32 over all writes) added; all writes go through `Dmem._store`. Priority rule stated as "toggle on conflict".
- **P7a fix round 1.** `restart()` now resets the divider `acc` to 0, so engines restarted together stay tick-phase aligned (before, a restarted engine kept its frozen phase). `rs_prev` (the RESYNC previous-clk sample of `in_base`) is now tracked every clk, also while the engine is halted (before, it kept a stale value and the first clk after run saw a false edge). Host-op timing unified (see Chip model). Snapshot gains `step_pend` and `inj_started`. `EngineOps` split into `engine_ops.py` (no semantic change).
- v1: the original brief gave SET `imm(16)`, but dst(3)+imm(16) = 19 bits exceeded the 18-bit operand, so SET used `imm(15)`. Superseded by v1.1 (dst is 2 bits, imm is 16 bits, TMR/MATCH*/DIV moved to SETR).
- Provisional semantics (STUFF_ERR, CFG layouts) await the line-coder, CRC and divider tasks.
- Round 4 (P6b fix): Cond 20 NOT_LTX_EMPTY; the queued SE0 (now LINE_FORCE in v1.1) waits behind buffered data (`force_pending`, `force_active`); LTX_EMPTY is literal pre-slot state again (no lookahead); CFG CODER_TX/RX writes keep coder state except where stated in the LINE port rules.
- Round 2: CRC_CTL is now only a bank select between host-loaded `crc_a` and `crc_b` (each now with its own register in v1.1); the poly-select, reflect, init_ones and xorout_ones fields were removed.
- Round 3 (P6a): Cond 18 LTX_EMPTY and 19 LRX_AVAIL; CODER_TX bits [11] line_tx_en and [12] force_se0 (removed in v1.1); CODER_RX bit [11] line_rx_en; STUFF_ERR is now cleared by CFG CODER_RX writes (the controller ruling overrides the earlier "sticky until read by this cond" text); engine rulings folded into the "Engine model" section.

## Engine model (normative; `sw/polyglot/engine.py`)

The golden model is the cycle-accurate spec. The RTL is compared against `Engine.snapshot()` every clk.

### Interface and ticks
- The engine sees 16 logical pins P0-P15. `step(pins_in, irq)` is called once per clk: `pins_in` is 16 bits and already synchronized (the chip applies 2 synchronizer flops; no sync inside the engine); `irq` is the 8-bit snapshot of the shared flags.
- Outputs: `pins_out`, `pins_oe` (16 bits each), and for the current clk `irq_set` and `irq_clr` (8-bit masks, zero on clks with no event). The chip applies them after all engines have stepped.
- Pin indices wrap mod 16. PIN `idx`, IN PINS and MOV PINS source use `in_base`. OUT PINS/PINDIRS and MOV PINS/PINDIRS destination use `out_base`/`out_count`. SET PINS/PINDIRS use `set_base`/`set_count`. Side-set uses `side_base`/`side_count`. JMP PIN uses absolute `jmp_pin`. WAIT GPIO `idx` is absolute (mod 16).
- Everything except the divider happens only on clks where the divider ticks. One instruction slot is one tick. While `running` is false nothing steps, divider included.
- Reset: pc=0; x=y=isr=osr=0; isr_cnt=0; osr_cnt=32 (OSR empty); tmr=0; divider acc=0; FIFOs and line buffers empty; pins_out=0, pins_oe=0; side-set inactive; all flags clear; both CRC registers = their bank's init; bank 0; CRC disabled.
- `snapshot()` is the co-sim contract: the RTL must expose every key below and match it every clk. Keys:
  - core: pc, x, y, isr, osr, isr_cnt, osr_cnt, tmr, pins_out, pins_oe, stalled, delay_left, ltx_cnt, lrx_cnt, crc_reg_a, crc_reg_b, acc, tx_fifo (tuple), rx_fifo (tuple), flags (dict: overflow, line_ovf, stuff_err, line_err, line_unf, illegal)
  - outputs and config state: irq_set, irq_clr, matchv, matchm, crc_en, crc_bank, side_on, side_pins, coder_tx_imm, coder_rx_imm (the 11-bit coder part), resync_imm, line_tx_en, force_imm, line_rx_en, running, div_int, div_frac
  - line state: ltx_buf and lrx_buf (tuples, oldest first), tx_sent (a bit was sent since line_tx_en or the last line force), line_out (the (p, n) the TX coder drove), prev_in (in_base sample of the previous tick, for WAIT EDGE), rs_prev (in_base sample of the previous clk, for RESYNC), tx_state = (level, ones, slot, second, stuff_pending), rx_state = (prev, ones, slot, first, hunting, both_low)
  - `force_pending` and `force_active` (queued line force, see LINE port) are also in the snapshot. `force_imm` is the 4-bit LINE_FORCE register (en, p, n, release_oe); it replaces v1's `force_se0` in the co-sim contract keys (listed above).
  - EXEC and step state: `exec_valid` (0/1) and `exec_word` (32 bits, 0 when not valid) hold a pending host EXEC word; `inj_started` (0/1) is set once the pending word has begun executing (it stalled); `step_pend` (0/1) is a pending host step request for a halted engine (see "Host EXEC and step").
  - `fifo_depth` is configuration, not state: it is not a snapshot key, but the RTL build must use the same depth as the model `EngineConfig` it is compared with (the `tx_fifo` and `rx_fifo` tuples are at most `fifo_depth` long).
  - Reset values: everything is 0/false/empty/(0,0) except: osr_cnt = 32; div_int, div_frac = EngineConfig values (div_int default 1); crc_reg_a and crc_reg_b = their bank's `init`; coder_tx_imm, coder_rx_imm = the EngineConfig coder configs encoded as CFG words; resync_imm = EngineConfig.resync; tx_state level = TX idle level (diff mode: the idle level, i.e. `1 ^ invert`), rx_state prev = RX idle level, rx_state hunting = 1; running = constructor argument (default true).

### Per-clk order
```
step(pins_in, irq):
  irq_set = irq_clr = 0
  if not running: return
  # resync uses the config as it was BEFORE this clk's instruction
  cur = pins_in[in_base]; edge = (cur != rs_prev); rs_prev = cur
  resync = edge and (resync_imm & 15) != 0 and line_rx_en and not line_tx_en
  tick = divider.step(resync_edge=resync)      # a resync clk never ticks
  if not tick: return
  # tick:
  if delay_left: delay_left -= 1 else: execute the instruction at pc
      (JMP conds RX_BOTH_LOW, STUFF_ERR, LRX_AVAIL, LTX_EMPTY, NOT_LTX_EMPTY and WAIT EDGE
       read the state from BEFORE this tick's TX/RX slot)
  TX slot (if line_tx_en)        # runs on delay ticks and stall ticks too
  RX slot (if line_rx_en)        # samples this tick's pins_in; decoded bit feeds the CRC (after any TX feed)
  prev_in = cur                  # tick-sampled in_base for WAIT EDGE
  TMR decrement (unless SETR TMR ran)
```
- A CFG write (and OUT LINE, CRC EMIT) takes effect in the same tick's slot, because the instruction runs before the slot.
- `prev_in` and `rs_prev` reset to 0, so a pin held at 1 from clk 0 counts as a rising edge on the first clk (for RESYNC) and the first tick (for WAIT EDGE).

### Tick behaviour
- Fetch/execute: on a tick with `delay_left` > 0 the engine only decrements `delay_left`. Otherwise it executes the instruction at pc. An instruction that completes sets pc and `delay_left = delay`; a stalling one sets `stalled`. Total cost of a non-stalling instruction is 1 + delay ticks.
- Side-set is applied on the instruction's first tick (`stalled` false at entry), also if it then stalls, and holds. When `side_count` > 0 every instruction sets side. Pin drive priority, highest first: line TX (while line_tx_en), side-set, OUT/SET PINS. The same order applies to OE: side-set pins have OE forced to 1, except that a line force with `release_oe`=1 forces OE to 0 on the line pins (line outranks side).
- TMR: on every tick TMR decrements if nonzero, after the instruction has run (so WAIT timeout and JMP TMR_Z see the pre-decrement value), unless that tick executed SETR TMR (SETR wins).
- Illegal instruction: reaching a reserved encoding (including op > 16, opcodes 17-31) sets the sticky flag `flags["illegal"]` and the word executes as a NOP (`MOV Y,Y` with the word's own delay and side fields, see Reserved encodings). The flag is cleared only by reset or a host W1C write of `FLAGS` bit 5. Nothing is raised.
- **Hardware wrap (v1.2).** `EngineConfig` has `wrap_bottom` (8 bits), `wrap_top` (8 bits) and `wrap_en`. When an instruction completes and does not write pc (no taken JMP, no OUT/MOV PC, no JTAB), the next pc is `wrap_bottom` if `wrap_en` and `pc == wrap_top`, else `pc + 1`. A JMP that is not taken completes normally and wraps; a taken JMP wins over the wrap. A stalled instruction does not complete, so nothing wraps. The wrap costs zero cycles: delay and stalls are unchanged, so a wrap loop takes exactly the sum of (1 + delay) over its instructions per iteration. An EXEC-injected instruction never wraps (pc is held). Restart sets `pc = 0`, not `wrap_bottom`: PIO-style programs place an init sequence before `.wrap_target`, and restart re-runs it. A stalled instruction at `wrap_top` does not wrap until it completes; JTAB, OUT PC and MOV PC at `wrap_top` win over the wrap (like a taken JMP); `wrap_top == wrap_bottom` is a one-instruction loop. Reset: `wrap_bottom` 0, `wrap_top` 255, `wrap_en` 0. No constraint between bottom and top.
- `pc` wraps mod 256, including `pc + 1`, address fields (mod 256) and OUT/MOV to PC. imem is padded with zero words (JMP ALWAYS 0).

### IRQ
- `IRQ idx` (clr=0, wait=0) sets flag idx via `irq_set`. clr=1 clears it via `irq_clr`.
- wait=1: sets the flag on the first tick, then stalls. Completion is checked from the NEXT tick on (the `irq` snapshot of the setting clk predates the set): completes on the first later tick where the chip's flag idx reads 0. The set is not repeated while stalled.
- WAIT IRQ with pol=1 clears the flag via `irq_clr` when satisfied.

### FIFOs, autopush, autopull
- `tx_fifo` and `rx_fifo` each hold `EngineConfig.fifo_depth` words (2 or 4, default 2; a `collections.deque`; the host fills `tx_fifo`). The model enforces the depth on `rx_fifo` (a full rx FIFO stalls a blocking PUSH, or drops a non-blocking PUSH and sets `overflow`). The engine does not bound `tx_fifo` itself; the host TX bound is enforced in the chip layer (`Chip.push_tx`: a push into a full `tx_fifo` drops the word and sets the sticky `host_ovf[e]`; a host pop from an empty `rx_fifo` returns 0 and sets `host_unf[e]`), because only the host writes `tx_fifo`. With depth 2 a blocking PUSH stalls after 2 pushes.
- Autopush (EngineConfig `autopush`): after an IN, if the new `isr_cnt >= push_thresh`, a blocking PUSH happens in the same instruction. If the rx FIFO is full the instruction stalls before the IN takes effect (no state change) and the whole IN is retried.
- Autopull (`autopull`): before an OUT (any dst), if `osr_cnt >= pull_thresh` and the tx FIFO has data, it pulls first (`OSR = pop`, `osr_cnt = 0`) then performs the OUT. If the FIFO is empty the OUT stalls without effect.
- PUSH/PULL `if_fullempty` not satisfied: no-op, completes, registers untouched.

### LINE port (decoupled serializer/deserializer; implemented in P6b)
- TX line buffer: 32 bits plus `ltx_cnt`. `OUT LINE n` appends n bits in OSR output order, the first bit out being the first on the wire. If `ltx_cnt + n > 32` it stalls (no delay consumed).
- Each tick the TX coder produces one symbol slot. When the coder needs a bit (`need_bit`) and `ltx_cnt > 0` it consumes the next bit. Stuff slots and Manchester second halves consume no bit. If a bit is needed and the buffer is empty the coder outputs the idle level (in diff mode `(p=1, n=0)` before inversion, otherwise the CODER_TX idle level). The exact per-clk order is given under "Per-clk order" below.
- TX pin drive: while `line_tx_en` = 1 the coder drives `out_base` (p) and, in diff mode, `out_base+1` (n), with OE forced to 1 (except while a line force with `release_oe`=1 is active).
- Queued line force (CFG LINE_FORCE: [0] en, [1] p, [2] n, [3] release_oe): when `en` goes 0 to 1 while `line_tx_en` = 1, `force_pending` is set. Buffered data and any pending stuff slot drain first. The force starts on the first slot where the coder needs a bit, `ltx_cnt == 0` and no stuff slot is pending: that slot sets `force_active`, clears `force_pending`, resets the TX coder to idle and drives the pins at `(p, n)`. While `force_active` every slot drives `(p, n)` (the current register values; in non-diff mode only `p` reaches a pin). If `release_oe` = 1, both line pins' OE is 0 (Hi-Z, for bus turnaround) while the force is active, overriding side-set and SET/OUT PINDIRS; the pins_out value is still `(p, n)`. Before the force starts (pending), the coder keeps driving with OE = 1. Queueing and driving the force set `sent` = false and never set `line_unf`. Cancellation (`en` 1 to 0): if the force is only pending (not yet active) it is cancelled, the coder state is untouched, and buffered data keeps draining normally. If the force is active it ends and the coder does the idle reset: the NRZI reference is the idle level, ones = 0, and `sent` = false. In the tick of the release the slot is an idle slot if the buffer is empty; otherwise it sends the first queued bit, encoded from the idle reference. Data written to the line buffer while a force is active stays queued and goes out after the release, starting from the idle reference. In diff mode the idle level is `(p=1, n=0)`. Clearing `line_tx_en` (1 to 0) cancels a pending or active force immediately; `force_imm` stays latched, the coder is reset to idle the next time `line_tx_en` goes 0 to 1, and if `en` is still 1 then the force is queued afresh. A LINE_FORCE write while `line_tx_en` = 0 is latched (`force_imm` updates) but has no pin effect until TX is enabled; the queue rules above then apply. The force drives absolute `(p, n)` levels: `invert` does not apply to it. `release_oe` overrides side-set and PINDIRS OE on the line pins, consistent with the priority line > side > OUT/SET.
- Force-for-EOP idiom (exact accounting). With the buffer holding the packet and the TX enabled:
  ```
  CFG LINE_FORCE (en=1, p, n)          ; tick A: queues the force
  wait: JMP NOT_LTX_EMPTY wait         ; 1-instruction poll, one check per tick
  [delay or filler instructions]       ; each extra tick adds one forced slot
  CFG LINE_FORCE (en=0)                ; tick R: idle slot
  ```
  If the force activates in tick T (slot T), the poll executed in tick T still sees `force_pending` (pre-slot state) and loops; the poll in tick T+1 falls through. With the release CFG in tick T+2, the force is driven in exactly 2 slots (T, T+1) and slot T+2 is an idle slot. If the buffer was already empty at tick A, then T = A. A filler of k extra ticks before the release gives 2+k forced slots.
- Example: USB mapping (non-normative). J = the idle level `(p=1, n=0)`, K = `(0, 1)`, SE0 = a force of `(0, 0)`, and EOP = a force held for 2 bit-times (the idiom above). Hi-Z turnaround after EOP is a force with `release_oe` = 1. The decoder side sees SE0 as `RX_BOTH_LOW`.
- Underrun: if a bit is needed, the buffer is empty and the coder is not idle (at least one bit was sent since line_tx_en or since the last line force), set sticky `line_unf`; output idle anyway.
- CFG CODER_TX writes keep the coder state (ones count, NRZI level, stuff_pending) and the buffer; the new config applies from the next slot. The coder is reset to idle only if the encoding mode field [3:0] changes, or line_tx_en goes 0 to 1 (this also clears `sent`), or the line force `en` goes 1 to 0. CFG CODER_RX writes behave the same way (reset only on a mode change or line_rx_en 0 to 1); a reset RX coder starts hunting (idle slots give no bits until the first non-idle slot). Every CODER_RX write clears STUFF_ERR; line_err stays sticky until reset.
- RX: while `line_rx_en` = 1 the RX coder samples `in_base` (p) and `in_base+1` (n, diff) once per tick. Decoded bits (post-destuff) append to the RX line buffer (32 bits plus `lrx_cnt`); on overflow set sticky `line_ovf` and drop the bit. `IN LINE n` stalls until `lrx_cnt >= n`, then shifts the oldest n bits into ISR, oldest bit first.
- RX_BOTH_LOW is the RxCoder's current-slot state (p=0, n=0 in diff mode); `line_err` and STUFF_ERR are sticky RxCoder flags (STUFF_ERR cleared by CFG CODER_RX writes).
- CRC tap: while ENABLE is set the active bank's register updates (a) with each data bit as it enters the TX line buffer at `OUT LINE` time, in wire order (pre-stuff), and (b) with each decoded RX bit in the tick it is decoded. If both occur in the same clk, TX first, then RX. Only one direction should have CRC enabled at a time. `CRC EMIT` appends the active bank's CRC `value()` bits (width bits; bit 0 first when the bank has refin, MSB first otherwise) to the TX line buffer as if by OUT LINE, stalls if they do not fit, and the emitted bits do NOT feed the CRC. OUT LINE data followed immediately by CRC EMIT puts the CRC on the wire back to back with no idle gap.
- WAIT EDGE: an edge is a change between the previous and current samples of `in_base` (raw p) on a tick; idx 0 any, 1 rising, 2 falling. Edges are evaluated every tick, even when line_rx_en is 0. The previous sample is 0 at reset.

### RESYNC (divider phase correction; implemented in P6b)
- CFG RESYNC max_corr = 0 disables resync. On every clk (not only ticks) the engine watches raw `in_base` for a change from the previous clk. It resyncs only if max_corr > 0, line_rx_en = 1 and line_tx_en = 0 (a half-duplex line must not re-phase on its own transmit). On a resync that clk calls `Divider.step(resync_edge=True)`: acc = period // 2, no tick.
- max_corr magnitude is reserved for v2 soft-sync; any nonzero value is a hard resync on every edge.

### Model decisions (not covered by the ISA text; PIO-like choices)
- Each CRC bank has its own register (`crc_reg_a`, `crc_reg_b`). CRC ops and CRC_OK act on the active bank. A bank switch does not touch either register, so nothing is lost. CRC RESET loads the active bank's init into that bank's register.
- With the inert default CRC banks (`poly` == 0), CRC_OK is false at all times, even though raw 0 == residue 0 (P7a ruling, replaces the v1.1 "true at reset" decision). `Crc.ok()` is `poly != 0 and raw == residue`. Firmware must configure a bank (host-loaded parameters) before relying on CRC_OK.
- IN CRC: the source is the active bank's `value()`, zero-extended; it is a plain IN (no CRC update).
- IN PINS / MOV src PINS read 32 bits: bit k is pin `(in_base + k) mod 16`, so the 16-pin ring repeats (IN PINS wraps the 16-pin ring; this is a binding decision, not an accident).
- MOV src PINDIRS reads the effective 16-bit `pins_oe` (absolute, zero-extended). MOV src PC reads the address of the executing MOV (the current address, not `pc + 1`; binding).
- MOV to ISR sets `isr_cnt = 0`; MOV to OSR sets `osr_cnt = 0` (PIO).
- OUT PINS/PINDIRS write only the low `out_count` bits of the shifted value; SET PINS/PINDIRS the low `set_count` bits of imm. Counts are 0-16, bases 0-15.
- OUT/MOV to PC takes the value mod 256 and does not add 1; delay still applies.
- Side-set OE: once any instruction has applied side-set, the side pins have OE forced to 1 and drive the side value, regardless of SET/OUT PINDIRS.
- Non-running engines ignore the divider as well.
- IN LINE / OUT LINE with autopush/autopull follow the same stall rules as other IN/OUT; OUT LINE checks that the bits fit before autopull.
- If a decoded RX bit overflows the RX line buffer it still feeds the CRC.
- In diff mode the TX coder idle level is forced to the idle level (p = 1 on the wire) whatever the idle and invert bits say.

### Host EXEC and step (engine side, P7a)
- `inject(word)`: the word runs on the engine's next tick (a tick that would execute an instruction, i.e. `delay_left` == 0) in place of `imem[pc]`. A stalling word is retried every tick until it completes. Only a jump changes `pc` (JMP taken, JTAB, OUT/MOV to PC); a non-taken JMP and every non-jump leave `pc` unchanged. The injected word's `delay` is ignored. Side-set applies as usual. When the injected word starts, `stalled` is cleared. An instruction that was stalled when the EXEC arrived is interrupted and restarts from its first tick (tick 1) once the injected word completes: side-set is re-applied, and an IRQ wait (wait=1) sets its flag again. A second EXEC while one is pending is ignored (the chip sets `wr_err`). A reserved EXEC word sets `illegal` and acts as a NOP (pc held, delay ignored).
- A running engine executes the word on its next divider tick. A halted engine ticks on every clk while an EXEC is pending (divider bypassed) until the word completes, then stops.
- `request_tick()` (host step on a halted engine): exactly one tick on the next clk, the divider bypassed (its accumulator is untouched, RESYNC is not evaluated). Pending until consumed: snapshot `step_pend`. A step request for a running engine is ignored. A halted-engine tick runs the full tick: instruction, line slots, TMR decrement.
- `restart()`: `pc`=0, `delay_left`=0, `stalled`=0, divider `acc`=0 (so restarted engines are tick-phase aligned; the divider period is kept), pending EXEC and step request dropped, `tx_fifo` and `rx_fifo` emptied. Registers, line state, CRC, flags and config are untouched.

## Chip model (normative; `sw/polyglot/chip.py`, P7a)

Halted engines still sample `rs_prev` every clk. The `Engine` op semantics live in `engine_ops.py` (mixin); `engine.py` holds the clock model.

`Chip(cfgs, imems, n_engines=2, f_clk=60 MHz)`; `n_engines` 1..4. Engines are halted after reset. Pin map: `docs/host.md`.

### Per-clk order
```
step(ui_in, uio_in):
  pins = sync2(uio_in) | sync2(ui_in[4:0]) << 8 | driven(P13..P15) << 13   # state before this clk
  flags = irq_flags
  for each engine: engine.step(pins, flags)        # same flags snapshot for all
  irq_flags = (flags | OR(irq_set)) & ~OR(irq_clr) # clear wins over set
  sync stage2 <- stage1 <- input
  outputs = merge(engine pins_out/pins_oe)
  dmem.serve(cycle)                                # P7b: land pending read, slot owner action
  apply queued host ops (imem, cfg, fifo, exec, ctrl)
  cycle += 1
```
- Input synchronizer: 2 flops on `ui_in` and `uio_in`; an input presented in step k reaches the engines in step k+2. P13-P15 (output-only) read back the merged value driven during the previous clk, unsynchronized.
- Output merge: per logical pin the lowest-numbered engine with OE=1 drives value and OE; no driver gives value 0 and OE 0. Output writes to the input-only pins P8-P12 are ignored.
- `IRQ_OUT` = OR of (`irq_flags` & `irq_out_mask`), from the registered flags after the clk.
- Host-op timing rule: every host op (`ctrl`, `exec`, `push_tx`, `pop_rx`, `write_imem`, and in P7c config writes) is queued and applied at the END of step k, in this fixed order: (1) `write_imem`, (2) ring/`rx_dest` config (P7b), (3) FIFO ops in call order, (4) `exec`, (5) `ctrl`. Engines see the effect in step k+1. Several `ctrl` calls before a step have their masks OR'd. `ctrl` order: restart, run, halt (halt wins over run), step (only for engines halted after run/halt).
- `write_imem` address is taken mod `IMEM_DEPTH` (8-bit RTL address). A write applied while the engine runs is ignored and sets the sticky `wr_err`. A push into a full `tx_fifo` at apply time drops the word and sets `host_ovf`; a pop from an empty `rx_fifo` sets `host_unf` and produces no result. `pop_rx` returns nothing: popped words go to the host read-result queue (see "Host read path"). EXEC with one pending is ignored and sets `wr_err`.

### Chip snapshot (co-sim contract)
`Chip.snapshot()` returns `{cycle, flags, wr_err, host_ovf, host_unf, running, sync_ui, sync_uio, engines, slot, rings, rx_dest, slot_prio, dmem_rd_pend, dmem_wr, hostq}` (the last seven are P7b; see "DMEM, rings and chaining"):
- `cycle`: free-running clk counter from reset. `flags`: the 8-bit shared IRQ flags. `wr_err`: sticky bool.
- `host_ovf`, `host_unf`: tuples of sticky bools, one per engine.
- `running`: bitmask, bit e set when engine e runs.
- `sync_ui`, `sync_uio`: tuples `(stage1, stage2)` of the 2-flop synchronizers (8 bits each; reset (0, 0)).
- `engines`: list of `Engine.snapshot()` dicts.
`irq_out_mask` is a host register (P7c adds it to the register map and the snapshot).

## DMEM, rings and chaining (normative; `sw/polyglot/dmem.py`, P7b)

One shared DMEM, `DMEM_WORDS` = 512 x 32 (`Chip(dmem_words=...)`). One access per clk, registered read (1 clk latency).

### TDM
`slot = cycle mod (N+1)`, `cycle` being the value during the clk served. Slot `e < N` belongs to engine `e`, slot `N` is the host slot. Only the owner accesses DMEM. No arbitration. Each engine gets 1 slot per N+1 clks, i.e. `f_clk/(N+1)` words/s: 20 Mwords/s at N=2 (the baseline), 15 at N=3, f_clk 60 MHz. Slot timing is independent of other engines' activity by construction.

### Per-clk service order
After the engines step and the output merge, `Dmem.serve(cycle)` runs, then the queued host ops are applied (so a host op queued in clk k is served in clk k+1 at the earliest):
1. A pending read lands: its word is appended to the target `tx_fifo`. Engines see it in the next clk.
2. The slot owner does at most one action (below).

### Rings
Per engine one TX ring and one RX ring: `base`, `size` (0 = disabled), `head`, `tail`, `count` (words; `head`/`tail` are word indices mod `size`, full is `count == size`). `Chip.set_ring(e, 'tx'|'rx', base, size)` (host op) resets head, tail and count to 0. `base + size <= DMEM_WORDS`. In P7c these map to registers.
- **TX read** (engine slot): TX ring `count > 0` and room in `tx_fifo`, where room is `len(tx_fifo) + in_flight < fifo_depth` (`in_flight` = 1 if a read for this engine is pending). Reads `mem[base+head]`, `head++`, `count--`; the word lands in `tx_fifo` at the end of the next clk (`dmem_rd_pend = (engine, word)` in between).
- **RX action** (engine slot): `rx_fifo` nonempty and `rx_dest == 0xF` with RX ring enabled and not full: write `rx_fifo` head to `mem[base+tail]`, `tail++`, `count++`. A full ring leaves data in `rx_fifo`, so blocking PUSH back-pressure works. RX ring disabled and `rx_dest == 0xF`: words stay in the host-visible `rx_fifo`.
- **One action per engine slot.** If an RX action (including chain moves) and a TX read are both possible, `slot_prio[e]` picks: 0 = RX first, 1 = TX first; it toggles on conflict: each time both an RX action and a TX read are possible in the engine's slot, the one `slot_prio` selects is served and the bit flips (reset 0, so RX goes first). It does not toggle when only one action is possible, and never on slots where nothing is possible.
- `Chip.restart` flushes that engine's own TX ring (`head`, `tail`, `count` = 0) and drops its in-flight read. Its RX ring is untouched, so sniffer data survives a restart.
- Ring and `rx_dest` configuration (`set_ring`, `set_rx_dest`) is valid only while the engine is halted: applied while it runs, it is ignored and sets `wr_err` (same as the P7a config rule). `set_ring` also drops an in-flight read of that engine (config applies after the clk's slot service, so only a read issued in that same clk is affected).

### Chaining (`rx_dest`)
`0xF` = normal. `j` (valid, `j != self`) moves engine k's RX words to engine j's TX path in **k's slot**: into j's TX ring (needs it enabled and not full; DMEM write; j's `tail`/`count` change) or, with no TX ring on j, directly into `tx_fifo[j]` if it has room (counting in-flight). If the target has no room, the word stays in k's `rx_fifo` (back-pressure). `rx_dest` is validated at the call (`ValueError` for self or out of range).

### Host ring access (host slot)
`push_tx` and `pop_rx` on an engine whose ring is enabled put a request in the **global** host request queue (`hostq`, depth 4, FIFO, snapshot-visible, shared by all engines). One request is served per host slot. A `push_tx` arriving at a full queue is dropped and sets `host_ovf[e]`; a `pop_rx` arriving at a full queue is dropped and sets the sticky global `hostq_ovf` (not `host_unf`). A push to a full TX ring is dropped when served and sets sticky `host_ovf[e]`. A pop from an empty RX ring sets `host_unf[e]` when served and produces no result. With the TX ring disabled, pushes take the FIFO path (end-of-clk, room check includes in-flight reads).

### Host read path (result queue)
All host reads (RX ring pop, FIFO-mode pop, and a future READ_DMEM) feed one global result path, so the RTL has one contract:
- Ring pop: served in the host slot (DMEM read, `head++`, `count--`); the word sits in `host_rd_pend` and lands in the result queue at the end of the next clk (1-clk read latency).
- FIFO-mode pop (RX ring disabled): `rx_fifo` is popped at the end of the clk (apply phase) and the word is appended to the result queue immediately. If the queue (counting a pending ring read) is full, the word stays in `rx_fifo` and `hostq_ovf` is set. Empty `rx_fifo`: `host_unf[e]`, no result.
- Result queue: global, depth 4. `host_rdata` is the head word (0 if empty), `host_rvalid` says the queue is nonempty. `Chip.host_read_result()` drains one word (immediately, like a register read; the RTL equivalent is the SPI read of the result register) and returns `None` if empty. A ring-pop request that finds the result queue full stays at the head of `hostq` (the host slot idles) until the host drains a word; nothing is lost.
- There is no call-time peek: results are only visible through this path.

### Snapshot additions
`slot` (= `cycle mod (N+1)`, the slot of the next clk), `rings` (per engine `(tx, rx)`, each `(base, size, head, tail, count)`), `rx_dest`, `slot_prio`, `dmem_rd_pend` (`(engine, word)` or None), `dmem_wr` (`(addr, data)` written during the clk just completed, or None; at most one because of one access per clk), `hostq` (tuple of `("push", e, word)` / `("pop", e)`), `hostq_ovf` (sticky bool, at chip level), `host_rd_pend` (word or None), `host_rq` (result queue tuple), `host_rdata`, `host_rvalid`, `dmem_hash`. `dmem_hash` is a CRC32 chained over every DMEM write: `h = crc32(pack('<HI', addr, data), h)`, `h` reset 0. Every write (rings, chaining, host) goes through the single `Dmem._store`, so the hash and `dmem_wr` cover all of them; `dmem_wr` is kept as the exact per-clk log. `Chip.dmem_dump()` returns the 512 words.
