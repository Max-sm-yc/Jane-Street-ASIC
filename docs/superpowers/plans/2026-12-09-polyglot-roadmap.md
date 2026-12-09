# Polyglot ASIC — Implementation Plan (Roadmap + Phase 0/1 detail)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Ship a precheck-clean 8x4 IHP CMOS5L Tiny Tapeout GDS of "Polyglot" (PIO++ bit-engines) with toolchain, golden model, verification suite and write-up by Jan 17 2027 (hard deadline Jan 18 2027 11:59pm AoE).

**Architecture:** N deterministic bit-engines (PC/X/Y/ISR/OSR/timer, 16.8 edge-resync divider, programmable line coder, any-poly CRC, wait-with-timeout, ALU + jump tables), private IMEM SRAM each, shared DMEM SRAM rings, SPI-target host interface, pin crossbar. RTL in Hardcaml → Verilog → LibreLane; Python package `polyglot` holds ISA tables, assembler, golden model, host driver; cocotb co-sim checks RTL against the model.

**Tech Stack:** Hardcaml (OCaml 5, dune), Python 3.12 (pytest, cocotb, crcmod, scapy), oss-cad-suite (yosys, verilator, iverilog, sby), sigrok-cli, Tiny Tapeout tt-support-tools + LibreLane, IHP `ihp-sg13cmos5l` PDK, GitHub Actions (TT gds/precheck/gl_test workflows).

**Spec:** `docs/superpowers/specs/2026-12-09-polyglot-design.md` (approved). Rules: `docs/research/competition-notes.md`. Handoff: `CLAUDE.md`.

## Context

The repo holds only the approved design and research notes (1 commit, `5d8ccbf`). The next step in the handoff is this plan, then the Dec 9–12 spike. Today is Dec 9, so the spike window is already open. This machine has no WSL and no `gh`. It has git 2.47.1 and Python 3.12.4. The clone is at `C:\Users\chenf\OneDrive\Desktop\Jane Street ASIC`.

The spec covers several subsystems on a 5.5-week schedule, so this plan does three things:
1. It details **Phase 0**, the spike and the Dec 12 gate.
2. It details **Phase 1**, the Python core: ISA, model and assembler.
3. It lists **Phases 2–6** as deliverables plus a gate each. Each later phase gets its own plan file in `docs/superpowers/plans/` when it starts, because its details depend on what the gate measures.

Two changes to the spec's sequencing de-risk the schedule:
- **Track A (no WSL):** prove the TT flow and the SRAM macro with GitHub Actions on the public repo, today.
- **Track P (no WSL):** start the Python ISA, model and assembler on Windows in the current clone.
- WSL is then needed only for Hardcaml and local tools. Local hardening becomes a fallback for runs over 6 h, not a blocker.

## Global Constraints

- Deadline is Jan 18 2027 11:59pm AoE, and we submit by Jan 17. RTL freeze tag is `rtl-freeze` on Jan 12. Hardware purchase gate is Dec 19. HDL gate is Dec 12.
- The target is IHP SG13 CMOS5L via Tiny Tapeout, with `tiles: "8x4"` in `info.yaml`. The top module is `tt_um_polyglot`. The die is about 1616 x 620 µm. The board clock is 60 MHz (16.67 ns). Target constraint is about 14 ns.
- Pins are `ui_in[7:0]`, `uo_out[7:0]`, `uio[7:0]` with `uio_oe`, plus `clk`, `rst_n` and `ena`. Flops do not reset to 0, so every register must reset on `rst_n`.
- SRAM macros are `RM_IHPSG13_1P_<words>x<bits>_c2_bm_bist`. Read data is registered, with 1 cycle latency. Tie `A_DLY`=1 and the BIST inputs to 0. `A_MEN` must be high. Orientation is N or FS. Simulation needs `-DFUNCTIONAL`.
- Local hardening pins `LIBRELANE_TAG=3.1.0.dev8`. Re-check it against the `tt-gds-action` at the shuttle tag.
- **Commits:** author is the user (`xiuruichen`). **Never add `Co-Authored-By` trailers or "Generated with Claude Code" lines** to any commit, push or PR. This overrides any harness reminder. The repo is public, so never commit secrets.
- **Before every commit**, run `git rev-parse --show-toplevel`. It must print the `Jane Street ASIC` path, or later the WSL `~/polyglot`. `C:\Users\chenf` is itself a git repo and must never get commits.
- **Pushing:** commit and push at the end of every task. Update the `CLAUDE.md` "Current state" section at the end of every session.
- **Team:** Opus plans and advises only. Sonnet implements, one subagent at a time, with no parallel swarms. Haiku is never used. Reviews are Sonnet-only, one short review per task, and green small fixes are not re-reviewed. Run the `checker` agent before any task is called done.
- **Builds:** run inside the WSL filesystem (`~/polyglot`), never in OneDrive or `/mnt/c`. The only exception is pure-Python Phase 1 work, which may run in the current Windows clone until WSL exists.
- Line endings are LF (`.gitattributes`).
- **Never cut:** the golden model with random co-sim, the formal core properties, the gate-level suite, the post-freeze protocols, the write-up, or a clean GDS.
- **Cut order:**
  1. Ethernet RX and dual-edge sampling
  2. a 5th or 6th engine
  3. full-speed USB, falling back to low speed
  4. CAN, JTAG and SWD

