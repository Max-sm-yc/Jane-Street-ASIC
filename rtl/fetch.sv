// Mirrors: the fetch/next-pc part of sw/polyglot/engine.py Engine.step and sw/polyglot/engine_ops.py
// (docs/isa.md "Tick behaviour": pc, hardware wrap v1.2, JMP/JTAB/OUT PC/MOV PC targets, host EXEC injection,
// restart to pc 0). IMEM is a synchronous SRAM macro outside this module (one read per clk): `imem_addr` is
// the address presented this clk, `imem_q` the word returned for the previous one. The next-pc loop must
// match the model exactly across stalls, delay and EXEC injection. Shell: ports final, logic arrives in R3.
module fetch (
    input  logic                    clk,
    input  logic                    clear,
    input  logic                    run,
    input  logic                    restart,
    input  logic                    advance,
    input  logic                    pc_load,
    input  logic [isa_pkg::ISA_IMEM_AW-1:0]  pc_load_val,
    input  logic                    wrap_en,
    input  logic [isa_pkg::ISA_IMEM_AW-1:0]  wrap_bottom,
    input  logic [isa_pkg::ISA_IMEM_AW-1:0]  wrap_top,
    input  logic                    exec_valid,
    input  logic [31:0]             exec_word,
    input  logic [31:0]             imem_q,
    output logic [isa_pkg::ISA_IMEM_AW-1:0]  imem_addr,
    output logic [isa_pkg::ISA_IMEM_AW-1:0]  pc,
    output logic [31:0]             instr
);
  assign imem_addr = '0;
  assign pc        = '0;
  assign instr     = '0;
  wire unused_ok = &{1'b0, clk, clear, run, restart, advance, pc_load, pc_load_val, wrap_en,
                     wrap_bottom, wrap_top, exec_valid, exec_word, imem_q};
endmodule
