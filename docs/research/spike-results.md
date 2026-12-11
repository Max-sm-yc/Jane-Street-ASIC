# Spike results: Task A1 (TT 8x4 flow with IHP SRAM placeholder)

## Source
- Template: TinyTapeout/ttihp-cmos5l-sram-example @ 15ac9bc8560384d1ca7b24e5df0b7b82357d98db (also cloned: TinyTapeout/ttihp-verilog-template).
- Ported as `tt_um_polyglot`, `tiles: "8x4"`, clock_hz 60000000. Design is the example's placeholder, unchanged functionally. No `sram_wrap.v` created: the example instantiates the macro directly, with `src/sram_bb.v` as the synthesis blackbox.
- Extra files the example needs at repo root: `librelane_plugin_sram_pdn.py`, `odb_stripes.py` (the `Project.ExtendPowerStripes` step).
- `CLOCK_PERIOD` in `src/config.json` is still the example's 20 ns (50 MHz); info.yaml says 60 MHz. Must be tightened later.

## Workflows
- `gds.yaml`: jobs `gds`, `precheck` (needs gds), `gl_test` (needs gds), `viewer` (needs gds).
- `test.yaml`: job `test` (iverilog + cocotb 2.0.1, pytest 8.4.2).
- `docs.yaml`: job `docs`.
- `fpga.yaml`: job `fpga`, disabled on push (`branches: none`), manual only.
- Pinned action tag: `TinyTapeout/tt-gds-action@ttihp27a` (also `/precheck`, `/gl_test`, `/viewer`, `/docs`, `/fpga/ice40up5k` at the same tag). pdk: `ihp-sg13cmos5l`. `actions/checkout@v6`.
- LibreLane version: not pinned in the repo. `pdn_cfg.tcl` is adapted from LibreLane 3.1.0.dev4; competition-notes.md cites `LIBRELANE_TAG=3.1.0.dev8` for the shuttle tag. The exact version used by `ttihp27a` is pending: needs job log access.

## Config blocks (src/config.json)
```json
"meta": {
  "flow": "Classic",
  "substituting_steps": { "+OpenROAD.GeneratePDN": "Project.ExtendPowerStripes" }
},
"MACROS": {
  "RM_IHPSG13_1P_256x16_c2_bm_bist": {
    "instances": { "sram": { "location": [3.36, 3.78], "orientation": "FS" } },
    "gds": ["pdk_dir::libs.ref/sg13cmos5l_sram/gds/RM_IHPSG13_1P_256x16_c2_bm_bist.gds"],
    "lef": ["pdk_dir::libs.ref/sg13cmos5l_sram/lef/RM_IHPSG13_1P_256x16_c2_bm_bist.lef"],
    "lib": {
      "*_typ_*":  ["pdk_dir::libs.ref/sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x16_c2_bm_bist_typ_1p20V_25C.lib"],
      "*_fast_*": ["pdk_dir::libs.ref/sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x16_c2_bm_bist_fast_1p32V_m55C.lib"],
      "*_slow_*": ["pdk_dir::libs.ref/sg13cmos5l_sram/lib/RM_IHPSG13_1P_256x16_c2_bm_bist_slow_1p08V_125C.lib"]
    }
  }
},
"PDN_MACRO_CONNECTIONS": [
  "sram VPWR VGND VDD! VSS!",
  "sram VPWR VGND VDDARRAY! VSS!"
],
"PDN_CFG": "dir::pdn_cfg.tcl",
"EXTEND_STRIPES_SRAM_ARRAY_EVERY_OTHER": true,
"ERROR_ON_PDN_VIOLATIONS": 0, "RUN_MAGIC_DRC": 0, "ERROR_ON_ILLEGAL_OVERLAPS": 0,
"FP_PDN_VPITCH": 44.96, "FP_PDN_VWIDTH": 2.1, "FP_PDN_VSPACING": 3.52, "FP_PDN_VOFFSET": 6.15
```

## SRAM macros in the IHP PDK
Source: https://github.com/IHP-GmbH/IHP-Open-PDK/tree/main/ihp-sg13g2/libs.ref/sg13g2_sram/lef (GitHub contents API, main branch; the example says `sg13cmos5l_sram` is a link to `sg13g2_sram`). Whether the `ttihp27a` PDK revision matches main is unverified.

Single port (note the suffixes: not all are `c2_bm_bist`):
- 64x16_c2 (no bm_bist), 64x64_c2_bm_bist
- 256x8_c3, 256x16_c2, 256x32_c2, 256x48_c2, 256x64_c2
- 512x8_c3, 512x16_c2, 512x32_c2, 512x64_c2
- 1024x8_c2, 1024x16_c2, 1024x32_c2, 1024x64_c2
- 2048x32_c2, 2048x64_c2
- 4096x8_c3, 4096x16_c3
- 8192x32_c4 (no bm_bist)

All of the above except the exceptions noted are named `RM_IHPSG13_1P_<words>x<bits>_<c2|c3|c4>_bm_bist`. Exceptions with different names: `RM_IHPSG13_1P_64x16_c2`, `RM_IHPSG13_1P_8192x32_c4`; `_c3_bm_bist` for 256x8, 512x8, 4096x8, 4096x16.

Dual port: 2P_64x22_c2_bm_bist, 2P_64x32_c2, 2P_256x8, 2P_256x16, 2P_256x32, 2P_512x8, 2P_512x16, 2P_512x32, 2P_1024x16, 2P_1024x32 (all `_c2_bm_bist` except 64x32).

Not present: 1P 128-word sizes, 1P 2048x8/x16, 1P 4096x32/x64, 1P 8192x8/x16/x64. Re-check against the exact PDK used by CI before depending on a size.

## CI outcome
See the CI section below (updated after the push).

Run URLs (commit 1c75644):
- test: https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/48416527060 -> success (cocotb RTL test green)
- docs: https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/48416527054 -> success
- gds: https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/48416527142 -> in_progress at time of writing; the `precheck`, `gl_test`, `viewer` jobs start after it.

Pending (controller monitors the gds run):
- gds job conclusion: pending
- precheck: pending
- gl_test, viewer: pending
- total core area, utilization, macro footprint: pending: needs artifact access
- LibreLane version actually used: pending: needs job log access

## A3 (CI): Hardcaml fetch-loop stub with 256x32 SRAM macro at 8x4

Design: `hw/src/fetch_stub.ml` (Hardcaml v0.17.0, OCaml 5.2), generated `src/polyglot_core.v`, wrapper `src/tt_um_polyglot.v` (instance `core`). Timing and area proxy only, not the ISA. CLOCK_PERIOD 14 ns. LibreLane v3.1.0rc1 (as run by `ttihp27a`).

### Measured (commit 92172c7, gds run 48433606987)
- Die area 1,225,260 um2 (1724.16 x 710.64); core area 1,208,170 um2.
- Macro (256x32) 49,488.5 um2; stdcell area 34,535.3 um2; 1758 stdcells (289 sequential, 416 hold buffers, 527 timing-repair buffers).
- Instance utilization (macro + stdcell over core) 6.95 %; stdcell-only utilization 2.98 %. The rest of the 1.2 mm2 instance area is fill.
- Setup ws at 14 ns: slow 125C 5.267 ns, typ 7.876 ns, fast 8.929 ns. Hold ws: fast 0.113, typ 0.315, slow 0.649 ns. No violations.
- Fetch path (slow corner, post-PNR): `core.imem0/A_CLK -> A_DOUT[31]` (5.52 ns clk-to-Q) -> buf -> buf -> fanout buf -> a22oi -> dlygate (hold fix, 0.70 ns) -> o21ai -> dlygate (hold fix, 0.87 ns) -> `core.imem0/A_ADDR[7]`. Slack 5.716 ns at 14 ns, so about 8.39 ns derived at 16.67 ns (14 + 2.67). Worst fetch-path period is about 14 - 5.716 = 8.28 ns (about 120 MHz), mostly the macro clock-to-Q. 43 paths end at imem0.
- Worst overall setup path is `core.imem0 -> _1790_` (keep-alive logic flop D), slack 5.267 ns at 14 ns (8.0 ns derived at 16.67 ns), 5.45 ns clk-to-Q.
- Macro instance path: `core.imem0` (netlist name `\core.imem0`). Used verbatim in MACROS and PDN_MACRO_CONNECTIONS.

### IR drop
- Removing `RUN_IRDROP_REPORT: 0` fails: PSM-0043 shorted shapes on VPWR to `core.imem0` (Metal4, y 77.355-83.475 um, x pitch 22.48 um, e.g. x 7.62, 30.10, 244.33, 412.93 um), then PSM-0069 connectivity failed on VPWR. Run 48435674728.
- One fix tried: `EXTEND_STRIPES_SRAM_ARRAY_EVERY_OTHER: false`. Same PSM-0043/PSM-0069 (fewer warnings, still fails). Run 48436583161.
- Not tried: macro x/y offset to the 44.96 um stripe pitch plus 3.36, or FP_PDN_VOFFSET change. Restored `RUN_IRDROP_REPORT: 0` and the stripes option. Open item.

### CI runs
- hw (build, expect test, generated Verilog matches): https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/48433606737 success
- test (cocotb RTL): https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/48433606662 success
- gds, precheck, gl_test, viewer: https://github.com/xiuruichen/Jane-Street-ASIC/actions/runs/48433606987 all success
- IR drop attempts (gds failed as expected): 48435674728, 48436583161

