# Verilator build of the lockstep process: `make -C test/lockstep` -> build/vproc
# Keep the compile at -j2 (the box is shared with floorplan hardens). Needs verilator >= 5.020.
ROOT    := ../..
VERILATOR ?= verilator
RTL_SV  := $(ROOT)/rtl/isa_pkg.sv $(filter-out $(ROOT)/rtl/isa_pkg.sv,$(wildcard $(ROOT)/rtl/*.sv))
SIM_SV  := $(wildcard $(ROOT)/rtl/sim/*.sv)
GEN     := $(ROOT)/rtl/sim/dbg_ports.svh dbg_map.h

build/vproc: vproc.cpp $(RTL_SV) $(SIM_SV) $(GEN)
	$(VERILATOR) --cc --exe --build -j 2 --top-module polyglot_dbg --Mdir build \
	  -DPOLYGLOT_SIM --x-initial unique --x-assign unique --public-flat-rw -Wno-fatal -Wno-lint -Wno-style \
	  -I$(ROOT)/rtl/sim -CFLAGS "-O2 -I$(CURDIR)" -o vproc \
	  $(RTL_SV) $(SIM_SV) vproc.cpp

clean:
	rm -rf build
.PHONY: clean
