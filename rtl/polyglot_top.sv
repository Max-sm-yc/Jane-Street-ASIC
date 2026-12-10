// Mirrors: the Tiny Tapeout pin interface of sw/polyglot/chip.py Chip.step(ui_in, uio_in) ->
// (uo_out, uio_out, uio_oe) and the pin map of docs/host.md "Chip pins". This is the `tt_um_polyglot`
// interface under a neutral name (the TT wrapper src/tt_um_polyglot.v switches to this design in R5/R7).
// rst_n goes through a 2-flop synchronizer into the synchronous active-high `clear` that every flop uses
// (no async resets). The SRAM macros (IMEM per engine, shared DMEM) are instantiated here in R5; until then
// their read data is tied to 0. Shell: ports final, the design arrives in R3-R7.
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
  logic clear;
  logic [N_ENGINES*isa_pkg::ISA_IMEM_AW-1:0] imem_addr;
  logic [N_ENGINES*32-1:0]          imem_q;
  logic                             dmem_en, dmem_we;
  logic [8:0]                       dmem_addr;
  logic [31:0]                      dmem_wdata, dmem_q;

  // reset synchronizer: the flops have no reset themselves, clear is held while rst_n is low
  sync2 #(.W(1)) u_rst_sync (.clk(clk), .clear(1'b0), .d(~rst_n), .q(clear));

  assign imem_q = '0;
  assign dmem_q = '0;

  chip #(.N_ENGINES(N_ENGINES)) u_chip (
      .clk(clk), .clear(clear), .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in),
      .uio_out(uio_out), .uio_oe(uio_oe), .imem_addr(imem_addr), .imem_q(imem_q),
      .dmem_en(dmem_en), .dmem_we(dmem_we), .dmem_addr(dmem_addr), .dmem_wdata(dmem_wdata),
      .dmem_q(dmem_q));

  wire unused_ok = &{1'b0, ena, imem_addr, dmem_en, dmem_we, dmem_addr, dmem_wdata};
endmodule