## Review Focus

1. **Reset with undefined flops.** After `rst_n`, every engine register, FIFO pointer and output enable has a defined value, even when the flops start random. Model and RTL must agree on the first cycle after reset. Test: Task P6 `test_reset_defines_all_state`; later in co-sim with randomized init.
2. **Degenerate divider settings.** A divider of 0.0 or below 1.0 must tick every clk, never stall or divide by zero. A resync edge arriving mid-instruction re-phases only the tick, never the PC. Test: Task P4.
3. **Blocking and non-blocking FIFO edges.** A blocking PUSH into a full FIFO or PULL from an empty one stalls and does not consume delay cycles. Non-blocking PUSH on full drops the data and sets a sticky overflow flag. Non-blocking PULL on empty copies X into OSR (PIO semantics). Test: Task P6.
4. **Out-of-range control flow.** Jump targets and `JTAB` results wrap modulo the IMEM depth and never read past the program. Test: Tasks P2 and P6.
5. **Host writes to a running engine.** An IMEM write while the engine runs is ignored and sets a `wr_err` status bit. The engine's timing must not change. Test: the Phase 2 host-interface plan, plus a formal property. The model enforces it from P7.

---

## Task 0: Housekeeping after approval (Claude + PM)

- [ ] **Step 1:** Verify the repo root. `git rev-parse --show-toplevel` must print `C:/Users/chenf/OneDrive/Desktop/Jane Street ASIC`.
- [ ] **Step 2:** Copy this plan to `docs/superpowers/plans/2026-12-09-polyglot-roadmap.md`. Update `CLAUDE.md` "Current state" (plan written; Tracks A/P under way; WSL pending) and the `README.md` status line.
- [ ] **Step 3:** Commit `docs: add implementation roadmap and phase 0/1 plan` and push with `git push origin main`. If push asks for credentials, the PM runs `! git push origin main` once so Git Credential Manager can sign in.
- [ ] **Step 4 (PM, admin):** Run `wsl --install -d Ubuntu-24.04` in an admin PowerShell, reboot, then create the Linux user. Then install Claude Code inside WSL and `git clone https://github.com/xiuruichen/Jane-Street-ASIC ~/polyglot`. All WSL-tagged tasks continue from a Claude Code session inside WSL.
- [ ] **Step 5 (PM):** In the GitHub repo settings, confirm Actions are enabled and set Pages to "GitHub Actions" (the TT docs and viewer jobs need it).

## Phase 0 — Spike and Dec 12 gate

### Task A1: TT template plus SRAM example green in CI (Windows, git only, today)

**Files:**
- Create: `info.yaml`, `src/config.json`, `src/pdn_cfg.tcl`, `src/tt_um_polyglot.v`, `src/sram_wrap.v`
- Create: `.github/workflows/{gds,test,docs}.yaml`
- Create: `test/Makefile`, `test/tb.v`, `test/test.py`, `docs/info.md`

