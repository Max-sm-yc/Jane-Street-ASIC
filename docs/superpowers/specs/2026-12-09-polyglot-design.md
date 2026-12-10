# POLYGLOT: design for a Jane Street protocol-emulator ASIC competition entry

> Working name "Polyglot", meaning one chip that can speak any protocol. Principal engineer: Claude. PM: the user (solo entry).
> Once this design is approved, it goes into the repo as `docs/superpowers/specs/2026-12-09-polyglot-design.md`, and then `superpowers:writing-plans` produces the implementation plan.

## Revisions (2026-12-10)

The body below is the original 2026-12-09 design and is kept as written. Statements that no longer hold are marked inline with "(superseded, see Revisions)". Measured numbers behind these revisions are in `docs/research/spike-results.md` (sections A4, A5, FP, FP2).

1. **HDL changed from Hardcaml to SystemVerilog.** The PM reopened the HDL decision on Dec 10. The Hardcaml spike worked: the fetch-loop stub hardened and passed precheck and gl_test (and the A5 gate recorded a pass). SystemVerilog was chosen because:
   - it is more reliable to execute on a 5-week schedule with a heavily AI-assisted team;
   - its native module hierarchy gives per-module area and congestion attribution, which matters because routing is the binding constraint (FP2);
   - the floorplan spike work was already Verilog.

   The Jane Street post states no HDL preference. The Hardcaml stub stays in git history as a spike. Python remains for the assembler, golden model, host driver and test harness. RTL is restricted to a yosys-safe SystemVerilog subset, with CI lint, synth smoke and per-module area budgets.
2. **Engine count: N=2 baseline (was N=4 target).** FP and FP2 showed routing, not placement density, is the binding constraint: Metal3 is the only horizontal signal layer, and three skeleton engines used 95-100% of its derated capacity without closing detailed routing. N=3 is a stretch, gated on a lean engine plus a routed harden that reaches DRT 0. N_ENGINES stays a parameter. Demos and firmware must work on 2 engines. The extrapolated routable logic budget (not measured) is roughly 450-510k um2 post-PNR.
3. **Clock:** signoff target 60 MHz (16.67 ns). Slow-corner closure of the fetch loop is unproven; the named fallback is a pipeline register on the SRAM data output plus a minimum divider of 2.
4. **No hardware purchase gate.** The PM leans no; hardware only if clearly beneficial, and Claude must flag it explicitly. FPGA bring-up is not scheduled.
5. **Verification architecture (replaces the Hardcaml-based items in the Verification plan below):**
   - Lockstep co-simulation: a persistent Verilator process driven by Python Hypothesis against the Python `Chip` model every clk, with shrinking to a minimal failing program.
   - cocotb for gate-level simulation and the sigrok/scapy protocol oracles.
   - SymbiYosys formal using immediate assertions shared with simulation, including a non-interference property. Its scope is stated precisely: an engine's timing and pins are independent of other engines and the host except through declared shared resources (pins it reads, including the output-pin loopback; IRQ flags; DMEM rings and chaining).
   - Verilator coverage for the functional coverage numbers.
   - Hypothesis property tests on the Python model are already in place (29 properties, no bugs found).
6. **ISA v1.2 adds hardware wrap** (`wrap_bottom`/`wrap_top`, PIO parity, zero-cycle loops), planned with the host-interface work.

## Context

Jane Street will fabricate about 4 of the "most novel" open-source protocol-emulator ASICs. These are reprogrammable chips that implement protocols (UART, SPI, I2C, and as stretch goals USB and 10BASE-T) in firmware. The process is IHP 130nm CMOS5L via Tiny Tapeout, in at most 8x4 tiles (about 1.0 mm²). **Deadline: Jan 18 2027, 11:59pm AoE.** Today is Dec 9 2026, leaving about 5.5 weeks.

There's no fixed weighting in the judging. In order of emphasis:
1. **Flexibility after fabrication**
2. Novelty, and what the architecture makes possible
3. **Verification approach**
4. **Write-up quality**
5. Protocols demonstrated

The user wants a moonshot: aim for full-speed USB and 10BASE-T, and still be strong if those fall short.

