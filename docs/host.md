# Polyglot host and pin interface

Normative with `docs/isa.md`. P7a defines the pin map, P7b the DMEM and rings, P7c the SPI target, the register map and the host driver.

## Chip pins (Tiny Tapeout 8x4)

| Pin | Dir | Function |
|---|---|---|
| `ui_in[0..4]` | in | Logical P8-P12 (engine inputs only) |
| `ui_in[5]` | in | SPI MOSI (P7c) |
| `ui_in[6]` | in | SPI CS_n (P7c) |
| `ui_in[7]` | in | SPI SCK (P7c) |
| `uio[0..7]` | bidir | Logical P0-P7 (data and OE driven by engines) |
| `uo_out[0..2]` | out | Drive 0 in v1; reserved for a v2 "extra outputs" option |
| `uo_out[3..5]` | out | Logical P13-P15 |
| `uo_out[6]` | out | IRQ_OUT = OR of (shared flags & `irq_out_mask`) |
| `uo_out[7]` | out | SPI MISO (P7c); drives 0 while CS_n is high, so outputs are never Hi-Z |

## Logical pins P0-P15 (fixed map, no crossbar in v1)

| Logical | Physical | Direction |
|---|---|---|
| P0-P7 | `uio[0..7]` | bidirectional with OE |
| P8-P12 | `ui_in[0..4]` | input only; engine output writes ignored |
| P13-P15 | `uo_out[3..5]` | output only; reads return the driven value |

This matches the TT UART convention: RX = `ui_in[3]` = P11, TX = `uo_out[4]` = P14.

- Input synchronizer: all external inputs pass through 2 flops before the engines see them (2-clk latency).
- Output merge: per logical pin, the lowest-numbered engine with OE=1 drives value and OE. An output-only pin (P13-P15) outputs the winning engine's value, or 0 if no engine has OE=1 on it, so firmware must enable OE (SET PINDIRS or the line TX enable) before it drives P13-P15. The host SPI pins `ui_in[5..7]` are never routed to engines.
- `f_clk` default is 60 MHz; timing in tests and firmware is computed from it.

## Host operation timing (P7a, binding for P7c)

Every host operation (`ctrl`, `exec`, TX push, RX pop, IMEM write and, in P7c, config writes) is queued and applied at the END of clk k, in this fixed order:
1. IMEM writes
2. Ring and `rx_dest` configuration (P7b) and register writes (P7c, call order; see regmap rules)
3. FIFO ops (call order): TX push, RX pop, RX peek/commit and host DMEM read/write (P7c)
4. EXEC
5. CTRL (restart, run, halt, step)

Engines see the effect in clk k+1, so an EXEC and a CTRL issued in the same clk act on the same next clk. Several CTRL writes in one clk have their masks OR'd. IMEM write addresses are 8 bits (taken mod 256). The `Chip` back-door helpers follow the same rule.

## Output-only pins at power-up

P13-P15 (`uo_out[3..5]`) drive 0 until firmware sets OE (SET PINDIRS or line TX enable). A UART TX on P14 therefore idles low until the engine is initialized; the firmware init sequence must set the pin high first (SET PINS 1 before, or together with, SET PINDIRS) so the line never glitches low after enable.

## DMEM access and rings (P7b; registers in P7c)

DMEM (512 x 32) is shared by TDM: `slot = cycle mod (N+1)`; slots `0..N-1` are the engines', slot `N` is the host's. The host reaches DMEM only in the host slot, one word per host slot. Each engine's DMEM bandwidth is `f_clk/(N+1)`: 20 Mwords/s at N=2 (the baseline) and 60 MHz, 15 Mwords/s at N=3. Host TX pushes and RX pops on an engine with an enabled ring wait in a global 4-entry FIFO request queue (`hostq`) and are served one per host slot, so a host push is visible in the ring 1 to N+1 clks after the op is applied. A full queue drops the request: push sets `host_ovf[e]`, pop sets the sticky global `hostq_ovf`. Ring and `rx_dest` configuration is valid only while the engine is halted (ignored with `wr_err` otherwise); `restart` flushes the engine's TX ring but keeps its RX ring.

