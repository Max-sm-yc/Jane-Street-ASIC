// Black-box stub of the IHP SRAM macro for lint and yosys (the macro is a hard cell in the flow; sim uses
// rtl/sim/RM_IHPSG13_1P_256x32_c2_bm_bist.sv, the gate-level flow the vendor model in test/sram_model/).
/* verilator lint_off UNUSEDSIGNAL */
/* verilator lint_off UNDRIVEN */
(* blackbox *)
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
endmodule
