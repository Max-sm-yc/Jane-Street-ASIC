// Mirrors: sw/polyglot/regmap.py class Regmap (read/write, status_word, _g_read/_e_read, _g_write/_e_write) and
// the register tables of docs/host.md. Readback structure (RTL contract): each engine has a local mux on
// addr[7:0] (engine.cfg_rdata); this block does one (N+1):1 select on addr[11:8] (0 = global block, e+1 =
// engine e). Writes to an engine block go to that engine's cfg bus and are accepted only while it is halted.
// Constants come from isa_pkg (generated). Shell: ports final, logic arrives in R6.
module regmap #(
    parameter int N = 2
) (
    input  logic            clk,
    input  logic            clear,
    // host register port (from spi_target)
    input  logic            reg_we,
    input  logic [15:0]     reg_addr,
    input  logic [31:0]     reg_wdata,
    output logic [31:0]     reg_rdata,
    // per-engine local register bus
    output logic [N-1:0]    eng_cfg_we,
    output logic [7:0]      eng_cfg_addr,
    output logic [31:0]     eng_cfg_wdata,
    input  logic [N*32-1:0] eng_cfg_rdata,
    input  logic [N-1:0]    eng_cfg_err,
    input  logic [N-1:0]    eng_running,
    input  logic [N-1:0]    eng_exec_pending,
    // global state
    input  logic [7:0]      irq_flags,
    output logic [7:0]      irq_flags_clr,
    output logic [7:0]      irq_out_mask,
    input  logic [31:0]     status,
    output logic            ctrl_we,
    output logic [31:0]     ctrl_val,
    output logic            wr_err_set
);
  assign reg_rdata     = '0;
  assign eng_cfg_we    = '0;
  assign eng_cfg_addr  = '0;
  assign eng_cfg_wdata = '0;
  assign irq_flags_clr = '0;
  assign irq_out_mask  = '0;
  assign ctrl_we       = 1'b0;
  assign ctrl_val      = '0;
  assign wr_err_set    = 1'b0;
  wire unused_ok = &{1'b0, clk, clear, reg_we, reg_addr, reg_wdata, eng_cfg_rdata, eng_cfg_err,
                     eng_running, eng_exec_pending, irq_flags, status};
endmodule
