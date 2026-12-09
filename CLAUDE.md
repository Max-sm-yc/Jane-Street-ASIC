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
- **Next steps:**
  1. Install WSL2 Ubuntu on the new machine (`wsl --install -d Ubuntu-24.04`, needs admin and a reboot) and clone the repo into `~/`.
  2. Invoke `superpowers:writing-plans` on the design doc. Save the plan to `docs/superpowers/plans/` and push it.
  3. Run the Dec 9–12 spike:
     - set up the environment
     - get a Hardcaml design with an SRAM macro through hardening in 8x4, passing precheck
     - measure area per engine and timing
     - decide the HDL and engine count
     - write ISA v1
