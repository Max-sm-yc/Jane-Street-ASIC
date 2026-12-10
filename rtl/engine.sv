// Mirrors: sw/polyglot/engine.py class Engine (step(pins_in, irq), snapshot()) with engine_ops.py and
// engine_line.py (LINE port, coders), per docs/isa.md "Engine model". One bit-engine: fetch, ALU/shifter, ISR/OSR,
// X/Y, TMR/MATCH, two FIFOs, two CRC banks, divider, line coder. `imem_*` is the SRAM macro read port,
// `cfg_*` the local register bus (the engine owns a local readback mux selected by cfg_addr[7:0]; the chip
// does the N:1 select), `dm_*` the DMEM TDM request port, `host_*` the host control and FIFO ops.
// R2 scope (minimal, lockstep-checked): NOP/JMP-ALWAYS only. Every opcode other than `JMP ALWAYS` acts as a
// NOP (pc+1 with the v1.2 wrap, then its delay), which is exact for the NOP (`MOV Y,Y`) and wrong for every
// other op until R3/R4 implement them. Implemented: host run/halt/step/restart, divider, delay, fetch, and
// the DIV and WRAP registers of the local register bus. Everything else is shell, logic arrives in R3/R4.
module engine #(
    parameter int FIFO_DEPTH = 4
) (
    input  logic                    clk,
    input  logic                    clear,
    // pins (already synchronized by the chip)
    input  logic [15:0]             pins_in,
    output logic [15:0]             pins_out,
    output logic [15:0]             pins_oe,
    // shared IRQ flags
    input  logic [7:0]              irq_in,
    output logic [7:0]              irq_set,
    output logic [7:0]              irq_clr,
    // IMEM read port
    output logic [isa_pkg::ISA_IMEM_AW-1:0]  imem_addr,
    input  logic [31:0]             imem_q,
    // local register bus
    input  logic                    cfg_we,
    input  logic [7:0]              cfg_addr,
    input  logic [31:0]             cfg_wdata,
    output logic [31:0]             cfg_rdata,
    output logic                    cfg_err,
    // host control (applied at the end of the clk)
    input  logic                    host_run,
    input  logic                    host_halt,
    input  logic                    host_step,
    input  logic                    host_restart,
    input  logic                    host_exec_valid,
    input  logic [31:0]             host_exec_word,
    input  logic                    host_tx_push,
    input  logic [31:0]             host_tx_din,
    input  logic                    host_rx_pop,
    output logic [31:0]             host_rx_dout,
    output logic                    host_rx_empty,
    output logic                    host_tx_full,
    output logic                    running,
    output logic                    exec_pending,
    output logic                    ovf_flag,
    // DMEM TDM port
    output logic                    dm_req,
    output logic                    dm_we,
    output logic [8:0]              dm_addr,
    output logic [31:0]             dm_wdata,
    input  logic                    dm_gnt,
    input  logic [31:0]             dm_rdata,
    input  logic                    dm_rvalid
);
  logic [isa_pkg::ISA_IMEM_AW-1:0] f_pc;
  logic [31:0]            f_instr;
  logic                   tick;
  logic [23:0]            div_acc;
  logic [31:0]            crc_a, crc_a_res, crc_a_cfg, crc_b, crc_b_res, crc_b_cfg;
  logic                   crc_a_ok, crc_b_ok;
  logic [31:0]            txf_dout, rxf_dout;
  logic                   txf_empty, txf_full, rxf_empty, rxf_full;
  logic [$clog2(FIFO_DEPTH+1)-1:0] txf_count, rxf_count;

  // ---- R2 logic ---------------------------------------------------------------------------------
  localparam int AW = isa_pkg::ISA_IMEM_AW;
  localparam int DW = isa_pkg::ISA_DELAY_W;

  // the register fields and the instruction fields must fit the widths used below
  if (isa_pkg::F_JMP_TARGET_W < AW) begin : g_chk_target
    $error("JMP target field is narrower than the IMEM address");
  end
  if (isa_pkg::REG_E_WRAP_WRAP_BOTTOM_W != AW || isa_pkg::REG_E_WRAP_WRAP_TOP_W != AW) begin : g_chk_wrap
    $error("WRAP register fields must be IMEM-address wide");
  end
  if (isa_pkg::REG_E_DIV_DIV_INT_W != 16 || isa_pkg::REG_E_DIV_DIV_FRAC_W != 8) begin : g_chk_div
    $error("divider is built for a 16.8 period");
  end

  logic          running_q, step_pend_q, wrap_en_q;
  logic [isa_pkg::REG_E_DIV_DIV_INT_W-1:0]  div_int_q;
  logic [isa_pkg::REG_E_DIV_DIV_FRAC_W-1:0] div_frac_q;
  logic [AW-1:0] wrap_bottom_q, wrap_top_q;
  logic [DW-1:0] delay_left_q;
  logic          running_n, go, execute, is_jmp, cfg_ok, div_wr_chg;
  logic [isa_pkg::ISA_OP_W-1:0]     i_op;
  logic [isa_pkg::F_JMP_COND_W-1:0] i_cond;
  logic [DW-1:0] i_delay;
  logic [AW-1:0] i_target;

  assign i_op     = f_instr[isa_pkg::ISA_OP_LSB+:isa_pkg::ISA_OP_W];
  assign i_delay  = f_instr[isa_pkg::ISA_DELAY_LSB+:isa_pkg::ISA_DELAY_W];
  assign i_cond   = f_instr[isa_pkg::F_JMP_COND_LSB+:isa_pkg::F_JMP_COND_W];
  assign i_target = f_instr[isa_pkg::F_JMP_TARGET_LSB+:AW];
  assign is_jmp   = (i_op == isa_pkg::OP_JMP) && (i_cond == isa_pkg::COND_ALWAYS);

  // host ctrl order (Chip._apply_host): config writes, then restart, run, halt (wins over run), step (only if
  // halted after that). A config write is accepted only while the engine is halted (state before this clk's
  // ctrl); a refused write raises cfg_err, which the chip latches into the sticky wr_err.
  assign cfg_ok     = cfg_we && !running_q;
  assign cfg_err    = cfg_we && running_q;
  assign running_n  = host_halt ? 1'b0 : host_run ? 1'b1 : running_q;
  // a changed DIV register re-creates the divider in the model (Engine.reconfigure): acc back to 0
  assign div_wr_chg = cfg_ok && cfg_addr == isa_pkg::REG_E_DIV_OFF &&
                      cfg_wdata[isa_pkg::REG_E_DIV_DIV_FRAC_LSB+:isa_pkg::REG_E_DIV_DIV_FRAC_W] != div_frac_q ||
                      cfg_ok && cfg_addr == isa_pkg::REG_E_DIV_OFF &&
                      cfg_wdata[isa_pkg::REG_E_DIV_DIV_INT_LSB+:isa_pkg::REG_E_DIV_DIV_INT_W] != div_int_q;
  // a tick: the divider's while running, the pending host step while halted (divider bypassed)
  assign go      = running_q ? tick : step_pend_q;
  assign execute = go && (delay_left_q == '0);

  always_ff @(posedge clk) begin
    if (clear) begin
      running_q     <= 1'b0;
      step_pend_q   <= 1'b0;
      delay_left_q  <= '0;
      div_int_q     <= isa_pkg::REG_E_DIV_RST[isa_pkg::REG_E_DIV_DIV_INT_LSB+:isa_pkg::REG_E_DIV_DIV_INT_W];
      div_frac_q    <= isa_pkg::REG_E_DIV_RST[isa_pkg::REG_E_DIV_DIV_FRAC_LSB+:isa_pkg::REG_E_DIV_DIV_FRAC_W];
      wrap_bottom_q <= isa_pkg::REG_E_WRAP_RST[isa_pkg::REG_E_WRAP_WRAP_BOTTOM_LSB+:AW];
      wrap_top_q    <= isa_pkg::REG_E_WRAP_RST[isa_pkg::REG_E_WRAP_WRAP_TOP_LSB+:AW];
      wrap_en_q     <= isa_pkg::REG_E_WRAP_RST[isa_pkg::REG_E_WRAP_WRAP_EN_LSB];
    end else begin
      running_q <= running_n;
      if (host_restart) begin
        delay_left_q <= '0;
        step_pend_q  <= 1'b0;
      end else begin
        if (go) delay_left_q <= (delay_left_q != '0) ? delay_left_q - DW'(1) : i_delay;
        if (!running_q) step_pend_q <= 1'b0;   // a pending step is consumed only while halted
      end
      if (host_step && !running_n) step_pend_q <= 1'b1;
      if (cfg_ok && cfg_addr == isa_pkg::REG_E_DIV_OFF) begin
        div_int_q  <= cfg_wdata[isa_pkg::REG_E_DIV_DIV_INT_LSB+:isa_pkg::REG_E_DIV_DIV_INT_W];
        div_frac_q <= cfg_wdata[isa_pkg::REG_E_DIV_DIV_FRAC_LSB+:isa_pkg::REG_E_DIV_DIV_FRAC_W];
      end
      if (cfg_ok && cfg_addr == isa_pkg::REG_E_WRAP_OFF) begin
        wrap_bottom_q <= cfg_wdata[isa_pkg::REG_E_WRAP_WRAP_BOTTOM_LSB+:AW];
        wrap_top_q    <= cfg_wdata[isa_pkg::REG_E_WRAP_WRAP_TOP_LSB+:AW];
        wrap_en_q     <= cfg_wdata[isa_pkg::REG_E_WRAP_WRAP_EN_LSB];
      end
    end
  end

  fetch u_fetch (
      .clk(clk), .clear(clear), .run(running_q), .restart(host_restart), .advance(execute),
      .pc_load(is_jmp), .pc_load_val(i_target), .wrap_en(wrap_en_q), .wrap_bottom(wrap_bottom_q),
      .wrap_top(wrap_top_q), .exec_valid(1'b0), .exec_word('0), .imem_q(imem_q),
      .imem_addr(imem_addr), .pc(f_pc), .instr(f_instr));

  divider u_div (
      .clk(clk), .clear(clear), .run(running_q), .acc_clr(host_restart | div_wr_chg),
      .div_int(div_int_q), .div_frac(div_frac_q), .resync_edge(1'b0), .tick(tick), .acc(div_acc));

  crc_bank u_crc_a (
      .clk(clk), .clear(clear), .cfg_we(1'b0), .cfg_sel('0), .cfg_wdata('0), .step(1'b0),
      .bit_in(1'b0), .load_init(1'b0), .crc(crc_a), .ok(crc_a_ok), .result(crc_a_res),
      .cfg_rdata(crc_a_cfg));
  crc_bank u_crc_b (
      .clk(clk), .clear(clear), .cfg_we(1'b0), .cfg_sel('0), .cfg_wdata('0), .step(1'b0),
      .bit_in(1'b0), .load_init(1'b0), .crc(crc_b), .ok(crc_b_ok), .result(crc_b_res),
      .cfg_rdata(crc_b_cfg));

  fifo #(.WIDTH(32), .DEPTH(FIFO_DEPTH)) u_txf (
      .clk(clk), .clear(clear), .push(1'b0), .din('0), .pop(1'b0), .dout(txf_dout),
      .empty(txf_empty), .full(txf_full), .count(txf_count));
  fifo #(.WIDTH(32), .DEPTH(FIFO_DEPTH)) u_rxf (
      .clk(clk), .clear(clear), .push(1'b0), .din('0), .pop(1'b0), .dout(rxf_dout),
      .empty(rxf_empty), .full(rxf_full), .count(rxf_count));

  assign pins_out      = '0;
  assign pins_oe       = '0;
  assign irq_set       = '0;
  assign irq_clr       = '0;
  assign cfg_rdata     = '0;
  assign host_rx_dout  = '0;
  assign host_rx_empty = 1'b1;
  assign host_tx_full  = 1'b0;
  assign running       = running_q;
  assign exec_pending  = 1'b0;
  assign ovf_flag      = 1'b0;
  assign dm_req        = 1'b0;
  assign dm_we         = 1'b0;
  assign dm_addr       = '0;
  assign dm_wdata      = '0;
  wire unused_ok = &{1'b0, pins_in, irq_in, host_exec_valid, host_exec_word, host_tx_push,
                     host_tx_din, host_rx_pop, dm_gnt, dm_rdata, dm_rvalid, f_pc, f_instr, tick,
                     div_acc, crc_a, crc_a_res, crc_a_cfg, crc_b, crc_b_res, crc_b_cfg, crc_a_ok,
                     crc_b_ok, txf_dout, rxf_dout, txf_empty, txf_full, rxf_empty, rxf_full,
                     txf_count, rxf_count};
endmodule