## Goals
1. Run USB (low speed and **full speed**) and **10BASE-T Ethernet TX and RX** as *firmware* on a general engine, with no hard-wired protocol blocks.
2. Show flexibility in a way that can be proven: protocols written **after the RTL freeze tag**, with git history as evidence.
3. Make verification a written-up showcase: lockstep co-simulation against an independent Python golden model, formal properties, gate-level runs and independent protocol decoders. The strategy is described below (updated in Revisions, 2026-12-10).
4. Write a clear write-up that someone can learn from.
5. Fill the 8x4 area productively. A pile of buffers doesn't count.

## Non-goals
- Analog blocks, PLLs, or a custom clock above the 60 MHz board clock.
- A full USB stack or TCP/IP on-chip. The packet layer runs on the host or in firmware; the chip owns the timing, line coding, CRC and handshakes.
- Hardware demos by default. The plan is **simulation-first**. FPGA work is an optional add-on, triggered by the purchase gate below (superseded, see Revisions: no purchase gate).

## Anti-goals (failure even if it "works")
- Missing the deadline without a submittable, precheck-clean GDS. **We always keep a last-known-good GDS tag.**
- A "PIO clone" with nothing new.
- Protocol support that depends on fixed-function blocks named after protocols.
- An unreadable write-up.

## Constraints (from the competition and Tiny Tapeout research)
- IHP SG13 CMOS5L, Tiny Tapeout flow (LibreLane; local hardening uses `LIBRELANE_TAG=3.1.0.dev8`, to be checked against the `tt-gds-action` at the shuttle tag), `info.yaml` `tiles: "8x4"`. The die is about 1616 x 620 µm.
- Pins: `ui_in[7:0]` in, `uo_out[7:0]` out, `uio[7:0]` bidirectional with `uio_oe`, plus `clk`, `rst_n` and `ena`. The pads top out at about 66 MHz, with about 10 ns round trip. I/O is 3.3 V on the demo board.
- The clock is 60 MHz on the board, measured at +92 ppm. Flops do not reset to 0, so the design must use `rst_n`. All state is lost on deselect, so the host must reload.
- SRAM: `RM_IHPSG13_1P_<words>x<bits>_c2_bm_bist`, from 64x16 to 8192x32. Read data is registered (1 cycle). The 512x32 macro is 417x191 µm (about 0.08 mm²), and 256x16 is 237x119 µm. The flow needs `MACROS` plus the `Project.ExtendPowerStripes` substituted step from `ttihp-cmos5l-sram-example`, orientation N or FS, and `-DFUNCTIONAL` for simulation.
- Submission: public repo with RTL, tests, a passing GDS and precheck, architecture and instruction-set docs, assembler or toolchain with examples, a verification write-up, and a note on AI tool use. A video is optional. Gate-level simulation is strongly recommended.

