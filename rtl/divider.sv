// Mirrors: sw/polyglot/divider.py class Divider (`step(resync_edge) -> tick`), docs/isa.md "SETR / SETR DIV",
// "CFG DIV_FRAC" and "RESYNC". 24-bit accumulator, period = div_int*256 + div_frac (a period below 256 acts
// as 256: tick every clk); a resync clk never ticks and re-phases the accumulator. `acc` is exported for the
// co-sim snapshot key `acc`. Each clk with `run`: acc += 256; if acc >= period then tick and acc -= period.
// With run low the accumulator holds (a halted engine does not step the divider). `acc_clr` (host restart)
// zeroes the accumulator and wins over a tick in the same clk. The sum is 25 bits wide: acc can reach
// period-1 = 2^24-2 and the addend is 256.
// R2 scope: no resync (`resync_edge` is ignored until the line coder lands in Phase 3).
module divider (
    input  logic        clk,
    input  logic        clear,
    input  logic        run,
    input  logic        acc_clr,
    input  logic [15:0] div_int,
    input  logic [7:0]  div_frac,
    input  logic        resync_edge,
    output logic        tick,
    output logic [23:0] acc
);
  logic [23:0] acc_q;
  logic [24:0] period, sum, rest;
  logic        hit;

  assign period = (div_int == 16'd0) ? 25'd256 : {1'b0, div_int, div_frac};
  assign sum    = {1'b0, acc_q} + 25'd256;
  assign hit    = sum >= period;
  assign rest   = sum - period;
  assign tick   = run && hit;

  always_ff @(posedge clk) begin
    if (clear || acc_clr)  acc_q <= '0;
    else if (run)          acc_q <= hit ? rest[23:0] : sum[23:0];
  end

  assign acc = acc_q;
  wire unused_ok = &{1'b0, resync_edge, rest[24], sum[24]};
endmodule
