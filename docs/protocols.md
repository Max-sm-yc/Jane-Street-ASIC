# Protocol firmware

Each program runs on the cycle-accurate `Chip` model at 60 MHz with two engines. The tests load and start it over `SpiHost`, move data through DMEM rings, and exercise the external pins. Firmware lives in `sw/firmware/` and the tests are `sw/tests/test_fw_*.py`. Python peers, the reference decoders in `sw/polyglot/refdec.py`, sigrok VCD decoders and Scapy provide the checks listed below. The results cover the chip model.

Pin map used by the original firmware (logical pins): UART TX P14, UART RX P11, SPI controller SCK/MOSI/CS = P0/P1/P2 and MISO P8, SPI target MOSI/SCK/CS = P8/P9/P10 and MISO P13, I2C controller SCL/SDA = P0/P1, 1-Wire DQ = P0, WS2812 DIN = P14.

| Protocol | Firmware | Engines | Instr. (of 256) | Rates / modes verified | Oracle | Result |
|---|---|---|---|---|---|---|
| UART TX 8N1 | `uart_tx_line.pasm` | 1 | 16 | 9600 (slow test), 115200, 1M, 3M baud; 256 random bytes at 1M/3M and in the slow sweep, 48 at 115200 | in-repo decoder + sigrok `uart` | pass |
| UART TX 8E1, 7N2 | same file, `.define` variants | 1 | 16 | 115200, 1M; parity from the CRC unit | in-repo + sigrok `uart` (parity, stop bits) | pass |
| UART RX 8N1 | `uart_rx_line.pasm` | 1 | 29 | 9600 (slow), 115200, 1M, 3M, 256 bytes at 9600/115200/1M/3M; baud mismatch swept -5 % to +5 % in 0.5 % steps at 115200 and 1M (64 bytes each, all pass; edges -5.0/+5.5 % at 1M, -5.5/+5.5 % at 115200); gaps between frames; framing error; break | sigrok `uart` on the stimulus, exact word check | pass |
| UART RX 8E1, 7N2 | same file | 1 | 29 | 115200, 1M | word check (parity and stop bits in the word) | pass |
| SPI controller | `spi_ctrl.pasm` | 1 | 22 | modes 0-3, 8 and 32 bit, MSB and LSB first at clk/4 and clk/8; mode 0 and 3 at clk/16, 1 MHz, 100 kHz | Python SPI target + sigrok `spi` (5 configs) | pass |
| SPI target | `spi_target.pasm` | 1 | 13 | modes 0 and 3, 8 and 32 bit, MSB/LSB, master at clk/8, clk/12, 1 MHz; CS spacing and CS-abort behaviour pinned | Python SPI master + sigrok `spi` | pass |
| I2C controller | `i2c_ctrl.pasm` | 1 | 77 | 100 kHz and 400 kHz; write, read, repeated START, NACK address/data, clock stretching (100k, 400k, after the address byte only), stretch timeout; UM10204 timing measured from the pin trace | Python target + sigrok `i2c` (data, ACK/NACK) | pass |
| I2C target | `i2c_target.pasm` | 1 | 70 | 100 and 400 kHz; 7-bit address match, wrong-address NACK, write, read, repeated START and empty TX | Open-drain bus paired with the controller firmware | pass |
| 1-Wire controller | `onewire_ctrl.pasm` | 1 | 89 | standard speed: reset/presence, write/read byte and bit, READ ROM with the on-chip CRC unit (bank A = CRC8_MAXIM, CRC_STATUS via CRC_OK; good and corrupted ROMs), slot timing from the trace | Python slave + sigrok `onewire_link` | pass |
| WS2812 TX | `ws2812_tx.pasm` | 1 | 4 | 800 kHz, GRB 24 bit; T0H/T0L/T1H/T1L within datasheet +-150 ns; latch gap >= 280 us (WS2812B) | sigrok `rgb_led_ws281x` + timing check | pass |
| PS/2 receive | `ps2_rx.pasm` | 1 | 25 | 10–16.7 kHz keyboard-to-host framing, odd parity, bad stop bit and incomplete clock recovery | PS/2 pin stimulus | pass |
| USB low-speed EP0 | `usb_ls_ep0.pasm` | 1 | 243 | SETUP ACK, DATA0/DATA1 IN, NAK and STALL, status OUT, address filtering, bus reset and rejection of bad CRCs and short SETUP packets | USB host stimulus, exact waveform/response interval, sigrok `usb_signalling` and `usb_packet` | pass |
| 10BASE-T TX | `ethernet_tx.pasm` | 1 | 57 | 10 Mbit/s, minimum frame padding, all tail lengths, 1500-byte MTU, FCS and normal link pulses | Manchester waveform, `binascii.crc32`, Scapy UDP pcap | pass |
| Classical CAN TX | `can_tx.pasm` | 1 | 46 | 500 kbit/s, 11-bit identifier, zero to eight data bytes, arbitration loss and missing ACK | Transceiver peer, destuff and polynomial division | pass |
| JTAG controller | `jtag_ctrl.pasm` | 1 | 18 | 1–16 clocks per command, reset, 32-bit IDCODE scan and TDI at 3.75 MHz in the scan loop | TAP model | pass |
| SWD controller | `swd_ctrl.pasm` | 1 | 79 | line reset and mode select, DP read/write, AP WAIT, one-cycle turnaround, 32-bit data and parity | SWD target stimulus | pass |
| UART RX to I2C write bridge | `uart_i2c_bridge.pasm` + `i2c_ctrl.pasm` | 2 | 46 + 77 | 115200 baud in, 400 kHz out, two packets | sigrok `uart` and `i2c`, target log | pass |
| SPI controller + UART TX concurrently | `spi_ctrl.pasm` + `uart_tx_line.pasm` | 2 | 22 + 16 | SPI clk/4 mode 1 32 bit, UART 1 Mbaud | sigrok `spi` and `uart` | pass |