### Notes
- Hardcaml `Reg_spec ~reset` is asynchronous (`posedge clk or posedge reset`); `~clear` is the synchronous one.
- IMEM startup: pc trace after run is `0 0 1 5 1 5 ...` (one startup cycle plus the nop at 0).
- Hold buffers (dlygate4sd3) add about 1.6 ns to the A_ADDR path; the real minimum period would shrink if the macro A_ADDR hold requirement were met another way.

## A4 (gate inputs)

Date 2026-12-09. Toolchain: yosys 0.71+220, PDK ihp-sg13cmos5l e73adb40 (`$PDK_ROOT=~/ttsetup/pdk`), LibreLane 3.1.0rc1 (Docker) unless stated.

### Part 1: engine area (one engine, ISA v1.1)
Source: `hw/area/engine_skeleton.v` (throwaway; area-dominant state and datapath, not bit-exact). Reproduce with `hw/area/synth.sh` (yosys `synth -flatten -top engine_skeleton; dfflibmap; abc -liberty; stat -liberty` against `sg13cmos5l_stdcell_typ_1p20V_25C.lib`; logs in `/tmp/area_*.log`).

| Variant | Cells | Flops | Area (um2) | Delta vs base |
|---|---|---|---|---|
| base (2 CRC banks, FIFO depth 4) | 7978 | 1061 | 121,009 | |
| `-DONE_BANK` (1 CRC bank) | 6862 | 893 | 104,722 | -16,287 (-13.5 %), 168 flops per bank |
| `-DFIFO_DEPTH=2` | 7666 | 927 | 110,376 | -10,633 (-8.8 %) for both FIFOs, 134 flops |

- Sequential share about 43 %. Every flop maps to `dfrbpq_1` (the lib has no enable flop, so enables become mux2/a21oi in front).
- Synth-to-final growth measured on the A3 stub: yosys 25,387 um2 -> final stdcell 34,535 um2 = x1.36 (hold buffers, timing repair, CTS, taps). Source: `runs/wokwi/06-yosys-synthesis/reports/stat.rpt` vs `final/metrics.json` of the A3 run. Use x1.36 for the post-PNR estimate: one engine ~165,000 um2.
- Caveats: the skeleton has no real control FSM beyond the decode, so treat the base number as a floor (+10..20 % likely). Yosys here uses a plain `abc -liberty` script (area-oriented, no timing constraint), not the LibreLane synth script; the FIFO-depth delta is 134 flops, not 128, because the 2-bit pointers and 3-bit count shrink slightly.

### Part 2: macro geometry
LEF SIZE from `$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_sram/lef/RM_IHPSG13_1P_<w>x32_c2_bm_bist.lef`:

| Macro | W x H (um) | Area (um2) |
|---|---|---|
| 256x32 | 416.64 x 118.78 | 49,488 |
| 512x32 | 416.64 x 191.34 | 79,720 |
| 1024x32 | 416.64 x 336.46 | 140,183 |
| 2048x32 | 416.64 x 626.70 | 261,112 |

- 8x4 die 1724.16 x 710.64 um (1,225,260 um2); core bbox (2.88, 3.78)-(1721.28, 706.86) = 1718.40 x 703.08 um, 1,208,173 um2. Source: `13-openroad-floorplan` log (`IFP-0101`), `final/metrics.json`.
- Placement rules: x = 3.36 + k * 44.96 (example `src/config.json` comment: "x = 3.36 puts the macro's power columns right under the PDN stripes"; stripes pitch `FP_PDN_VPITCH` 44.96 = 4 x 11.24 macro column pitch). Orientation N or FS (FS puts the pin edge up, N puts it down). Macro y on the 3.78 um row grid.
- Width limit: 416.64 um needs k step >= 10 (449.6 um; 9 steps = 404.6 overlaps). Columns at x = 3.36, 452.96, 902.56 end at 1319.2; a fourth column at 1352.16 ends at 1768.8 > 1721.28. So at most 3 macro columns; more macros must stack in y.
- Layout policy: IMEMs fill cols 0 and 1, bottom row FS at y 3.78 (pins up), then top row N flush to the top (pins down), leaving a logic channel between (465 um for 256x32 pairs; assumed minimum 60 um); DMEM in col 2 (top-N for 512/1024, bottom-FS for 2048). The strip right of col 2 (x 1319 to 1721, 402 um) is free for logic.
- Model: `hw/area/placement.py` (prints the table below). Stdcells = N x engine + 50,000 um2 host IF / crossbar / DMEM arbiter. "raw" = synth number; "xPAD" = x1.36 post-PNR. "std density in free area" = padded stdcell area / (core - macros), to compare with `PL_TARGET_DENSITY_PCT` 60.

core 1,208,173 um2; engine 121,009; PAD 1.36; host 50,000
| N | DMEM | macros um2 | std raw um2 | util raw % | std xPAD um2 | util xPAD % | std density in free area (xPAD) % | feasible | placement (x,y,orient) |
|---|---|---|---|---|---|---|---|---|---|
| 2 | 512x32 | 178,697 | 292,018 | 39.0 | 397,144 | 47.7 | 38.6 | yes | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.dmem (902.56, 514.08, N) |
| 2 | 1024x32 | 239,160 | 292,018 | 44.0 | 397,144 | 52.7 | 41.0 | yes | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.dmem (902.56, 366.66, N) |
| 2 | 2048x32 | 360,085 | 292,018 | 54.0 | 397,144 | 62.7 | 46.8 | yes | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.dmem (902.56, 3.78, FS) |
| 3 | 512x32 | 228,185 | 413,027 | 53.1 | 561,717 | 65.4 | 57.3 | yes | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.dmem (902.56, 514.08, N) |
| 3 | 1024x32 | 288,648 | 413,027 | 58.1 | 561,717 | 70.4 | 61.1 | density | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.dmem (902.56, 366.66, N) |
| 3 | 2048x32 | 409,574 | 413,027 | 68.1 | 561,717 | 80.4 | 70.3 | density | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.dmem (902.56, 3.78, FS) |
| 4 | 512x32 | 277,674 | 534,036 | 67.2 | 726,289 | 83.1 | 78.1 | density | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.imem3 (452.96, 585.90, N); core.dmem (902.56, 514.08, N) |
| 4 | 1024x32 | 338,137 | 534,036 | 72.2 | 726,289 | 88.1 | 83.5 | density | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.imem3 (452.96, 585.90, N); core.dmem (902.56, 366.66, N) |
| 4 | 2048x32 | 459,062 | 534,036 | 82.2 | 726,289 | 98.1 | 97.0 | density | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.imem3 (452.96, 585.90, N); core.dmem (902.56, 3.78, FS) |

Recommendation for the Dec 12 gate: N = 3 engines + DMEM 512x32 (2 KB). Padded instance utilization 65.4 %, padded stdcell density in the free area 57.3 % (inside the 60 % target). N = 3 + 1024x32 (4 KB) is 70.4 % / 61.1 %: viable only with `PL_TARGET_DENSITY_PCT` raised to about 65-70 (config.json notes say up to 80 worked for others). N = 4 is 83-98 % utilization and 78-97 % density: not realistic on this core. N = 2 + 2048x32 (62.7 % / 46.8 %) is the fallback if memory matters more than engines. Every feasible layout keeps macros on the stripe grid, FS or N, with no overlap; routing between macros and logic has not been tried in a harden. The skeleton is a floor (see caveats), so the real engine may be 10-20 % larger, which would push N = 3 + 512x32 toward 70 %.

### Part 3: IR drop (RUN_IRDROP_REPORT)
Scratch clone `~/scratch/sram-example` (TinyTapeout/ttihp-cmos5l-sram-example @ 15ac9bc, 2x2, 256x16 macro, cloned outside the repo), same `tt/` (tt-support-tools 213aaa9) and PDK.

| Run | Flow | Config | Result |
|---|---|---|---|
| U1 | LibreLane 3.1.0rc1 | example + `RUN_IRDROP_REPORT: 1` | FAIL: PSM-0043 shorted shape on VPWR to instance `sram` (7.620, 77.355)-(10.430, 83.475) Metal4 (+8 similar), then `PSM-0069 Check connectivity failed on VPWR` |
| U2 | LibreLane 3.1.0rc1 | example unmodified (default `RUN_IRDROP_REPORT` is true, `resolved.json`) | FAIL: same PSM-0043/PSM-0069 |
| U3 | LibreLane 3.1.0.dev4 (`~/ttsetup/venv-dev4`, image `ghcr.io/librelane/librelane:3.1.0.dev4`) | example + `RUN_IRDROP_REPORT: 1` | PASS, 5m26s total. PSM-0069 only a warning ("Grid check for VPWR failed", GeneratePDN step); IR step: "All shapes on net VPWR are connected". VPWR: total power 4.88e-04 W, avg IR drop 3.10e-06 V, worst 3.50e-05 V. VGND: avg 3.44e-06 V, worst 4.30e-05 V |
| P1 | LibreLane 3.1.0.dev4 | our 8x4 design (A3 stub, macro at (3.36, 3.78) FS), `RUN_IRDROP_REPORT: 1`, config restored afterwards | PASS (harden completed). VPWR: total power 2.89e-03 W, avg IR drop 2.79e-06 V, worst 1.20e-04 V (0.01 %). VGND: avg 2.81e-06 V, worst 1.22e-04 V. PSM-0069 only a warning; 94,577 power-grid violations (PSM-0038/0039) warned ("you may ignore these if LVS passes") |