**Host read path.** Every host read lands in one global result queue (depth 4): `host_rdata` (head word), `host_rvalid`, drained by `Chip.host_read_result()` (P7c: the SPI result-register read). A ring pop is read in the host slot and lands one clk later; a FIFO-mode pop is applied at the end of the clk and lands immediately. Full result queue: a ring pop waits in `hostq`, a FIFO pop leaves the word and sets `hostq_ovf`. There is no call-time peek. READ_DMEM (P7c) uses the same path. Pointers, `rx_dest`, the queues and `dmem_hash` (CRC32 over all DMEM writes) are in the snapshot. Back-door helpers: `Chip.set_ring`, `Chip.set_rx_dest`, `Chip.dmem_dump`. Full rules in `docs/isa.md` ("DMEM, rings and chaining").

## SPI target (P7c)

Pins: `ui_in[7]` SCK, `ui_in[6]` CS_n, `ui_in[5]` MOSI, `uo_out[7]` MISO. Mode 0 framing, MSB first, multi-byte fields big-endian. All three inputs go through the chip's 2-flop synchronizer (an edge driven in clk t is acted on in clk t+2). The target keeps one more flop (`sck_prev`) to detect the synced SCK rising edge. `SpiTarget.step` runs once per clk at the start of `Chip.step`, reading stage-2 values and its own state as left by the previous clk, like the engines. Ops it issues are applied at the end of that same clk in the usual host-op order (so a write whose last bit is seen in clk k is visible in the snapshot after clk k).

**Rate.** SCK must be at most clk/4 (period >= 4 clks, 2 high and 2 low). 15 MHz at 60 MHz is the theoretical maximum; recommend <= 10 MHz. `SpiHost` refuses `sck_div < 4`. Tests run clk/4 and clk/8.

**MISO timing (deviation from the "falling edge" ruling, binding for the RTL).** MOSI is sampled at the synced SCK rising edge. MISO is *launched at the synced rising edge too*, one bit ahead: the bit the master samples at the next rising edge is launched now. The first data bit (MSB) is launched at the rising edge of the last dummy-byte bit (`d = 0`), and the master samples it at the first rising edge of the data phase. Reason: a launch on the synced falling edge reaches the pin 3 clks after the falling edge was driven (2 sync flops plus the output register), which is later than the next rising edge at clk/4, so a master that samples at the rising edge would read the previous bit. Launching on the rising edge leaves 1 clk of margin at clk/4 (data valid on the pin 3 clks after the edge is driven, next sample 4 clks later) and more at slower rates. A master samples MISO at its rising edge from the pin value that was present just before it drove the edge. MISO is 0 whenever synced CS_n is high and outside a read data phase.

**Frame.** CS_n low, a command byte, then the fields. Synced CS_n high ends the frame at once and resets all frame state; MISO goes to 0.

| Code | Command | Fields (after the command byte) | Op and commit point |
|---|---|---|---|
| 0x01 | WRITE_REG | addr16, data32 ... | one register write per word; address += 4 per word (mod 0x10000) |
| 0x02 | READ_REG | addr16, dummy8, then data32 out ... | address += 4 per word; value sampled when the word is latched |
| 0x03 | WRITE_IMEM | engine8, addr8, word32 ... | `write_imem` per word; addr8 += 1 per word, wraps mod 256 |
| 0x04 | WRITE_DMEM | addr16, word32 ... | host DMEM write per word (host slot); addr (in words) += 1 per word |
| 0x05 | READ_DMEM | addr16, dummy8, word32 out ... | addr (in words) += 1 per word |
| 0x06 | TX_PUSH | engine8, word32 ... | one `push_tx` per word (ring if enabled, else FIFO) |
| 0x07 | RX_POP | engine8, dummy8, word32 out ... | pops from the RX ring if enabled, else the RX FIFO |
| 0x08 | STATUS | dummy8, then status32 out ... | the status word is re-read for every word |
| 0x09 | EXEC | engine8, word32 | one `exec`; extra bytes ignored |
| 0x0A | CTRL | run8, halt8, step8, restart8 | commits when the 4th byte completes, not at CS_n; masks are cut to N bits |

