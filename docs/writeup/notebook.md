# Polyglot write-up notebook

Running notebook. The final write-up is built from this file. Started 2026-12-10 (judge review #2 flagged the write-up as missing). Rule for this file: state only what was measured or is written in the ISA; anything else is marked "to verify". Status of the project when this was written: the ISA (v1.1) and a cycle-accurate Python golden model exist; the RTL is a fetch-loop stub (Hardcaml) that proves the flow. The full engine RTL does not exist yet, so nothing below about the chip is measured on real engine RTL.

## 1. What Polyglot is

Polyglot is a small programmable chip for speaking serial protocols. A microcontroller loads a short program into it over SPI, and the chip then drives and samples its pins on its own, to the clock cycle, with no software in the loop. If you know the RP2040's PIO, the idea is the same: a few tiny processors whose only job is to wiggle pins with exact timing. Polyglot adds the things that PIO programs must otherwise build by hand out of many instructions: a line coder (NRZI, Manchester and bit stuffing), a programmable CRC unit, a divider that re-phases itself on an input edge (a small digital clock-recovery loop), a WAIT with a timeout, and branches that decide on a whole received word (a masked compare, and a jump table). The goal is that UART, SPI, I2C, and, as stretch goals, low-speed USB and 10BASE-T, are all just firmware for the same hardware, with no protocol-named blocks. The design is meant for the Tiny Tapeout IHP 130 nm CMOS5L process, in an 8x4 tile area, and the engine count (target 3) is a build-time parameter.

## 2. Comparison: RP2040 PIO vs TI PRU vs Polyglot

Only facts I am sure of are stated as facts. Everything else says "to verify".

| Feature | RP2040 PIO | TI PRU | Polyglot (design, ISA v1.1) |
|---|---|---|---|
| Instruction-level timing determinism | Yes: each instruction takes 1 cycle plus an optional delay | Yes: single-cycle instructions at a fixed clock (to verify clock and exceptions such as memory access latency) | Yes: 1 tick plus `delay`; stalls do not consume `delay` |
| Line coding (NRZI, Manchester, bit stuffing) in hardware | No: done in program code | No (to verify) | Yes: programmable TX and RX coder (NRZ, NRZI, Manchester, optional inversion, bit stuffing of configurable run length, differential pair) |
| CRC in hardware | No | No in the core (to verify for the PRU subsystem peripherals) | Yes: two host-loaded banks, each with its own parameters and register; width, poly, init, reflect, xorout, residue |
| Clock recovery / edge resync | No: the fractional divider free-runs (16.8 format) | No (to verify) | Yes (model): the divider hard-resyncs on input edges (CFG RESYNC) |
| WAIT with timeout | No | Not an instruction (to verify) | Yes: `WAIT ... timeout_en` branches to `alt` when TMR reaches 0 |
| Packet-level decisions (MATCH, JTAB) | No dedicated instruction; possible with general branches and MOV/OUT to PC (to verify) | General-purpose core: arbitrary code (to verify) | Yes: MATCH/NOT_MATCH on the newest 16 ISR bits with a mask; JTAB jumps by an ISR bit field |
| Engines | 4 state machines per PIO block, 2 blocks on RP2040 (8 total) | 2 PRU cores in a PRU-ICSS (to verify count per device) | Target 3 (Hardcaml parameter `N_ENGINES`; N=2 is the fallback, N=4 ruled out by area) |
| Per-engine program memory | 32 instruction slots shared by the 4 state machines of a block | Per-core instruction RAM, several KB (to verify size) | 256 words x 32 bits, a private SRAM macro per engine |
| Host interface | Memory-mapped on the RP2040 bus: FIFOs and registers, DMA-capable (to verify details) | Shared memory with the host processor (to verify) | SPI target (mode 0) plus an IRQ pin; registers, IMEM, DMEM and FIFO streaming (planned; not yet specified in detail) |

The Polyglot column describes the golden model and the ISA, not silicon. The host regmap is still to be specified (judge review #2, item 2).

## 3. ISA v1.1 in one page

Source of truth: `docs/isa.md` and `sw/polyglot/isa.py`.

An instruction is 32 bits: 5 bits of opcode, a 5-bit `delay` (0 to 31 extra ticks), a 4-bit `side` value for side-set pins, and an 18-bit operand. Every instruction takes one tick plus `delay`. A tick is one tick of a fractional clock divider; with a divider of 1 every clk is a tick. A stalled instruction (a blocking WAIT, PUSH or PULL, and so on) repeats without using up its `delay`, so timing is predictable.

State per engine: X and Y (32 bits), ISR and OSR (32-bit shift registers with fill counters and auto push/pull thresholds), a 16-bit down-counter TMR, a 256-word instruction memory, two small FIFOs (`fifo_depth` 2 or 4 words each), 16 logical pins, and 8 IRQ flags shared between engines.

The 17 opcodes:

| Group | Ops |
|---|---|
| Control flow | JMP (21 conditions: X/Y tests and decrements, pin, OSRE/ISRF, MATCH, CRC_OK, line-decoder state, TMR_Z, IRQ_SET, line buffer state), JTAB, WAIT (pin, GPIO, IRQ, edge; optional timeout branch) |
| Data movement | IN, OUT (sources and destinations include pins, X, Y, ISR, OSR, and the LINE port), MOV (optional invert or bit-reverse), PUSHPULL, SET, SETR |
| Arithmetic | ADD, SUB, AND, OR, XOR with a 16-bit immediate or a register |
| Peripherals | CFG (runtime mode switch of the line coders, CRC bank, resync, divider fraction, line force), CRC (reset, enable, disable, emit), IRQ |

What is different from PIO: the LINE port (OUT/IN LINE) puts bits through the programmable coder in hardware, the CRC taps the same bit stream, and CFG lets a program switch coder or CRC bank in the middle of a packet.

Example: ending a USB packet with an end-of-packet (EOP). USB signals EOP by holding both data lines low (SE0) for two bit-times. Polyglot has no USB-named hardware, so this is done with a generic queued line force:

```
CFG LINE_FORCE (en=1, p=0, n=0)   ; queue "drive both lines low"; waits behind data still in the TX buffer
wait: JMP NOT_LTX_EMPTY wait      ; poll until the force has started
[ delay or filler ]               ; each extra tick adds one forced slot
CFG LINE_FORCE (en=0)             ; release: back to idle
```

The force starts on the first slot after the buffered packet bits and any pending stuff bit have drained. By the ISA's exact accounting, with the release CFG placed two ticks after the force becomes active, it drives exactly 2 slots and the next slot is idle; k filler ticks add k slots. With `release_oe` set, the force instead releases the pins (Hi-Z), which gives a bus turnaround. The decoder on the receiving side reports the same condition as `RX_BOTH_LOW`. The same mechanism works for any forced line state, not only USB. (This is the ISA text; it has been run in the Python model only, not on RTL.)

## 4. Area and floorplan

All numbers from `docs/research/spike-results.md` (A3 and A4). Process: IHP SG13 CMOS5L, 8x4 tiles. Die 1724.16 x 710.64 um (1,225,260 um2), core 1,208,173 um2.

Engine area is from a yosys area-oriented synthesis of a throwaway skeleton (`hw/area/engine_skeleton.v`), not the real engine: 121,009 um2 per engine at synthesis, about 165,000 um2 after place and route using the x1.36 growth measured on the A3 stub. The skeleton has no real control FSM, so it is a floor (real engine probably 10 to 20 percent larger, to verify with a real harden).

Macro sizes (LEF): 256x32 is 416.64 x 118.78 um (49,488 um2); 512x32 is 416.64 x 191.34 um (79,720 um2); 1024x32 is 416.64 x 336.46 um; 2048x32 is 416.64 x 626.70 um.

Placement constraint: macros must sit on the power-stripe grid at x = 3.36 + k x 44.96 um. A macro is 416.64 um wide, so adjacent columns need a step of at least 10 stripe pitches (449.6 um). A fourth column would end beyond the core edge. Result: at most 3 macro columns, at x = 3.36, 452.96 and 902.56 um. More macros must stack vertically.

Table (core 1,208,173 um2; engine 121,009 um2 raw; x1.36 padding; 50,000 um2 for the host interface and arbiter). Density is stdcell area over the free (non-macro) area and must stay at or under 60 percent.

| N | DMEM | macros um2 | util % (padded) | stdcell density in free area % (padded) | feasible |
|---|---|---|---|---|---|
| 2 | 512x32 | 178,697 | 47.7 | 38.6 | yes |
| 2 | 1024x32 | 239,160 | 52.7 | 41.0 | yes |
| 2 | 2048x32 | 360,085 | 62.7 | 46.8 | yes |
| 3 | 512x32 | 228,185 | 65.4 | 57.3 | yes |
| 3 | 1024x32 | 288,648 | 70.4 | 61.1 | density |
| 3 | 2048x32 | 409,574 | 80.4 | 70.3 | density |
| 4 | 512x32 | 277,674 | 83.1 | 78.1 | density |
| 4 | 1024x32 | 338,137 | 88.1 | 83.5 | density |
| 4 | 2048x32 | 459,062 | 98.1 | 97.0 | density |

Why N = 3 with a 512x32 DMEM (2 KB): it is the largest engine count that fits at 57 percent density (about 62 percent with +10 percent engine area, about 66 to 67 percent with +20 percent). N = 4 needs 78 to 97 percent density and there is no single-port 128-word SRAM macro to shrink the instruction memory (the PDK has 64 and 256 words, nothing between). If the real engine is larger than the skeleton, the fallback ladder is: FIFO depth 4 to 2 (about 4.4 points), then a higher placement density target (`PL_TARGET_DENSITY_PCT` 65 to 70), then N = 2. The ladder is frozen at the first full real-engine harden (target Dec 18). Routing between macros and logic has not been tried in a harden yet (to verify).

**The density model held; routing capacity was the binding constraint (FP and FP2, 2026-12-10).** With four macros and three skeleton engines (FIFO 4, two CRC banks), the post-route stdcell area was 616,000 um2, which is 63 percent of the free area: the density model above predicted 57 to 62 percent. What failed was routing. The tile gives the router Metal2 to Metal4 only (the PDK excludes Metal1, Metal5 does not exist in CMOS5L, TopMetal1 is reserved for the chip power grid), so Metal3 is the only horizontal layer, and the demand is not lopsided: in the best floorplan Metal3 carried 202,000 units against 210,600 of derated capacity (96 percent, about 64 percent of the raw tracks) while Metal4 was at 47 percent. Three floorplans on the same logic gave Metal3 at 99.8, 95.4 and 96.1 percent and 83,000 to 139,000 detailed-routing violations after pass 0 (the best run stalled near 38,000 after pass 2). The same four macros with tiny logic close completely (0 violations, LVS clean, CI precheck and gl_test green), so the macros and the power grid are not the problem. Removing the global OR-fold in the FP test harness and changing the floorplan together cut Metal3 demand by 30 percent at the same logic area (the split was not measured; three floorplans with the new harness agree within 5 percent on Metal3 demand, which suggests the harness dominates), and the later macro moves changed the overflow by less than a third. The demand is about 0.33 Metal3 units per stdcell um2, so, extrapolated and not measured, roughly 450,000 to 510,000 um2 of stdcells (N of about 2.2 to 2.5 at the skeleton size) is the routable range at 70 to 80 percent Metal3 usage. The N = 3 gate decision therefore stays open until a harden with `RT_MIN_LAYER` Metal1 or a lower-demand RTL closes detailed routing. Details and the floorplan rules: `docs/research/spike-results.md`, section "FP2 (routability)".

## 5. The IR-drop story

What we wanted: turn on the static IR-drop report (`RUN_IRDROP_REPORT`) in the Tiny Tapeout flow, to check that the power grid around the SRAM macro is sound.

What failed: with the report on, our 8x4 design stops in the power-grid check. OpenROAD's PSM reports shorted shapes on VPWR against the macro instance (PSM-0043, Metal4, near y 77 to 83 um) and then a connectivity failure on VPWR (PSM-0069). Two attempts on our design (one tried dropping the extra array stripes) failed the same way.

Upstream reproduction: we ran the unmodified Tiny Tapeout SRAM example (`ttihp-cmos5l-sram-example`, 2x2, 256x16 macro) on the same LibreLane version used by CI (3.1.0rc1). It fails identically, with the report on and with its default settings (runs U1 and U2). So the cause is not our die size or our macro position.

Flow-version finding: the same example passes in its own CI, which used LibreLane 3.1.0.dev4. Run locally on dev4, the example passes (U3, 5 min 26 s), and so does our own 8x4 design (P1): IR step "all shapes on net VPWR are connected", worst-case VPWR drop 1.20e-04 V on our design (0.01 percent). What changed between dev4 and rc1 is not known (to verify). We treat the dev4 numbers as weak evidence: the grid still has unconnected shapes (the macro rails are reported unconnected) and there is no voltage-source location file, so they mean "no gross drop", not signoff.

Decision: by our timebox rule (if upstream fails, do not tune our own config), `RUN_IRDROP_REPORT` stays 0 in `src/config.json`. A question for the Tiny Tapeout community is drafted in `docs/research/ir-drop-question.md`; posting it is a PM action and has not been done.

Rewritten gate criterion (replaces "IR report passes"): the PSM unconnected and short lists are no worse than the upstream example on the same flow, the LVS step passes in the harden log, and precheck is green.

## 6. Verification log (running)

Golden model tests (pytest, `sw/`), 2026-12-10: 134 passed.

| File | Tests |
|---|---|
| `test_coder.py` | 12 |
| `test_crc.py` | 12 |
| `test_divider.py` | 8 |
| `test_engine.py` | 44 |
| `test_engine_line.py` | 42 |
| `test_isa.py` | 15 |
| `test_smoke.py` | 1 |

Hardware side so far: a Hardcaml expect test of the fetch-loop stub, and CI results for the A3 stub (gds, precheck and gate-level test jobs green). No co-simulation exists yet: RTL against `Engine.snapshot()` starts in Phase 2.

Co-sim mismatches found (fill in as they happen; one row per mismatch):

| Date | Symptom | Root cause | Which side was wrong (model or RTL) | Fix |
|---|---|---|---|---|
| | | | | |

## 7. AI-assisted process (running)

- Roles: Claude Opus plans, advises and judges. Claude Sonnet implements. Sonnet checkers review each finished task. One subagent at a time; no parallel swarms.
- Per-task review loop: implement, then one short Sonnet review, then fix findings, then commit and push. Small green fixes are not re-reviewed.
- Judge reviews: Opus plays a competition judge at each milestone and scores the project against the published criteria. Verdicts and the actions taken are in `docs/process/judge-log.md`. Two so far: review #1 (2026-12-09, before the Dec 12 gate) and review #2 (before the gate, after the A3 and A4 spikes).
- Counts so far (to update): 2 judge reviews; 134 golden-model tests; 37 commits in the repository before task A5. Counts of review findings per task are to be filled from the task reports (to verify).
- Disclosure: all of the code and documents in this repository are written with AI assistance. The PM (the human) sets goals and takes gate decisions.
