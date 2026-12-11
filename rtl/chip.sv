// Mirrors: sw/polyglot/chip.py class Chip (step(ui_in, uio_in) -> (uo_out, uio_out, uio_oe), snapshot()) and
// docs/isa.md "Chip model": 2-flop input synchronizers, N engines (parameter N_ENGINES, baseline 2), the pin
// merge (pinmux), the shared IRQ flags and IRQ_OUT, the SPI host (spi_target + regmap), and DMEM TDM. The
// SRAM macros (per-engine IMEM, shared DMEM) are not instantiated here: their ports (`imem_*`, `dmem_*`)
// are exposed so the top level can place the macros. `clear` is the synchronous reset from the top.
// Shell: ports final for the vertical slice, logic arrives in R5/R6 (R3 added the pin merge and the engines'
// pin input path: raw pins -> sync2 -> engines, P13-P15 fed back from the merged outputs).
module chip #(
    parameter int N_ENGINES = 2,
    parameter int FIFO_DEPTH = 2
) (
    input  logic                       clk,
`ifdef POLYGLOT_SIM
    // sim-only back door (POLYGLOT_SIM; absent from the synthesized chip): host ctrl masks and one engine
    // config register write, each applied on the clk edge they are driven in; OR'd with / muxed over the
    // SPI+regmap path (R6)
    input  logic [N_ENGINES-1:0]       dbg_run,
    input  logic [N_ENGINES-1:0]       dbg_halt,
    input  logic [N_ENGINES-1:0]       dbg_step,
    input  logic [N_ENGINES-1:0]       dbg_restart,
    input  logic                       dbg_cfg_we,
    input  logic [1:0]                 dbg_cfg_eng,
    input  logic [7:0]                 dbg_cfg_addr,
    input  logic [31:0]                dbg_cfg_wdata,
`endif
    input  logic                       clear,
    input  logic [7:0]                 ui_in,
    output logic [7:0]                 uo_out,
    input  logic [7:0]                 uio_in,
    output logic [7:0]                 uio_out,
    output logic [7:0]                 uio_oe,
    // per-engine IMEM macro read port (write port added with the macro in R5)
    output logic [N_ENGINES*isa_pkg::ISA_IMEM_AW-1:0] imem_addr,
    input  logic [N_ENGINES*32-1:0]    imem_q,
    // shared DMEM macro
    output logic                       dmem_en,
    output logic                       dmem_we,
    output logic [8:0]                 dmem_addr,
    output logic [31:0]                dmem_wdata,
    input  logic [31:0]                dmem_q
);
  localparam int N = N_ENGINES;

  // host back door as seen by the engines: the debug ports in sim, constant 0 otherwise
  logic [N-1:0] h_run, h_halt, h_step, h_restart;
  logic         h_cfg_we;
  logic [1:0]   h_cfg_eng;
  logic [7:0]   h_cfg_addr;
  logic [31:0]  h_cfg_wdata;
  logic         wr_err_q;
`ifdef POLYGLOT_SIM
  assign {h_run, h_halt, h_step, h_restart} = {dbg_run, dbg_halt, dbg_step, dbg_restart};
  assign {h_cfg_we, h_cfg_eng, h_cfg_addr, h_cfg_wdata} = {dbg_cfg_we, dbg_cfg_eng, dbg_cfg_addr, dbg_cfg_wdata};
`else
  assign {h_run, h_halt, h_step, h_restart} = '0;
  assign {h_cfg_we, h_cfg_eng, h_cfg_addr, h_cfg_wdata} = '0;