Findings:
- Upstream, unmodified, also fails with the same PSM-0043/PSM-0069 on the version `ttihp27a` pins (3.1.0rc1), at the same y range as ours. So the cause is the flow/macro combination, not our die size or macro position. The example CI run 42110088562 (2026-11-05) used `librelane==3.1.0.dev4` and passed with the same worst-case numbers as U3, so the example passes in its own CI. What changed between dev4 and rc1 is unverified (rc1's IR step reports the PSM-0043 shorts and aborts; dev4's IR step reports all shapes connected).
- The dev4 numbers are weak evidence: the grid still has unconnected shapes (macro rails `sram/VDD!` unconnected per PSM-0039) and there is no `VSRC_LOC_FILES`. Read them as "no gross drop", not as signoff.
- Per the timebox rule (upstream fails): no config-fix attempts on our own design. Own harden attempts used: 1 (P1, a flow-version change). Upstream runs used: 3 (each about 2 min; U3 needed the dev4 image pull). Untried: patching `odb_stripes.py` so no VPWR Metal4 stripe touches the macro VDD!/VDDARRAY! shapes at y 77.4-83.5 (macro-local, not placement dependent). `FP_PDN_VOFFSET` or macro x offset cannot help: upstream uses the same values and still fails.
- Decision: `RUN_IRDROP_REPORT` stays 0 in `src/config.json` (CI flow is rc1). Draft question in `docs/research/ir-drop-question.md` (not sent). To get an IR report, use a separate venv with `librelane==3.1.0.dev4` and set the flag locally; do not commit it.

## A5: Dec 12 gate decision

Gate date Dec 12. Normative. Inputs: A3 and A4 above, `hw/area/placement.py`.

### HDL: Hardcaml. PASS
- Evidence: the A3 stub with the 256x32 macro hardens at 8x4 with precheck green and GL sim green (run 48433606987).
- The fetch path is SRAM CLK to Q, then next-PC, then `A_ADDR`. Its slack is 5.716 ns at 14 ns, i.e. 8.39 ns at 16.67 ns.

### Engine count: N_ENGINES = 3 (target)
`N_ENGINES` is a Hardcaml parameter.
- Density ruling: density is measured as stdcell density in the free (non-macro) area, which must stay <= 60 %. This replaces the plan's macro-inclusive 60 % formula, because macros do not consume placement density.
- Estimate for N = 3 with the 512x32 DMEM: 57 % at the skeleton floor, about 62 % at +10 % engine area and about 66-67 % at +20 % (engine area scaled, host IF unchanged).
- Fallback ladder, applied in order and frozen at the first full real-engine harden in Phase 2 (target Dec 18):
  1. FIFO depth 4 to 2. This saves about 4.4 points of density.
  2. Raise `PL_TARGET_DENSITY_PCT` to 65-70.
  3. N = 2.
- N = 4 is ruled out: 78-97 % density, and no 1P 128-word macro exists.

### Memories
- IMEM: a private `RM_IHPSG13_1P_256x32_c2_bm_bist` per engine.
- DMEM: one `RM_IHPSG13_1P_512x32_c2_bm_bist`. Fixed TDM slots (slot = cycle mod N). Ring base and size are host-configurable per engine and per direction, so one engine can own a 1518-byte frame buffer. 1024x32 is used only if density allows.

### Macro placement
At most 3 macro columns, at x = 3.36, 452.96 and 902.56 um. Stacked macros share an x. The full table is in "A4 (gate inputs)", Part 2 above (reproduce with `hw/area/placement.py`).

### IR drop
- `RUN_IRDROP_REPORT` stays 0.
- The failure is a LibreLane 3.1.0rc1 flow issue: the unmodified upstream TT SRAM example fails identically (A4 Part 3, runs U1 and U2).
- Rewritten gate criterion: the PSM unconnected and short lists are no worse than the upstream example on the same flow, the LVS step passes in the harden log, and precheck is green.
- A question is to be posted to the TT Discord (draft in `docs/research/ir-drop-question.md`). That is a PM action.

### Phase 2
A vertical slice: one engine, the SPI host, lockstep co-sim against `snapshot()`, and UART decoded by sigrok on the GL netlist. Replicate to N after that.

### Model follow-up done in A5
`EngineConfig.fifo_depth` (2 or 4, default 4) replaces the constant `FIFO_DEPTH`, so the ladder step 1 is a config change in the model and a parameter change in Hardcaml.


## FP (multi-macro floorplan)

Date 2026-12-10. Toolchain verified before the runs: LibreLane 3.1.0rc1 in `~/ttsetup/venv` (Docker image `ghcr.io/librelane/librelane:3.1.0rc1`), tt-support-tools `213aaa9`, PDK `e73adb40`, `CLOCK_PERIOD` 14. Spike code is on branch `fp-spike` (not merged): `src/fp_top.v` (3 engine skeletons, `imem0..2` = `RM_IHPSG13_1P_256x32_c2_bm_bist`, `dmem` = `RM_IHPSG13_1P_512x32_c2_bm_bist` with a slot = cycle mod 3 TDM port, 16-pin crossbar stub, byte-serial loader), `src/engine_skeleton.v` (A4 skeleton plus a `pc_next_o` output so the fetch loop is `A_DOUT -> next PC -> A_ADDR`), 4 macros in `MACROS` and `PDN_MACRO_CONNECTIONS` at the A4 coordinates: imem0 (3.36, 3.78) FS, imem1 (452.96, 3.78) FS, imem2 (3.36, 585.90) N, dmem (902.56, 514.08) N. RTL cocotb (fetch loop per engine, DMEM write then read back through the TDM port, uio_oe) passes. Observability: every engine output is OR-folded to 8 bits (about 900 bits per engine, an estimated 1-2 % of area), then registered.

### Verdict
**No configuration has completed the flow yet, so the N=3 gate question is open, not answered "no".** What was measured: N=3 + 512x32 (FIFO 4 and FIFO 2) ends global routing with Metal3 at 133-144 % and detailed routing aborts at its start (DRT-0218). N=2 + 512x32 (FIFO 2, all 4 macros kept) gets through global routing but was at 100k+ detailed-routing violations when I stopped it, and an N=2 run is the one pushed to CI (result below). The cause of the congestion is **not diagnosed**, and it does not track engine count the way A4's density model assumed: run 3 has only 36 % free-area density and still has Metal3 at 90 % with overflow. So there is no LVS result and no signoff STA from my local runs, and precheck and gl_test need a green gds job.

### Runs (3 hardens; one more attempt was lost to a host disk-full event, see Notes)
| Run | Design | Synth area (um2) | Flops | GPL util | Post-GRT stdcell (um2) / density in free area | Core util | GRT usage M2 / M3 / M4 / total | Result |
|---|---|---|---|---|---|---|---|---|
| 1 | N=3, FIFO 4, 2 CRC banks | 520,121 (39,348 cells, 9,774 buffers) | 3,278 | 59.6 % | 604,290 (45,685 cells) / **61.7 %** | 68.9 % | 94.5 / **143.9** / 68.9 / 107.3 % | GRT finished with congestion (15.5 min); DRT-0218 "Guide is not connected to design for net _13165_" |
| 2 | N=3, FIFO 2, registered outputs | 489,379 (9,329 buffers) | 2,892 | 56.3 % | 561,550 (43,187 cells) / **57.3 %** | 65.4 % | 95.1 / **133.3** / 69.2 / 103.3 % | same: GRT congestion (14 min), DRT-0218 on net `_05042_` |
| 3 | N=2 (engine 2 removed, imem2 kept), FIFO 2 | 301,009 (2,841 buffers) | 1,965 | 34.8 % | 356,842 (25,917 cells) / **36.4 %** | 48.4 % | 79.1 / 90.5 / 47.0 / 74.7 % | GRT finished with overflow (Total congestion 31,235); DRT started: 112,791 violations after pass 0, 124,656 in pass 1. I stopped it at pass 1, 30 % (violations 100,835 and falling). Not completed |

Density denominator: core 1,208,173 um2 minus macros 228,185 = 979,988 um2 (run 3 uses the same macros, imem2 is still there). A4 estimate for N=3 + 512x32: 57.3 % padded density, 65.4 % utilization. Measured run 1: 61.7 % / 68.9 %, run 2: 57.3 % / 65.4 %. So the density estimate was right for the FIFO 2 variant, but the routing capacity was not part of the A4 model.

Findings that change the model:
- LibreLane's synthesis (timing-driven abc at 14 ns) makes the engines larger than A4's plain `abc -liberty`: run 1 synth is 520k against the A4 raw estimate 413k (+26 %). The FIFO 4 to 2 delta matches A4 (31k for 3 engines, 10.4k each, vs 10.6k).
- 2 to 3 engines is not linear in synth area: 301k (N=2) to 489k (N=3, same FIFO 2), and buffers 2,841 to 9,329. The extra 188k per engine is well above the A4 110k. Not understood; treat any linear extrapolation with suspicion.
- Routability, not placement density, is what failed. Metal2-Metal4 only (`RT_MAX_LAYER` Metal4, no Metal1 routing), 4 macros blocking Metal1-4. Even N=2 at 36 % free-area density has Metal3 at 90 % with overflow. Cause not diagnosed (no congestion map: the databases were deleted for disk space). Unverified hypotheses, none tested: (a) the ExtendPowerStripes step logs "76 full-height stripes added over macro pin columns" plus rail via stacks; these run through the logic rows, take Metal2/Metal3/Metal4 tracks at every row, and scale with the macro count, not the engine count, which would fit N=2 still congesting; (b) pin-face congestion at the macro edges (about 80 signal pins per macro face); (c) long top-level nets between the three IMEM columns; (d) my OR-fold observability tree and `valid` gating (a harness artifact).

