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
| base (2 CRC banks, FIFO depth 4) | 7411 | 993 | 113,454 | |
| `-DONE_BANK` (1 CRC bank) | 6633 | 859 | 100,802 | -12,653 (-11.2 %) per removed bank |
| `-DFIFO_DEPTH=2` | 7127 | 859 | 103,619 | -9,836 (-8.7 %) for both FIFOs |

- Sequential share 42.9 % (48,646 um2). Every flop maps to `dfrbpq_1` (the lib has no enable flop, so enables become mux2/a21oi in front).
- Synth-to-final growth measured on the A3 stub: yosys 25,387 um2 -> final stdcell 34,535 um2 = x1.36 (hold buffers, timing repair, CTS, taps). Source: `runs/wokwi/06-yosys-synthesis/reports/stat.rpt` vs `final/metrics.json` of the A3 run. Use x1.36 for the post-PNR estimate: one engine ~154,000 um2.
- Caveats: the skeleton has no real control FSM beyond the decode, so treat the base number as a floor (+10..20 % likely). Yosys here uses a plain `abc -liberty` script (area-oriented, no timing constraint), not the LibreLane synth script; the flop-count deltas for variants are slightly smaller than the raw register counts because yosys removes constant bits.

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

core 1,208,173 um2; engine 113,454; PAD 1.36; host 50,000
| N | DMEM | macros um2 | std raw um2 | util raw % | std xPAD um2 | util xPAD % | std density in free area (xPAD) % | feasible | placement (x,y,orient) |
|---|---|---|---|---|---|---|---|---|---|
| 2 | 512x32 | 178,697 | 276,908 | 37.7 | 376,595 | 46.0 | 36.6 | yes | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.dmem (902.56, 514.08, N) |
| 2 | 1024x32 | 239,160 | 276,908 | 42.7 | 376,595 | 51.0 | 38.9 | yes | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.dmem (902.56, 366.66, N) |
| 2 | 2048x32 | 360,085 | 276,908 | 52.7 | 376,595 | 61.0 | 44.4 | yes | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.dmem (902.56, 3.78, FS) |
| 3 | 512x32 | 228,185 | 390,363 | 51.2 | 530,893 | 62.8 | 54.2 | yes | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.dmem (902.56, 514.08, N) |
| 3 | 1024x32 | 288,648 | 390,363 | 56.2 | 530,893 | 67.8 | 57.7 | yes | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.dmem (902.56, 366.66, N) |
| 3 | 2048x32 | 409,574 | 390,363 | 66.2 | 530,893 | 77.8 | 66.5 | density | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.dmem (902.56, 3.78, FS) |
| 4 | 512x32 | 277,674 | 503,817 | 64.7 | 685,191 | 79.7 | 73.6 | density | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.imem3 (452.96, 585.90, N); core.dmem (902.56, 514.08, N) |
| 4 | 1024x32 | 338,137 | 503,817 | 69.7 | 685,191 | 84.7 | 78.8 | density | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.imem3 (452.96, 585.90, N); core.dmem (902.56, 366.66, N) |
| 4 | 2048x32 | 459,062 | 503,817 | 79.7 | 685,191 | 94.7 | 91.5 | density | core.imem0 (3.36, 3.78, FS); core.imem1 (452.96, 3.78, FS); core.imem2 (3.36, 585.90, N); core.imem3 (452.96, 585.90, N); core.dmem (902.56, 3.78, FS) |

Recommendation for the Dec 12 gate: N = 3 engines + DMEM 1024x32 (4 KB). Padded instance utilization 67.8 %, padded stdcell density in the free area 57.7 % (inside the 60 % target). N = 3 + 512x32 gives 62.8 % / 54.2 % if more routing margin is wanted. N = 4 needs `PL_TARGET_DENSITY_PCT` of about 75-80 and 80-85 % instance utilization (config.json notes up to 80 worked for others): treat it as a stretch, not a plan. N = 2 + 2048x32 is the fallback if memory matters more than engines (61.0 % / 44.4 %). Every feasible layout keeps macros on the stripe grid, FS or N, with no overlap; routing between macros and logic has not been tried in a harden.

