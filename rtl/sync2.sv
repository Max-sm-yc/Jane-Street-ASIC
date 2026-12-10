// Mirrors: the chip's 2-flop input synchronizer (docs/isa.md "Interface and ticks", docs/host.md "Chip pins";
// sw/polyglot/chip.py Chip.step, stage 1 and stage 2 of the input path). Parameter W is the bus width. The
// first flop is the metastability stage, the second the stage the engines see, so an input driven in clk t is
// seen by the engines in clk t+2. `clear` is the synchronous active-high reset (the reset synchronizer itself
// is instantiated with clear tied low). Real logic: this is the one module that is not an empty shell.
module sync2 #(
    parameter int W = 1
) (
    input  logic         clk,
    input  logic         clear,
    input  logic [W-1:0] d,
    output logic [W-1:0] q
);
  logic [W-1:0] s1;
  always_ff @(posedge clk) begin
    if (clear) begin
      s1 <= '0;
      q  <= '0;
    end else begin
      s1 <= d;
      q  <= s1;
    end
  end
endmodule