### Timing (mid-flow STA only, typical corner)
The flow only recomputes the typical corner after global placement, and signoff STA (all three corners) is after detailed routing, which never ran. The per-corner worst slack the flow reports for slow and fast in these runs is stale (from before placement) and is not meaningful; I do not report it.
- Run 1 (post-GRT, typ): setup ws -0.716 ns at `uio_out[6]`: `core.valid` fanout tree through the OR-fold to an output port. That is a harness artifact of the unregistered fold, fixed in run 2. Flop-to-flop worst +5.07 ns. Hold ws +0.18 ns.
- Run 2 (post-GRT, typ): setup ws +4.70 ns, hold +0.245 ns. Top 3 setup paths: `core.valid` (my instruction-valid gate, fanning out to the 32-bit instr AND of each engine through a chain of `fanoutNNNN` buf_1 cells) to engine flops, slacks 4.696, 4.725, 4.750 ns. The `imem*/A_DOUT` paths appear lower in the report; I did not extract their slack or check for a DMEM TDM path. So the critical path in this mid-flow STA is not the fetch loop; it is high-fanout decode, with large slack at 14 ns.
- Run 3 (post-GRT, typ): setup +2.77 ns, hold +0.24 ns.

### Power connectivity (the key result)
- GeneratePDN `Unconnected instance` list is identical in all three runs (same PDN, 4 macros): `imem0/VDD!`; `imem1/VDD!, VDDARRAY!, VSS!`; `imem2/VDD!, VDDARRAY!, VSS!`; `dmem/VDD!, VDDARRAY!, VSS!` (10 pins). The previous single-macro local run (A3-like stub; its directory was deleted, flow version not recorded) lists only `imem0/VDD!`. The upstream example scratch clone (`~/scratch/sram-example`, one macro `sram`, last run there is most likely the LibreLane 3.1.0.dev4 run; version not recorded in the run directory) also lists only `sram/VDD!`, with 94,577 power-grid violations; that count is not comparable to rc1 numbers. As in A3 these are expected at this step, because `Project.ExtendPowerStripes` runs after it. The same step also reports PSM-0069 on VPWR and VGND, as in A3 and the upstream example.
- `Project.ExtendPowerStripes` (step 22) handles all four instances, including the two N-oriented ones (`imem2` 19 VPWR / 19 VGND stripes, `dmem` 19 / 19), and prints no error.
- Power-grid violation count (step 31, "you may ignore these if LVS passes"): 12,002 (VPWR 6,151, VGND 5,851), same in all runs, against 13,999 in the single-macro local run. So the 4-macro grid is no worse than A3 by this metric.
- LVS: **not reached** (no run got past global routing into signoff). The gate criterion "LVS passes" is therefore unverified for 4 macros.

### Precheck and gl_test
Not obtained locally (no local precheck, and no final netlist). `fp-spike` (commit `251956a`, the N=2 run 3 design) is pushed and CI ran: `hw`, `test` and `docs` are green; the `gds` job (run 48485032064) was still running when this was written (about 75 minutes in, started 2026-12-10 06:09 UTC), so precheck and gl_test had not started. Result: see the follow-up note below if one was added.

### Decision input
- N=3 + 512x32 at the A4 skeleton did not route in either FIFO variant I tried; the root cause looks floorplan/PDN driven rather than engine driven (see hypotheses above), so a different floorplan or PDN stripe policy is as plausible a fix as removing an engine.
- `PL_TARGET_DENSITY_PCT` 65 was not tried: raising the target packs the cells tighter, and GPL routability mode had already raised its effective target to 0.62-0.65. It would make the Metal3 overflow worse. I used the third run on the next ladder step instead.
- N=2 + 512x32 + FIFO 2 gets through global routing, but its detailed routing was at 100k+ violations when I stopped it; not shown to close.
- Next experiments worth a run (not done, budget): (1) find the hot spots with the GRT congestion map on a kept database; (2) remove the OR-fold and the `valid` gating to see how much of the congestion is harness; (3) N=2 with FIFO 4 and one CRC bank to find a design that closes DRT and gives LVS, precheck and gl_test for 4 macros.

### Notes
- A first run-2 attempt was killed when the Windows host disk ran out of space (C: had 1.3 GB free): the WSL ext4 volume went I/O-error, Docker died, and I had to `wsl --shutdown`. The repo was intact. It was re-run from scratch and is the "run 2" above; it is not counted as a result.
- DRT-0218 happens at the start of detailed routing on a plain logic net (5 cells), so it follows from the unresolved global-routing overflow (`GRT_ALLOW_CONGESTION` 1 lets the flow continue with unrouted guides), not from a pin-access problem.

## FP2 (routability)

Date 2026-12-10. Same toolchain as FP: LibreLane 3.1.0rc1 (Docker image `ghcr.io/librelane/librelane:3.1.0rc1`), tt-support-tools `213aaa9`, PDK `e73adb40`. Spike code is on branch `fp2-spike` (not merged; based on `fp-spike`): `src/fp_top.v` (parameter `TINY`), `src/config.json`, plus spike-only LibreLane steps in `librelane_plugin_sram_pdn.py` (`Project.GlobalRoutingCongestion`, which is the stock global routing plus `-congestion_report_file`, and `Project.PlacementBlockage`, which adds hard placement blockages).

### Verdict
**No real-logic configuration closed detailed routing, and the cause is structural: Metal3 is the only horizontal signal layer and the N=3 skeleton engines need about as much of it as the router will give.** What was measured: tiny logic with all 4 macros closes completely (0 DRT violations, LVS clean, CI precheck and gl_test green). N=3 skeleton engines (616,000 um2 of stdcells, 63 % of the free area) end global routing with Metal3 at 95-100 % of the derated capacity in all three floorplans tried, and detailed routing ends pass 0 at 83,000-139,000 violations. Only Step 3b was followed beyond pass 0: 82,877, 44,234 and 37,856 violations after passes 0, 1 and 2 (-47 %, then -14 %). It was stalling well above 0 when I stopped it in pass 3; the other two runs were stopped at the start of pass 1. The macro floorplan changed the DRT pass-0 violation count by a factor of 1.7 (138,614 to 82,877) but did not change the picture: Metal3 usage stayed at 95-96 % and the best run stalled near 38,000 violations. The Metal3 demand per stdcell um2 is the thing to bring down.

What did **not** matter, with numbers: PDN stripes (the Metal3 capacity changed by 0.3 % when the stripe count changed by 20 %), the I/O corner (0.5-1.3 % of the overflow), and macro pin-face channels as a separate cause (9-12 % of the overflow in the column floorplan). Removing the harness OR-fold and the shared valid gate, together with the first floorplan change, cut the Metal3 demand from 303,019 (FP run 1) to 210,835 (Step 2), -30 %, and the global-routing wirelength from 5.43 m to 4.43 m, -18 %, at the same logic area. The split between the two changes was not measured: FP run 1's floorplan (three columns, imem2 over the I/O corner, no blockages) was not rerun with the new harness. Across the three new-harness floorplans the Metal3 demand stayed within 201,000-211,000 (5 %), so the floorplan probably explains little of the drop.

