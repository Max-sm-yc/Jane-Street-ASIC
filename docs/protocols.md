# Protocols demonstrated (P9)

Every protocol is pasm firmware on the same chip and ISA: no protocol-specific hardware. Each program runs on the cycle-exact `Chip` model at f_clk = 60 MHz, N = 2, is loaded and started over the SPI host interface (`SpiHost`), streams data through the DMEM rings, and is checked against an independent decoder. Tests: `sw/tests/test_fw_*.py`; sources: `sw/firmware/`. Pin traces go to VCD through `sw/polyglot/trace.py` and are decoded by `sigrok-cli`; `sw/polyglot/refdec.py` holds the fast in-repo decoders. External devices are Python models in `sw/tests/fw_models.py`.

Pin map used by the firmware (logical pins): UART TX P14, UART RX P11, SPI controller SCK/MOSI/CS = P0/P1/P2 and MISO P8, SPI target MOSI/SCK/CS = P8/P9/P10 and MISO P13, I2C SCL/SDA = P0/P1, 1-Wire DQ = P0, WS2812 DIN = P14.

| Protocol | Firmware | Engines | Instr. (of 256) | Rates / modes verified | Oracle | Result |
|---|---|---|---|---|---|---|
| UART TX 8N1 | `uart_tx_line.pasm` | 1 | 16 | 9600 (slow test), 115200, 1M, 3M baud; 256 random bytes at 1M/3M and in the slow sweep, 48 at 115200 | in-repo decoder + sigrok `uart` | pass |
| UART TX 8E1, 7N2 | same file, `.define` variants | 1 | 16 | 115200, 1M; parity from the CRC unit | in-repo + sigrok `uart` (parity, stop bits) | pass |
| UART RX 8N1 | `uart_rx_line.pasm` | 1 | 29 | 115200, 1M, 3M, 256 bytes at 1M/3M; +2 % and -2 % mismatch at all three; gaps between frames | sigrok `uart` on the stimulus, exact word check | pass |
| UART RX 8E1, 7N2 | same file | 1 | 29 | 115200, 1M | word check (parity and stop bits in the word) | pass |
| SPI controller | `spi_ctrl.pasm` | 1 | 22 | modes 0-3, 8 and 32 bit, MSB and LSB first at clk/4 and clk/8; mode 0 and 3 at clk/16, 1 MHz, 100 kHz | Python SPI target + sigrok `spi` (5 configs) | pass |
| SPI target | `spi_target.pasm` | 1 | 22 | modes 0 and 3, 8 and 32 bit, MSB/LSB, master at clk/8, clk/12, 1 MHz | Python SPI master + sigrok `spi` | pass |
| I2C controller | `i2c_ctrl.pasm` | 1 | 77 | 100 kHz and 400 kHz; write, read, repeated START, NACK address/data, clock stretching, stretch timeout | Python target + sigrok `i2c` | pass |
| 1-Wire controller | `onewire_ctrl.pasm` | 1 | 77 | standard speed: reset/presence, write/read byte and bit, READ ROM with CRC8 check | Python slave + sigrok `onewire_link` | pass |
| WS2812 TX | `ws2812_tx.pasm` | 1 | 4 | 800 kHz, GRB 24 bit; T0H/T0L/T1H/T1L within datasheet +-150 ns | sigrok `rgb_led_ws281x` + timing check | pass |
| UART RX to I2C write bridge | `uart_i2c_bridge.pasm` + `i2c_ctrl.pasm` | 2 | 46 + 77 | 115200 baud in, 400 kHz out, two packets | sigrok `uart` and `i2c`, target log | pass |
| SPI controller + UART TX concurrently | `spi_ctrl.pasm` + `uart_tx_line.pasm` | 2 | 22 + 16 | SPI clk/4 mode 1 32 bit, UART 1 Mbaud | sigrok `spi` and `uart` | pass |

An I2C target (7-bit address match) was not written; it was optional.

## Hardware features exercised

| Feature | Where |
|---|---|
| Edge resync (CFG RESYNC) | `uart_rx_line` (a test shows resync off fails at +-2.5 % mismatch for some start phases, resync on passes every phase) |
| Line coder TX/RX (NRZ, hunting) | `uart_tx_line`, `uart_rx_line`, `uart_i2c_bridge` |
| CRC unit | UART 8E1 parity (1-bit CRC bank, `CRC EMIT`); the 1-Wire test checks the ROM CRC8 with the same preset |
| WAIT with TMR timeout | `i2c_ctrl` (clock stretch timeout) |
| JTAB | `uart_rx_line` (16-entry start-bit table), `i2c_ctrl` and `onewire_ctrl` (command dispatch) |
| MATCH | not used by these firmwares (no protocol needed it) |
| Side-set | `spi_ctrl` (SCK), `ws2812_tx` (DIN) |
| Hardware wrap (v1.2) | all programs with a main loop: `uart_*`, `spi_*`, `i2c_ctrl`, `onewire_ctrl`, `ws2812_tx` |
| Open drain via PINDIRS | `i2c_ctrl`, `onewire_ctrl` |
| Fractional divider | 115200 baud, 400 kHz I2C (7.5 clks/tick), WS2812 (7.5 clks/tick) |
| Chaining (`rx_dest`) and rings | the UART to I2C bridge; every test streams through TX/RX rings |

## Limits worth knowing

- SPI controller samples MISO one SCK period late, so it works at clk/4 despite the 3-clk input path. SPI target supports masters up to clk/8 and needs a CS-high gap of about 60 clks between 8-bit MSB-first frames.
- UART RX tolerates about +-3 % mismatch at 3 Mbaud (sample point at 0.65 bit because of the input synchronizer).
- UART TX leaves `line_unf` set (sticky, harmless) whenever it idles between frames.
- `.include` is not part of pasm; no firmware needs it.
