// Mirrors: the output merge and pin map of sw/polyglot/chip.py Chip._merge / Chip.step and docs/host.md "Logical
// pins P0-P15": P0-P7 = uio[0..7] (bidirectional, with OE), P8-P12 = ui_in[0..4] (input only: engine output
// writes are ignored), P13-P15 = uo_out[3..5] (output only, 0 when no engine has OE). Per logical pin the
// lowest-numbered engine with OE=1 drives value and OE. `pin_in` is the raw (unsynchronized) logical input
// vector (P13-P15 read 0: they come back through `fb`); the chip runs it through sync2. `fb` is the merged
// driven value of the output-only pins, which the engines read with no extra latency (the model feeds back
// `_val & _oe & P_OUT_ONLY` of the previous step, which is exactly the engines' registered outputs of this clk).
// Pulled forward from R5 in R3: without the merge the chip-level output keys cannot match once an engine
// drives a pin. The merge is combinational from the engines' registered outputs (no state here).
module pinmux #(
    parameter int N = 2
) (
    input  logic [N*16-1:0] eng_out,
    input  logic [N*16-1:0] eng_oe,
    input  logic [4:0]      ui_in_pins,
    input  logic [7:0]      uio_in,
    output logic [15:0]     pin_in,
    output logic [15:0]     fb,
    output logic [7:0]      uio_out,
    output logic [7:0]      uio_oe,
    output logic [2:0]      uo_pins
);
  localparam logic [15:0] P_IN_ONLY = 16'h1F00;

  logic [15:0] val, oe, drv;

  always_comb begin
    val = '0;
    oe  = '0;
    drv = '0;
    for (int e = 0; e < N; e++) begin
      drv = eng_oe[e*16+:16] & ~oe & ~P_IN_ONLY;
      val = val | (eng_out[e*16+:16] & drv);
      oe  = oe | drv;
    end
  end

  assign pin_in  = {3'b000, ui_in_pins, uio_in};
  assign fb      = val & oe & 16'hE000;
  assign uio_out = val[7:0] & oe[7:0];
  assign uio_oe  = oe[7:0];
  assign uo_pins = val[15:13] & oe[15:13];
endmodule