An unknown command or an engine byte >= N (IMEM, TX_PUSH, EXEC, RX_POP) sets `wr_err` and the op is dropped; an unknown command ignores the rest of the frame.

**Commit and abort rule (per word).** An op commits in the clk where the synced rising edge of its final bit is seen. Every auto-increment word is its own op. A multi-word op aborted (CS_n high) after word k keeps words 0..k (they were committed); a partial word or partial byte has no effect. CTRL and EXEC commit at their last byte. An aborted *read* has no side effects at all: a word is consumed only when its last bit is clocked, an outstanding lookahead is discarded, and a lookahead request that finds `hostq` full is a no-op that returns an invalid 0 word and sets no flag (`hostq_ovf` is only set for dropped writes and pushes).

**CS_n hold.** CS_n and SCK share the 2-flop sync delay, so CS_n rising in the same clk as the last SCK rise masks that edge (the final word is dropped, no effect). CS_n may rise 1 clk after the last SCK rise at the earliest (documented minimum hold: 1 clk); `SpiHost` always holds `sck_div/2 >= 2` clks. CS_n must also be low >= 2 clks before the first SCK rise.

**Counter widths (RTL).** The target uses narrow counters, all in the `spi` snapshot: `bitc` bit in byte (0..7, 3 bits), `nbyte` header bytes seen (saturates at the header length, <= 4, 3 bits), `wb` byte in data word (0..3), `dbit` data bit in word (0..31; 0 = word start, 1 = first pulse read), `wdone` (1 bit: a one-word command EXEC/CTRL has committed; this replaces a word counter, so "nwords" is 1 bit saturating) and a 16-bit `addr` register that auto-increments (+4 mod 0x10000 for WRITE_REG/READ_REG, +1 mod 0x10000 for DMEM, +1 mod 256 for IMEM) instead of base + k. `hdone` (read header complete) and `dstart` (first word latched) are 1-bit flags.

**DMEM address.** WRITE_DMEM and READ_DMEM take addr16 as a word address, auto-increment (+1, mod 2^16), and reduce `addr mod DMEM_WORDS` on the actual access. There is no out-of-range error: 511 wraps to 0, address 600 is 88.

**Read path.** READ_REG and STATUS are combinational reads of the regmap at the latch edge. READ_DMEM and RX_POP use the host read-data path (`hostq` request, host slot, result queue; see the P7b section) with a one-word prefetch, because the 2 clks between two words are shorter than the up to N+2 clks a DMEM read takes:
- Word `k` is *latched* into the shift register at data-phase edge `d = 32k` (the same rising edge that samples word `k-1`'s last bit; `k = 0` is the dummy byte's last edge) and its MSB is launched at that edge. Latching takes the head of the result queue. READ_DMEM: word 0's `drd` request is issued when addr16 completes; at each latch the request for word `k+1` is issued. RX_POP: word 0's `peek(e, 0)` is issued when engine8 completes.
- RX_POP uses non-destructive `peek(e, off)` (a normal `hostq` request served in the host slot that lands in the result queue; it is *not* the call-time peek that P7b removed) (RX ring head + off, or `rx_fifo[off]`) and a separate `commit(e)` that advances the head or pops the FIFO without a DMEM access. At latch `k` the target first commits word `k-1` (its last bit is being sampled), then latches word `k`, then issues `peek(e, 1)` for word `k+1` (word `k` is still unconsumed at the head), or `peek(e, 0)` if word `k` was empty. A word is therefore consumed exactly when its 32 bits have been clocked out; a frame ended earlier loses nothing, and the lookahead peek has no side effect.
- Every `peek` and `drd` produces exactly one result, with a valid flag (`host_rq_ok`): an empty source or an address outside DMEM yields word 0 with valid = 0. A word with valid = 0 is *delivered* at its first data pulse (`d = 32k + 1`): RX_POP sets `host_unf[e]`, READ_DMEM sets `wr_err`; it is never committed. The spare lookahead at the end of a frame never sets any flag.
- Results of requests still outstanding when a frame ends are discarded in arrival order (`outst` and `discard` counters in the target), so they cannot leak into the next frame. Latching with an empty queue (only possible above the supported SCK rate) shifts 0 and sets `wr_err`.

