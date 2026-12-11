# Risk register

The controller reviews this at every gate and every judge review. Each risk has a trigger date, an owner, a mitigation already in place, and a named fallback.

| # | Risk | Likelihood / impact | Mitigation in place | Trigger / check date | Fallback |
|---|---|---|---|---|---|
| R1 | Real-engine logic doesn't route (Metal3 is the only horizontal layer) | Med / High | N=2 baseline; bay floorplan + fences; per-module area budgets in CI; lean-engine study (R0) | FP3 result (Dec 10–11); every RTL harden | Shrink the engine (shared shifter, CRC storage), raise GRT adjust, Metal1 routing; last resort FIFO 2 |
| R2 | 60 MHz slow-corner timing fails on the real fetch loop | Med / High | Fences next to the IMEM; ≥4 ns typical-corner slack target; slow-corner check at every harden | First real-engine harden (R7, by Dec 19) | Pipeline register on A_DOUT plus minimum divider 2 (ISA v1.3, Changelog); or a 50 MHz target with protocol tables re-derived |
| R3 | Phase 2 RTL scope (model grew: DMEM rings, chaining, SPI regmap, wrap) overruns Dec 19 | Med / High | Started R0/R1 on Dec 10 (3 days early); lockstep harness first; parallel agents | `v0-safe` Dec 19 | Phase 3 absorbs DMEM rings and chaining; v0-safe = engines + SPI + UART only |
| R4 | Model and RTL agree but are both wrong (same AI wrote both) | Med / High | Independent oracles: sigrok, scapy, crcmod/reveng, Hypothesis properties, formal properties | Every protocol test, F1 | Post-freeze outsider challenge; extra sigrok decoders |
| R5 | IR-drop report disabled (flow-version bug) hides a real power problem | Low / High | Upstream reproduction; LVS clean; PG-violation counts; 4-macro gate green | Every harden | Ask TT (PM to post); dev4 cross-check run |
| R6 | Macro power-pin connectivity on 3+ macros | Low / High | 4-macro stub gate: LVS clean, precheck green | Every harden | Revert to the known-good floorplan |
| R7 | yosys rejects SV constructs; sim/synth mismatch | Med / Med | yosys-safe subset rule; CI yosys smoke on every push; GL sim of every harden | R1 onward | sv2v pass, committed |
| R8 | Hold violations / reset issues on silicon (flops undefined) | Med / High | Sync reset to all flops; formal F1(e); Verilator `--x-initial unique` random-init runs | F1, GL suite | — |
| R9 | Disk or RAM exhaustion on the PC crashes WSL mid-harden | Med / Med | C: ≥ 5 GB check before every harden; one harden at a time; OneDrive paused | Every harden | Move the WSL distro to another drive (PM) |
| R10 | Usage/rate limits stall agents | Med / Low | Ledger + saved agent state; resume after reset | Ongoing | Serialize agents |
| R11 | TT shuttle/tool changes (tt-gds-action tag, LibreLane version) before the deadline | Low / High | CI pins the action tag; weekly check of the TT repos/blog | Weekly; Jan 10 | Re-run the full flow on the new tag |
| R12 | Write-up quality and stale claims hurt judging | Med / High | Notebook kept continuously; judge reviews flag stale text; docs sync after each gate | Each judge review | Dedicated write-up days Jan 13–16 |
| R13 | Single point of failure: no submission rehearsal | Low / High | Dry-run submission (public repo checklist, GDS, precheck links) on Jan 10 | Jan 10 | — |
| R14 | Gate-level sim gaps (only RTL verified) | Med / Med | GL suite on every v0/v1 tag; cocotb GL for protocols | v0-safe onward | — |
| R15 | Sonnet rate-limit throughput (hit 3× on Dec 10) starves the RTL critical path | High / High | At most one heavy RTL agent, one harden and one light task at a time; ledger plus resume | Daily | Cut list items |
| R16 | Clock choice breaks 10BASE-T timing (a non-integer clk per half-bit adds jitter) | Med / High | Clock decided only from FP3 path numbers, among 60/pipelined-60/40 | FP3 result | 40 MHz (drop USB FS) |
