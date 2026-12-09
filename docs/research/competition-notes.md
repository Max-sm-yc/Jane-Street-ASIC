# Competition and Tiny Tapeout research notes (gathered 2026-12-09)

Source: https://blog.janestreet.com/protocol-emulator-asic-competition/ (Sep 10 2026, with later updates), plus the Tiny Tapeout pages linked below. This is paraphrased; check the post again for rule changes.

## Task
- Build an open-source, general-purpose **protocol-emulator ASIC**: a small programmable engine (pin read and write, cycle counting, precise timing) that implements protocols in firmware.
- It must be reprogrammable enough to support **new protocols after fabrication**. Fixed UART, SPI and I2C blocks miss the point.
- Suggested inspiration: RP2040 PIO and TI PRU ("consider what you'd do differently").
- Protocols:
  - Start with UART, SPI and I2C.
  - Stretch: low-speed USB and 10 Mbit Ethernet.
  - Also suggested: JTAG, SWD, PS/2, CAN.
- There's no fixed speed target. Good targets are common UART bauds, SPI modes 0–3, and I2C at 100 and 400 kHz. Concurrent protocols and controller/target roles count as a plus. For USB and Ethernet, the more on-chip work (line coding, CRC, clock recovery), the better.
- The architecture doesn't have to be a CPU. An eFPGA or engine pipelines are fine if the chip stays reprogrammable after fabrication. The software side is required: an assembler or toolchain plus example programs.

## Judging
- There's **no fixed weighting**. Flexibility is primary: can the chip be reprogrammed for protocols it wasn't designed for?
- Also judged:
  - protocols demonstrated
  - unique things the architecture enables
  - how the design was built and **verified** (formal, constrained-random and AI-assisted verification are all welcome)
- **The write-up is weighed heavily**: its readability and how clearly it explains new techniques.
- Fewer protocols with a strong architecture and verification "can definitely be competitive."
- About 4 designs will be taped out. Winners are announced in early Feb 2027, with tapeout around the March 2027 CMOS5L shuttle. Winners get the chip on a demo board.

## Submission (deadline Jan 18 2027, 11:59pm AoE)
- Submit a link to a public repo containing:
  - RTL, tests, and a passing GDS and precheck from the Tiny Tapeout flow
  - architecture and instruction-set docs
  - an assembler or toolchain with example programs
  - a verification write-up
  - a description of the AI tools used
- A video or demo is optional but will be reviewed.
- Gate-level simulation is "strongly recommended." The submission form is to be published closer to the deadline.
- Solo or teams are allowed, one entry per team. Questions go to asic-competition@janestreet.com.

## Technical constraints
- IHP SG13 **CMOS5L**, Tiny Tapeout. Template: https://github.com/TinyTapeout/ttihp-verilog-template (main targets CMOS5L). Set `tiles: "8x4"` in `info.yaml`.
- **Area:** up to 8x4 tiles, about 1.0 mm² (a tile is about 202 x 155 µm), with roughly 1K cells per tile nominal. Winners occupy a full 8x4 slot, so designs that use the area well are favored.
- **Pins:** 8 in (`ui_in`), 8 out (`uo_out`), 8 bidirectional (`uio_*` with `uio_oe`), plus `clk`, `rst_n` and `ena`. No analog pads. Internal analog (for example a PLL) is allowed if it passes precheck.
- **Voltage and speed:** the core runs at 1.2 V, and demo-board I/O is 3.3 V. Pad round trip is about 10 ns, and maximum output is about 66 MHz (estimated).
- **Clock:** the demo board runs at 60 MHz (derived from the RP2350's 120 MHz PLL, 50% duty), measured at +92 ppm. For tight ppm such as 10BASE-T, an external oscillator can drive the clock pin.
- **Reset and state:** flops don't reset to 0, so use `rst_n`. State is lost on deselect, so the program must be reloaded.
- **Custom SDC** is allowed via `PNR_SDC_FILE` and `SIGNOFF_SDC_FILE` in `src/config.json`. It fully replaces the defaults.
- **Long runs:** if hardening exceeds GitHub Actions' 6-hour limit, harden locally (https://tinytapeout.com/guides/local-hardening/) and use the custom-GDS action. It must still pass precheck.
- **External parts** go on a Pmod and must be documented. Board: https://tinytapeout.com/specs/pcb-etr/. Pinouts: https://tinytapeout.com/specs/pinouts/

## SRAM (IHP CMOS5L)
- Macros are named `RM_IHPSG13_1P_<words>x<bits>_c2_bm_bist`. Single-port sizes run from 64x16 to 8192x32. Dual-port (2P) goes up to 1024x32 (per a third-party blog, unverified).
- **Sizes:**
  - 256x16 is 236.8 x 118.78 µm.
  - 512x32 is 416.64 x 191.34 µm, about 0.08 mm².
- **Behavior:** read data is registered, so there's 1 cycle of latency. Tie `A_DLY` to 1 and the BIST inputs to 0. `A_MEN` must be high to do anything.
- **Example repo:** https://github.com/TinyTapeout/ttihp-cmos5l-sram-example
  - `src/config.json` uses the `"flow": "Classic"` meta setting and `"substituting_steps": {"+OpenROAD.GeneratePDN": "Project.ExtendPowerStripes"}`.
  - It also needs the `MACROS` block with paths under `pdk_dir::libs.ref/sg13cmos5l_sram/...`, `PDN_MACRO_CONNECTIONS` (VDD!/VSS!/VDDARRAY!), and a custom `pdn_cfg.tcl`.
  - Orientation must be N or FS. Stacked macros need the same x position.
  - Check the IR-drop report.
- **Simulation:** the behavioral model needs `-DFUNCTIONAL`, and gate-level simulation needs the model too.
- **Walkthrough:** https://kdp1965.github.io/ihp-um-janestreet-prism/ihp_sram_macro.html
- **Gotchas:**
  - The instance path in `MACROS` must match the flattened netlist.
  - Magic DRC markers inside the macro are acceptable (precheck uses KLayout).

## Local hardening (from the TT guide)
```
git clone https://github.com/TinyTapeout/tt-support-tools tt     # inside the project
python3 -m venv ~/ttsetup/venv && source ~/ttsetup/venv/bin/activate
pip install -r tt/requirements.txt
export PDK_ROOT=~/ttsetup/pdk PDK=ihp-sg13cmos5l LIBRELANE_TAG=3.1.0.dev8   # match tt-gds-action at the shuttle tag
pip install librelane==$LIBRELANE_TAG
./tt/tt_tool.py --pdk $PDK --create-user-config
./tt/tt_tool.py --pdk $PDK --harden
./tt/tt_tool.py --pdk $PDK --print-warnings
```
- Requires Docker.
- Gate-level simulation: copy `runs/wokwi/final/nl/<top>.nl.v` to `test/gate_level_netlist.v`, then run `make -B GATES=yes`. IHP uses the `nl` netlist, not `pnl`.

## Demo-board pin conventions (TT pinouts page)
- UART to USB: `ui_in[3]` RX and `uo_out[4]` TX.
- SPI RAM: `uio[0..3]` = CS, MOSI, MISO, SCK.
- Common Pmod protocols use the `uio` pins.
- The pinouts page still refers to an RP2040. Check which microcontroller the IHP shuttle board uses, and how it connects to all pins, during the spike.
