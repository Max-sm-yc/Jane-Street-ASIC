# Polyglot: a protocol-emulator ASIC

**A small array of cycle-exact bit engines that speaks any serial protocol as firmware, with the line coding, CRC and clock recovery in hardware instead of in the program.**

Entry to the [Jane Street protocol-emulator ASIC competition](https://blog.janestreet.com/protocol-emulator-asic-competition/). Target: IHP SG13 CMOS5L via Tiny Tapeout, 8x4 tiles, 60 MHz. Deadline: Jan 18 2027, 11:59pm AoE.

What is different from a PIO-style engine (all of it is implemented in the golden model today; RTL is next, see [Status](#status-at-a-glance)):

- **The protocol machinery is a peripheral of the engine, not code.** A programmable line coder (NRZ, NRZI, Manchester, configurable bit stuffing), an any-polynomial CRC unit with two host-loaded banks, and a fractional divider that hard-resyncs on input edges (a tiny clock-recovery loop). `CFG` switches coder or CRC bank in the middle of a packet.
- **Packet-level decisions in one instruction.** `WAIT ... timeout` branches to a handler when a counter expires. `MATCH` tests the newest 16 received bits under a mask. `JTAB` jumps through a table indexed by a bit field of the shift register.
- **Engines are composable and deterministic.** Per-engine DMEM rings and engine-to-engine FIFO chaining (a UART-to-whatever bridge needs no host), zero-cost hardware wrap, and a fixed TDM memory schedule (`slot = cycle mod (N+1)`), so one engine's timing cannot depend on another's memory traffic.

No block is named after a protocol. UART, SPI and WS2812 firmware run today on the model; the rest of the protocol list is [planned](#protocols).

## Status at a glance

| Deliverable | State | Evidence |
|---|---|---|
| ISA spec | ✅ | [`docs/isa.md`](docs/isa.md), v1.2, executable and binding; changelog in the file. Operand layouts, engine/chip model and DMEM rules are normative. |
| Golden model (engine, chip, SPI target, DMEM) | ✅ | `sw/polyglot/`; cycle-accurate, snapshot of every state element per clk. 623 tests collected at `main`, CI `test` workflow green (`cd sw && python -m pytest -q`). |
| Assembler (`pasm`) | ✅ | [`docs/pasm.md`](docs/pasm.md); words come from the same `isa.encode` the model decodes, round-trip tested. Macros, `.wrap`, `.config`, `baud=`. `--timing` analysis planned. |
| Protocol firmware | 🚧 | Model-tested UART, SPI, I2C, 1-Wire, WS2812, PS/2 receive, low-speed USB endpoint zero, 10BASE-T transmit, Classical CAN transmit, JTAG and SWD. See the [protocol matrix](docs/protocols.md) for roles, limits and host word formats. |
| RTL (SystemVerilog) | 🚧 | Starting (plan: [`docs/superpowers/plans/2026-12-10-phase2-rtl.md`](docs/superpowers/plans/2026-12-10-phase2-rtl.md)). No engine RTL exists yet; the only RTL is spike stubs (a Hardcaml fetch loop, Verilog area skeletons). |
| Lockstep co-sim vs. model | ⏳ | Planned (task R2): Verilator process driven by Hypothesis, compared to `snapshot()` every clk. Zero co-sim runs so far. |
| Formal (SymbiYosys) | ⏳ | Planned (task F1, start by Dec 28). Nothing proven yet. |
| Gate-level sim | 🚧 | CI `gl_test` is green on the spike stub only. Engine GL suite is planned. |
| GDS and precheck | 🚧 | `main`: a 1-macro stub passes the TT flow, precheck and GL in CI ([run 48433606987](https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/48433606987)). The 4-macro floorplan (3 IMEM + 1 DMEM) passed precheck with *tiny stub logic at 20 ns* only; real-engine logic has not routed yet (see [engineering log](#engineering-log-and-negative-results)). The real-engine harden is in progress. |
| Write-up | 🚧 | Running notebook [`docs/writeup/notebook.md`](docs/writeup/notebook.md); the final write-up is built from it. |

Last CI on `main`: the `test`, `docs`, `hw` and `gds` workflows are green on the latest pushes ([Actions](https://github.com/xiuruichen/Jane-Street-ASIC/actions)). There is no hardware purchase; the plan is simulation-first with a documented bring-up plan.

## Quick start

Python 3.12+. Run from the repo root. This was run end to end in WSL Ubuntu 24.04.

```sh
python3 -m venv .venv && . .venv/bin/activate
pip install -e "sw[dev]"                      # golden model, pasm, tests (pytest, hypothesis)

# 1. assemble a firmware file (UART TX, 115200 baud) and look at it
python -m polyglot.asm sw/firmware/uart_tx_line.pasm -D BAUD=115200 -o uart_tx.json
python -m polyglot.asm --disasm uart_tx.json | head

# 2. run it on the cycle-exact chip model, loaded over the SPI host pins, and decode the TX pin
python - <<'PY'
import sys; sys.path.insert(0, "sw/tests")
from fw_helpers import Bench, build            # chip + SPI host driver + pin recorder
from polyglot.refdec import uart_decode
from polyglot.trace import write_vcd
prog = build("uart_tx_line.pasm", BAUD=115200)
b = Bench(n=2); b.add_net("tx", lambda b: b.pin(14))
b.load(0, prog, tx_ring=(0, 32)); b.host.start(1)   # IMEM + config over SPI, then run
b.host.tx_push(0, list(b"Hello, Polyglot!"))
bit = 60e6 / 115200
b.run(16 * 10 * bit + 2000)
print(bytes(v for v, ok in uart_decode(b.rec.changes["tx"], bit, b.host.cycle)))
write_vcd("tx.vcd", b.rec, ["tx"])              # 1 clk drawn as 1 ns
PY

# 3. decode the same waveform with an independent tool (sigrok; 115200 baud * 1e9/60e6 = 1920000)
sigrok-cli -i tx.vcd -I vcd -P uart:rx=tx:baudrate=1920000 -A uart=rx-data
```

Expected: step 2 prints `b'Hello, Polyglot!'`; step 3 prints one `uart-1: 48 / 65 / 6C ...` line per byte. Run the suite with `cd sw && python -m pytest -q` (add `-m "not slow"` to skip the long rate sweeps).

## Architecture

```mermaid
flowchart LR
  subgraph PINS[Tiny Tapeout pins]
    UI["ui_in[4:0] = P8-P12 in"]
    UIO["uio[7:0] = P0-P7 bidir"]
    UO["uo_out[5:3] = P13-P15 out"]
    SPIP["SPI: ui_in[7:5], uo_out[7]"]
    IRQP["uo_out[6] = IRQ_OUT"]
  end
  HOST["Host MCU (SPI mode 0)"] --> SPIP
  SPIP --> SPI["SPI target + regmap"]
  SPI -->|"IMEM write, cfg, ctrl, FIFO ops"| E0
  SPI --> E1
  SPI -->|"host slot"| DM
  subgraph CORE[Polyglot core, N engines, baseline N=2]
    subgraph E0[Engine 0]
      IM0[("IMEM 256x32 SRAM")] --> FE0["fetch / ALU / X Y ISR OSR TMR"]
      FE0 --- LC0["line coder TX/RX + CRC A/B + resync divider"]
    end
    subgraph E1[Engine 1]
      IM1[("IMEM 256x32 SRAM")] --> FE1["fetch / ALU / X Y ISR OSR TMR"]
      FE1 --- LC1["line coder TX/RX + CRC A/B + resync divider"]
    end
    DM[("Shared DMEM 512x32, TDM: slot = cycle mod N+1")]
    E0 <-->|"slot 0: TX/RX rings"| DM
    E1 <-->|"slot 1: TX/RX rings"| DM
    E0 -. "rx_dest chaining" .-> E1
    IRQF["8 shared IRQ flags"] --- E0
    IRQF --- E1
  end
  UI --> SYNC["2-flop input sync"]
  UIO --> SYNC
  SYNC --> E0
  SYNC --> E1
  E0 --> MERGE["pin merge: lowest engine with OE wins"]
  E1 --> MERGE
  MERGE --> UIO
  MERGE --> UO
  IRQF --> IRQP
```

- **Engine.** 32-bit instructions: 5-bit op, 5-bit `delay`, 4-bit side-set, 18-bit operand. 17 opcodes (JMP, JTAB, WAIT, IN, OUT, MOV, PUSH/PULL, SET/SETR, ALU, CFG, CRC, IRQ). Every instruction is 1 tick plus `delay`; stalls do not consume `delay`, so timing is statically readable. State: X, Y, ISR, OSR, a 16-bit down-counter, two small FIFOs, 16 logical pins. Details: [`docs/isa.md`](docs/isa.md).
- **Line port.** `OUT LINE` / `IN LINE` move bits through the TX/RX coder; the CRC taps the same stream. This is what removes per-bit instruction counting for NRZI/Manchester/stuffing protocols.
- **Memory.** Each engine owns a 256x32 IMEM macro. One 512x32 DMEM macro is shared by a fixed TDM schedule; the host gets slot N. Per engine and direction, a host-configurable ring gives 20 Mwords/s per engine at N=2, 60 MHz.
- **Host.** An SPI target (mode 0, SCK at most clk/4) with a register map loads IMEM, configures engines, starts them with a simultaneous mask, single-steps, pushes TX data and pops RX data. Spec: [`docs/host.md`](docs/host.md).
- **Pins.** Fixed map, no crossbar in v1: P0-P7 bidirectional on `uio`, P8-P12 inputs on `ui_in[0..4]`, P13-P15 outputs on `uo_out[3..5]`. UART RX = P11, TX = P14, matching the TT convention.
- **Engine count.** `N_ENGINES` is a parameter. N=2 is the baseline, N=3 is a stretch gated on routing (next sections).

## Why not just PIO? PIO and PRU comparison

| | RP2040 PIO | TI PRU | Polyglot |
|---|---|---|---|
| Timing model | 1 cycle/instruction plus delay | Single-cycle core (clock and memory-access stalls: to verify) | 1 tick plus `delay`; stalls do not consume `delay` |
| Line coding (NRZI, Manchester, stuffing) | In program code | In program code (to verify) | Hardware, runtime-switchable with `CFG` |
| CRC | Program code | Core: program code (peripheral CRC in some PRU-ICSS parts: to verify) | Hardware, any width and polynomial, 2 host-loaded banks, residue check (`CRC_OK`) |
| Clock recovery | Free-running 16.8 divider | None in the core (to verify) | Divider hard-resyncs on input edges (`resync`) |
| Wait with timeout | No: needs a counter loop | Software loop (to verify) | `WAIT ... timeout`, branches to `alt` at TMR = 0 |
| Packet decisions | Branch on pins, X/Y or OSR state | General-purpose code | `MATCH` (masked compare of newest 16 bits), `JTAB` (table jump on a bit field) |
| Program memory | 32 shared slots per 4-SM block | KB-scale per core (to verify) | 256 words per engine, private SRAM macro |
| Number of engines | 8 on RP2040 (2 blocks x 4) | 2 cores per PRU subsystem (to verify per device) | 2 baseline, 3 stretch |
| Host interface | On-chip bus, FIFOs, DMA | Shared memory with the host CPU (to verify) | SPI target; DMEM rings; engine-to-engine chaining |
| Loops | `.wrap` | Normal branches | `.wrap` equivalent (ISA v1.2) |
| General-purpose compute | Minimal | Full 32-bit core | Minimal: add/sub/and/or/xor, X/Y, no multiplier |

What this buys: a PIO program for USB-style framing spends instructions on stuffing, NRZI and CRC; here the same program is a few `OUT LINE` loops. What it costs: Polyglot has less general compute than a PRU and fewer engines than the RP2040. Chip numbers are model-level until silicon-realistic RTL exists. A fuller comparison with a worked example is in the [notebook](docs/writeup/notebook.md) (sections 2 and 3).

## Protocols

Only firmware that exists and passes is listed. "Oracle" is what the output was checked against besides the model itself. All runs are on the chip model, through the SPI host path, at 60 MHz.

| Firmware | Verified | Oracle | Test |
|---|---|---|---|
| [`uart_tx_line.pasm`](sw/firmware/uart_tx_line.pasm) | 8N1 at 115200, 1M, 3M baud, plus 9600; 8E1, 7N2; 256-byte runs | sigrok `uart`, in-repo reference decoder | [`test_fw_uart.py`](sw/tests/test_fw_uart.py) |
| [`uart_rx_line.pasm`](sw/firmware/uart_rx_line.pasm) | Same rates and formats; +/-2% baud mismatch; resync shown load-bearing; framing errors | Reference waveform generator (itself checked by sigrok) | [`test_fw_uart.py`](sw/tests/test_fw_uart.py) |
| [`uart_tx.pasm`](sw/firmware/uart_tx.pasm), [`uart_rx.pasm`](sw/firmware/uart_rx.pasm) | Plain-ISA 1 Mbaud versions, no coder | In-repo decoder | model tests |
| [`spi_ctrl.pasm`](sw/firmware/spi_ctrl.pasm) | Master, modes 0-3, 8 and 32 bit, MSB/LSB first, SCK from clk/4 (15 MHz) down to 100 kHz | Python SPI target model, sigrok `spi` | [`test_fw_spi.py`](sw/tests/test_fw_spi.py) |
| [`ws2812_tx.pasm`](sw/firmware/ws2812_tx.pasm) | 800 kHz, datasheet timing tolerances, frame latch | sigrok `rgb_led_ws281x` | [`test_fw_ws2812.py`](sw/tests/test_fw_ws2812.py) |
| [`i2c_ctrl.pasm`](sw/firmware/i2c_ctrl.pasm), [`i2c_target.pasm`](sw/firmware/i2c_target.pasm) | Controller and 7-bit target at 100 and 400 kHz, read/write and repeated START | Python target and sigrok for the controller, two-engine open-drain bus for the target | [`test_fw_i2c_target.py`](sw/tests/test_fw_i2c_target.py) |
| [`onewire_ctrl.pasm`](sw/firmware/onewire_ctrl.pasm) | Reset/presence, read/write, READ ROM CRC | Python slave and sigrok | [`test_fw_onewire.py`](sw/tests/test_fw_onewire.py) |
| [`usb_ls_ep0.pasm`](sw/firmware/usb_ls_ep0.pasm) | 1.5 Mbit/s endpoint-zero SETUP, IN and status OUT, host-assisted control transfers | Reference USB host stimulus, exact waveform comparison and sigrok USB decoders | [`test_fw_usb_ls.py`](sw/tests/test_fw_usb_ls.py) |
| [`ethernet_tx.pasm`](sw/firmware/ethernet_tx.pasm) | 10 Mbit/s Manchester TX, on-chip FCS, normal link pulses | Differential pin decoder, CRC32 and UDP pcap checked with Scapy | [`test_fw_ethernet.py`](sw/tests/test_fw_ethernet.py) |
| [`can_tx.pasm`](sw/firmware/can_tx.pasm) | 500 kbit/s base-format TX, arbitration loss and ACK readback | Transceiver model, independent destuff and CRC check | [`test_fw_can.py`](sw/tests/test_fw_can.py) |
| [`ps2_rx.pasm`](sw/firmware/ps2_rx.pasm), [`jtag_ctrl.pasm`](sw/firmware/jtag_ctrl.pasm), [`swd_ctrl.pasm`](sw/firmware/swd_ctrl.pasm) | PS/2 receive, JTAG TAP scan, SWD read/write/turnaround | Pin-level peripheral models | [Protocol matrix](docs/protocols.md) |

Full-speed USB, 10BASE-T receive and the post-freeze protocol challenge remain planned. Gate-level runs of the firmware depend on the remaining engine RTL.

## Verification strategy

The same AI team wrote the model and will write the RTL, so correctness cannot rest on the model alone. The layers, with what is real today:

| Layer | State | Numbers |
|---|---|---|
| Executable spec: the Python model is the ISA's normative text; `docs/isa.md` says where they differ | ✅ | 623 tests in `sw/tests/` at `main`, firmware tests included once pushed |
| Hypothesis property tests on model, assembler, CRC, divider, coder | ✅ | 29 properties, all pass, no model bugs found (commit `5186efc`) |
| Non-interference property: engine k's timing and pins do not depend on other engines or the host, *except* through declared shared resources (pins it reads, including the output-pin loopback on P13-P15; IRQ flags; DMEM rings and chaining). The slot schedule itself is independent. | ✅ on the model | Evidence about the model, not the RTL |
| Independent oracles: sigrok decoders (uart, spi, rgb_led_ws281x), `crcmod` for CRC, in-repo reference decoders | ✅ | See [Protocols](#protocols) |
| Assembler round trip: assemble, disassemble, re-assemble to identical words | ✅ | `test_asm_roundtrip.py`, `test_prop_isa_asm.py` |
| Cycle-by-cycle lockstep RTL vs. model: Verilator process driven by Hypothesis, shrinks to a minimal pasm program plus VCD excerpt on mismatch | ⏳ planned | Mismatch log table is in the notebook, empty |
| Formal with SymbiYosys: 1+delay retire timing, FIFO/ring count invariants, CS_n abort has no side effect, flops defined after reset, and the non-interference miter (same scope as above; for ring programs, slot-schedule independence instead) | ⏳ planned | Nothing proven yet |
| Gate-level simulation of every harden; protocols decoded by sigrok on the GL netlist | 🚧 | Stub only so far |
| Random-init (`--x-initial unique`) runs, Verilator coverage | ⏳ planned | |

## Engineering log and negative results

Full detail in [`docs/writeup/notebook.md`](docs/writeup/notebook.md) and [`docs/research/spike-results.md`](docs/research/spike-results.md). Short version:

- **Routing, not area, set the engine count.** With four macros and three skeleton engines, stdcell density was 63% of free area (the estimate said 57-62%), but detailed routing never closed. The TT flow routes on Metal2-Metal4 only, so Metal3 is the only horizontal signal layer; it ran at 95-100% of derated capacity in three floorplans and ended pass 0 with 83,000-139,000 violations. Tiny logic with the same four macros closes with 0 violations, so macros and power grid are not the cause. Decision: **N=2 baseline, N=3 a stretch.** Removing a global OR-fold from the test harness cut Metal3 demand 30%, a reminder that harness structure matters.
- **IR drop report is off, on purpose.** With `RUN_IRDROP_REPORT` on, the PDN check fails (PSM-0043 shorted VPWR at the SRAM macro, then PSM-0069). The unmodified upstream TT SRAM example fails identically on LibreLane 3.1.0rc1 and passes on 3.1.0.dev4, where our design shows a worst VPWR drop of 1.2e-4 V. So we treat it as a flow-version issue, keep the report off, and use LVS plus precheck as the gate. This is weak evidence, not signoff. Question for TT: [`docs/research/ir-drop-question.md`](docs/research/ir-drop-question.md) (not yet posted).
- **Hardcaml spike, then SystemVerilog.** The first plan used Hardcaml. The spike passed the gate (stub hardened, precheck and GL green; fetch-path slack 5.716 ns at 14 ns, slow corner). The PM then moved the RTL to SystemVerilog for schedule reliability, per-module area and congestion attribution after flattening, and because the floorplan work was already Verilog. The Hardcaml stub stays in history.
- **Timing is not proven.** At 14 ns the 4-macro stub failed the slow corner by 1.60 ns on one fetch path while the typical corner passed. The 60 MHz target is unproven on real logic. Named fallback: a pipeline register on the SRAM output plus a minimum divider of 2.
- **Review findings that changed the design** ([`docs/process/judge-log.md`](docs/process/judge-log.md)): MATCH looked at the oldest bits (broken for LSB-first streams); 15-bit `SET` could not load a 1200-baud divider; a USB-named SE0 bit was replaced by a generic queued line force; the shared CRC register lost bits on bank switch.

## How this was built: AI-assisted process

Everything in this repo, code and documents, was written with AI assistance. The human (PM) sets goals and takes gate decisions.

- **Roles.** Claude Opus plans, advises and acts as an independent judge. Claude Sonnet implements and reviews. One agent works a task at a time by default; parallel agents only for independent spikes, never two hardens at once.
- **Per-task loop.** Implement, one short Sonnet review, fix findings, commit, push. Small green fixes are not re-reviewed. Reviews so far (P2, P4+P5, P6a/b, ISA v1.1, P7a/b/c, P8) produced fix rounds; example: P7b found 3 important issues. A total finding count has not been tallied.
- **Judge reviews.** At each milestone an Opus reviewer scores the repo as a competition judge against the published criteria. Three done; the log lists the scores and what we changed because of them. Review 3 scored verification 3/10 and write-up 4/10, and named a missing lockstep harness and formal as the top gaps; those are now the Phase 2 plan.
- **Risk register.** [`docs/process/risk-register.md`](docs/process/risk-register.md): 14 risks with trigger dates and named fallbacks. Biggest: engine logic not routing (R1), 60 MHz slow-corner timing (R2), model and RTL both wrong because the same AI wrote them (R4).
- **Independence measures** for R4: sigrok and crcmod as oracles, property tests, formal, and an outsider-chosen post-freeze protocol.
- **Numbers.** 3 judge reviews, 623 tests collected, 29 property tests, about 60 commits on `main`.

## Repo map

```
docs/isa.md              binding ISA, engine, chip and DMEM spec
docs/host.md             pin map, SPI host, register map, host timing
docs/pasm.md             assembler reference
docs/env.md              pinned toolchain versions
docs/writeup/            running write-up notebook
docs/research/           competition notes, spike results, IR-drop question
docs/process/            judge log and rubric, risk register
docs/superpowers/        design spec and implementation plans
sw/polyglot/             golden model, chip model, pasm, host driver, decoders
sw/firmware/             protocol firmware (.pasm)
sw/tests/                unit, property and firmware tests
hw/                      Hardcaml spike stub and engine-area skeleton (spike code)
src/, tt/, info.yaml     Tiny Tapeout project (stub RTL today), tt-support-tools
test/                    cocotb RTL and gate-level testbench
scripts/                 env and area-budget helpers
.github/workflows/       test, docs, hw, gds (precheck + GL), fpga (disabled)
```

## Reproducing the GDS

CI does it on every push: the `gds` workflow runs the Tiny Tapeout flow (`tt-gds-action`, LibreLane 3.1.0rc1, PDK `ihp-sg13cmos5l`), then precheck and gate-level test. Locally (WSL2 Ubuntu 24.04, inside the Linux filesystem, Docker running):

```sh
. scripts/env.sh                                  # PDK_ROOT, PDK, tool PATH
. ~/ttsetup/venv/bin/activate
./tt/tt_tool.py --pdk $PDK --create-user-config
./tt/tt_tool.py --pdk $PDK --harden               # about 14 min on 12 cores, stub design
```

Pinned versions (full table in [`docs/env.md`](docs/env.md)): LibreLane 3.1.0rc1 (Docker image `ghcr.io/librelane/librelane:3.1.0rc1`), tt-support-tools `213aaa9`, PDK `e73adb40`, yosys 0.71, Verilator 5.055, iverilog 13.0, sigrok-cli 0.7.2, Python 3.12. `scripts/check_env.sh` prints and checks them. Note: the committed `src/` is the spike stub, so a local harden today reproduces the stub, not the final chip.

## Roadmap and key dates

| Date | Milestone |
|---|---|
| Dec 19 | `v0-safe`: one real engine plus SPI host in SystemVerilog, lockstep co-sim green, UART/SPI decoded on the GL netlist, precheck-clean GDS |
| Dec 20 - Jan 9 | Line coder, CRC, divider and DMEM in RTL; formal; more protocols (cut order if behind: Ethernet RX, extra engines, full-speed USB, CAN/JTAG/SWD breadth) |
| Jan 12 | RTL freeze, then post-freeze protocols (including an outsider's pick) |
| Jan 13 - 17 | Write-up, video, final GDS, dry-run submission; submit by Jan 17 |
| Jan 18 | Deadline, 11:59pm AoE |
| early Feb / Mar 2027 | Winners announced / CMOS5L shuttle (per the competition post) |

## License

Apache-2.0, see [`LICENSE`](LICENSE).