- [ ] **Step 1:** Clone https://github.com/TinyTapeout/ttihp-verilog-template and https://github.com/TinyTapeout/ttihp-cmos5l-sram-example into the scratchpad. Record in the commit message:
  - the workflows' job names (gds, precheck, gl_test, viewer)
  - the pinned action tag and LibreLane version
  - the exact `MACROS`, `PDN_MACRO_CONNECTIONS` and `substituting_steps` blocks
- [ ] **Step 2:** Port the SRAM example into this repo:
  - Rename the top module to `tt_um_polyglot`.
  - Set `tiles: "8x4"` in `info.yaml`.
  - Keep the example's SRAM read/write test logic as the placeholder design.
  - Carry over `"flow": "Classic"`, `"+OpenROAD.GeneratePDN": "Project.ExtendPowerStripes"`, `MACROS`, `PDN_MACRO_CONNECTIONS` (VDD!/VSS!/VDDARRAY!) and `pdn_cfg.tcl`.
- [ ] **Step 3:** Run the example's cocotb test locally on Windows if iverilog is present. Otherwise rely on the CI `test` job, with the RTL test green.
- [ ] **Step 4:** Commit `spike: TT 8x4 flow with IHP SRAM macro placeholder` and push. Then watch Actions in a browser (no `gh`): the PM shares a screenshot, or Claude reads the public run page.
- [ ] **Step 5: Pass criteria.**
  - The `gds` job is green.
  - The precheck step is green.
  - The GDS viewer artifact shows the macro.
  - From the run artifacts, record total core area, utilization and the macro footprint.
- [ ] **Step 6:** Download the PDK listing, or read `libs.ref/sg13cmos5l_sram` in the action logs. Record which `RM_IHPSG13_1P_*` sizes actually exist in `docs/research/spike-results.md`. Never assume a size exists just because it is inside the 64x16–8192x32 range.

### Task A2: WSL toolchain (WSL; needs Task 0 Step 4)

- [ ] **Step 1:** Install the following, and pin all versions in `docs/env.md`:
  - Docker Engine inside WSL
  - opam with OCaml 5.x, then `opam install hardcaml hardcaml_waveterm ppx_hardcaml ppx_jane dune`
  - oss-cad-suite (latest release tarball; add `~/oss-cad-suite/bin` to PATH)
  - `python3 -m venv ~/polyglot/.venv`, then `pip install cocotb pytest crcmod scapy`
  - `apt install sigrok-cli`
  - `git clone https://github.com/TinyTapeout/tt-support-tools tt`, then `pip install -r tt/requirements.txt librelane==3.1.0.dev8`, with `PDK_ROOT=~/ttsetup/pdk PDK=ihp-sg13cmos5l`
- [ ] **Step 2:** Write `scripts/check_env.sh`. It prints the version of each tool and exits 1 if any tool is missing. Run it, and expect exit 0.
- [ ] **Step 3:** Commit `chore: pinned WSL toolchain and env check`.

### Task A3: Hardcaml stub with SRAM blackbox hardened (WSL)

**Files:**
- Create: `hw/dune-project`, `hw/src/dune`, `hw/src/fetch_stub.ml`, `hw/bin/gen.ml`, `hw/test/test_fetch_stub.ml`
- Create: `src/polyglot.v` (generated, committed)
- Modify: `src/tt_um_polyglot.v`, `src/config.json`

**What the stub is:** the engine's fetch loop. One IMEM macro, plus a PC whose next value is computed combinationally from the SRAM `A_DOUT`:
- `pc+1`, or a jump target from bits [8:0] when bit 31 is set
- feeding the SRAM `A_ADDR` the same cycle

It has a 32-bit LFSR register and a CRC32 bit-serial unit, both loaded from instruction bits, so synthesis can't remove the path. The SRAM is instantiated with Hardcaml `Instantiation` under a fixed instance name, `imem0`.

- [ ] **Step 1:** Write an expect test, `test_fetch_stub.ml`, that preloads IMEM with a model:
  - `[0]=nop`, `[1]=jmp 5`, `[5]=jmp 1`
  - expected PC sequence `0,1,5,1,5`
  - one instruction per cycle after the 1-cycle startup latency
