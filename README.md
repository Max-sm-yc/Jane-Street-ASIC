# Polyglot: a protocol-emulator ASIC

Polyglot is our entry to the [Jane Street protocol-emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/). Its target is IHP 130nm CMOS5L via Tiny Tapeout, in 8x4 tiles. The deadline is **Jan 18 2027, 11:59pm AoE**.

The chip has several cycle-exact bit engines, in the spirit of PIO but extended. Each engine has a programmable line coder (NRZI, Manchester, bit-stuffing, differential pairs), a CRC unit that takes any polynomial, a clock divider that resyncs on edges, wait-with-timeout, and a small ALU. All engines share on-chip SRAM, and the demo board's microcontroller loads them over SPI. Every protocol is firmware, from UART, SPI and I2C up to full-speed USB and 10BASE-T.

## Status
- **2026-12-09:** design approved. See [`docs/superpowers/specs/2026-12-09-polyglot-design.md`](docs/superpowers/specs/2026-12-09-polyglot-design.md).
- **Next:** write the detailed implementation plan, then run the Dec 9–12 toolchain spike (Hardcaml with an SRAM macro, hardened in 8x4, passing precheck).

## Resuming on a new machine
1. Clone this repo.
2. Install WSL2 Ubuntu: `wsl --install -d Ubuntu-24.04`. This needs admin and a reboot.
3. Do all builds inside the WSL filesystem (`~/polyglot`), not OneDrive or `/mnt/c`.
4. Open Claude Code in the repo and ask it to continue from the design doc. Its next step is `superpowers:writing-plans`.
