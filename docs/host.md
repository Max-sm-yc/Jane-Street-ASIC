# Polyglot host and pin interface

Normative with `docs/isa.md`. P7a defines the pin map; P7b and P7c extend this file (SPI framing, commands, register map).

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
2. Ring and `rx_dest` configuration (P7b)
3. FIFO ops (call order)
4. EXEC
5. CTRL (restart, run, halt, step)

Engines see the effect in clk k+1, so an EXEC and a CTRL issued in the same clk act on the same next clk. Several CTRL writes in one clk have their masks OR'd. IMEM write addresses are 8 bits (taken mod 256). The `Chip` back-door helpers follow the same rule.

## Output-only pins at power-up

P13-P15 (`uo_out[3..5]`) drive 0 until firmware sets OE (SET PINDIRS or line TX enable). A UART TX on P14 therefore idles low until the engine is initialized; the firmware init sequence must set the pin high first (SET PINS 1 before, or together with, SET PINDIRS) so the line never glitches low after enable.

## DMEM access and rings (P7b; registers in P7c)

DMEM (512 x 32) is shared by TDM: `slot = cycle mod (N+1)`; slots `0..N-1` are the engines', slot `N` is the host's. The host reaches DMEM only in the host slot, one word per host slot. Each engine's DMEM bandwidth is `f_clk/(N+1)`: 20 Mwords/s at N=2 (the baseline) and 60 MHz, 15 Mwords/s at N=3. Host TX pushes and RX pops on an engine with an enabled ring wait in a global 4-entry FIFO request queue (`hostq`) and are served one per host slot, so a host push is visible in the ring 1 to N+1 clks after the op is applied. A full queue drops the request: push sets `host_ovf[e]`, pop sets the sticky global `hostq_ovf`. Ring and `rx_dest` configuration is valid only while the engine is halted (ignored with `wr_err` otherwise); `restart` flushes the engine's TX ring but keeps its RX ring.

**Host read path.** Every host read lands in one global result queue (depth 4): `host_rdata` (head word), `host_rvalid`, drained by `Chip.host_read_result()` (P7c: the SPI result-register read). A ring pop is read in the host slot and lands one clk later; a FIFO-mode pop is applied at the end of the clk and lands immediately. Full result queue: a ring pop waits in `hostq`, a FIFO pop leaves the word and sets `hostq_ovf`. There is no call-time peek. READ_DMEM (P7c) uses the same path. Pointers, `rx_dest`, the queues and `dmem_hash` (CRC32 over all DMEM writes) are in the snapshot. Back-door helpers: `Chip.set_ring`, `Chip.set_rx_dest`, `Chip.dmem_dump`. Full rules in `docs/isa.md` ("DMEM, rings and chaining").
