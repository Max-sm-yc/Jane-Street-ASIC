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
