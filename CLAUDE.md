# CLAUDE.md: Polyglot handoff context

This file is the handoff between sessions and computers. Read it first, and keep the **Current state** section updated and pushed at the end of every work session.

## What this is
Polyglot is our entry to the Jane Street protocol-emulator ASIC competition: IHP 130nm CMOS5L via Tiny Tapeout, 8x4 tiles. **The deadline is Jan 18 2027, 11:59pm AoE**, and we aim to submit by Jan 17.
- Approved design: `docs/superpowers/specs/2026-12-09-polyglot-design.md`
- Competition rules and research: `docs/research/competition-notes.md`

## Working agreement
- **The user is the PM. Claude is the principal engineer.** The user knows Python and has no HDL, FPGA or ASIC flow experience. Claude makes the technical calls and states them plainly. Ask the user only about scope, money, priorities, accounts and admin-only actions.
- The user wants a **moonshot**: aim to be one of the roughly 4 designs taped out.
- The user works from more than one computer. **Commit and push everything**: plans, decisions and status. Nothing important should live only in local files.
- **No Claude attribution in commits, pushes or PRs.** That means no Co-Authored-By trailers and no "Generated with Claude Code" lines.
- The repo is **public**, at https://github.com/xiuruichen/Jane-Street-ASIC. Never commit secrets.

## Decisions already made (don't reopen)
- **Architecture:** "PIO++" bit-engines. Each has a line coder, a CRC unit that takes any polynomial, an edge-resync fractional divider, wait-with-timeout and an ALU with jump tables. They share SRAM and are loaded over an SPI host interface.
- **HDL: SystemVerilog** (PM reopened this on Dec 10; supersedes the earlier Hardcaml choice). Hardcaml was spiked: the stub hardened and passed precheck and gl_test, and it stays in git history. SV was chosen for execution reliability on a 5-week schedule, native module hierarchy for per-module area and congestion attribution (routing is the binding constraint), and because the floorplan work is already Verilog. The Jane Street post states no HDL preference. Python stays for the assembler, golden model, host driver and test harness.
- **Verification architecture:** Verilator persistent process + Hypothesis lockstep against the Python `Chip` with shrinking; cocotb for gate level and sigrok/scapy oracles; immediate assertions shared by simulation and SymbiYosys; Verilator coverage.
- **Engines:** N=2 is the baseline. N=3 is a stretch, taken only if a lean engine fits the area budget and an N=3 harden closes detailed routing (DRT 0). N_ENGINES stays a parameter. Demos and firmware must work on 2 engines.
- **Clock:** signoff target 60 MHz (16.67 ns). Fallback if the slow corner fails: pipeline `A_DOUT` plus minimum divider 2, decided on data.
- **Simulation-first; no hardware by default.** The PM leans no on buying hardware. Only if it turns out clearly beneficial, and Claude must flag that explicitly. There is no hardware purchase gate and FPGA bring-up is not scheduled.
- **Cut order if behind:**
  1. Ethernet RX and dual-edge sampling
  2. (extra engines: already taken, the baseline is N=2)
  3. full-speed USB, falling back to low speed
  4. CAN, JTAG and SWD breadth

  Never cut the golden model with co-sim, the formal core, the gate-level suite, the post-freeze protocols, the write-up, or a clean GDS.
- **RTL freeze is Jan 12.** Protocols added after the freeze prove flexibility.

## Environment notes
- Builds must run in **WSL2 Ubuntu 24.04**, inside the WSL filesystem (`~/...`), never in OneDrive or `/mnt/c`.
- Tools: Docker, oss-cad-suite (yosys, Verilator, SymbiYosys, iverilog), Python with Hypothesis and cocotb, sigrok-cli, scapy, tt-support-tools and LibreLane (CI uses 3.1.0rc1) with the `ihp-sg13cmos5l` PDK. opam/OCaml/hardcaml stay installed from the spike but are no longer needed.
- Line endings are LF, enforced by `.gitattributes`.