- [ ] **Step 2:** Implement it. Then `dune test` must pass, and `dune exec bin/gen.exe > ../src/polyglot.v` must regenerate the file.
- [ ] **Step 3:** Harden locally with `./tt/tt_tool.py --pdk $PDK --harden`, or push and use CI.
- [ ] **Step 4:** Check the netlist instance name: `grep -n "RM_IHPSG13_1P" runs/wokwi/final/nl/*.nl.v`. The hierarchical instance path must equal the `MACROS` key in `src/config.json`. Fix the config if it doesn't.
- [ ] **Step 5:** Read the fetch-loop timing path from the signoff STA report: SRAM CLK→Q, then next-PC logic, then SRAM `A_ADDR` setup. Record the worst slack at 16.67 ns and at 14 ns in `spike-results.md`.
- [ ] **Step 6:** Run gate-level sim. Copy the `nl` netlist to `test/gate_level_netlist.v`, then `make -B GATES=yes`, and expect a pass.
- [ ] **Step 7:** Commit `spike: hardcaml fetch loop + SRAM hardened`.

### Task A4: Area per engine (WSL)

- [ ] **Step 1:** Add `hw/src/engine_skeleton.ml` with the area-dominant state:
  - 32-bit X, Y, ISR, OSR with shift-by-1..32 muxes
  - a 16-bit timer
  - a 16.8 accumulator divider
  - a 32-bit any-polynomial CRC (bit-serial, with poly, init and xorout registers)
  - a line-coder stub: 3-bit state plus a 6-bit stuff counter
  - 4-entry 32-bit TX and RX FIFOs
- [ ] **Step 2:** Synthesize with yosys against the IHP stdcell liberty (`sg13g2_stdcell_typ_1p20V_25C.lib` or the CMOS5L equivalent found in the PDK). Record cell count and area µm² in `spike-results.md`.
- [ ] **Step 3:** Commit `spike: engine area estimate`.

### Task A5: Dec 12 gate decision (Opus advises; Claude records)

**PASS needs all three:**
1. A3 precheck is green.
2. A3 fetch-path slack is ≥ 0 at 16.67 ns.
3. The budget below gives N ≥ 2 engines.

**The budget:**
- usable area = core area × 0.60
- minus DMEM (the measured 512x32 macro area)
- minus host IF and crossbar (estimate 0.05 mm²)
- remainder ÷ (engine area + its IMEM macro area)
- floor that, capped at 6

**Fallbacks:**
- Hardcaml fails to harden or pass precheck: switch the RTL to SystemVerilog (spec). Python and the ISA are unchanged.
- Fetch slack < 0 at 16.67 ns: IMEM becomes a flop or latch register file, 64x32 per engine (spec fallback), and the `IMEM_DEPTH` parameter drops.
- **Step 1:** Write the decision, with the numbers, to `docs/research/spike-results.md`. It sets `N_ENGINES`, `IMEM_DEPTH` and `DMEM_WORDS`, and the HDL.
- **Step 2:** Update `sw/polyglot/isa.py` `IMEM_DEPTH` if it changed. Then tag `v0-spike` and push.

## Phase 1 — Python core (Track P; starts today on Windows, moves to WSL later)

Each task is TDD: failing test, then implementation, then passing test, then commit.

**Layout:**
- `sw/pyproject.toml` (package `polyglot`, Python ≥3.12, deps `crcmod`, dev dep `pytest`)
- `sw/polyglot/{isa,crc,linecoder,divider,engine,chip}.py`
- `sw/polyglot/asm/{lexer,parser,assembler,__main__}.py`
- `sw/tests/test_*.py`, `sw/firmware/*.pasm`

### Task P1: Package scaffold
- [ ] Create `sw/pyproject.toml`, `sw/polyglot/__init__.py` and `sw/tests/test_smoke.py` (asserts `import polyglot` works). Run `cd sw && python -m pip install -e .[dev] && python -m pytest -q` and expect 1 passed. Commit `feat(sw): python package scaffold`.

### Task P2: ISA v1 — single source of truth
**Files:** `sw/polyglot/isa.py`, `docs/isa.md`, `sw/tests/test_isa.py`

**Produces:**
- `IMEM_DEPTH = 256`, `TARGET_BITS = 9`
- `class Op(IntEnum)`
- `@dataclass(frozen=True) class Instr(op: Op, delay: int = 0, side: int = 0, args: Mapping[str,int])`
- `FIELDS: dict[Op, tuple[tuple[str,int],...]]`
- `encode(i: Instr) -> int`, `decode(w: int) -> Instr`
- enums `Cond`, `Src`, `Dst`, `CfgSel`

