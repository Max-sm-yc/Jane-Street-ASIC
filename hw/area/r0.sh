#!/usr/bin/env bash
# R0 lean-engine area study. "lean" = the recommended structure (one shared right-only funnel shifter, no X/Y shifters). Usage: hw/area/r0.sh   (hierarchical stat per variant; JSON in /tmp/r0_*.json)
set -euo pipefail
cd "$(dirname "$0")"
. ../../scripts/env.sh
LIB=$PDK_ROOT/ihp-sg13cmos5l/libs.ref/sg13cmos5l_stdcell/lib/sg13cmos5l_stdcell_typ_1p20V_25C.lib
declare -A V=(
  [base]=""
  [noxy]="-DNO_XY"
  [shift]="-DSHARED_SHIFT"
  [shift_ro]="-DSHARED_SHIFT_RO"
  [crc_lean]="-DCRC_LEAN"
  [crc_nores]="-DCRC_LEAN -DCRC_NORES"
  [div_lean]="-DDIV_LEAN"
  [fifo2]="-DFIFO_DEPTH=2"
  [latch_crc]="-DLATCH_CRC"
  [latch_fifo]="-DLATCH_FIFO"
  [lean]="-DSHARED_SHIFT_RO"
  [lean_f2]="-DSHARED_SHIFT_RO -DFIFO_DEPTH=2"
  [lean_latch]="-DSHARED_SHIFT_RO -DLATCH_CRC -DLATCH_FIFO"
  [lean_f2_latch]="-DSHARED_SHIFT_RO -DFIFO_DEPTH=2 -DLATCH_CRC -DLATCH_FIFO"
)
ORDER=(base noxy shift shift_ro crc_lean crc_nores div_lean fifo2 latch_crc latch_fifo lean lean_f2 lean_latch lean_f2_latch)
args=()
for n in "${ORDER[@]}"; do
  [ "$(awk '/^MemAvailable/ {print int($2/1048576*10)}' /proc/meminfo)" -ge 15 ] || { echo "low memory, abort" >&2; exit 1; }
  yosys -q -p "read_verilog -sv ${V[$n]} engine_skeleton.v; hierarchy -top engine_skeleton; synth -top engine_skeleton; dfflibmap -liberty $LIB; abc -liberty $LIB; opt_clean; tee -q -o /tmp/r0_$n.json stat -liberty $LIB -json -top engine_skeleton" >/dev/null 2>&1
  args+=("$n=/tmp/r0_$n.json")
done
python3 r0_table.py "${args[@]}"
