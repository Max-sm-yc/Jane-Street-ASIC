// Mirrors: the output merge and pin map of sw/polyglot/chip.py Chip.step and docs/host.md "Logical pins P0-P15":
// P0-P7 = uio[0..7] (bidirectional, with OE), P8-P12 = ui_in[0..4] (input only), P13-P15 = uo_out[3..5]
// (output only, 0 when no engine has OE). Per logical pin the lowest-numbered engine with OE=1 drives value and
// OE. `pin_in` is the raw (unsynchronized) logical input vector; the chip runs it through sync2. Shell: ports
// final, logic arrives in R5.
module pinmux #(
    parameter int N = 2
) (
    input  logic [N*16-1:0] eng_out,
    input  logic [N*16-1:0] eng_oe,
    input  logic [4:0]      ui_in_pins,
    input  logic [7:0]      uio_in,
    output logic [15:0]     pin_in,
    output logic [7:0]      uio_out,
    output logic [7:0]      uio_oe,
    output logic [2:0]      uo_pins
);
  assign pin_in  = '0;
  assign uio_out = '0;
  assign uio_oe  = '0;
  assign uo_pins = '0;
  wire unused_ok = &{1'b0, eng_out, eng_oe, ui_in_pins, uio_in};
endmodule