### Step 0: facts (read-only)
| Question | Answer | Source |
|---|---|---|
| Routing layers and pitch | Metal1 H, Metal2 V, Metal3 H, Metal4 V, all 0.42/0.48 um (GRT track pitch: M1 0.42, M2 0.48, M3 0.42, M4 0.48); TopMetal1 H at 3.28 um pitch; there is no Metal5 or TopMetal2 in sg13cmos5l | `sg13cmos5l_tech.lef` |
| Where RT_MAX_LAYER is set | `tt-support-tools/librelane_utils.py:27` sets `RT_MAX_LAYER` to `tech.project_top_metal_layer`, which is `"Metal4"` for `IHPCmos5lTech` in `tech.py`. The PDK default is TopMetal1; TT overrides it | tt-support-tools `213aaa9` |
| Is routing above Metal4 allowed for IHP? | **No.** `tech.py` docstring: "TopMetal1 is reserved for the chip-level power grid". The precheck layer list `valid_layers_ihp_sg13cmos5l` does not contain `TopMetal1.drawing` and the comment says Metal5/TopMetal2 do not exist in the process. So the Metal5 option in the FP2 brief does not exist | `tech.py`, `precheck/tech_data.py` |
| Why is Metal1 excluded? | The PDK's `libs.tech/librelane/config.tcl` sets `RT_MIN_LAYER Metal2`; GRT therefore reports 0 Metal1 resources. This is a PDK default, not a TT rule: `Metal1.drawing` is a valid precheck layer. Untested here | PDK `config.tcl:143` |
| Which layer carries the TT PDN? | Metal4 vertical stripes (2.1 um wide, 44.96 um pitch, `FP_PDN_*` in `src/config.json`), no horizontal straps (`FP_PDN_MULTILAYER` 0), Metal1 follow-pin rails; the macro's own power columns are on Metal4 too | `src/config.json`, `pdn_cfg.tcl` |
| SRAM macro pins | 186 signal pins, all on Metal2 (5 also touch Metal3), each a stub at y 0 to 0.26 um: on the **bottom** edge in orientation N and on the **top** edge in FS; 3 power pins (VDD!, VDDARRAY!, VSS!) on Metal4. Pin pitch is about 2.3 um over the 416.64 um long edge. About 110 of the 186 signal pins are tied constants in our use (A_BM 32, A_BIST_* 77, A_DLY) and still need a tie-cell net | `RM_IHPSG13_1P_*.lef` |
| What do the macro OBS cover? | Metal1: the whole footprint (one rect). Metal3: the whole footprint. Metal2: 1,379 small rects, about 3 % of the footprint. Metal4: the power columns (2.3 um wide every 11.24 um) plus small blocks. So vertical wires (Metal2/Metal4) can cross a macro; **horizontal wires cannot** (Metal3 capacity is exactly 0 inside every macro) | LEF OBS |
| `Project.ExtendPowerStripes` | **Not in tt-support-tools.** It is project code in this repo: `odb_stripes.py`, adapted from kdp1965's prism project, loaded by `librelane_plugin_sram_pdn.py`. Layer: Metal4 only (`EXTEND_STRIPES_LAYER`). Every stripe is drawn full core height; its own `tidy()` removes partial-height segments because the TT pin check rejects power port rects that stop short of the edges, so **limiting the extension to the macro footprint is not possible**. Options that exist: `EXTEND_STRIPES_SRAM_ARRAY_EVERY_OTHER` (on; adds 8 pairs per macro, 19 VPWR plus 19 VGND stripes per macro), `EXTEND_STRIPES_PIN_FACE_MARGIN` (3 um: no rail via stack within 3 um of a macro pin face), `EXTEND_STRIPES_CLEARANCE` | `odb_stripes.py`, `librelane_plugin_sram_pdn.py` |
| Tracks blocked per extended stripe | Metal4: the stripe (2.1 um) plus 2 x 0.24 um spacing plus half a wire each side is about 5-6 tracks of 0.48 um, over the full height. Metal2 and Metal3: each rail crossing gets a via stack with 2.1 x 0.44 um patches, so a stack takes about 5-6 Metal2 tracks over about 1 um and about 2-3 Metal3 tracks over about 2.6 um; one stack per same-net rail, about every 7.56 um | computed from the LEF rules and `odb_stripes.py` |
| Does the stripe count matter? | **Little.** Metal3 derated resource 211,212 (48 + 48 stripes), 210,621 (58 + 58 stripes), 210,610 (FP, more); Metal4 166,175, 155,988, 146,579. A 20 % change in stripe count moves Metal3 by 0.3 % and Metal4 by 6 %, and Metal4 is only 44-47 % used | GRT logs |
| GRT adjustment | `GRT_ADJUSTMENT` 0.3 is the LibreLane default (`steps/common.py`); neither TT nor the PDK sets it (the PDK only sets `GRT_LAYER_ADJUSTMENTS` to 0). GRT logs "Global adjustment: 30%" and the derate table shows 33.7 % per layer. It is not a precheck setting. Lowering it only changes what GRT believes: detailed routing is the real test | `resolved.json`, GRT log |
| Which corner do the resizer steps see? | One. `common/io.tcl:210-220` defines and reads only `_CURRENT_CORNER_NAME` (the default typical corner) for every OpenROAD step; the other corners are only checked in the STA steps. This is why Step 1's slow-corner violation (-1.60 ns) was not repaired while the typical corner had +4.23 ns | LibreLane `io.tcl` |