### Part 3: IR drop (RUN_IRDROP_REPORT)
Scratch clone `~/scratch/sram-example` (TinyTapeout/ttihp-cmos5l-sram-example @ 15ac9bc, 2x2, 256x16 macro, cloned outside the repo), same `tt/` (tt-support-tools 213aaa9) and PDK.

| Run | Flow | Config | Result |
|---|---|---|---|
| U1 | LibreLane 3.1.0rc1 | example + `RUN_IRDROP_REPORT: 1` | FAIL: PSM-0043 shorted shape on VPWR to instance `sram` (7.620, 77.355)-(10.430, 83.475) Metal4 (+8 similar), then `PSM-0069 Check connectivity failed on VPWR` |
| U2 | LibreLane 3.1.0rc1 | example unmodified (default `RUN_IRDROP_REPORT` is true, `resolved.json`) | FAIL: same PSM-0043/PSM-0069 |
| U3 | LibreLane 3.1.0.dev4 (`~/ttsetup/venv-dev4`, image `ghcr.io/librelane/librelane:3.1.0.dev4`) | example + `RUN_IRDROP_REPORT: 1` | PASS, 5m26s total. PSM-0069 only a warning ("Grid check for VPWR failed", GeneratePDN step); IR step: "All shapes on net VPWR are connected". VPWR: total power 4.88e-04 W, avg IR drop 3.10e-06 V, worst 3.50e-05 V. VGND: avg 3.44e-06 V, worst 4.30e-05 V |
| P1 | LibreLane 3.1.0.dev4 | our 8x4 design (A3 stub, macro at (3.36, 3.78) FS), `RUN_IRDROP_REPORT: 1`, config restored afterwards | PASS (harden completed). VPWR: total power 2.89e-03 W, avg IR drop 2.79e-06 V, worst 1.20e-04 V (0.01 %). VGND: avg 2.81e-06 V, worst 1.22e-04 V. PSM-0069 only a warning; 94,577 power-grid violations (PSM-0038/0039) warned, "you may ignore these if LVS passes" |

Findings:
- Upstream, unmodified, also fails with the same PSM-0043/PSM-0069 on the version `ttihp27a` pins (3.1.0rc1), at the same y range as ours. So the cause is the flow/macro combination, not our die size or macro position. The example's own CI (2026-11-05, log of run 42110088562) used `librelane==3.1.0.dev4` and passed with the same worst-case numbers as U3, so the example is not broken in CI: the newer OpenROAD in rc1 turns the PSM check into a hard error.
- The dev4 numbers are weak evidence: the grid still has unconnected shapes (macro rails `sram/VDD!` unconnected per PSM-0039) and no `VSRC_LOC_FILES`. Treat them as "no gross drop", not as a signoff.
- Per the timebox rule (upstream fails: no fix attempts on our own design). No local fix tried; our own attempts used: 1 (P1, a flow-version change, not a config fix). Untried ideas: patching `odb_stripes.py` so no VPWR Metal4 stripe touches the macro's VDD!/VDDARRAY! shapes at the y range 77.4-83.5 (local to the macro, not placement-dependent), `FP_PDN_VOFFSET`/x offset (cannot help: upstream uses the same offset and still fails).
- Decision: `RUN_IRDROP_REPORT` stays 0 in `src/config.json` (the CI flow is rc1). Draft question in `docs/research/ir-drop-question.md` (not sent). To get an IR report, use venv-dev4 (`pip install librelane==3.1.0.dev4` in a separate venv) and set the flag locally; do not commit it.

