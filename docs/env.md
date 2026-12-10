# Local toolchain (WSL2 Ubuntu 24.04)

Pinned versions of the local environment, set up 2026-12-09. Everything lives in the WSL filesystem (`~/polyglot`), never in OneDrive or `/mnt/c`. Run `scripts/check_env.sh` to print the live versions and fail if a tool is missing. Source `scripts/env.sh` for `PDK_ROOT`, `PDK` and PATH.

| Tool | Version | Source |
|---|---|---|
| Ubuntu | 24.04.5 LTS (WSL2, kernel 6.18.58.1-microsoft-standard-WSL2, systemd on) | |
| Docker Engine | 29.10.1 | Docker official apt repo |
| opam | 2.1.5 | apt |
| OCaml | 5.2.1 (opam switch `5.2.1`) | opam |
| dune | 3.25.0 | opam |
| hardcaml | v0.17.0 | opam |
| ppx_hardcaml | v0.17.0 | opam |
| hardcaml_waveterm | v0.17.0 | opam |
| ppx_jane | v0.17.0 | opam |
| ppx_expect | v0.17.2 | opam |
| oss-cad-suite | 20261209 (release 2026-12-09) | YosysHQ/oss-cad-suite-build |
| yosys | 0.71+220 (git 0717fcbab) | oss-cad-suite |
| verilator | 5.055 devel (rev v5.054-582-g3b026d650) | oss-cad-suite |
| sby | oss-cad-suite 20261209 | oss-cad-suite |
| iverilog | 13.0 (v13_0-dirty), `.deb` from TinyTapeout/iverilog v13.0 | matches the CI gl_test action |
| sigrok-cli | 0.7.2 | apt |
| Python (system) | 3.12.3 (CI uses 3.11) | apt |
| cocotb | 2.0.1 (pinned by `test/requirements.txt`) | PyPI, `~/polyglot/.venv` |
| pytest (test/requirements.txt) | 8.4.2 pinned there; the venv has 9.2.0 from `sw[dev]` | PyPI |
| crcmod / scapy | 1.7 / 2.8.0 | PyPI |
| LibreLane | 3.1.0rc1 (the version `tt-gds-action@ttihp27a` pins for ihp-sg13cmos5l) | PyPI, `~/ttsetup/venv` |
| ciel | 3.3.0 | PyPI, `~/ttsetup/venv` |
| LibreLane Docker image | `ghcr.io/librelane/librelane:3.1.0rc1` (tt_tool runs the flow inside it) | |
| tt-support-tools | `213aaa9129cba4434c079619dd96121ba8984f9a` (`main` on 2026-12-09; the action defaults `tools-ref` to `main`) | TinyTapeout GitHub, cloned to `~/polyglot/tt` (gitignored) |
| PDK ihp-sg13cmos5l | `e73adb4045731ddec21634146d536380057f6a26` (the version the precheck action pins) | ciel, `PDK_ROOT=~/ttsetup/pdk` |
| klayout (apt, precheck only) | 0.28.16 | apt |

## Layout
- `~/polyglot`: the repo clone. `.venv` is the Python venv for sw, cocotb and pytest.
- `~/ttsetup/venv`: tt-support-tools requirements, LibreLane and ciel.
- `~/ttsetup/pdk`: `PDK_ROOT`. `ihp-sg13cmos5l` links into `ciel/ihp-sg13/versions/<hash>/`.
- `~/oss-cad-suite`: appended to the END of PATH (see gotchas).

## Commands
```
. scripts/env.sh                         # PDK_ROOT, PDK, opam env, oss-cad-suite on PATH
cd hw && dune build && dune test         # hardcaml build and expect tests
cd hw && dune exec bin/gen.exe | diff - ../src/polyglot_core.v
. .venv/bin/activate; (cd sw && pytest -q); (cd test && make)   # 112 sw tests, cocotb RTL
. ~/ttsetup/venv/bin/activate
./tt/tt_tool.py --pdk $PDK --create-user-config
./tt/tt_tool.py --pdk $PDK --harden      # about 14 min on 12 cores
./tt/tt_tool.py --pdk $PDK --print-warnings
# gate level (use the .venv, not the ttsetup venv)
cp runs/wokwi/final/nl/*.nl.v test/gate_level_netlist.v
. .venv/bin/activate; (cd test && make clean && make -B GATES=yes)
```

## Gotchas
- oss-cad-suite goes at the END of PATH. Its `vvp` links an old libexpat and cannot load cocotb's libpython (`undefined symbol: XML_SetHashSalt16Bytes`). The apt/TT iverilog and vvp must win. yosys, verilator and sby are not in apt, so they still come from oss-cad-suite.
- iverilog 12.0 (the Ubuntu apt build) gives X on the gate-level sim of the hardened netlist. The TT 13.0 `.deb` (what CI gl_test installs) passes. RTL passes on both.
- `make clean` in `test/` after switching iverilog versions (VVP files are version-locked).
- `tt_tool.py --harden` pulls and runs the LibreLane Docker image, so Docker must run (systemd starts it).
- Gate-level sim needs `$PDK_ROOT/ihp-sg13cmos5l`, created by `ciel enable --pdk-family ihp-sg13 --pdk-root $PDK_ROOT e73adb4045731ddec21634146d536380057f6a26` (the harden alone only fills `ciel/`).
- `src/user_config.json`, `src/config_merged.json` and `test/gate_level_netlist.v` are generated and gitignored.
