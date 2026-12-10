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
