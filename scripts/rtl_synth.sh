#!/usr/bin/env bash
# Yosys smoke + hierarchical area stat for rtl/. Usage: scripts/rtl_synth.sh [out.json]   (needs $PDK_ROOT)
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=${1:-/tmp/rtl_stat.json}
LIB=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib
SRC="rtl/isa_pkg.sv $(ls rtl/*.sv | grep -v isa_pkg | tr "\n" " ") rtl/stubs/*.sv"
yosys -q -p "read_verilog -sv $SRC; hierarchy -check -top polyglot_top; synth -top polyglot_top; dfflibmap -liberty $LIB; abc -liberty $LIB; opt_clean; tee -q -o $OUT stat -liberty $LIB -json -top polyglot_top"
echo "yosys ok, stat in $OUT"
