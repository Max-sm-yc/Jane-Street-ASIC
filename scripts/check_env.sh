#!/usr/bin/env bash
# Prints the version of each toolchain component; exits 1 if any is missing.
# Run inside WSL: scripts/check_env.sh
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck disable=SC1091
. "$ROOT/scripts/env.sh"
missing=0
row() { printf '%-18s %s\n' "$1" "$2"; }
check() { # name, command that prints a version (first line used)
  local name=$1; shift
  local out
  if out=$("$@" 2>&1 | grep -v 'Unable to get version' | head -n 1) && [ -n "$out" ]; then
    row "$name" "$out"
  else
    row "$name" "MISSING"; missing=1
  fi
}
need() { command -v "$1" >/dev/null 2>&1 || { row "$1" "MISSING"; missing=1; return 1; }; }

check ubuntu      bash -c '. /etc/os-release && echo "$PRETTY_NAME"'
need docker && check docker docker --version
need opam && check opam opam --version
need ocaml && check ocaml ocaml -vnum
need dune && check dune dune --version
if command -v opam >/dev/null; then
  for p in hardcaml ppx_hardcaml hardcaml_waveterm ppx_jane ppx_expect; do
    check "$p" bash -c "opam list --installed --short --columns=name,version $p 2>/dev/null | head -n 1 | tr -s ' '"
  done
fi
need yosys && check yosys yosys -V
need verilator && check verilator verilator --version
need iverilog && check iverilog iverilog -V
need sby && check sby bash -c 'sby --help >/dev/null 2>&1 && echo present'
need sigrok-cli && check sigrok-cli sigrok-cli --version
check python3 python3 --version
PYV="$ROOT/.venv/bin/python"
if [ -x "$PYV" ]; then
  for p in cocotb pytest crcmod scapy; do
    check "$p" "$PYV" -c "import importlib.metadata as m; print(m.version('$p'))"
  done
  check polyglot-sw "$PYV" -c "import polyglot; print('importable')"
else
  row ".venv" "MISSING ($PYV)"; missing=1
fi
TTV="$HOME/ttsetup/venv/bin/python"
if [ -x "$TTV" ]; then
  check librelane "$TTV" -c "import importlib.metadata as m; print(m.version('librelane'))"
  check ciel "$TTV" -c "import importlib.metadata as m; print(m.version('ciel'))"
else
  row "ttsetup venv" "MISSING ($TTV)"; missing=1
fi
if [ -d "$ROOT/tt/.git" ]; then row tt-support-tools "$(git -C "$ROOT/tt" rev-parse HEAD)"
else row tt-support-tools "MISSING ($ROOT/tt)"; missing=1; fi
row PDK "$PDK (root $PDK_ROOT)"
if [ -d "$PDK_ROOT/$PDK" ]; then row pdk-version "$(basename "$(dirname "$(readlink -f "$PDK_ROOT/$PDK")")")"
else row "pdk" "MISSING ($PDK_ROOT/$PDK)"; missing=1; fi
exit $missing