## Register map (P7c)

`addr[15:12]` must be 0. `addr[11:8]` selects the block: 0 = global, `e+1` = engine `e`; a block above N reads 0 and a write to it sets `wr_err`. `addr[7:0]` is the offset, word aligned (`addr[1:0]` ignored). **Readback structure (RTL contract):** each engine has a local mux on `addr[7:0]`; the chip then does one (N+1):1 select on `addr[11:8]`. Reading an unmapped offset returns 0; writing one, or a read-only register, is ignored and sets `wr_err`.

**Config write rule.** An engine register write (everything except `FLAGS`) is accepted only while that engine is halted. Otherwise, or if the new value is invalid (see below), it is ignored and sets `wr_err`. Exceptions that work any time: `irq_out_mask`, W1C of `irq_flags`, `ERR_FLAGS` and engine `FLAGS`, the `CTRL` register, and all reads. A valid write also reloads the live state derived from it: `DIV` loads a new divider period and clears its accumulator; a `CRC_x_*` write resets that bank's register to its `init`; `CODER_TX`, `CODER_RX` and `RESYNC` rebuild the LINE port (buffers, coder state, force, tx/rx enable cleared; the flags are kept); pin registers recompute the side-set mask. Nothing else (pc, x, y, ISR/OSR, FIFOs, flags, IRQ) changes. Invalid values: `fifo_depth` not 2 or 4; a threshold 0 or above 32; a count above 16; a pin base above 15; a CRC width outside 1..32; a coder imm with an undefined or reserved bit; `rx_dest` equal to self or an engine >= N (other than 0xF); a ring that does not fit in 512 words. Because each register is validated on its own, write ring `SIZE` (or `BASE`) in an order that keeps `base + size <= 512` at every step.

**CRC registers** are stored raw (32 bits) and read back as written; the bank uses them masked to the width, so changing `CTL` does not lose the upper bits. A `SIZE`/`BASE` write resets that ring's `head`, `tail` and `count`.

### Global block (0x0000)

| Offset | Name | Width | R/W | Reset | Fields |
|---|---|---|---|---|---|
| 0x00 | ID | 32 | RO | 0x504C5947 | "PLYG" |
| 0x04 | VERSION | 32 | RO | 0x00010200 | ISA 1.2, host 0 |
| 0x08 | CTRL_STATUS | 32 | RO | N << 8 | [3:0] running mask, [11:8] N, [19:16] exec_pending mask |
| 0x0C | IRQ_FLAGS | 32 | R/W1C | 0 | [7:0] shared IRQ flags; writing 1 clears the bit |
| 0x10 | IRQ_OUT_MASK | 32 | R/W | 0 | [7:0]; IRQ_OUT = OR(flags & mask) |
| 0x14 | ERR_FLAGS | 32 | R/W1C | 0 | STATUS bit positions: [7:4] host_ovf, [11:8] host_unf, [15:12] eng_ovf (read-only), [24] wr_err, [25] hostq_ovf |
| 0x18 | STATUS | 32 | RO | 0 | the SPI STATUS word, below |
| 0x1C | CTRL | 32 | W | 0 | byte 3 run, byte 2 halt, byte 1 step, byte 0 restart (masks); reads 0. Masks are cut to the low N bits, in this register and in the SPI CTRL command alike (`Chip.ctrl` does it) |

**STATUS word** (also `STATUS` command and `0x18`): `[3:0]` running mask, `[7:4]` `host_ovf[e]`, `[11:8]` `host_unf[e]`, `[15:12]` per engine `line_ovf | overflow`, `[23:16]` IRQ flags, `[24]` `wr_err`, `[25]` `hostq_ovf`, `[26]` IRQ_OUT level, `[31:27]` 0. Bits above N engines are 0. `ERR_FLAGS = STATUS & (0xFFF0 | 3 << 24)`; its W1C-writable bits are `0x0FF0 | 3 << 24` (`eng_ovf` is a read-only view).