## Current state
Updated 2026-12-10. Plan: `docs/superpowers/plans/2026-12-09-polyglot-roadmap.md`; Phase 2 plan is being finalized (SystemVerilog vertical slice).
- **Done (all pushed unless noted):**
  - **A1-A5 and the Dec 12 gate (A5, be21240):** the TT 8x4 flow with IHP SRAM macros is green in CI. The A5 gate chose Hardcaml on spike evidence; the PM then reopened the HDL on Dec 10 and the project switched to SystemVerilog (see Decisions). Engine skeleton from A4: 121k um2 (7978 cells) per engine at synthesis; macros 256x32 = 49.5k um2, 512x32 = 79.7k um2; at most 3 macro columns.
  - **FP / FP2 (floorplan and routability spikes):** with 3 skeleton engines, post-route stdcell area was 616k um2 (63% of free area), matching the density prediction, but global routing failed: Metal3 at 95-100% of derated capacity (133-144% in FP), detailed routing ended pass 0 at 83k-139k violations, best run stalled near 38k. 4 macros with tiny stub logic close fully (DRT 0, LVS clean, CI precheck and gl_test green at 20 ns). 14 ns failed the slow corner (-1.60 ns on one path; the resizer only sees typical). Extrapolated, not measured: routable logic is roughly 450-510k um2 post-PNR. Floorplan rules are in `docs/research/spike-results.md` "FP2". FP3 (further hardens) was running in a worktree when this was written; its result is not recorded here.
  - **Golden model and tools (`sw/`):** ISA v1.1, CRC, divider, line coder, engine with LINE port (P1-P6); P7a chip core (clk/N parameters, host ops); P7b DMEM rings, TDM mod N+1 and chaining; P8 `pasm` assembler (`sw/polyglot/asm`); PT 29 Hypothesis property tests, all pass, no bugs found (5186efc). Total 481 tests (`cd sw && python -m pytest -q`). `docs/isa.md` is the binding executable spec.
  - **Protocol firmware:** model coverage includes I2C controller/target, PS/2 receive, low-speed USB endpoint zero with SPI-host control policy, 10BASE-T transmit with on-chip FCS, Classical CAN transmit, JTAG and SWD. The [protocol matrix](docs/protocols.md) records the host interfaces and verification scope.
- **Open risks:**
  - **Routing:** Metal3 is the only horizontal signal layer and routability, not placement density, is the binding constraint. N=3 is unproven. Untested levers: `RT_MIN_LAYER` Metal1, `GRT_ADJUSTMENT`, lower-demand RTL (shared shifter).
  - **Slow-corner fetch loop:** the resizer only sees the typical corner. Need a slow-corner repair option or at least 4 ns typical slack on the fetch loop; fallback named above.
  - **IR drop:** `RUN_IRDROP_REPORT` is 0. With it on, the run fails with PSM-0043 and PSM-0069. The unmodified upstream SRAM example fails the same way on LibreLane 3.1.0rc1 and passes on 3.1.0.dev4, so it looks like a flow-version issue. See `docs/research/spike-results.md` "A4" and `docs/research/ir-drop-question.md` (posting the question is a PM action, not done).
  - **Disk:** C: had about 4.8 GB free at last report (WSL vhdx lives there); hardens need about 20 GB.
- **Rulings made during execution** (also recorded in `docs/isa.md`):
  - SET imm is 16 bits (dst 2 bits); SETR (op 16) writes TMR, MATCHV, MATCHM and DIV (ISA v1.1).
  - MATCH tests the newest 16 ISR bits. Two host-loaded CRC banks (crc_a, crc_b), selected by CFG CRC_CTL, each with its own register.
  - Coder mode 4 was removed; stuffing is set orthogonally via stuff_len. The line force (CFG LINE_FORCE) is queued behind buffered data.
  - Cond 18 is LTX_EMPTY, 19 is LRX_AVAIL and 20 is NOT_LTX_EMPTY. The Chip applies a 2-flop input sync. Pin priority is line, then side, then OUT/SET.
  - Hardware `.wrap` (wrap_bottom/wrap_top) is planned for ISA v1.2 with the P7c batch. The assembler rejects WAIT PIN/GPIO index >= 16.
  - Non-interference claim: engine k's timing and pins are independent of other engines and the host, except via declared shared resources (pins it reads including output-pin loopback P13-15, IRQ flags, DMEM rings/chaining).
  - Regmap readback: per-engine local mux, then N:1 at the top.
- **Tooling:**
  - WSL (`~/polyglot`) is the primary clone. `gh` is at `"/c/Program Files/GitHub CLI/gh.exe"` on the Windows side.
  - Running `wsl.exe bash -lc "..."` from Git Bash mangles `$`. Write a script file and run it: `MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu-24.04 -- bash -l /mnt/c/.../script.sh`.
  - Parallel agents are allowed when useful, but never two hardens at once.
- **Next steps:**
  1. **P7c** (in progress): SPI host command format and regmap, host driver, ISA v1.2 (incl. `.wrap`); owns `docs/host.md` and `docs/isa.md`.
  2. **P9:** UART and SPI firmware.
  3. **Phase 2:** SystemVerilog RTL per the Phase 2 plan (vertical slice, lockstep co-sim, `v0-safe` GDS, area budgets in CI), then formal F1 (incl. non-interference miter), `pasm --timing`, and the post-freeze outsider challenge.
