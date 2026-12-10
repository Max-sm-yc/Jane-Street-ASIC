// Sim-only behavioural model of the IHP SRAM macro RM_IHPSG13_1P_256x32_c2_bm_bist, for Verilator co-sim.
// Same ports and behaviour as the vendor functional model (test/sram_model/, used by the gate-level flow)
// without its #0 / specify / $display. Synchronous: a read or write with A_MEN & A_REN presents the word at
// A_DOUT after the edge; A_DOUT holds when not read; a write with A_REN is write-through. The array is public
// so the lockstep process can preload it (`W` command) at zero time. BIST pins are ignored. A_DLY must be 1.
module RM_IHPSG13_1P_256x32_c2_bm_bist (
    input  logic        A_CLK,
    input  logic        A_MEN,
    input  logic        A_WEN,
    input  logic        A_REN,
    input  logic [7:0]  A_ADDR,
    input  logic [31:0] A_DIN,
    input  logic        A_DLY,
    output logic [31:0] A_DOUT,
    input  logic [31:0] A_BM,
    input  logic        A_BIST_CLK,
    input  logic        A_BIST_EN,
    input  logic        A_BIST_MEN,
    input  logic        A_BIST_WEN,
    input  logic        A_BIST_REN,
    input  logic [7:0]  A_BIST_ADDR,
    input  logic [31:0] A_BIST_DIN,
    input  logic [31:0] A_BIST_BM
);
  logic [31:0] mem[0:255];
  logic [31:0] dr_r;
  logic [31:0] merged;

  assign merged = (mem[A_ADDR] & ~A_BM) | (A_DIN & A_BM);

  always_ff @(posedge A_CLK) begin
    if (A_MEN && A_WEN) begin
      mem[A_ADDR] <= merged;
      if (A_REN) dr_r <= merged;
    end else if (A_MEN && A_REN) begin
      dr_r <= mem[A_ADDR];
    end
  end

  assign A_DOUT = dr_r;
  wire unused_ok = &{1'b0, A_DLY, A_BIST_CLK, A_BIST_EN, A_BIST_MEN, A_BIST_WEN, A_BIST_REN,
                     A_BIST_ADDR, A_BIST_DIN, A_BIST_BM};
endmodule
