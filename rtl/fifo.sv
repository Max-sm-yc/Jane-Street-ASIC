// Mirrors: the engine tx_fifo / rx_fifo (sw/polyglot/engine.py, "FIFOs, autopush, autopull" in docs/isa.md;
// `fifo_depth` is a build-time parameter, 2 or 4). push into a full FIFO and pop from an empty one are
// ignored here; the engine and chip layers raise the sticky overflow/underflow flags. Shell: ports final,
// storage and pointers arrive in R3/R4.
module fifo #(
    parameter int WIDTH = 32,
    parameter int DEPTH = 4
) (
    input  logic                     clk,
    input  logic                     clear,
    input  logic                     push,
    input  logic [WIDTH-1:0]         din,
    input  logic                     pop,
    output logic [WIDTH-1:0]         dout,
    output logic                     empty,
    output logic                     full,
    output logic [$clog2(DEPTH+1)-1:0] count
);
  assign dout  = '0;
  assign empty = 1'b1;
  assign full  = 1'b0;
  assign count = '0;
  wire unused_ok = &{1'b0, clk, clear, push, din, pop};
endmodule
