// Mirrors: the Tiny Tapeout pin interface of sw/polyglot/chip.py Chip.step(ui_in, uio_in) ->
// (uo_out, uio_out, uio_oe) and the pin map of docs/host.md "Chip pins". This is the `tt_um_polyglot`
// interface under a neutral name (the TT wrapper src/tt_um_polyglot.v switches to this design in R5/R7).
// Thin wrapper around polyglot_chip. With POLYGLOT_SIM (lint/sim of this file only) the sim back door is tied off.
module polyglot_top #(
    parameter int N_ENGINES = 2
) (
    input  logic       clk,
    input  logic       rst_n,
    input  logic       ena,
    input  logic [7:0] ui_in,
    output logic [7:0] uo_out,
    input  logic [7:0] uio_in,
    output logic [7:0] uio_out,
    output logic [7:0] uio_oe
);
  polyglot_chip #(.N_ENGINES(N_ENGINES)) u_core (
`ifdef POLYGLOT_SIM
      .dbg_run('0), .dbg_halt('0), .dbg_step('0), .dbg_restart('0), .dbg_cfg_we(1'b0),
      .dbg_cfg_eng('0), .dbg_cfg_addr('0), .dbg_cfg_wdata('0),
`endif
      .clk(clk), .rst_n(rst_n), .ena(ena), .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in),
      .uio_out(uio_out), .uio_oe(uio_oe));
endmodule