**Encoding v1** (revisable only at the Dec 12 gate). 32-bit word:
- `[31:27]` op
- `[26:22]` delay (0–31 extra ticks)
- `[21:18]` side-set (low `side_count` bits drive side pins, per engine config)
- `[17:0]` operand, packed MSB-first in the `FIELDS` order

| Op | Operand fields (width) |
|---|---|
| JMP=0 | cond(5) target(9) |
| WAIT=1 | pol(1) src(2: PIN, GPIO, IRQ, EDGE) idx(5) timeout_en(1) alt(9); timeout counts the 16-bit `TMR` register down per tick |
| IN=2 | src(3: PINS, X, Y, NULL, ISR, OSR, LINE, CRC) count(5; 0 means 32) |
| OUT=3 | dst(3: PINS, X, Y, NULL, PINDIRS, PC, ISR, LINE) count(5) |
| PUSHPULL=4 | dir(1) if_fullempty(1) block(1) |
| MOV=5 | dst(3) op(2: NONE, INV, REV) src(3) |
| IRQ=6 | clr(1) wait(1) idx(3) |
| SET=7 | dst(3: PINS, PINDIRS, X, Y, TMR, MATCHV, MATCHM, DIV) imm(16) |
| CFG=8 | sel(4: CODER_TX, CODER_RX, CRC_CTL, RESYNC, …) imm(14); runtime line-coder and CRC mode switch |
| CRC=9 | op(2: RESET, ENABLE, DISABLE, EMIT) |
| JTAB=10 | base(9) lo(5) width(3; 0 means 8); `pc = (base + ISR[lo+width-1:lo]) mod IMEM_DEPTH` |
| ADD..XOR=11..15 | dst(1: X, Y) use_reg(1) imm(16) |

`Cond` values:
- `ALWAYS`, `NOT_X`, `X_DEC`, `NOT_Y`, `Y_DEC`, `X_NE_Y`
- `PIN`, `NOT_PIN`, `OSRE`, `ISRF`
- `MATCH` (ISR & MATCHM == MATCHV), `NOT_MATCH`
- `CRC_OK`, `NOT_CRC_OK`
- `SE0`, `STUFF_ERR`, `TMR_Z`, `IRQ_SET`

Steps:
- [ ] Write the tests:
  - `test_roundtrip_all_ops`: for every op, random valid args give `decode(encode(i)) == i`.
  - `test_field_overflow_raises`: `encode` raises `ValueError` if `delay=32`.
  - `test_target_wraps`: `encode(JMP target=300)` raises; the model wraps only computed targets.
  - `test_operand_fits_18_bits`: every `FIELDS` entry sums to ≤18 bits.
- [ ] Implement `isa.py` and generate `docs/isa.md` (opcode table plus semantics of each instruction and timing: 1 tick + delay; stalls do not consume delay). Run pytest, expect all pass, commit `feat(isa): ISA v1 encoding tables`.

### Task P3: Programmable CRC
**Produces:**
- `@dataclass CrcConfig(width:int, poly:int, init:int, refin:bool, refout:bool, xorout:int, residue:int)`
- `class Crc: reset(); feed_bit(b:int); value()->int; ok()->bool`, where `ok` means raw register == residue
- `crc_bytes(cfg, data: bytes) -> int`
- presets `CRC5_USB, CRC16_USB, CRC32_ETH, CRC15_CAN, CRC8_MAXIM`

- [ ] Tests on the check string `b"123456789"`:
  - CRC-32 = `0xCBF43926`
  - CRC-16/USB = `0xB4C8`
  - CRC-5/USB = `0x19`
  - CRC-15/CAN = `0x059E`
  - CRC-8/MAXIM = `0xA1`
  - 1000 random (cfg, data) pairs agree with `crcmod.mkCrcFun`
  - `ok()` is true after feeding data plus its transmitted CRC, for USB16 and ETH32
- [ ] Implement bit-serial, matching the RTL structure. Then pass, and commit.

