// Mirrors: the Tiny Tapeout pin interface of sw/polyglot/chip.py Chip.step(ui_in, uio_in) ->
// (uo_out, uio_out, uio_oe) and the pin map of docs/host.md "Chip pins". Everything of the design except the
// thin wrapper polyglot_top: reset synchronizer, chip (N engines), and the IMEM SRAM macros. (Named
// polyglot_chip, not polyglot_core: src/polyglot_core.v is the Hardcaml spike module.)
// rst_n goes through a 2-flop synchronizer into the synchronous active-high `clear` that every flop uses
// (no async resets). Macro A_MEN is low while clear is high (docs plan "Reset").
// The `dbg_*` inputs exist only with `POLYGLOT_SIM` defined: they are the sim-only back door of the lockstep
// harness (config register poke and host run/halt/step/restart masks, applied on the clk edge like the host
// path). Without the define the ports are absent and the chip sees constant 0 (scripts/check_no_dbg.sh proves
// the synthesized top is identical either way); the real host path (regmap/SPI) arrives in R6.
// IMEM is the RM_IHPSG13_1P_256x32_c2_bm_bist macro per engine (read-only here; the write port arrives in R6).
module polyglot_chip #(
    parameter int N_ENGINES = 2
) (
    input  logic       clk,
`ifdef POLYGLOT_SIM
    input  logic [N_ENGINES-1:0] dbg_run,
    input  logic [N_ENGINES-1:0] dbg_halt,
    input  logic [N_ENGINES-1:0] dbg_step,
    input  logic [N_ENGINES-1:0] dbg_restart,
    input  logic                 dbg_cfg_we,
    input  logic [1:0]           dbg_cfg_eng,
    input  logic [7:0]           dbg_cfg_addr,
    input  logic [31:0]          dbg_cfg_wdata,
`endif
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

  for (genvar e = 0; e < N_ENGINES; e++) begin : g_imem
    RM_IHPSG13_1P_256x32_c2_bm_bist u_imem (
        .A_CLK(clk), .A_MEN(~clear), .A_WEN(1'b0), .A_REN(1'b1),
        .A_ADDR(imem_addr[e*isa_pkg::ISA_IMEM_AW+:isa_pkg::ISA_IMEM_AW]), .A_DIN(32'd0),
        .A_DLY(1'b1), .A_DOUT(imem_q[e*32+:32]), .A_BM(32'hFFFFFFFF), .A_BIST_CLK(1'b0),
        .A_BIST_EN(1'b0), .A_BIST_MEN(1'b0), .A_BIST_WEN(1'b0), .A_BIST_REN(1'b0),
        .A_BIST_ADDR(8'd0), .A_BIST_DIN(32'd0), .A_BIST_BM(32'd0));
  end

  assign dmem_q = '0;

  chip #(.N_ENGINES(N_ENGINES)) u_chip (
`ifdef POLYGLOT_SIM
      .dbg_run(dbg_run), .dbg_halt(dbg_halt), .dbg_step(dbg_step), .dbg_restart(dbg_restart),
      .dbg_cfg_we(dbg_cfg_we), .dbg_cfg_eng(dbg_cfg_eng), .dbg_cfg_addr(dbg_cfg_addr),
      .dbg_cfg_wdata(dbg_cfg_wdata),
`endif
      .clk(clk), .clear(clear), .ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in),
      .uio_out(uio_out), .uio_oe(uio_oe), .imem_addr(imem_addr), .imem_q(imem_q),
      .dmem_en(dmem_en), .dmem_we(dmem_we), .dmem_addr(dmem_addr), .dmem_wdata(dmem_wdata),
      .dmem_q(dmem_q));

  wire unused_ok = &{1'b0, ena, dmem_en, dmem_we, dmem_addr, dmem_wdata};
endmodule
