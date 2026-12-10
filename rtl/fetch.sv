// Mirrors: the fetch/next-pc part of sw/polyglot/engine.py Engine.step and sw/polyglot/engine_ops.py
// (docs/isa.md "Tick behaviour": pc, hardware wrap v1.2, JMP/JTAB/OUT PC/MOV PC targets, host EXEC injection,
// restart to pc 0). IMEM is a synchronous SRAM macro outside this module (one read per clk): `imem_addr` is
// the address presented this clk, `imem_q` the word returned for the previous one.
// Loop: `pc` is the register that holds the address read at the last edge, so `instr` (= imem_q) is always
// imem[pc]. Every clk presents imem_addr: pc again (hold), the sequential next pc (advance, with the v1.2
// wrap), the jump target (advance with pc_load), or 0 (restart). pc <= imem_addr, so the instruction for the
// next executing tick is already in imem_q when that tick comes, even at one tick per clk.
// R2 scope: sequential, wrap, JMP target, restart. EXEC injection (exec_*) arrives with the engine core (R3).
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
  localparam int AW = isa_pkg::ISA_IMEM_AW;

  logic [AW-1:0] pc_q;
  logic [AW-1:0] seq;

  assign seq = (wrap_en && pc_q == wrap_top) ? wrap_bottom : pc_q + AW'(1);

  always_comb begin
    if (restart)      imem_addr = '0;
    else if (advance) imem_addr = pc_load ? pc_load_val : seq;
    else              imem_addr = pc_q;
  end

  always_ff @(posedge clk) begin
    if (clear) pc_q <= '0;
    else       pc_q <= imem_addr;
  end

  assign pc    = pc_q;
  assign instr = imem_q;
  wire unused_ok = &{1'b0, run, exec_valid, exec_word};
endmodule