### Task P4: Fractional divider with edge resync
**Produces:** `class Divider(int_part:int 16b, frac:int 8b)` with `step(resync_edge:bool) -> bool` (tick).
- Each clk adds 256 to an accumulator. It ticks and subtracts the period when `acc >= period`, where period = `int_part*256+frac`.
- On resync, the accumulator is set to `period//2`, so the next tick lands mid-bit.
- `period < 256` acts as 256, ticking every clk.

- [ ] Tests:
  - `test_integer_div` (period 5.0 gives a tick every 5 clks)
  - `test_fractional_mean` (UART 115200 at 60 MHz gives div 520.83, mean error <0.01% over 10⁶ clks)
  - `test_zero_and_sub1_tick_every_clk`
  - `test_resync_sets_half_period`
- [ ] Implement, pass, and commit.

### Task P5: Line coder (TX and RX)
**Produces:** `@dataclass CoderConfig(stuff_len:int 0..15 (0=off), stuff_bit:int, enc: Enc{NRZ,NRZI,MANCH}, manch_inv:bool, diff:bool)`, plus:
- `class TxCoder: step(bit:int|None) -> tuple[int,int]`, returning the (p, n) pin levels for one symbol slot. Manchester uses 2 slots per bit. It sets `.need_bit` false while inserting a stuff bit.
- `class RxCoder: step(p:int, n:int) -> int|None`, returning the decoded bit or None, with `.se0` and `.stuff_err` flags.

- [ ] Tests:
  - USB SYNC: `0x80` LSB-first, NRZI from idle J, gives the canonical KJKJKJKK.
  - Bit-stuff: seven 1s with stuff_len=6 get a 0 inserted after the 6th; RX removes it; 7 ones on RX set `stuff_err`.
  - Manchester round trip with IEEE polarity (1 = low→high).
  - `diff` gives `n == 1-p` except during SE0.
  - Random round trip `RxCoder(TxCoder(bits)) == bits` for every config.
- [ ] Implement, pass, and commit.

### Task P6: Engine golden model
**Consumes:** P2, P3, P4, P5.

**Produces:**
- `@dataclass EngineConfig`: divider, side_count, pin bases (in, out, set, side, jmp_pin), coder TX/RX, crc, autopush/pull thresholds, shift directions, resync pin/edge
- `class Engine(cfg, imem: list[int])`
- `step(pins_in:int, irq:int) -> None`, called once per clk
- attributes `pc, x, y, isr, osr, isr_cnt, osr_cnt, tmr, pins_out, pins_oe, stalled`
- `tx_fifo`, `rx_fifo`: `collections.deque` of depth 4
- `snapshot() -> dict`, for co-sim

Semantics follow `docs/isa.md`. Execution happens only on a divider tick. Side-set is applied on the instruction's first tick even if it stalls. The delay counts after completion.

- [ ] Tests:
  - `test_reset_defines_all_state`
  - one test per op
  - `test_wait_timeout_branches_to_alt`
  - `test_blocking_push_full_stalls_no_delay`
  - `test_nonblocking_push_full_sets_overflow`
  - `test_pull_empty_nonblocking_copies_x`
  - `test_jtab_wraps`
  - `test_match_cond`
  - `test_timing_1_plus_delay` (property test: random straight-line programs take Σ(1+delay) ticks)
- [ ] Implement, pass, and commit.

### Task P7: Chip model and pin map
**Produces:**
- `class Chip(n_engines:int=4)`: `load(engine:int, words:list[int], cfg:EngineConfig)`, `run(mask)`, `halt(mask)`, `step(ui_in:int, uio_in:int) -> tuple[uo_out, uio_out, uio_oe]`
- shared 8-bit IRQ flags
- logical pins P0–P15 mapped via a crossbar table

Pin assignment:
- `ui_in[7:5]` = host SCK, CS_n, MOSI
- `uo_out[7:6]` = MISO, IRQ
- logical pins = `uio[7:0]`, `ui_in[4:0]`, `uo_out[5:0]`

Check this against the TT pinout page in Task A1. Note: the TT UART convention (`ui_in[3]` RX, `uo_out[4]` TX) falls inside the logical pins, so the default crossbar maps it.

- [ ] Tests:
  - two engines synchronize via IRQ
  - output-enable conflict: the lower engine index wins, documented
  - IMEM write while running is ignored and sets `wr_err`