`endif

  logic [15:0]    pin_in_raw, pin_in_s, pin_fb;
  logic [7:0]     ui_in_s;
  logic [N*16-1:0] eng_out, eng_oe;
  logic [2:0]     uo_pins;
  logic [7:0]     irq_flags, irq_out_mask;
  logic [N-1:0]   e_running, e_exec_pending, e_cfg_we, e_cfg_err, e_ovf;
  logic [N*32-1:0] e_cfg_rdata;
  logic [7:0]     cfg_addr;
  logic [31:0]    cfg_wdata, reg_rdata;
  logic           miso, op_valid, rd_req, spi_wr_err, rm_wr_err, ctrl_we;
  logic [7:0]     op_cmd, irq_flags_clr;
  logic [1:0]     op_eng;
  logic [15:0]    op_addr;
  logic [31:0]    op_wdata, ctrl_val;
  logic [N*9-1:0] dm_addr_e;
  logic [N-1:0]   dm_req_e, dm_we_e, dm_gnt_e, dm_rvalid_e;
  logic [N*32-1:0] dm_wdata_e, dm_rdata_e;
  logic [N*8-1:0] e_irq_set, e_irq_clr;
  logic [N*32-1:0] e_rx_dout;
  logic [N-1:0]   e_rx_empty, e_tx_full;
  logic [31:0]    host_rdata;
  logic           host_rvalid;

  sync2 #(.W(8)) u_sync_ui (.clk(clk), .clear(clear), .d(ui_in), .q(ui_in_s));
  sync2 #(.W(16)) u_sync_pins (.clk(clk), .clear(clear), .d(pin_in_raw), .q(pin_in_s));

  pinmux #(.N(N)) u_pinmux (
      .eng_out(eng_out), .eng_oe(eng_oe), .ui_in_pins(ui_in[4:0]), .uio_in(uio_in),
      .pin_in(pin_in_raw), .fb(pin_fb), .uio_out(uio_out), .uio_oe(uio_oe), .uo_pins(uo_pins));

  for (genvar e = 0; e < N; e++) begin : g_eng
    engine #(.FIFO_DEPTH(FIFO_DEPTH)) u_engine (
        .clk(clk), .clear(clear), .pins_in(pin_in_s | pin_fb), .pins_out(eng_out[e*16+:16]),
        .pins_oe(eng_oe[e*16+:16]), .irq_in(irq_flags), .irq_set(e_irq_set[e*8+:8]), .irq_clr(e_irq_clr[e*8+:8]),
        .imem_addr(imem_addr[e*isa_pkg::ISA_IMEM_AW+:isa_pkg::ISA_IMEM_AW]), .imem_q(imem_q[e*32+:32]),
        .cfg_we(e_cfg_we[e] | (h_cfg_we & (h_cfg_eng == 2'(e)))),
        .cfg_addr(h_cfg_we ? h_cfg_addr : cfg_addr),
        .cfg_wdata(h_cfg_we ? h_cfg_wdata : cfg_wdata),
        .cfg_rdata(e_cfg_rdata[e*32+:32]), .cfg_err(e_cfg_err[e]), .host_run(h_run[e]),
        .host_halt(h_halt[e]), .host_step(h_step[e]), .host_restart(h_restart[e]),
        .host_exec_valid(1'b0),
        .host_exec_word('0), .host_tx_push(1'b0), .host_tx_din('0), .host_rx_pop(1'b0),
        .host_rx_dout(e_rx_dout[e*32+:32]), .host_rx_empty(e_rx_empty[e]), .host_tx_full(e_tx_full[e]), .running(e_running[e]),
        .exec_pending(e_exec_pending[e]), .ovf_flag(e_ovf[e]), .dm_req(dm_req_e[e]),
        .dm_we(dm_we_e[e]), .dm_addr(dm_addr_e[e*9+:9]), .dm_wdata(dm_wdata_e[e*32+:32]),
        .dm_gnt(dm_gnt_e[e]), .dm_rdata(dm_rdata_e[e*32+:32]), .dm_rvalid(dm_rvalid_e[e]));
  end

  spi_target u_spi (
      .clk(clk), .clear(clear), .sck(ui_in_s[7]), .cs_n(ui_in_s[6]), .mosi(ui_in_s[5]),
      .miso(miso), .op_valid(op_valid), .op_cmd(op_cmd), .op_eng(op_eng), .op_addr(op_addr),
      .op_wdata(op_wdata), .reg_rdata(reg_rdata), .status('0), .rd_data(host_rdata),
      .rd_valid(host_rvalid), .rd_ok(1'b0), .rd_req(rd_req), .wr_err_set(spi_wr_err));

  regmap #(.N(N)) u_regmap (
      .clk(clk), .clear(clear), .reg_we(1'b0), .reg_addr('0), .reg_wdata('0),
      .reg_rdata(reg_rdata), .eng_cfg_we(e_cfg_we), .eng_cfg_addr(cfg_addr),
      .eng_cfg_wdata(cfg_wdata), .eng_cfg_rdata(e_cfg_rdata), .eng_cfg_err(e_cfg_err),
      .eng_running(e_running), .eng_exec_pending(e_exec_pending), .irq_flags(irq_flags),
      .irq_flags_clr(irq_flags_clr), .irq_out_mask(irq_out_mask), .status('0),
      .ctrl_we(ctrl_we), .ctrl_val(ctrl_val), .wr_err_set(rm_wr_err));

  dmem_tdm #(.N(N)) u_dmem (
      .clk(clk), .clear(clear), .eng_req(dm_req_e), .eng_we(dm_we_e), .eng_addr(dm_addr_e),
      .eng_wdata(dm_wdata_e), .eng_gnt(dm_gnt_e), .eng_rdata(dm_rdata_e),
      .eng_rvalid(dm_rvalid_e), .host_req(1'b0), .host_we(1'b0), .host_addr('0),
      .host_wdata('0), .host_rdata(host_rdata), .host_rvalid(host_rvalid), .ram_en(dmem_en),
      .ram_we(dmem_we), .ram_addr(dmem_addr), .ram_wdata(dmem_wdata), .ram_q(dmem_q));

  assign irq_flags = '0;
  // sticky write-error flag (model Chip.wr_err): a config write refused by a running engine. Cleared by reset
  // only until the ERR_FLAGS W1C register arrives (R6).
  always_ff @(posedge clk) begin
    if (clear)             wr_err_q <= 1'b0;
    else if (|e_cfg_err)   wr_err_q <= 1'b1;
  end
  assign uo_out    = {miso, 1'b0, uo_pins, 3'b000};
  wire unused_ok = &{1'b0, wr_err_q, ui_in_s[4:0], irq_out_mask, e_ovf, op_valid, op_cmd, op_eng, op_addr,
                     op_wdata, ctrl_we, ctrl_val, irq_flags_clr, rd_req, spi_wr_err, rm_wr_err,
                     e_irq_set, e_irq_clr, e_rx_dout, e_rx_empty, e_tx_full};
endmodule