Recommendation for the Dec 12 gate: N = 3 engines + DMEM 1024x32 (4 KB). Padded instance utilization 67.8 %, padded stdcell density in the free area 57.7 % (inside the 60 % target). N = 3 + 512x32 gives 62.8 % / 54.2 % if more routing margin is wanted. N = 4 needs `PL_TARGET_DENSITY_PCT` of about 75-80 and 80-85 % instance utilization (config.json notes say up to 80 worked for others): treat it as a stretch, not a plan. N = 2 + 2048x32 is the fallback if memory matters more than engines (61.0 % / 44.4 %). Every feasible layout keeps macros on the stripe grid, FS or N, with no overlap; routing between macros and logic has not been tried in a harden.

### Part 3: IR drop (RUN_IRDROP_REPORT)
Scratch clone `~/scratch/sram-example` (TinyTapeout/ttihp-cmos5l-sram-example @ 15ac9bc, 2x2, 256x16 macro, cloned outside the repo), same `tt/` (tt-support-tools 213aaa9) and PDK.

| Run | Flow | Config | Result |
|---|---|---|---|
| U1 | LibreLane 3.1.0rc1 | example + `RUN_IRDROP_REPORT: 1` | FAIL: PSM-0043 shorted shape on VPWR to instance `sram` (7.620, 77.355)-(10.430, 83.475) Metal4 (+8 similar), then `PSM-0069 Check connectivity failed on VPWR` |
| U2 | LibreLane 3.1.0rc1 | example unmodified (default `RUN_IRDROP_REPORT` is true, `resolved.json`) | FAIL: same PSM-0043/PSM-0069 |
| U3 | LibreLane 3.1.0.dev4 (`~/ttsetup/venv-dev4`, image `ghcr.io/librelane/librelane:3.1.0.dev4`) | example + `RUN_IRDROP_REPORT: 1` | PASS, 5m26s total. PSM-0069 only a warning ("Grid check for VPWR failed", GeneratePDN step); IR step: "All shapes on net VPWR are connected". VPWR: total power 4.88e-04 W, avg IR drop 3.10e-06 V, worst 3.50e-05 V. VGND: avg 3.44e-06 V, worst 4.30e-05 V |
| P1 | LibreLane 3.1.0.dev4 | our 8x4 design (A3 stub, macro at (3.36, 3.78) FS), `RUN_IRDROP_REPORT: 1`, config restored afterwards | PASS (harden completed). VPWR: total power 2.89e-03 W, avg IR drop 2.79e-06 V, worst 1.20e-04 V (0.01 %). VGND: avg 2.81e-06 V, worst 1.22e-04 V. PSM-0069 only a warning; 94,577 power-grid violations (PSM-0038/0039) warned ("you may ignore these if LVS passes") |

Findings:
- Upstream, unmodified, also fails with the same PSM-0043/PSM-0069 on the version `ttihp27a` pins (3.1.0rc1), at the same y range as ours. So the cause is the flow/macro combination, not our die size or macro position. The example CI run 42110088562 (2026-11-05) used `librelane==3.1.0.dev4` and passed with the same worst-case numbers as U3, so the example is not broken in its CI: the newer OpenROAD in rc1 turns the PSM check into a hard error.
- The dev4 numbers are weak evidence: the grid still has unconnected shapes (macro rails `sram/VDD!` unconnected per PSM-0039) and there is no `VSRC_LOC_FILES`. Read them as "no gross drop", not as signoff.
- Per the timebox rule (upstream fails): no config-fix attempts on our own design. Own harden attempts used: 1 (P1, a flow-version change). Upstream runs used: 3 (each about 2 min; U3 needed the dev4 image pull). Untried: patching `odb_stripes.py` so no VPWR Metal4 stripe touches the macro VDD!/VDDARRAY! shapes at y 77.4-83.5 (macro-local, not placement dependent). `FP_PDN_VOFFSET` or macro x offset cannot help: upstream uses the same values and still fails.
- Decision: `RUN_IRDROP_REPORT` stays 0 in `src/config.json` (CI flow is rc1). Draft question in `docs/research/ir-drop-question.md` (not sent). To get an IR report, use a separate venv with `librelane==3.1.0.dev4` and set the flag locally; do not commit it.