### Engine block (0x0100 x (e+1))

All registers are 32 bits. Reserved bits read 0. Writing them is ignored, except `CODER_TX`/`CODER_RX`, where a set bit above bit 10 (or a reserved mode) is an invalid value (`wr_err`, no change).

| Offset | Name | Width | R/W | Reset | Fields |
|---|---|---|---|---|---|
| 0x00 | DIV | 32 | R/W | 0x00000001 | [15:0] div_int, [23:16] div_frac. Period = int*256+frac (isa.md); write reloads the divider (acc = 0) |
| 0x04 | PIN_IN | 32 | R/W | 0x00000000 | [3:0] in_base, [11:8] jmp_pin |
| 0x08 | PIN_OUT | 32 | R/W | 0x00000000 | [3:0] out_base, [12:8] out_count (0..16) |
| 0x0C | PIN_SET | 32 | R/W | 0x00000000 | [3:0] set_base, [12:8] set_count (0..16) |
| 0x10 | PIN_SIDE | 32 | R/W | 0x00000000 | [3:0] side_base, [12:8] side_count (0..16) |
| 0x14 | SHIFT | 32 | R/W | 0x00202003 | [0] in_shift_right, [1] out_shift_right, [2] autopush, [3] autopull, [13:8] push_thresh (1..32), [21:16] pull_thresh (1..32) |
| 0x18 | FIFO | 32 | R/W | 0x00000002 | [2:0] fifo_depth (2 or 4) |
| 0x1C | RESYNC | 32 | R/W | 0x00000000 | [4:0] initial CFG RESYNC imm; write rebuilds the LINE port |
| 0x20 | CODER_TX | 32 | R/W | 0x00000000 | [10:0] initial CFG CODER_TX imm (no line_tx_en bit); write rebuilds the LINE port |
| 0x24 | CODER_RX | 32 | R/W | 0x00000000 | [10:0] initial CFG CODER_RX imm (no line_rx_en bit); write rebuilds the LINE port |
| 0x28 | CRC_A_CTL | 32 | R/W | 0x00000020 | [5:0] width (1..32), [8] refin, [9] refout |
| 0x2C | CRC_A_POLY | 32 | R/W | 0x00000000 | raw 32-bit register; the bank uses it masked to width; read back as written |
| 0x30 | CRC_A_INIT | 32 | R/W | 0x00000000 | raw, as POLY; also the register value after a write to this bank |
| 0x34 | CRC_A_XOROUT | 32 | R/W | 0x00000000 | raw, as POLY |
| 0x38 | CRC_A_RESIDUE | 32 | R/W | 0x00000000 | raw, as POLY |
| 0x3C | CRC_B_CTL | 32 | R/W | 0x00000020 | [5:0] width (1..32), [8] refin, [9] refout |
| 0x40 | CRC_B_POLY | 32 | R/W | 0x00000000 | raw 32-bit register; the bank uses it masked to width; read back as written |
| 0x44 | CRC_B_INIT | 32 | R/W | 0x00000000 | raw, as POLY; also the register value after a write to this bank |
| 0x48 | CRC_B_XOROUT | 32 | R/W | 0x00000000 | raw, as POLY |
| 0x4C | CRC_B_RESIDUE | 32 | R/W | 0x00000000 | raw, as POLY |
| 0x50 | WRAP | 32 | R/W | 0x0000FF00 | [7:0] wrap_bottom, [15:8] wrap_top, [16] wrap_en (ISA v1.2) |
| 0x54 | TX_RING_BASE | 32 | R/W | 0x00000000 | [15:0] word address; write resets the ring pointers |
| 0x58 | TX_RING_SIZE | 32 | R/W | 0x00000000 | [15:0] words, 0 = disabled; base+size <= 512; write resets pointers |
| 0x5C | TX_RING_HEAD | 32 | RO | 0x00000000 | [15:0] next word the engine reads |
| 0x60 | TX_RING_TAIL | 32 | RO | 0x00000000 | [15:0] next word the host/chain writes |
| 0x64 | RX_RING_BASE | 32 | R/W | 0x00000000 | [15:0] word address; write resets the ring pointers |
| 0x68 | RX_RING_SIZE | 32 | R/W | 0x00000000 | [15:0] words, 0 = disabled; base+size <= 512; write resets pointers |
| 0x6C | RX_RING_HEAD | 32 | RO | 0x00000000 | [15:0] next word the host pops |
| 0x70 | RX_RING_TAIL | 32 | RO | 0x00000000 | [15:0] next word the engine writes |
| 0x74 | RX_DEST | 32 | R/W | 0x0000000F | [3:0] 0xF = own RX ring/FIFO, j = chain to engine j (j != self, < N) |
| 0x78 | PC | 32 | RO | 0x00000000 | [7:0] program counter |
| 0x7C | FLAGS | 32 | R/W1C | 0x00000000 | W1C: [0] line_ovf, [1] line_unf, [2] stuff_err, [3] line_err, [4] overflow, [5] illegal (any time) |
| 0x80 | STATE | 32 | RO | 0x00000000 | [0] running, [1] stalled, [2] exec_pending |
| 0x84 | TX_RING_COUNT | 32 | RO | 0x00000000 | words in the TX ring |
| 0x88 | RX_RING_COUNT | 32 | RO | 0x00000000 | words in the RX ring |