## Host word formats for the additional firmware

The helpers below live in `polyglot.firmware`. They return words for `SpiHost.tx_push` except for `usb_ep0_address_instruction`, which returns a word for `SpiHost.exec`.

| Firmware | Logical pins | Ring interface |
|---|---|---|
| I2C target | SDA P0, SCL P1 | TX provides reply bytes and RX collects write bytes. Set `ADDRESS` at assembly time. The target returns `0xff` if TX runs empty and leaves SCL to the controller. |
| PS/2 receive | CLK P0, DATA P1 | RX bits 0–7 are data, bit 8 is the received parity, bit 9 is the stop bit, bit 10 indicates a parity error. An interrupted frame is discarded. Both pins require pull-ups. |
| USB low-speed EP0 | D− P0, D+ P1 | Read two little-endian RX words per accepted SETUP. Queue each full reply from `usb_ep0_in_words(payload, data1=...)` or `USB_EP0_STALL` before its IN token. The SPI host handles descriptors, configuration, data toggles and retransmission. The bus host's ACK of an IN packet raises `ACK_IRQ` (default 1). After SET_ADDRESS's status ACK, execute `usb_ep0_address_instruction(address)` while the bus is idle. A bus reset restores address zero and raises `RESET_IRQ` (default 0). The SPI host should reset its transfer state and clear stale queued replies. Requires a D− pull-up. |
| 10BASE-T TX | Differential logic P13/P14 | `ethernet_tx_words(frame)` accepts an untagged MAC frame from destination through payload, supplies minimum padding, and leaves the preamble and FCS to firmware. Fill the TX ring before starting a frame. A full frame needs 380 ring words. An external line driver and magnetics are needed for cable signaling. |
| Classical CAN TX | TXD P0, RXD P8 | `can_tx_words(id, payload)` supplies the stuffed data frame with its CRC. Queue all words before transmission. Firmware reads the transceiver during arbitration and acknowledgment. RX returns 0 for success, 1 for arbitration loss, 2 for missing ACK, or 3 for a bit error. Retries and CAN fault confinement are outside this transmitter. |
| JTAG controller | TMS P0, TDI P1, TCK P2, TDO P8 | `jtag_scan_words(tms, tdi, count)` queues a 1–16 bit segment, LSB first. The RX word contains the matching TDO bits, right-aligned. Chain segments to scan longer registers. |
| SWD controller | SWDIO P0, SWCLK P1 | Use `swd_raw_words(bits, count)` to drive a reset or mode-select sequence and `swd_transfer_words(address, ap=..., write=...)` for transfers. RX returns ACK plus data and parity for an OK read. Validate the received parity with `data.bit_count() & 1`. It uses one turnaround clock and the default data-phase behavior on WAIT/FAULT. |

