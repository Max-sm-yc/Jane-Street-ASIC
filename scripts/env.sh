# Source this inside WSL (`. scripts/env.sh`) for local RTL work and hardening.
export PDK_ROOT="$HOME/ttsetup/pdk"
export PDK=ihp-sg13cmos5l
# oss-cad-suite is appended so apt iverilog/vvp (12.0) win: oss vvp clashes with cocotb's libpython.
case ":$PATH:" in *":$HOME/oss-cad-suite/bin:"*) ;; *) export PATH="$PATH:$HOME/oss-cad-suite/bin" ;; esac
[ -f "$HOME/.opam/opam-init/init.sh" ] && eval "$(opam env 2>/dev/null)"
