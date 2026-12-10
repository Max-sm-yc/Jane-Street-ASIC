# Judge review log

Verdicts from the Opus judge reviews (see judge-review.md), with the actions taken.

## Review #1: 2026-12-09, commit 0ec7a94 (before the Dec 12 gate)
- **Scores:** flexibility 6, novelty 6, verification 3, write-up 3, protocols 2, area/GDS 3. **Rank: middle today; top-10 potential; top-4 if Phase 2 lands.**
- **Top changes:**
  - (1) Fix ISA weaknesses before RTL:
    - MATCH should test the newest bits; it is broken for LSB-first streams.
    - The 15-bit SET limits DIV/TMR.
    - Replace the USB-named SE0/force_se0 with a generic queued force_state.
    - Use neutral CRC reset defaults, not USB.
    - Remove the lossy CRC masking.
  - (2) Make Phase 2 a vertical slice: one engine, SPI host, lockstep co-sim, UART decoded by sigrok on GL. Then replicate. DMEM becomes fixed TDM slots instead of rings, a round-robin arbiter and routing.
  - (3) Start the write-up now as a running notebook: a PIO/PRU comparison with numbers, and a log of co-sim mismatches.
- **Engine count:** 3-4 expected. Macro geometry and the PDN stripe grid decide it. Fill area with a bigger DMEM, not more engines.
- **IR drop:** the TT precheck has no IR-drop step, but PSM-0069 may be real unpowered metal. Timebox 1 day: run the upstream example with the IR-drop report on, then try the stripe-grid x-offset and FP_PDN_VOFFSET.
- **Standout demo:** post-freeze protocols (DShot, DALI, one picked by an outsider) run on the gate-level netlist of the exact submitted GDS and decoded by stock sigrok. This leads the write-up and the video.
- **Actions taken:**
  - Task ISA-v2 (the ISA fixes) is scheduled before the gate.
  - A4 adds a DMEM-size area measurement and the IR-drop investigation.
  - The Phase 2 plan becomes a vertical slice with TDM DMEM.
  - A write-up notebook starts now.

## Review #2: before the Dec 12 gate (after A3 and A4)
- **Scores:** flexibility 7, novelty 6, verification 3, write-up 2, protocols 2, area/GDS 4. **Rank: middle; top-10 potential if the Phase 2 slice lands by Dec 19.**
- **Gate verdict:** Hardcaml PASS. IR-drop criterion rewritten (see spike-results A5). Density range corrected (stdcell density in the free area). Fallback ladder added (FIFO depth 4 to 2, `PL_TARGET_DENSITY_PCT` 65-70, N = 2).
- **Top 3 changes:**
  - (1) P7-P9 (assembler plus UART/SPI firmware) before Phase 2 RTL.
  - (2) Spec and model the host regmap, the simultaneous start mask, single-step/exec, DMEM rings with host-configurable base/size, FIFO chaining (engine k `rx_fifo` feeding engine j `tx_fifo`, config-level), and fix the FIFO depth.
  - (3) Start the write-up now.
- **Penalty risks:**
  - Claimed actions that were not done.
  - Ethernet claims with no buffer path.
  - Overclaiming the bridge.
- **Actions taken:** task A5 (gate record, `EngineConfig.fifo_depth`, this log, `docs/writeup/notebook.md`); P7 expanded with item (2); the write-up notebook started.