Ring `HEAD`/`TAIL`/`COUNT` are live pointers (see isa.md "DMEM, rings and chaining"). `STATE.exec_pending` is set between an EXEC and its completion.

## Host driver (P7c)

`sw/polyglot/host.py` `SpiHost(chip, sck_div=4, drive=None, on_clk=None, record=False, miso_sample_delay=0)`. It reaches the chip only through `Chip.step` (pins). `drive(cycle) -> (ui_in[4:0], uio_in)` supplies the non-SPI inputs every clk, `on_clk(cycle, uo, uio_out, uio_oe)` and `trace` see every clk's outputs. API: `write_reg`, `read_reg(addr, n)`, `load_program`, `configure(engine, EngineConfig)` (needs the engine halted), `set_ring`, `set_rx_dest`, `ctrl`/`start`/`halt`/`step_engines`/`restart`, `tx_push`, `rx_pop(engine, n)`, `read_dmem`, `write_dmem`, `exec`, `status`, `frame`, `abort`. The master samples MISO at each rising edge from the outputs it already holds, exactly like a real SPI master (no late sampling).

## Snapshot additions (P7c)

`irq_out_mask`, `host_rq_ok` (valid flags parallel to `host_rq`), `hostq` entries `("peek", e, off)`, `("drd", addr)`, `("dwr", addr, word)` besides push/pop, and `spi`, a dict with `active`, `bitc`, `nbyte`, `sh`, `cmd`, `hdr`, `addr`, `acc`, `wb`, `wdone`, `hdone`, `dbit`, `dstart`, `bad`, `out_sr`, `cur`, `miso`, `sck_prev`, `outst`, `discard` (widths above): `active` frame flag, `sh` the MOSI shift register, `hdr` header bytes after the command (max 3), `acc` the word being assembled, `bad` unknown-command flag, `out_sr` the latched output word, `cur` its state (0 ok, 1 empty, 2 underrun), `miso` the MISO register, `sck_prev` the edge flop, `outst`/`discard` the read-result counters. Config registers are not in the snapshot (compare through `Regmap.read`).

RX_POP on an engine whose `rx_dest != 0xF` races the engine's chain moves out of `rx_fifo` in FIFO mode: the result is unspecified (the host should only pop engines that do not chain).

**MISO sample margin.** The default samples MISO from the outputs held just before the rising edge is driven. `miso_sample_delay` (clks, negative = earlier, must stay inside the SCK period) moves the sample point. A bit launched at one rising edge is on the pin from 3 clks after that edge is driven until 3 clks after the next one, so at clk/4 the master may sample 1 clk early or up to 2 clks late (the driver allows +1 at clk/4); 2 clks early reads the previous bit (tested).
