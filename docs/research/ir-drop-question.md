# Draft question: IR-drop report fails with SRAM macro on LibreLane 3.1.0rc1 (not sent)

Target: TT Discord (#ihp / sram channel) or asic-competition@janestreet.com. Draft only; not sent.

---

Hi, we use the IHP SG13CMOS5L SRAM macro through `ttihp-cmos5l-sram-example` (8x4 tile in our design, 2x2 in the unmodified example) and want the `OpenROAD.IRDropReport` step to run.

Unmodified `TinyTapeout/ttihp-cmos5l-sram-example` @ 15ac9bc, hardened locally with `tt_tool.py --harden` and `ghcr.io/librelane/librelane:3.1.0rc1` (the version `tt-gds-action@ttihp27a` pins for this PDK), stops in the IRDropReport step:

```
[PSM-0043] Shorted shape on net VPWR to instance sram at (7.620um, 77.355um) - (10.430um, 83.475um), layer: Metal4.   (and 8 similar)
ERROR  OpenROAD.IRDropReport failed with the following errors:  [PSM-0069] Check connectivity failed on VPWR.
```

The same happens in our 8x4 design with `RUN_IRDROP_REPORT` on (macro `RM_IHPSG13_1P_256x32_c2_bm_bist` as `core.imem0`; same y range 77.355-83.475 um, x pitch 22.48 um). Setting `EXTEND_STRIPES_SRAM_ARRAY_EVERY_OTHER` to false gives fewer warnings but the same error.

With `librelane==3.1.0.dev4` (the image used by the example's own CI run on 2026-11-05) the same design passes: PSM-0069 only shows as a warning in the GeneratePDN step, the IR step prints "All shapes on net VPWR are connected" and reports worst-case IR drop 3.5e-5 V (VPWR) and 4.3e-5 V (VGND). So the newer OpenROAD in 3.1.0rc1 turns the PSM-0043/0069 findings into a hard error.

Questions:
1. Is `RUN_IRDROP_REPORT: 0` the intended setting for SRAM designs on 3.1.0rc1, or is there a PDN setting (stripe x offset, `FP_PDN_*`, ExtendPowerStripes option) that avoids the Metal4 short at the macro?
2. Is the IR-drop number from the dev4 run meaningful, given the macro's rails are reported as unconnected there (PSM-0038/0039 on `sram/VDD!`)?
3. Does the shuttle flow require the IR-drop step, or only the precheck?
