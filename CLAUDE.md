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
- **HDL:** Hardcaml (Jane Street's tool) for the RTL; Python for the assembler, golden model, cocotb tests and host driver. **Gate on Dec 12:** if a Hardcaml design with an SRAM macro can't harden and pass precheck by then, switch to SystemVerilog.
- **Simulation-first.** The hardware purchase gate is Dec 19. If `v0-safe` passes precheck and UART and SPI pass co-sim, send the PM a parts list (Tang Nano 20K FPGA, logic analyzer, USB breakout, RJ45 magjack).
- **Cut order if behind:**
  1. Ethernet RX and dual-edge sampling
  2. extra engines
  3. full-speed USB, falling back to low speed
  4. CAN, JTAG and SWD breadth

  Never cut the golden model with co-sim, the formal core, the gate-level suite, the post-freeze protocols, the write-up, or a clean GDS.
- **RTL freeze is Jan 12.** Protocols added after the freeze prove flexibility.

## Environment notes
- Builds must run in **WSL2 Ubuntu 24.04**, inside the WSL filesystem (`~/...`), never in OneDrive or `/mnt/c`.
- Tools to install: Docker, opam with OCaml 5 and hardcaml, oss-cad-suite, cocotb, sigrok-cli, scapy, tt-support-tools and LibreLane (pinned tag) with the `ihp-sg13cmos5l` PDK.
- Line endings are LF, enforced by `.gitattributes`.

## Current state
- **2026-12-09:** design approved. Implementation plan: `docs/superpowers/plans/2026-12-09-polyglot-roadmap.md`.
- **Done (2026-12-09, all pushed):**
  - **A1:** the TT 8x4 flow with an IHP SRAM macro is green in CI (gds, precheck, gl_test, viewer). GitHub Pages is enabled.
  - **P1–P6:** the Python golden model in `sw/polyglot`: ISA v1.1, CRC, divider, line coder, and the engine with its LINE port. `cd sw && python -m pytest -q` passes the full suite. `docs/isa.md` is the binding executable spec, including its "Model decisions" and "Changelog" sections.
  - **A3-CI:** a Hardcaml fetch-loop stub (`hw/`) with `RM_IHPSG13_1P_256x32_c2_bm_bist` as `core.imem0`. It is generated in CI (`.github/workflows/hw.yaml`) and hardened at 8x4 with a 14 ns clock: precheck and GL green.
    - Fetch-path slack is 5.716 ns at 14 ns (slow corner). The macro's clk-to-Q is 5.52 ns.
    - Stdcell area is 34.5k um2 (1758 cells). The 256x32 macro is 49.5k um2. The core is 1.208 mm2.
    - Numbers are in `docs/research/spike-results.md`, section "A3 (CI)".
- **Open risks:**
  - **IR drop:** `RUN_IRDROP_REPORT` is 0. With it on, the run fails with PSM-0043 (shorted VPWR at `core.imem0`) and PSM-0069. A4 found the unmodified upstream SRAM example fails the same way on LibreLane 3.1.0rc1 and passes on 3.1.0.dev4 (worst IR drop 1.2e-4 V on our 8x4 design). So it is a flow-version issue, not our placement; keep it at 0. See `docs/research/spike-results.md` "A4" and `docs/research/ir-drop-question.md`.
  - Hardcaml reset is generated as async. Decide sync vs. async in Phase 2.
- **Rulings made during execution** (also recorded in `docs/isa.md`):
  - SET imm is 16 bits (dst 2 bits); SETR (op 16) writes TMR, MATCHV, MATCHM and DIV (ISA v1.1).
  - MATCH tests the newest 16 ISR bits.
  - There are two host-loaded CRC banks (crc_a and crc_b), selected by CFG CRC_CTL.
  - Coder mode 4 was removed; stuffing is set orthogonally via stuff_len.
  - The line force (CFG LINE_FORCE) is queued behind buffered data.
  - Each CRC bank has its own register.
  - Cond 18 is LTX_EMPTY, 19 is LRX_AVAIL and 20 is NOT_LTX_EMPTY.
  - The Chip applies a 2-flop input sync.
  - Pin priority is line, then side, then OUT/SET.
- **Tooling:**
  - `gh` is authenticated on this PC at `"/c/Program Files/GitHub CLI/gh.exe"`; it is not on PATH in old shells.
  - The PM is installing WSL2 Ubuntu 24.04, with passwordless sudo inside WSL. Claude drives WSL from Windows with `wsl -d Ubuntu-24.04 -- bash -lc ...`. The repo goes in `~/polyglot` inside WSL.
- **Next steps:**
  1. Set up the WSL toolchain (plan Task A2): Docker, opam with OCaml 5 and hardcaml, oss-cad-suite, cocotb, sigrok-cli, tt-support-tools, LibreLane (CI uses v3.1.0rc1) and the IHP PDK. Clone into `~/polyglot`. Configure git in WSL to use the Windows credential manager.
  2. **A4:** measure engine skeleton area with yosys against the IHP liberty.
  3. **A5:** the Dec 12 gate decision: HDL, N_ENGINES, IMEM/DMEM sizes, and the IR-drop fix or a documented rationale.
  4. **P7–P9:** chip model, `pasm` assembler, UART/SPI firmware. Then write the Phase 2 plan.
