#!/usr/bin/env bash
# Reproduce engine-area numbers. Usage: hw/area/synth.sh   (prints a table; logs in /tmp/area_*.log)
# Variants: base (2 CRC banks, FIFO depth 4), ONE_BANK, FIFO_DEPTH=2.
set -euo pipefail
cd "$(dirname "$0")"
. ../../scripts/env.sh
LIB=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib
run() {
  name=$1; shift
  yosys -l /tmp/area_$name.log -q -p "read_verilog -sv $* engine_skeleton.v; synth -flatten -top engine_skeleton; dfflibmap -liberty $LIB; abc -liberty $LIB; opt_clean; stat -liberty $LIB" >/dev/null
  cells=$(awk '/^ +[0-9]+ +[0-9.E+]+ +cells$/ {n=$1} /scopeinfo$/ {s=$1} END{print n-s}' /tmp/area_$name.log)
  area=$(grep -E "Chip area for (top )?module" /tmp/area_$name.log | tail -1 | grep -oE "[0-9]+\.[0-9]+")
  flops=$(grep -E "sg13cmos5l_(dfr|dfs|df|dlh|dll|sdf)[a-z0-9_]*" /tmp/area_$name.log | awk '{s+=$1} END{print s+0}')
  printf "%-12s cells=%s flops=%s area_um2=%s\n" "$name" "$cells" "$flops" "$area"
}
run base
run one_bank -DONE_BANK
run fifo2 -DFIFO_DEPTH=2