## Approaches considered
| | Approach | Trade-off | Verdict |
|---|---|---|---|
| A | **PIO++**: several deterministic bit-engines, each with programmable line coding, CRC, edge-resynced clock dividers and a small ALU, sharing SRAM | Hits 5 clocks per bit for full-speed USB and 3 per half-bit for Ethernet, is easy to explain, and the novelty is clear | **Chosen** |
| B | Small RISC-V cores with timing-exact I/O (PRU-style) | General-purpose, but about 5–10 instructions per bit, so it can't reach full-speed USB or Ethernet at 60 MHz. Large area for the register file | Rejected |
| C | Embedded FPGA fabric | Maximally flexible, but 1 mm² gives only about 100 LUTs and the bitstream toolchain is a huge job | Rejected |
| D | RISC-V control core plus PIO engines | Most capable, but splits the area and doubles the verification | Rejected (A's ALU and jump tables cover the packet-level decisions) |

**HDL choice (superseded, see Revisions; the RTL is now SystemVerilog) (Claude's call, delegated by the PM):** RTL in **Hardcaml**. Jane Street built it, and its strong typing and parameterization suit a multi-engine design. It generates Verilog, which goes into the Tiny Tapeout flow. Python is used for the assembler, the golden model, cocotb tests and the host driver. **Decision gate, Dec 12:** if a small Hardcaml design with an SRAM macro doesn't harden and pass precheck by then, we switch the RTL to SystemVerilog and leave everything else unchanged.

## Architecture (proposal; numbers to be finalized after the area spike)

```
            +---------------- POLYGLOT (8x4 tiles) ------------------+
 host SPI ->| Host IF (SPI target, ≤15 MHz) -> regs / IMEM / DMEM / IRQ|-> MISO, IRQ
            |        |                                               |
            |  +-----v-----+  +-----------+  ... N engines (4 target)|
            |  | ENGINE 0  |  | ENGINE 1  |   each: IMEM SRAM,        |
            |  | PC/X/Y/ALU|  |           |   ISR/OSR, timers,        |
            |  | line coder|  |           |   CRC, edge-sync divider  |
            |  +--+-----+--+  +--+-----+--+                           |
            |     |     | FIFOs backed by shared DMEM SRAM (ring bufs)|
            |  +--v-----v--------------------------------------------+|
            |  | Pin crossbar: 16 logical pins <-> ui/uo/uio + OE     ||
            +--+------------------------------------------------------++
```

**Engine** (N = 4 target (superseded, see Revisions: N=2 baseline); Hardcaml parameter (superseded: SystemVerilog parameter), tuned to fill the area):
- Executes 1 instruction per enabled tick, cycle-deterministic. Every instruction carries a **delay** field and **side-set** (as in PIO).
- **Fractional clock divider (16.8) that resyncs on edges.** It can re-phase on a chosen pin edge, which is a small digital PLL. This one feature covers UART start-bit sync, USB per-transition resync and CAN hard and soft sync. PIO has no equivalent.
- **Programmable line coder** between the shift registers and the pins. Each stage is configured independently:
  - TX: bit-stuff (configurable run length and polarity) → NRZI or Manchester → single-ended or **differential pair**
  - RX: the mirror image, plus SE0 and stuff-error detection
  - This handles USB, CAN, 10BASE-T, DALI and others without protocol-specific blocks.
- **Programmable CRC unit:** any polynomial up to 32 bits, with init, reflect and xorout. It taps the unstuffed bit stream. Opcodes: reset, emit into OSR, and a "crc ok" condition. Covers CRC5/16 (USB), CRC32 (Ethernet), CRC15 (CAN) and CRC8 (1-Wire and others).
- **Wait with timeout:** WAIT on a pin, IRQ, FIFO or tick with a 16-bit timeout that branches to an alternate target. Useful for I2C clock stretching, USB turnaround, bus idle and protocol watchdogs. PIO has no timeouts.
- **Small ALU and jump tables:** add, sub, and, or, xor with a 16-bit immediate; a masked-compare branch on ISR (detects sync words such as USB SYNC or the Ethernet SFD); and `JMP TABLE ISR[k:j]` for PID or opcode dispatch. These let the engine make packet-level decisions (for example, automatic USB ACK) without the host.
- Registers: X, Y (32-bit), ISR and OSR with auto push/pull thresholds, and a 16-bit timer. There are 8 shared IRQ flags for synchronizing engines.
- Instruction memory: a private SRAM per engine, about 128–256 x 32. The next PC is computed combinationally from the SRAM output, so execution stays exactly 1 instruction per cycle with no stalls. The host writes it while the engine is halted.

**Shared data SRAM (DMEM),** about 512x32 (2 KB) or more:
- Holds per-engine TX and RX **ring buffers** whose sizes the host configures (large enough for a 1518-byte Ethernet frame). Small flop prefetch FIFOs keep the engines deterministic.
- Arbitration is round-robin, and the bandwidth (32 bits at 60 MHz) exceeds the worst-case demand.
- **Engine-to-engine routing:** one engine's RX ring can feed another engine's TX ring. That allows bridges such as UART↔I2C with no host involvement.

**Host interface:** an SPI target (mode 0), sampled synchronously, with SCK up to clk/4. Commands: read and write registers, IMEM and DMEM; stream FIFOs; status; and an IRQ output pin. The demo board's microcontroller drives it.
- Proposed pins: `ui_in[7:5]` = SCK, CS_n, MOSI; `uo_out[7:6]` = MISO, IRQ.
- That leaves 8 bidirectional pins (`uio`), 5 inputs and 6 outputs as logical pins P0–P15 for protocols. This is to be checked against the demo-board pinout in the spike.

**Stretch hardware (decided after the area spike):** dual-edge input sampling, which gives an effective 120 MHz input resolution for Ethernet RX; and a 5th or 6th engine if area allows (superseded, see Revisions).

## Software (Python package `polyglot`)
- **`pasm` assembler:** PIO-like syntax with macros, `.side_set`, `.define`, and a config block that sets the line coder, CRC, divider and pins. It outputs binary and JSON.
- **Golden model:** an instruction-level, cycle-accurate Python simulator of the whole chip. It is the executable spec, the firmware development tool and the cocotb scoreboard.
- **Host driver:** load, run and stream over SPI. A MicroPython variant runs on the demo board's microcontroller.
- **Firmware library**, one `.pasm` file plus a test each:
  - Core: UART TX/RX (any baud via the fractional divider); SPI controller and target, modes 0–3; I2C controller and target, 100 and 400 kHz with clock stretching.
  - Breadth: 1-Wire, WS2812, PS/2, JTAG, SWD, CAN (with arbitration and readback), DMX512, IR NEC.
  - Stretch: USB low and full speed device handshake layer (enumeration demo), 10BASE-T TX (UDP frames plus link pulses) and RX.
  - Bonus: a firmware **logic analyzer and sniffer** that captures into DMEM.
- **Post-freeze proof:** after the RTL freeze tag (Jan 12), add at least 2 protocols such as DShot and a Nintendo-style single-wire bus.

## Verification plan (a judged showcase)
1. **Unit level (Hardcaml Cyclesim and expect tests) (superseded, see Revisions: SystemVerilog with Verilator and Hypothesis):** CRC against `crcmod` vectors, line coders, divider and resync, FIFOs, SPI host interface.
2. **Constrained-random co-simulation (updated in Revisions: Verilator process + Hypothesis):** random valid programs and pin stimulus, with the RTL (Verilator via cocotb) checked against the Python golden model every cycle (pins, PC, registers). Functional coverage of instruction × condition × config.
3. **Formal (SymbiYosys on the generated Verilog):** FIFO and ring safety, arbiter fairness and no starvation, deterministic instruction timing (1 + delay ticks), host-write isolation.
4. **Independent protocol oracles:** firmware runs on the RTL, the VCD goes through **sigrok protocol decoders** (uart, spi, i2c, onewire, can, jtag, swd, usb_signalling and usb_packet), and Ethernet output is decoded into a **.pcap checked with scapy and Wireshark**. cocotbext partner models (uart, spi, i2c) act as bus peers.
5. **Gate-level simulation** of the protocol suite on the post-place-and-route netlist (`nl` netlist with `-DFUNCTIONAL` SRAM).
6. **AI-assisted verification, disclosed:** separate review agents audit spec against RTL, and every finding is logged.

## Repo layout (WSL filesystem, `~/polyglot`, pushed to a new GitHub repo)
```
info.yaml, src/ (tt_um_polyglot.v wrapper, generated polyglot.v, sram blackbox, config.json, pdn_cfg.tcl)
hw/   (Hardcaml dune project: src/, test/, bin/gen.ml -> src/polyglot.v)   (superseded, see Revisions: RTL is SystemVerilog; hw/ holds the Hardcaml spike)
sw/   (python: polyglot/asm, model, host; firmware/*.pasm)
test/ (cocotb: unit, cosim, protocol, gl)   formal/ (*.sby)   docs/ (write-up, ISA, cookbook)
```
The repo lives in the WSL filesystem, not OneDrive, because sync and NTFS would slow builds and could corrupt them. CI regenerates the Verilog and checks that it matches what's committed.

## Environment (one-time, needs the user for admin steps)
WSL2 Ubuntu 24.04 → Docker → opam, OCaml 5 and hardcaml (superseded, see Revisions; no longer needed) → oss-cad-suite (yosys, sby, verilator, iverilog) → cocotb, sigrok-cli and scapy → tt-support-tools and LibreLane at the pinned tag with the `ihp-sg13cmos5l` PDK.

## Milestones (each ends with a tagged, precheck-clean GDS as soon as one exists)
| Dates | Milestone |
|---|---|
| Dec 9–12 | Environment set up. **Spike:** Hardcaml with an SRAM in 8x4 goes through harden and precheck. Measure cell area per engine and timing. **Gate on HDL and engine count.** ISA v1 spec. (Outcome: see Revisions.) |
| Dec 13–19 | Golden model, assembler, engine core RTL. UART and SPI pass in co-sim. First full harden → `v0-safe` tag. **Hardware purchase gate on Dec 19.** (superseded, see Revisions: no purchase gate) |
| Dec 20–26 | Line coder, CRC, edge-resync divider, ALU and timeouts, DMEM rings, host interface, pin crossbar. I2C, 1-Wire, WS2812, PS/2. Random co-sim online. |
| Dec 27–Jan 2 | USB low and full speed, CAN, JTAG and SWD. Formal properties. Coverage closure. |
| Jan 3–9 | 10BASE-T TX and RX, sniffer, area and timing closure, gate-level suite. |
| **Jan 12** | **RTL freeze tag**, then post-freeze protocols. |
| Jan 12–17 | Write-up, docs, simulated demo video (PulseView and Wireshark), final GDS, buffer. |
| Jan 18 | Submit (target Jan 17). |

## Decisions settled during review
- **Host (from the competition FAQ):** program loading is our own design. The demo board's microcontroller is the natural host, and any documented host is allowed. Jane Street provides no harness and fixes no pinout. Our SPI-target host interface stands, and the pinout is documented in `info.yaml` and the docs.
- **Off-chip parts (from the FAQ):** external parts go on a Pmod and are documented. USB needs 22 Ω series resistors and a 1.5 kΩ pull-up (on D+ for full speed, D− for low speed). 10BASE-T TX goes through resistors to an RJ45 magjack, and RX goes through a comparator or differential receiver on the Pmod. The claims will distinguish "verified in RTL and gate-level simulation with independent decoders" from "shown on FPGA".
- **Hardware purchase gate (superseded, see Revisions: the PM leans no hardware; the gate is off) (PM decision):** the PM buys the FPGA, logic analyzer and connectors only if early work is promising. **Gate on Dec 19:** `v0-safe` passes precheck, and UART and SPI pass co-sim. If yes, Claude sends the parts list and FPGA bring-up joins Jan 3–9. If no, the project stays simulation-only and nothing else in the plan changes.
- **SRAM risk:** the competition explicitly allows multiple SRAM macros limited only by area, and the Dec 9–12 spike proves it on our flow. Fallback: latch-based register files for IMEM, which costs roughly half the engine count.
- **Cut order if behind (delegated to Claude, optimizing for the judging: flexibility, then verification, then write-up, then protocols):**
  1. Ethernet RX and dual-edge sampling
  2. a 5th or 6th engine (superseded, see Revisions: the baseline is already N=2)
  3. full-speed USB, falling back to low speed
  4. CAN, JTAG and SWD breadth

  **Never cut:** the golden model with random co-sim, the formal core properties, the gate-level suite, the post-freeze protocols, the write-up, or a clean GDS.
- **Repo (PM decision, updated):** **public** from the start, at https://github.com/xiuruichen/Jane-Street-ASIC. Building in public is explicitly allowed. Push continuously to get free Tiny Tapeout CI hardening.

## Left to the builder (Claude)
Exact instruction encoding, register map, SPI command format, engine count and memory sizes (after the spike), clock constraint margin (target about 14 ns, i.e. above 60 MHz; revised: signoff target 16.67 ns, see Revisions), and how the Hardcaml code is split into modules (superseded: SystemVerilog modules).

## Immediately after approval (on THIS computer; the PM continues from another machine)
1. Install the GitHub CLI (`winget install GitHub.cli`). The user runs `! gh auth login` once, in the browser.
2. `git init` in the current folder and add:
   - `docs/superpowers/specs/2026-12-09-polyglot-design.md` (this design)
   - `README.md` (one-paragraph project summary and status, plus "how to resume on a new machine")
   - `.gitignore`
   Commit, then `gh repo create polyglot --private --source . --push`.
3. Report the repo URL. On the other computer: clone it, install WSL2 Ubuntu (`wsl --install -d Ubuntu-24.04`, needs admin and a reboot), and continue there with `superpowers:writing-plans`, starting with the Dec 9–12 spike.

## Verification of this plan's execution (end to end)
- `make -C test` passes unit, co-sim, protocol and formal tests. sigrok and scapy oracles agree on every protocol.
- `./tt/tt_tool.py --pdk ihp-sg13cmos5l --harden` then `--print-warnings`, then the precheck is clean. The gate-level suite passes on `runs/wokwi/final/nl/*.nl.v`.
- GitHub Actions gds, test and docs pass on the public repo.
