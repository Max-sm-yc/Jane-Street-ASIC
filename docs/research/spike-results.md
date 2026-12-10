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