USB low-speed packet formatting follows USB 2.0 chapters 7–9. The Ethernet test checks differential timing against the nominal Clause 14 signaling intervals at the digital interface. [USB 2.0 specification](https://www.usb.org/document-library/usb-20-specification) · [UNH-IOL Clause 14 test suite](https://www.iol.unh.edu/sites/default/files/testsuites/ethernet/CL14_MAU/10BASE-Te_MAU_Test_Suite_v1.0.pdf)

## Hardware features exercised

| Feature | Where |
|---|---|
| Edge resync (CFG RESYNC) | `uart_rx_line`. `test_rx_resync_is_load_bearing`: 3 Mbaud, 24 bytes, +-2.5 % mismatch, 10 start phases each (0..18 clks, step 2). With resync on every run decodes; with resync off at least 4 of the 20 runs fail. Nothing else is claimed about resync |
| Line coder TX/RX | NRZ and hunting for UART, differential NRZI and stuffing for USB, Manchester for Ethernet TX |
| CRC unit | UART 8E1 parity (1-bit CRC bank), 1-Wire READ ROM (CRC8/MAXIM), USB token/data RX (CRC5/USB and CRC16/USB), USB data TX (CRC16/USB), Ethernet TX (CRC32) |
| WAIT with TMR timeout | `i2c_ctrl` (clock stretch timeout) |
| JTAB | `uart_rx_line` (16-entry start-bit table), `i2c_ctrl` and `onewire_ctrl` (command dispatch) |
| MATCH | I2C target address and USB endpoint/address filtering |
| Side-set | `spi_ctrl` (SCK), `ws2812_tx` (DIN) |
| Hardware wrap (v1.2) | all programs with a main loop: `uart_*`, `spi_*`, `i2c_ctrl`, `onewire_ctrl`, `ws2812_tx` |
| Open drain via PINDIRS | `i2c_ctrl`, `onewire_ctrl` |
| Fractional divider | 115200 baud, 400 kHz I2C (7.5 clks/tick), WS2812 (7.5 clks/tick) |
| Chaining (`rx_dest`) and rings | the UART to I2C bridge; every test streams through TX/RX rings |

## Limits worth knowing

- **SPI controller** samples MISO one SCK period late, so it works at clk/4 despite the 3-clk input path.
- **SPI target**: master SCK up to clk/8. This is an ISA limit: the bit loop is 5 instructions (wait, out, wait, in, jmp), the two input sync flops cost 2 clks and the output register 1 more, so MISO is valid 3 clks after the SCK edge; a half period under 4 clks samples the previous bit. The host aligns the words (MSB first: TX word `<< (32-FRAME)`; LSB first: RX word `>> (32-FRAME)`), so the engine has no alignment code (13 instructions). Spacing, pinned by `test_min_cs_spacing_boundary`: the next CS fall must be at least 4 clks after the last rising SCK edge of the previous frame (the CS rise itself is >= 1 clk high); CS low to the first SCK edge >= 5 clks in mode 0. A CS abort in mid frame is not detected (`jmp_pin` is not used, see the firmware header): it costs that frame and the next one, then the target is aligned again (`test_cs_abort_costs_two_frames_then_resyncs`).
- **I2C controller**: 100 kHz uses TLOW/THIGH = 11/9 ticks of 500 ns, 400 kHz uses 12/8 ticks of 125 ns. Measured from the pin trace at 60 MHz (minimum over a transaction with repeated START and a second transaction, spec minimum in brackets, NXP UM10204): 400 kHz tLOW 1500 ns [1300], tHIGH 1000 [600], tSU;STA 1250 [600], tHD;STA 1117 [600], tSU;STO 1000 [600], tBUF 4750 [1300], period 2500 ns; 100 kHz tLOW 5500 [4700], tHIGH 4500 [4000], tSU;STA 5500 [4700], tHD;STA 5000 [4000], tSU;STO 4500 [4000], tBUF 18500 [4700]. SDA never changes while SCL is high except for START and STOP, and neither line is ever driven push-pull high (bus model flags it).
- **UART RX**: tolerance measured with a sweep, see the table row; the specified tolerance is +-4 % (1 % margin to the measured band). A framing error shows as a clear stop bit in the word and the next frame is decoded normally. A break is read as consecutive all-zero words with a clear stop bit; after a break the line needs >= 9 idle bits before the next frame.
- **UART TX** leaves `line_unf` set (sticky, harmless) whenever it idles between frames.
- **1-Wire**: write-0 low 61 us then about 10 us recovery (slot about 73 us); read slots low 6 us, sample about 12 us after the falling edge (limit 15 us), checked with devices that release the line at 4 us and hold it to 14 us.
- **WS2812**: latch needs the line low for at least 280 us (WS2812B datasheet); the original WS2812 needed 50 us.
- `.include` is not part of pasm; no firmware needs it.