- [ ] Implement, pass, and commit.

### Task P8: `pasm` assembler
**Produces:**
- `assemble(src:str, *, origin:int=0) -> Program`
- `Program(words:list[int], config:EngineConfig, labels:dict[str,int])`
- CLI `python -m polyglot.asm in.pasm -o out.json` (JSON holds `words` as hex plus `config`)

Syntax is PIO-like:
- labels `name:`
- `.define`, `.macro/.endm`, `.side_set n [opt]`, `.wrap_target/.wrap`
- `.config { div=520.83 coder.tx=nrzi stuff=6 crc=CRC16_USB … }`
- `side N` and `[delay]` suffixes

- [ ] Tests:
  - every op parses to the exact `encode` value
  - an undefined label gives an error with line number
  - delay plus side over the field width gives an error
  - macro expansion
  - round trip: `disassemble(assemble(x))` re-assembles to the same words
- [ ] Implement, pass, and commit.

### Task P9: First firmware on the model (exits Phase 1)
**Files:** `sw/firmware/uart_tx.pasm`, `uart_rx.pasm`, `spi_ctrl.pasm`, `sw/tests/test_fw_uart.py`, `test_fw_spi.py`, `sw/polyglot/refdec.py` (minimal reference decoders; sigrok becomes the oracle in Phase 2)

- [ ] Tests:
  - UART 8N1 at 9600, 115200 and 1 Mbaud at 60 MHz: 256 random bytes TX decode correctly, and RX loopback matches.
  - SPI modes 0–3 at clk/4: random 32-byte transfers match a reference target model.
- [ ] Implement firmware until the tests pass. Commit, then tag `model-v1`.

## Phases 2–6 (each gets its own detailed plan file when it starts)

| Phase | Dates | Deliverables | Exit gate |
|---|---|---|---|
| 2 — Core RTL + co-sim | Dec 13–19 | Hardcaml engine core (fetch, ops, divider, FIFOs, side-set), SPI host IF, pin crossbar, N engines; cocotb co-sim vs `Chip.snapshot()` every cycle; sigrok uart/spi oracles; full harden | **Dec 19:** `v0-safe` tag precheck green + UART/SPI pass co-sim, then send PM the parts list (Tang Nano 20K, logic analyzer, USB breakout, RJ45 magjack). Else simulation-only. |
| 3 — Feature RTL | Dec 20–26 | Line coder, CRC, edge-resync, ALU/JTAB/MATCH, WAIT timeout, DMEM rings + round-robin arbiter + engine→engine routing; I2C ctrl/target, 1-Wire, WS2812, PS/2; constrained-random co-sim + functional coverage | All Phase 3 firmware passes sigrok oracles on RTL; random co-sim 10⁵ programs clean |
| 4 — Stretch protocols + formal | Dec 27–Jan 2 | USB LS/FS handshake layer (enumeration demo), CAN, JTAG, SWD; SymbiYosys: FIFO/ring safety, arbiter fairness, 1+delay timing, host-write isolation; coverage closure | `usb_signalling`/`usb_packet` decoders clean; all `.sby` pass |
| 5 — Ethernet + closure | Jan 3–9 | 10BASE-T TX (UDP + NLP) → pcap via scapy; RX (cut first if behind); sniffer firmware; area/timing closure; gate-level suite on `nl` netlist; optional FPGA bring-up | GL suite green; precheck green; last-known-good GDS tag |
| 6 — Freeze + write-up | Jan 12–17 | `rtl-freeze` tag Jan 12; ≥2 post-freeze protocols (DShot, single-wire bus); write-up, ISA/cookbook docs, AI-tools note, simulated demo video (PulseView + Wireshark); final GDS | Submit Jan 17 |

## Verification (end to end)

- `cd sw && python -m pytest -q`: all model, assembler and firmware tests pass.
- `make -C test`: unit, co-sim, protocol (sigrok and scapy oracles) and formal tests pass.
- `./tt/tt_tool.py --pdk ihp-sg13cmos5l --harden`, then `--print-warnings`: precheck clean. `make -B GATES=yes` passes on `runs/wokwi/final/nl/*.nl.v`.
- The GitHub Actions gds, test and docs jobs are green on the public repo.
- The `checker` agent runs before each task is marked done.
