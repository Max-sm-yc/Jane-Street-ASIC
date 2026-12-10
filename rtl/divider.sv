// Mirrors: sw/polyglot/divider.py class Divider (`step(resync_edge) -> tick`), docs/isa.md "SETR / SETR DIV",
// "CFG DIV_FRAC" and "RESYNC". 24-bit accumulator, period = div_int*256 + div_frac (a period below 256 acts
// as 256: tick every clk); a resync clk never ticks and re-phases the accumulator. `acc` is exported for the
// co-sim snapshot key `acc`. Shell: ports final, logic arrives in R3.
module divider (
    input  logic        clk,
    input  logic        clear,
    input  logic        run,
    input  logic [15:0] div_int,
    input  logic [7:0]  div_frac,
    input  logic        resync_edge,
    output logic        tick,
    output logic [23:0] acc
);
  assign tick = 1'b0;
  assign acc  = '0;
  wire unused_ok = &{1'b0, clk, clear, run, div_int, div_frac, resync_edge};
endmodule
