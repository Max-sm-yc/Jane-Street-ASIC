// Mirrors: sw/polyglot/dmem.py class Dmem (TDM slot = cycle mod (N+1), slot N = host; rings, rx_dest chaining,
// host request queue `hostq`, result queue) and docs/isa.md "DMEM, rings and chaining". One 512x32 SRAM macro
// (`ram_*`, outside this module) shared by the engines and the host; slot k grants engine k. Shell: ports
// final for the vertical slice, logic arrives in R5 (ring and chaining logic in Phase 3).
module dmem_tdm #(
    parameter int N = 2
) (
    input  logic            clk,
    input  logic            clear,
    input  logic [N-1:0]    eng_req,
    input  logic [N-1:0]    eng_we,
    input  logic [N*9-1:0]  eng_addr,
    input  logic [N*32-1:0] eng_wdata,
    output logic [N-1:0]    eng_gnt,
    output logic [N*32-1:0] eng_rdata,
    output logic [N-1:0]    eng_rvalid,
    input  logic            host_req,
    input  logic            host_we,
    input  logic [8:0]      host_addr,
    input  logic [31:0]     host_wdata,
    output logic [31:0]     host_rdata,
    output logic            host_rvalid,
    output logic            ram_en,
    output logic            ram_we,
    output logic [8:0]      ram_addr,
    output logic [31:0]     ram_wdata,
    input  logic [31:0]     ram_q
);
  assign eng_gnt     = '0;
  assign eng_rdata   = '0;
  assign eng_rvalid  = '0;
  assign host_rdata  = '0;
  assign host_rvalid = 1'b0;
  assign ram_en      = 1'b0;
  assign ram_we      = 1'b0;
  assign ram_addr    = '0;
  assign ram_wdata   = '0;
  wire unused_ok = &{1'b0, clk, clear, eng_req, eng_we, eng_addr, eng_wdata, host_req, host_we,
                     host_addr, host_wdata, ram_q};
endmodule
