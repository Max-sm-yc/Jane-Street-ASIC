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
- **2026-12-09:** design approved and pushed. Work continues on the second computer.
- **2026-12-09 (second computer):** implementation plan written and pushed: `docs/superpowers/plans/2026-12-09-polyglot-roadmap.md`. It details Phase 0 (spike, Dec 12 gate) and Phase 1 (Python ISA, model and assembler). Phases 2–6 each get their own plan file when they start.
- This machine has no WSL yet and no `gh`. It does have git and Python 3.12. The clone is in OneDrive, which is fine for docs and pure-Python work only.
- **Next steps (see the plan):**
  1. Task 0 Step 4 (PM, admin): install WSL2 Ubuntu 24.04, install Claude Code inside it, and clone into `~/polyglot`.
  2. Track A, Task A1: port the TT template and the SRAM example, then get the gds and precheck jobs green in GitHub Actions. This needs no WSL.
  3. Track P, Tasks P1–P9: the Python package `sw/polyglot`. This needs no WSL.
  4. Tasks A2–A5 (WSL): toolchain, Hardcaml fetch-loop stub hardened, area per engine, then the Dec 12 gate decision.