### Runs
Step 1: tiny stubs (one PC register and a one-entry TX register per engine) with all 4 macros. Steps 2, 3a, 3b: three `engine_skeleton` instances (FIFO depth 4, 2 CRC banks, the realistic target of FP run 1), `NE = 3`. The harness change in Steps 2-3b: no global OR-fold, no shared `valid` gate; each engine contributes `pc`, its 16 pin outputs, the TX FIFO head and a 4-bit hash register of its state words. Pruning check with yosys (flatten): 3,305 flops against 3,278 for FP run 1; LibreLane synthesis area 529,259 um2 against 520,121 for FP run 1 (+1.8 %), so the engines are not optimized away. All runs: `CLOCK_PERIOD` 14 (Step 1's CI run used 20), target density 60.

Floorplans (core x 2.88-1721.28, y 3.78-706.86; macro sizes 416.64 x 118.78 (imem) and 416.64 x 191.34 (dmem); all x on the stripe grid 3.36 + k x 44.96):
- **Column** (Steps 1, 2, 3a): all four macros at x = 1262.24, right of the I/O pins (the 43 I/O pins are all on the top edge at x 29-191, so the top-left corner must stay free). Bottom to top: imem0 FS y 3.78, imem1 N y 192.78, imem2 FS y 325.08, dmem N y 514.08. Two 70 um pin-face channels (imem0|imem1 and imem2|dmem) and a 13.5 um back-to-back gap. A column at x = 3.36 would bury the I/O corner. A 4-wide row does not fit on the stripe grid, and the grid leaves a 42 um dead-end sliver right of the column (x 1678.88 to 1721.28).
- **Bay** (Step 3b): two columns at x = 812.64 and 1262.24. Bottom row (FS, pins up): imem0, imem1 at y 3.78. Top row (N, pins down): imem2 at y 585.9, dmem at y 514.08. All four pin faces open into one 390 um tall bay; the 33 um slots between the columns and the sliver are blocked for placement.

| Run | Design | Floorplan | Stdcell um2 (cells) | GRT wirelength um | GRT usage M2 / M3 / M4 / total | GRT total overflow | DRT | LVS | Slack |
|---|---|---|---|---|---|---|---|---|---|
| 1 | tiny stubs | column | 37,239 (2,638) | 296,272 (final 228,636) | 7.2 / 9.0 / 1.4 / 6.2 % | 152 | **0 violations, complete** | clean (netgen: circuits match uniquely) | slow **-1.60**, typ +4.23, fast +7.84 ns; hold +0.65 / +0.31 / +0.07 (14 ns). CI at 20 ns green |
| 2 | N=3 skeleton, new harness | column | 615,969 (46,214) | 4,433,284 | 89.1 / **99.8** / 44.4 / 79.7 % | 26,078 | pass 0: **138,614**; stopped in pass 1 | not reached | mid-flow typ setup +3.84, hold +0.20 |
| 3a | Step 2 + sliver blockage | column | 615,733 (46,209) | 4,306,485 | 87.1 / **95.4** / 43.6 / 77.1 % | 19,581 | pass 0: **110,862**; stopped in pass 1 | not reached | mid-flow typ +3.72, hold +0.17 |
| 3b | Step 3a + bay floorplan + slot blockages | bay | 618,132 (46,332) | 4,274,956 | 87.1 / **96.1** / 46.5 / 78.8 % | 19,199 | passes 0 / 1 / 2: **82,877 / 44,234 / 37,856**; stopped in pass 3 (stalling) | not reached | mid-flow typ +4.48, hold **-0.03** |
| FP run 1 (old harness) | N=3 | 3 columns | 604,290 (45,685) | 5,431,694 | 94.5 / **143.9** / 68.9 / 107.3 % | 106,610 | aborted at start (DRT-0218) | n/a | n/a |

Power connectivity (Step 1, the 4-macro gate): `GeneratePDN` lists 12 unconnected instance pins, VDD!, VDDARRAY! and VSS! of each of the 4 macros, the expected state before `ExtendPowerStripes`, which then connects all four (19 + 19 stripes each, "moved" offsets identical to the single-macro runs). Power-grid violations: **424** (12,002 in FP's three-column floorplan, 13,999 in A3's single-macro run); Step 3b also gives 424. LVS: netgen "Circuits match uniquely" (2,646 devices and 2,750 nets on both sides). Magic illegal-overlap check reports 192, accepted by `ERROR_ON_ILLEGAL_OVERLAPS` 0 as in A3. **CI (commit `1ec7542`, `CLOCK_PERIOD` 20): gds, precheck and gl_test all green.** The first commit (`4fecca8`, 14 ns) failed the slow-corner setup check: the fetch loop (A_DOUT clock-to-Q 5.3 ns, then three weak gates driving 0.19-0.26 pF nets to A_ADDR) was -1.60 ns, and the resizer never saw it because it only reads the typical corner (+4.23 ns).

### Hotspot classification (from `-congestion_report_file`, summed overflow in gcells of 7.2 um)
| Class | Step 2 (column) | Step 3a (column + sliver blocked) | Step 3b (bay) |
|---|---|---|---|
| Inside a macro footprint (capacity 0) | 14,475 (55.5 %) | 9,403 (48.0 %) | 7,342 (38.2 %) |
| Pin-face channels (column floorplan) | 3,137 (12.0 %) | 1,807 (9.2 %) | n/a |
| The bay (cap > 0, between the macro rows) | n/a | n/a | 9,567 (49.8 %) |
| Logic region left of the macros | 7,593 (29.1 %) | 7,766 (39.7 %) | 1,637 (8.5 %) |
| Back-gap, column edges, flanks, slots | 745 (2.9 %) | 465 (2.4 %) | 398 (2.1 %) |
| I/O corner (top left) | 128 (0.5 %) | 140 (0.7 %) | 255 (1.3 %) |
| Total | 26,078 | 19,581 | 19,199 |

What the numbers say:
- **The overflow inside macros is an outlet, not a cause.** Those gcells have capacity 0 on Metal3, so no wire should be there. The nets involved (349 in Step 2, 281 in 3a, 139 in 3b) are ordinary logic nets with no macro pin on them, for example in 3b a 3-pin net from (325, 573) to (1446, 493) that GRT routed at y = 637 through imem2 because every Metal3 gcell on the direct path was already at 12 wires for a capacity of 11. They sit in the macros because the rest of Metal3 is full. The 42 um sliver was real (Step 2: 52 % of the crossing weight were nets from the logic to cells in the sliver) and blocking it cut the overflow by 25 %, but the crossings came back as soon as the channels saturated.
- The overflow is spread along a band at x = 800-1000 (and 1200-1500 in the column floorplans), tile after tile at capacity 11, usage 12. In 3a the band is left of the macros, in 3b it is the bay mouth, and in both it sits at x = 800-1000, which is independent of where the macros are. That points at the logic, not the floorplan. The nets in the logic region are ordinary ones (degree 2-10), and 63 % of the overflow hits are on nets with a half-perimeter wirelength over 200 um (Step 2).
- The macro-crossing overflow is not at the pin faces: only 11-16 % of it lies within 16 um of a pin face.
- The I/O corner is not a factor (0.5-1.3 %).
- Net names are anonymized after synthesis, so overflow could not be attributed per engine or per module. Area per module (yosys hierarchical synthesis with `abc -liberty` on the typical library, area-oriented, so about 25 % below LibreLane's timing-driven 529,259 um2): one engine is 121,137 um2 = `engine_skeleton` own logic 60,820 (50 %) + 2 x `crc_bank` 15,856 + 2 x `fifo32` 10,631 + `line_tx` 3,776 + `line_rx` 3,567; three engines are 363,400 um2 and the shared `fp_top` logic (loader, TDM port, crossbar, hash registers) is 38,275 um2; total 401,687 um2. The engine's own 60,820 um2 holds the ALU, shifters, decode and muxes (5,003 of the 22,524 flat generic cells are `$_MUX_`): the shifters are the candidate, not proven.

### Why it cannot close without changing the logic or the layer budget
- Metal3 is the only horizontal signal layer: Metal1 is outside the router (PDK `RT_MIN_LAYER`), Metal5 does not exist, TopMetal1 is reserved. Horizontal capacity (derated, from the GRT table) is 210,600 units against 321,000 for the two vertical layers, but the demand is isotropic: 202,000 on Metal3 and 217,000 on Metal2 + Metal4 in Step 3b. So Metal3 is at 96 % while the vertical layers are at 87 % (Metal2) and 47 % (Metal4).
- The derating is 33.7 % on every layer, so 96 % of the derated capacity is about 64 % of the raw track count (Metal3 raw 318,611 in the 3b GRT table, demand 202,370). That is why detailed routing gets guides at all, and why Step 1 (Metal3 at 9 %) closes with 0 violations.
- Floorplan can only move the overflow around. Three floorplans on the same logic: overflow 26,078 / 19,581 / 19,199 and DRT pass-0 violations 138,614 / 110,862 / 82,877, with Metal3 at 99.8 / 95.4 / 96.1 %.
- Metal3 demand is about 0.33 units per stdcell um2 (202,370 / 615,733 to 618,132 in 3a and 3b). For the free-area density this is 63 % at N=3 + 512x32. N=2 (FP run 3: 357,000 um2, 36 % density, old harness) had Metal3 at 90.5 %, so the harness-fixed N=2 is an open measurement, not something this task established.

### Recommendation
1. **Macro floorplan rules** (use these whatever else changes):
   - Keep the top-left corner free (the 43 I/O pins are on the top edge at x 29-191).
   - Put macros on the stripe grid, FS in the bottom row (pins up) and N in the top row (pins down) so that all four pin faces open into one bay. This was better than the column at pass 0 (82,877 against 110,862 and 138,614 violations) and keeps the channels at the width of the whole bay (390 um) instead of 70 um.
   - Block placement over every dead end the stripe grid leaves: the 42 um sliver right of the column at x = 1262.24 + 416.64 and any gap between macro columns that is narrower than about 40 um (`FP2_PLACEMENT_BLOCKAGES`, hard blockages from `Project.PlacementBlockage`). Cells there can only reach the rest of the logic across macros, where Metal3 capacity is 0.
   - Never rotate an SRAM macro (E/W): its Metal4 power columns would run horizontal and `ExtendPowerStripes` cannot reach them.
2. **Routing settings.** Keep `RT_MAX_LAYER` Metal4 (nothing above is allowed). Not tested, in order of expected effect: (a) `RT_MIN_LAYER` Metal1, a second horizontal layer; it is a PDK default and not a TT rule, but cell pins and rails are on Metal1, so it needs a trial; (b) `GRT_ADJUSTMENT` 0.15, 21 % more derated capacity; it changes what GRT believes, so only detailed routing can confirm it; (c) timing margin: the resizer sees only the typical corner, so a path that shows +4.2 ns typical can be -1.6 ns on the slow corner (one measured path; plan for roughly 6 ns of typical slack at 14 ns until measured otherwise). The PDN stripe options are not levers (capacity moved 0.3 %).
3. **Max routable logic.** No real-logic configuration closed, so this is an extrapolation and not a measurement. With 0.33 Metal3 units per stdcell um2 and 210,600 units of derated capacity, 80 % usage is about 510,000 um2 of stdcells and 70 % is about 450,000 um2 (N = 2.2 to 2.5 skeleton engines at 205,000 um2 each, which is 616,000 / 3 and includes the shared logic). A two-point fit including Step 1 (19,022 units at 37,239 um2) gives slope 0.316 and a fixed overhead of about 7,000 units, and lands at the same 510,000 um2 for 80 %. The 70-80 % threshold is an assumption: the only measured points are 9 % (closes, DRT 0) and 95-100 % (does not close at pass 0: 83,000-139,000 violations), plus FP run 3's 90.5 % (not closed either, old harness).
4. **RTL**, for the later task: the lever is demand per um2, not area. The engine's own logic is half of an engine (60,820 of 121,137 um2) and holds the shifters and wide muxes: try one shared shifter per engine instead of per-operand barrel shifters; verify per module with a hierarchy-preserving synthesis (net names are anonymous after flattening, so overflow cannot be attributed to a module today).
5. **Timing**: with the macros 400-1300 um from the I/O pins the fetch loop needs the resizer to see the slow corner, or a pipeline register on `A_ADDR`; Step 1 shows -1.60 ns on the slow corner at 14 ns with +4.23 ns on the typical corner.

### Not done / caveats
- Steps 2 and 3a were stopped at the start of pass 1 and Step 3b after pass 2 (pass 0 takes about 55 minutes, later passes about 25). Pass 0 counts are not final counts. Step 3b's counts fell -47 % and then -14 %, which does not look like converging to 0, but that is a trend from three points and not a proof.
- `GRT_ADJUSTMENT` 0.15, `RT_MIN_LAYER` Metal1 and cell padding were not run (the 4 hardens of the budget went to Steps 1, 2, 3a and 3b). Combining 0.15 with the 3b floorplan change was rejected because GRT overflow and usage measured against different adjusted capacities are not comparable between runs.
- The Step 2 harness change and floorplan change were made together and the split was not measured (see the Verdict).
- Step 3b's mid-flow typical hold slack is -0.03 ns (no post-GRT hold repair in this flow); not closed.

### Commits and run data
- `fp2-spike`: `4fecca8` (Step 1), `1ec7542` (Step 1, `CLOCK_PERIOD` 20, CI green), `0afdf84` (Step 2), `9111495`, `f14b2c1` (3a), `07b9940` (3b). No `Co-Authored-By` trailers.
- Local run data (not committed): `~/fpwork/keep_s1`, `keep_s2`, `keep_s3a`, `s3b.log`, and the congestion reports in `keep_*/`.

## R0 (lean engine)

Date 2026-12-10. Toolchain as in A4 (yosys 0.71+220, PDK e73adb40, `sg13cmos5l_stdcell_typ_1p20V_25C.lib`). Reproduce with `hw/area/r0.sh` (yosys `synth` **without** `-flatten`, `dfflibmap`, `abc -liberty`, `stat -json`; JSON in `/tmp/r0_*.json`; the table is built by `hw/area/r0_table.py` through the parser in `scripts/area_budget.py`). Source: the A4 skeleton `hw/area/engine_skeleton.v` with new `-D` variants. The method matches FP2: the baseline reproduces the FP2 breakdown (engine own 60.7k, 2 x crc_bank 15.9k, 2 x fifo32 10.6k, line tx/rx 3.8k + 3.5k) and the flat A4 total (121,009 flat vs 120,996 hierarchical).

All areas are um2 per engine, yosys typical corner. "Engine own" is the engine module without its submodules (it holds X/Y/ISR/OSR, config, shifters, ALU, divider, conditions, pin mux). Total = own + 2 x crc_bank + 2 x fifo32 + line_tx + line_rx.

| Variant | Defines | engine own | crc_bank (each) | fifo32 (each) | line tx / rx | Per-engine total | vs base |
|---|---|---|---|---|---|---|---|
| base | none | 60,668 | 15,884 | 10,631 | 3,753 / 3,547 | **120,996** | |
| noxy | `NO_XY` | 56,533 | 15,884 | 10,643 | 3,753 / 3,547 | 116,886 | -4,110 |
| shift | `SHARED_SHIFT` | 52,884 | 15,884 | 10,643 | 3,753 / 3,547 | 113,237 | -7,759 |
| shift_ro | `SHARED_SHIFT_RO` | 49,968 | 15,884 | 10,643 | 3,753 / 3,547 | 110,322 | -10,674 |
| crc_lean | `CRC_LEAN` | 63,710 | 14,834 | 10,643 | 3,753 / 3,527 | 121,944 | +948 |
| crc_nores | `CRC_LEAN CRC_NORES` | 63,710 | 12,005 | 10,643 | 3,753 / 3,527 | 116,287 | -4,709 |
| div_lean | `DIV_LEAN` | 60,543 | 15,884 | 10,631 | 3,753 / 3,547 | 120,871 | -125 |
| fifo2 | `FIFO_DEPTH=2` | 60,668 | 15,884 | 5,443 | 3,753 / 3,547 | 110,622 | -10,374 |
| latch_crc | `LATCH_CRC` | 60,618 | 10,457 | 10,631 | 3,753 / 3,527 | 110,072 | -10,924 |
| latch_fifo | `LATCH_FIFO` | 60,788 | 15,884 | 5,591 | 3,753 / 3,527 | 111,018 | -9,978 |
| **lean** | `SHARED_SHIFT_RO` | 49,968 | 15,884 | 10,643 | 3,753 / 3,547 | **110,322** | -10,674 |
| lean_f2 | lean + `FIFO_DEPTH=2` | 49,934 | 15,884 | 5,443 | 3,753 / 3,547 | 99,887 | -21,109 |
| lean_latch | lean + `LATCH_CRC LATCH_FIFO` | 50,115 | 10,388 | 5,591 | 3,753 / 3,527 | 89,353 | -31,643 |
| lean_f2_latch | lean_f2 + latches | 50,133 | 10,388 | 3,123 | 3,753 / 3,527 | 84,434 | -36,562 |

### What each variant is
- **noxy.** The A4 skeleton predates ISA v1.1 and has X/Y shifters ("op 1") that no instruction needs: op 1 is WAIT, and the ISA has no shift of X or Y. Removing them is a correction of the baseline, not an optimization. It is its own row so the shifter win is not overstated.
- **Only one shift per instruction** (isa.md: IN, OUT, JTAB, MOV REV). IN shifts ISR, OUT shifts OSR, JTAB extracts ISR bits, MOV REV is wiring. Autopush runs after the IN and autopull before the OUT, neither is a second shift in the same instruction. So one datapath serves both.
- **shift.** One shared `shf` instance for ISR and OSR, selected by op. **shift_ro** is one right-only 64-to-32 funnel shifter; left shifts reverse the two inputs and the result (rev, shift right, rev). The reversal costs about 96 mux2 and saves a second direction in the barrel, a net -2.9k over shift.
- **Not modeled** (the skeleton is a floor, as A4 said): the OUT value extraction (the OUT-left value is the high half of the same funnel result, free; OUT-right is a mask), the IN src and PINS rotate by base, JTAB's ISR field, MOV. Add +10..20 % for them and for the control FSM.
- **crc_lean** (left-justified CRC banks: tap fixed at bit 31, no width mask, no 32:1 tap mux): bank -1,050 each, but host/CFG data is right-aligned, so one per-engine aligner (a 32-bit barrel left shifter on the bank config write path, +3,050) is needed. Net **+948**, a loss. It also changes host.md (raw upper bits above `width` are no longer read back as written; `width` must be written before the other CRC registers; IN CRC and the readback need re-alignment). Rejected.
- **crc_nores** (informational, residue removed so CRC_OK is `crc == 0`): bank -2,829 each vs crc_lean. `residue` is any-poly (CRC_OK compares to a host-chosen residue; CRC32 and CRC16-USB need different non-zero residues) and cannot be derived, so it stays. Not recommended.
- The CRC premise "bit-serial vs the current one" does not apply: the existing bank is already bit-serial (one bit per `step`). The only structural alternative is the left-justified form above.
- **div_lean** (one subtract for both the compare and the update): -125, noise. Not worth a spec risk.
- **fifo2.** FIFO depth 2 vs 4: -5.2k per FIFO, -10.4k per engine (measured only; the depth ruling is unchanged, and `fifo_depth` stays a build-time parameter).
- **latch_crc / latch_fifo** (informational upper bound, **not recommended without a dedicated spike**): the 168 flops of each CRC bank (all the host-written parameters) and the FIFO storage words as level-sensitive latches `dlhq_1` (30.8 um2) or `dlhrq_1` (27.2 um2) instead of `dfrbpq_1` (49.0 um2) plus an enable mux. The lib has no enable flop, so each flop bit costs about 49 + 18 (mux2) + 6 (reset gate); a latch bit about 27-31. The cost is timing and test risk: yosys maps them (`dfflibmap` finds dlhq, dlhrq), but STA of latch loops and clock-gating, the gate-level cocotb flow, the Verilator co-sim (latches need the enable race handled) and precheck have not been exercised on this flow.

### Per-engine total vs the budgets (≤130k at N=2, ≤90k at N=3)
The skeleton is a floor: +10..20 % for the unmodeled logic is likely (see Caveats in A4), so compare `total x 1.15` to the budget.

| Variant | Total | x1.15 | N=2 (≤130k) | N=3 (≤90k) |
|---|---|---|---|---|
| base | 120,996 | 139k | over | over |
| lean | 110,322 | 127k | fits, 3k margin | over |
| lean_f2 | 99,887 | 115k | fits, 15k margin | over |
| lean_latch | 89,353 | 103k | fits | over by 13k |
| lean_f2_latch | 84,434 | 97k | fits | over by 7k |

### Recommendation (which structures the RTL must use)
1. **One shared right-only funnel shifter** for IN/OUT and the JTAB field (reverse-in, shift, reverse-out, with a direction mux). No X/Y shifter exists. This is the cheapest ISA-exact structure: -10.7k per engine. Required.
2. **CRC banks: keep the current structure** (width, poly, init, xorout, residue, refin, refout per bank, right-aligned, raw readback). Do not left-justify (it loses to its aligner), do not drop residue. Registers are host-read, so none can go.
3. **FIFO depth stays a build parameter, default 4** as ruled. Depth 2 is the reserve lever (-10.4k per engine) if a post-R3 budget check goes over.
4. **N=2 baseline fits with lean (shared shifter) alone, with 3k margin on the +15 % estimate and 15k at depth 2.** The N=3 budget (≤90k) is **not reachable** with these structural cuts: even lean + depth 2 + latch storage totals 84-89k, or 97-103k with the +15 % growth. N=3 stays a stretch that needs a further spike (latch storage, shared CRC datapath) after the vertical slice. This is for the PM/judge, not decided here.
5. Config storage as latches is the only large untapped lever (-20.9k per engine for CRC plus FIFO storage), with timing/test risk; propose a 1-day spike after R7, tracked in the risk register.

## FP3 (go/no-go)

Date 2026-12-10. Branch `fp3-spike` (from `fp2-spike` `07b9940`), flow LibreLane 3.1.0rc1, 8x4 tile, bay floorplan from FP2. **Verdict: N=2 with the lean engine (R0 baseline: one shared right-only funnel shifter, no X/Y shifters, FIFO depth 2) routes (DRT 0, LVS clean) and meets timing at 60 MHz (slow corner +0.03 ns at 16.67 ns, re-timed on the final SPEF). N=3 was not run: R0 showed it is unreachable.** The flow checker needs a longer clock to pass by itself, see "Clock" below.

### Design under test
`src/fp_top.v` NE=2: `imem0` (812.64, 3.78) FS, `imem1` (1262.24, 3.78) FS, `dmem` 512x32 (1262.24, 514.08) N; two `engine_skeleton` (2 CRC banks, local observability only), TDM DMEM slot = cycle mod 2. Placement blockages: sliver right of the macros (1678.88 to the core edge) and the bottom slot (1229.28 to 1262.24, y up to 122.56); harden 2 onward also the top slot (1229.28 to 1262.24, y 585.9 to 706.86). Harden 1 and 2 use the R0 baseline engine of FP2 (121k um2 yosys estimate); hardens 3 to 5 use `hw/area/engine_skeleton.v` of main `ab32f3e` with `SHARED_SHIFT_RO` and `FIFO_DEPTH 2` plus the `pc_next_o` output of the spike harness.

### Per-harden table
| | H1 | H2 | H3 | H4 | H5 |
|---|---|---|---|---|---|
| Engine | baseline (shifters, FIFO 4) | same | lean + FIFO 2 | lean + FIFO 2 | lean + FIFO 2 |
| Routing layers | M2-M4 | **M1-M4** | M2-M4 | M2-M4 | M2-M4 |
| GRT_ADJUSTMENT | 0.3 | 0.15 | 0.15 | 0.15 | 0.15 |
| Post-GRT resizer / design repair | resizer on | both on | both on | both on | both on |
| Setup / hold slack margins | default | hold 0.15 | hold 0.15, setup 0.5 | same | same |
| CLOCK_PERIOD (flow) | 16.67 | 16.67 | 16.67 | 15.5 | 17.2 |
| Stdcell um2 (final) | 389,123 | 392,224 | 337,223 | 337,159 | 337,223 |
| GRT usage M1 / M2 / M3 / M4 | 0 / 53 / 58 / 19 % | 14 / 37 / 41 / 6 % | 0 / 33 / 37 / 2.5 % | same as H3 | same as H3 |
| GRT overflow (sum) | about 1.7k (M3 1,566 to 1,686) | 0 | 0 | 0 | 0 |
| DRT passes (violations) | 22.5k, 12.2k, 10.7k, 1.4k, then stalled at 700 to 1,000 for 60 passes | 22.7k, 12.6k, 11.7k, 681, 102, 24, 1, 1, 0 | 17.7k, 11.5k, 11.0k, 323, 3, 3, 0 | same | same |
| DRT final | **1,941 errors** | 0 | 0 | 0 | 0 |
| LVS | 15 errors | **3,882 errors** | clean | clean | clean |
| Slow-corner setup at flow period | -3.19 | -0.79 | -0.295 | -1.14 (at 15.5) | +0.235 (at 17.2) |
| Typ / fast setup | +4.29 / +8.68 | +5.83 / +9.70 | +6.11 / +9.85 | +5.14 / +8.80 | +6.64 / +10.38 |
| Hold slow / typ / fast | 0.63 / 0.23 / **-0.055** | 0.71 / 0.36 / 0.155 | 0.70 / 0.34 / 0.143 | 0.70 / 0.34 / 0.143 | 0.70 / 0.34 / 0.143 |
| Power-grid violations | n/a | 318 | 318 | 318 | 318 |
| Result | fail (DRC, LVS, setup, hold) | fail (LVS, setup) | fail (setup -0.295) | fail at 15.5 (setup); **+0.03 at 16.67 re-timed** | **flow passes** |
| CI gds / precheck / gl_test | not pushed | not pushed | not pushed | gds failed (setup at 15.5) | running when written (see FP3 follow-up) |

Runs 1 to 5 took about 5 to 6 h each (DRT dominates, 1 to 2 min per pass after pass 3, about 10 min per pass with Metal1).

### Findings
- **The first-order problem was routing, and two cheap things fixed it.** GRT_ADJUSTMENT 0.3 to 0.15 raises M3 capacity from 221k to 275k tracks; with the 14 % smaller lean engine (final stdcell 389k to 337k um2, M3 usage 58 % to 37 %) global routing has zero overflow and DRT converges to 0 in 7 passes. The baseline engine at adjustment 0.3 (H1) ends with 1,941 DRC errors after 64 passes (it stalls at 700 to 1,000 from pass 4 on).
- **H1 DRC hotspot:** 1,801 of 1,941 errors are Metal4 shorts, 1,871 of all errors are shorts: 765 against `core.dmem` (a signal on Metal4 inside the dmem footprint column x 1262 to 1266, y 590 to 604 and below), 924 against VPWR/VGND Metal4 stripes. All of them lie in x 1200 to 1700, y 500 to 700 (the left edge and top of dmem, where the glue logic sits in the free top-left corner and has to reach dmem's pins; 443 in the single 100x100 um bin at x 1500, y 600). Fix that worked: blockage over the top slot (x 1229 to 1262, y 585.9 to 706.86) plus the capacity of GRT 0.15.
- **Metal1 as a routing layer (RT_MIN_LAYER Metal1) is not usable:** H2 closes DRT (0 violations, overflow 0, M1 14 % used) but **LVS fails with 3,882 errors**. In the extracted netlist `clk` is merged with VDD/VSS (netgen: every cell's VDD/VSS pins appear on net `clk`), i.e. a real short that DRT does not see. The likely cause is Metal1 pin access to the SRAM macros' Metal2 pin stubs: a V1 plus Metal1 landing pad overlaps the macro's own Metal1 inside its footprint (the LEF abstract has an OBS there, the GDS has real shapes, and magic extracts the GDS). Not diagnosed further. Precheck acceptance was therefore not tested. Without Metal1 DRT also closes, so the lever is not needed at this size.
- **Placement regions:** LibreLane rc1 OpenROAD (26.4) global placement honours ODB regions (`dbRegion` + `dbGroup`, "Initialize Region" per group), but everything outside the fences becomes the top-level region (a fence set covering the whole die gives GPL-0301 utilization 173 %). The detailed-placement legalizer (negotiation legalizer) then leaves cells off-row next to the macros (DPL-0033 "Placed in rows check failed", 5 to 15 cells, always at x 1230 to 1265 beside imem1 and dmem), with fences over whole macros, with a bay-only fence and with extra blockages (4 attempts). Without fences the same cells legalize. Using fences needs the engine hierarchy kept in synthesis (`keep_hierarchy` on `engine_skeleton`: after flatten the cells have anonymous names). Fences were dropped; nothing in the results depends on them. The code is kept (`FP3_FENCES`, `odb_blockage.py --fence`).
- **Resizer corners (rc1):** the post-GPL design repair, CTS and post-CTS timing steps already load all three STA corners (`RSZ_CORNERS` and `CTS_CORNERS` default to `STA_CORNERS`; `PNR_CORNERS` default is the typical corner only: global placement, global routing and the two STA steps use it). The post-GRT steps are off by default (`RUN_POST_GRT_RESIZER_TIMING`, `RUN_POST_GRT_DESIGN_REPAIR`); both were on from H1 on. Hold on the fast corner (-0.055 in H1) was fixed by `GRT_RESIZER_HOLD_SLACK_MARGIN` 0.15 (from 0.05): fast hold +0.143 to +0.155 since H2. The FP2 note "the resizer sees only the typical corner" was not right for the post-CTS steps; what is missing is routed parasitics for the slow corner during repair.

### Clock and the slow-corner critical path
- Critical path in all runs: `core.imem{0,1}/A_DOUT[9]` (SRAM clk-to-Q about 5.5 ns slow corner, 6.6 to 6.9 ns arrival) through the instruction decode into engine state flops. It is **not** the A_DOUT to A_ADDR fetch loop (that one has positive slack): the top 5 paths of H4 end at `_35138_`, `_35142_`, `_34167_`, `_34965_`, `_34966_` (engine state flops), all fed from `A_DOUT[9]` (the opcode bit with the largest fan-out). Logic depth after the SRAM is about 25 gates with 4 to 5 buffered fan-out stages at about 0.4 to 0.6 ns each in the slow corner.
- H4 (flow period 15.5 ns, 1.17 ns tighter than the target) re-timed with OpenSTA on the final netlist and SPEF at 16.67 ns with the I/O delays scaled (20 %): **slow +0.030 ns, typical +6.31, fast +9.97; hold slow +0.695, typ +0.343, fast +0.143.** Reproduction check at 15.5 ns gives exactly the flow's -1.140. Top 5 slow setup slacks at 16.67: +0.030, +0.159, +0.617, +0.778, +0.867. Scripts and reports: `~/fpwork/keep_h4/sta_retime`.
- The margin is thin (30 ps) and comes from repair luck: H3 with the identical netlist and a 16.67 ns flow period ends at -0.295 ns. Treat 16.67 ns as marginal with the skeleton; **17.2 ns (H5, 58 MHz) passes the flow checker with +0.235 ns**. A pipeline register on `A_DOUT[9]`'s fan-out (or registering the decoded opcode) is the fix for margin; with the real engine's decode the same path will exist.
- CI uses the flow's `CLOCK_PERIOD`; the proof commit is H5 (17.2 ns), `info.yaml` keeps `clock_hz` 60 MHz.

### Recommendation
- **N=2 + 3 macros (imem0, imem1, dmem 512x32) with the lean + FIFO 2 engine is go.** Settings: RT_MIN_LAYER Metal2 (default), RT_MAX_LAYER Metal4, GRT_ADJUSTMENT 0.15, RUN_POST_GRT_RESIZER_TIMING and RUN_POST_GRT_DESIGN_REPAIR on, GRT_RESIZER_HOLD_SLACK_MARGIN 0.15, PL/GRT_RESIZER_SETUP_SLACK_MARGIN 0.5, bay floorplan with the three blockages, no fences, no Metal1. Flow CLOCK_PERIOD 17.2 until the decode path is pipelined; target 16.67 after that.
- **Routable logic headroom (estimate, validated only at 337k um2):** M3 demand is 0.30 tracks per stdcell um2 (102,418 / 337,223) against 274,894 at adjustment 0.15. Closed at 37 % M3 usage. H1 failed DRT at 58 % (adjustment 0.3, M3 capacity 221,611), so a safe ceiling is about 50 % = 137k tracks = about **450k um2 of final stdcell area, i.e. about +110k um2 (+33 %) over the 337k of the lean skeleton** (final stdcell includes 48k of timing-repair buffers; the synthesized netlist was 278k). At 60 % M3 usage the ceiling would be about 550k. The first number is the one to plan with.
- **N=3 stays out:** at this per-engine area (about 99.9k synthesized) the third engine plus a third IMEM does not fit the budget, as R0 found.
- **Open:** (1) the 30 ps slow margin at 16.67 ns; (2) Metal1 LVS short is undiagnosed (do not enable `RT_MIN_LAYER` Metal1); (3) DRT takes 5 to 6 h per run locally with most of it in passes 0 to 3, plan CI runs accordingly; (4) the real engine's decode depth after the SRAM; (5) `test` CI job fails on the spike branches (cocotb RTL tests do not match the spike harness), not a flow issue.
