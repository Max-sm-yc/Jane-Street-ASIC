// Mirrors: sw/polyglot/engine.py class Engine (step(pins_in, irq), snapshot()) with engine_ops.py and
// engine_line.py (LINE port, coders), per docs/isa.md "Engine model". One bit-engine: fetch, ALU/shifter, ISR/OSR,
// X/Y, TMR/MATCH, two FIFOs, two CRC banks, divider, line coder. `imem_*` is the SRAM macro read port,
// `cfg_*` the local register bus (the engine owns a local readback mux selected by cfg_addr[7:0]; the chip
// does the N:1 select), `dm_*` the DMEM TDM request port, `host_*` the host control and FIFO ops.
//
// R3 scope (lockstep-checked against the model): fetch/delay/stall framework, divider, JMP (ALWAYS, NOT_X, X_DEC,
// NOT_Y, Y_DEC, X_NE_Y, PIN, NOT_PIN, MATCH, NOT_MATCH, TMR_Z; every other cond is "not taken" until R4 and
// Phase 3), SET, SETR, MOV (all MovReg, NONE/INV/REV), ADD/SUB/AND/OR/XOR, JTAB, WAIT PIN and WAIT GPIO with the
// timeout (pulled forward from R4: the one stall source that makes the stall framework testable), TMR, side-set
// with the pin priority (line > side > OUT/SET; the line lands in Phase 3), the sticky `illegal` flag, host
// run/halt/step/restart and the config registers DIV, PIN_IN, PIN_OUT, PIN_SET, PIN_SIDE, SHIFT, WRAP (written
// through cfg_*; a write to a running engine or with an invalid value raises cfg_err and changes nothing).
// Every other legal op (IN, OUT, PUSHPULL, IRQ, CFG, CRC, WAIT IRQ/EDGE) acts as a NOP until R4/Phase 3.
//
// Tick model (docs/isa.md "Per-clk order"): `go` is the divider tick (or the pending host step while halted);
// `execute` = go with delay_left == 0 runs the instruction in `f_instr` (= imem[pc], see fetch.sv). A stalling
// instruction (`stall_now`) holds pc and keeps delay_left at 0. A reserved encoding sets `illegal_q` and runs as
// `MOV Y,Y` with its own delay and side fields. State written by an instruction is written whatever a same-clk
// host restart does (restart only resets pc, delay and the stall: the model applies host ops after the tick).
// Model quirk mirrored on purpose: the DIV register keeps a shadow of the last host-written value
// (`div_cfg_*_q`, the model's EngineConfig); a host write that equals the shadow leaves the live divider alone
// (even after SETR DIV changed it), a different one reloads it and clears the accumulator.
module engine #(
    parameter int FIFO_DEPTH = 2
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
  if (isa_pkg::REG_E_PIN_IN_IN_BASE_W != 4 || isa_pkg::REG_E_PIN_IN_JMP_PIN_W != 4 ||
      isa_pkg::REG_E_PIN_OUT_OUT_BASE_W != 4 || isa_pkg::REG_E_PIN_SET_SET_BASE_W != 4 ||
      isa_pkg::REG_E_PIN_SIDE_SIDE_BASE_W != 4) begin : g_chk_pinbase
    $error("pin base fields are 4 bits");
  end
  if (isa_pkg::REG_E_PIN_OUT_OUT_COUNT_W != 5 || isa_pkg::REG_E_PIN_SET_SET_COUNT_W != 5 ||
      isa_pkg::REG_E_PIN_SIDE_SIDE_COUNT_W != 5) begin : g_chk_pincount
    $error("pin count fields are 5 bits");
  end
  if (isa_pkg::REG_E_SHIFT_PUSH_THRESH_W != 6 || isa_pkg::REG_E_SHIFT_PULL_THRESH_W != 6) begin : g_chk_thresh
    $error("threshold fields are 6 bits");
  end
  if (isa_pkg::F_SET_IMM_W != 16 || isa_pkg::F_SETR_IMM_W != 16 || isa_pkg::F_ADD_IMM_W != 16) begin : g_chk_imm
    $error("SET/SETR/ALU immediates are 16 bits");
  end
  if (isa_pkg::F_WAIT_ALT_W < AW || isa_pkg::F_JTAB_BASE_W < AW) begin : g_chk_addr
    $error("WAIT alt / JTAB base fields are narrower than the IMEM address");
  end

  // ---- reset values of the config registers (generated from a fresh model) -----------------------------
  localparam logic [3:0] RST_IN_BASE   = isa_pkg::REG_E_PIN_IN_RST[isa_pkg::REG_E_PIN_IN_IN_BASE_LSB+:4];
  localparam logic [3:0] RST_JMP_PIN   = isa_pkg::REG_E_PIN_IN_RST[isa_pkg::REG_E_PIN_IN_JMP_PIN_LSB+:4];
  localparam logic [3:0] RST_OUT_BASE  = isa_pkg::REG_E_PIN_OUT_RST[isa_pkg::REG_E_PIN_OUT_OUT_BASE_LSB+:4];
  localparam logic [4:0] RST_OUT_COUNT = isa_pkg::REG_E_PIN_OUT_RST[isa_pkg::REG_E_PIN_OUT_OUT_COUNT_LSB+:5];
  localparam logic [3:0] RST_SET_BASE  = isa_pkg::REG_E_PIN_SET_RST[isa_pkg::REG_E_PIN_SET_SET_BASE_LSB+:4];
  localparam logic [4:0] RST_SET_COUNT = isa_pkg::REG_E_PIN_SET_RST[isa_pkg::REG_E_PIN_SET_SET_COUNT_LSB+:5];
  localparam logic [3:0] RST_SIDE_BASE = isa_pkg::REG_E_PIN_SIDE_RST[isa_pkg::REG_E_PIN_SIDE_SIDE_BASE_LSB+:4];
  localparam logic [4:0] RST_SIDE_COUNT = isa_pkg::REG_E_PIN_SIDE_RST[isa_pkg::REG_E_PIN_SIDE_SIDE_COUNT_LSB+:5];
  localparam logic       RST_IN_SHR    = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_IN_SHIFT_RIGHT_LSB];
  localparam logic       RST_OUT_SHR   = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_OUT_SHIFT_RIGHT_LSB];
  localparam logic       RST_AUTOPUSH  = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_AUTOPUSH_LSB];
  localparam logic       RST_AUTOPULL  = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_AUTOPULL_LSB];
  localparam logic [5:0] RST_PUSH_THR  = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_PUSH_THRESH_LSB+:6];
  localparam logic [5:0] RST_PULL_THR  = isa_pkg::REG_E_SHIFT_RST[isa_pkg::REG_E_SHIFT_PULL_THRESH_LSB+:6];
  localparam logic [15:0] RST_DIV_INT  = isa_pkg::REG_E_DIV_RST[isa_pkg::REG_E_DIV_DIV_INT_LSB+:16];
  localparam logic [7:0]  RST_DIV_FRAC = isa_pkg::REG_E_DIV_RST[isa_pkg::REG_E_DIV_DIV_FRAC_LSB+:8];
  localparam logic [31:0] OSR_EMPTY_CNT = 32'd32;  // reset: OSR empty (docs/isa.md "Engine model")

  // ---- shell wires (crc banks and FIFOs arrive in R4 / Phase 3) ----------------------------------------
  logic [AW-1:0]          f_pc;
  logic [31:0]            f_instr;
  logic                   tick;
  logic [23:0]            div_acc;
  logic [31:0]            crc_a, crc_a_res, crc_a_cfg, crc_b, crc_b_res, crc_b_cfg;
  logic                   crc_a_ok, crc_b_ok;
  logic [31:0]            txf_dout, rxf_dout;
  logic                   txf_empty, txf_full, rxf_empty, rxf_full;
  logic [$clog2(FIFO_DEPTH+1)-1:0] txf_count, rxf_count;

  // ---- state ----------------------------------------------------------------------------------------
  logic          running_q, step_pend_q, stalled_q, illegal_q;
  logic [DW-1:0] delay_left_q;
  logic [31:0]   x_q, y_q, isr_q, osr_q, x_n, y_n;
  logic [5:0]    isr_cnt_q, osr_cnt_q;
  logic [15:0]   tmr_q, matchv_q, matchm_q;
  logic [15:0]   out_q, oe_q, side_pins_q;
  logic          side_on_q;
  // config registers (host written, see the cfg_* write block)
  logic [15:0]   div_int_q, div_cfg_int_q;
  logic [7:0]    div_frac_q, div_cfg_frac_q;
  logic [AW-1:0] wrap_bottom_q, wrap_top_q;
  logic          wrap_en_q;
  logic [3:0]    in_base_q, jmp_pin_q, out_base_q, set_base_q, side_base_q;
  logic [4:0]    out_count_q, set_count_q, side_count_q;
  logic          in_shr_q, out_shr_q, autopush_q, autopull_q;
  logic [5:0]    push_thr_q, pull_thr_q;

  // ---- instruction decode -----------------------------------------------------------------------------
  logic [isa_pkg::ISA_OP_W-1:0] i_op;
  logic [DW-1:0]                i_delay;
  logic [isa_pkg::ISA_SIDE_W-1:0] i_side;
  logic [isa_pkg::F_JMP_COND_W-1:0] j_cond;
  logic [AW-1:0]                j_target;
  logic                         w_pol, w_to_en;
  logic [isa_pkg::F_WAIT_SRC_W-1:0] w_src;
  logic [isa_pkg::F_WAIT_IDX_W-1:0] w_idx;
  logic [AW-1:0]                w_alt;
  logic [isa_pkg::F_MOV_DST_W-1:0]  m_dst, m_src;
  logic [isa_pkg::F_MOV_OP_W-1:0]   m_op;
  logic                         q_clr, q_wait;
  logic [isa_pkg::F_SET_DST_W-1:0]  s_dst, r_dst;
  logic [15:0]                  s_imm, r_imm, a_imm;
  logic                         a_dst_y, a_use_reg;
  logic [isa_pkg::F_CFG_SEL_W-1:0]  c_sel;
  logic [isa_pkg::F_CFG_IMM_W-1:0]  c_imm;
  logic [AW-1:0]                t_base;
  logic [4:0]                   t_lo;
  logic [2:0]                   t_w;

  assign i_op     = f_instr[isa_pkg::ISA_OP_LSB+:isa_pkg::ISA_OP_W];
  assign i_delay  = f_instr[isa_pkg::ISA_DELAY_LSB+:DW];
  assign i_side   = f_instr[isa_pkg::ISA_SIDE_LSB+:isa_pkg::ISA_SIDE_W];
  assign j_cond   = f_instr[isa_pkg::F_JMP_COND_LSB+:isa_pkg::F_JMP_COND_W];
  assign j_target = f_instr[isa_pkg::F_JMP_TARGET_LSB+:AW];
  assign w_pol    = f_instr[isa_pkg::F_WAIT_POL_LSB];
  assign w_src    = f_instr[isa_pkg::F_WAIT_SRC_LSB+:isa_pkg::F_WAIT_SRC_W];
  assign w_idx    = f_instr[isa_pkg::F_WAIT_IDX_LSB+:isa_pkg::F_WAIT_IDX_W];
  assign w_to_en  = f_instr[isa_pkg::F_WAIT_TIMEOUT_EN_LSB];
  assign w_alt    = f_instr[isa_pkg::F_WAIT_ALT_LSB+:AW];
  assign m_dst    = f_instr[isa_pkg::F_MOV_DST_LSB+:isa_pkg::F_MOV_DST_W];
  assign m_op     = f_instr[isa_pkg::F_MOV_OP_LSB+:isa_pkg::F_MOV_OP_W];
  assign m_src    = f_instr[isa_pkg::F_MOV_SRC_LSB+:isa_pkg::F_MOV_SRC_W];
  assign q_clr    = f_instr[isa_pkg::F_IRQ_CLR_LSB];
  assign q_wait   = f_instr[isa_pkg::F_IRQ_WAIT_LSB];
  assign s_dst    = f_instr[isa_pkg::F_SET_DST_LSB+:isa_pkg::F_SET_DST_W];
  assign s_imm    = f_instr[isa_pkg::F_SET_IMM_LSB+:16];
  assign r_dst    = f_instr[isa_pkg::F_SETR_DST_LSB+:isa_pkg::F_SETR_DST_W];
  assign r_imm    = f_instr[isa_pkg::F_SETR_IMM_LSB+:16];
  assign a_dst_y  = f_instr[isa_pkg::F_ADD_DST_LSB];
  assign a_use_reg = f_instr[isa_pkg::F_ADD_USE_REG_LSB];
  assign a_imm    = f_instr[isa_pkg::F_ADD_IMM_LSB+:16];
  assign c_sel    = f_instr[isa_pkg::F_CFG_SEL_LSB+:isa_pkg::F_CFG_SEL_W];
  assign c_imm    = f_instr[isa_pkg::F_CFG_IMM_LSB+:isa_pkg::F_CFG_IMM_W];
  assign t_base   = f_instr[isa_pkg::F_JTAB_BASE_LSB+:AW];
  assign t_lo     = f_instr[isa_pkg::F_JTAB_LO_LSB+:5];
  assign t_w      = f_instr[isa_pkg::F_JTAB_WIDTH_LSB+:3];

  // reserved encodings (isa.py check_reserved, plus opcodes above SETR): run as MOV Y,Y and set `illegal`
  logic [isa_pkg::F_CFG_IMM_W-1:0] c_mask;
  logic                            c_bad, illegal, ok;
  always_comb begin
    case (c_sel)
      isa_pkg::CFGSEL_CODER_TX:   c_mask = isa_pkg::CFG_MASK_CODER_TX;
      isa_pkg::CFGSEL_CODER_RX:   c_mask = isa_pkg::CFG_MASK_CODER_RX;
      isa_pkg::CFGSEL_CRC_CTL:    c_mask = isa_pkg::CFG_MASK_CRC_CTL;
      isa_pkg::CFGSEL_RESYNC:     c_mask = isa_pkg::CFG_MASK_RESYNC;
      isa_pkg::CFGSEL_DIV_FRAC:   c_mask = isa_pkg::CFG_MASK_DIV_FRAC;
      isa_pkg::CFGSEL_LINE_FORCE: c_mask = isa_pkg::CFG_MASK_LINE_FORCE;
      default:                    c_mask = '0;
    endcase
  end
  assign c_bad = (c_sel > isa_pkg::CFGSEL_LINE_FORCE) || ((c_imm & ~c_mask) != '0) ||
                 ((c_sel == isa_pkg::CFGSEL_CODER_TX || c_sel == isa_pkg::CFGSEL_CODER_RX) &&
                  c_imm[3:0] > 4'(isa_pkg::ISA_MAX_CODER_MODE));
  assign illegal = (i_op > isa_pkg::OP_SETR) ||
                   (i_op == isa_pkg::OP_JMP && j_cond > 5'(isa_pkg::ISA_MAX_COND)) ||
                   (i_op == isa_pkg::OP_WAIT &&
                    ((w_src == isa_pkg::WAITSRC_EDGE && w_idx > 5'(isa_pkg::ISA_EDGE_IDX_MAX)) ||
                     (w_src == isa_pkg::WAITSRC_IRQ && w_idx > 5'd7))) ||
                   (i_op == isa_pkg::OP_MOV && m_op == 2'd3) ||
                   (i_op == isa_pkg::OP_IRQ && q_clr && q_wait) ||
                   (i_op == isa_pkg::OP_CFG && c_bad);
  assign ok = ~illegal;

  logic is_jmp, is_wait, is_mov, is_set, is_setr, is_jtab, is_alu;
  assign is_jmp  = ok && i_op == isa_pkg::OP_JMP;
  assign is_wait = ok && i_op == isa_pkg::OP_WAIT;
  assign is_mov  = ok && i_op == isa_pkg::OP_MOV;
  assign is_set  = ok && i_op == isa_pkg::OP_SET;
  assign is_setr = ok && i_op == isa_pkg::OP_SETR;
  assign is_jtab = ok && i_op == isa_pkg::OP_JTAB;
  assign is_alu  = ok && i_op >= isa_pkg::OP_ADD && i_op <= isa_pkg::OP_XOR;

  // ---- tick, stall, side-set ---------------------------------------------------------------------------
  logic go, execute, stall_now, adv, side_apply;
  assign go      = running_q ? tick : step_pend_q;
  assign execute = go && (delay_left_q == '0);
  assign adv     = execute && !stall_now;
  assign side_apply = execute && (side_count_q != 5'd0) && !stalled_q;

  // ---- JMP condition and WAIT ---------------------------------------------------------------------------
  logic        pin_j, m_hit, cond_t, jmp_taken;
  logic [15:0] m_win;
  assign pin_j = pins_in[jmp_pin_q];
  // MATCH looks at the newest 16 ISR bits (docs/isa.md Cond 10)
  assign m_win = in_shr_q ? isr_q[31:16] : isr_q[15:0];
  assign m_hit = (m_win & matchm_q) == matchv_q;
  always_comb begin
    case (j_cond)
      isa_pkg::COND_ALWAYS:    cond_t = 1'b1;
      isa_pkg::COND_NOT_X:     cond_t = x_q == '0;
      isa_pkg::COND_X_DEC:     cond_t = x_q != '0;
      isa_pkg::COND_NOT_Y:     cond_t = y_q == '0;
      isa_pkg::COND_Y_DEC:     cond_t = y_q != '0;
      isa_pkg::COND_X_NE_Y:    cond_t = x_q != y_q;
      isa_pkg::COND_PIN:       cond_t = pin_j;
      isa_pkg::COND_NOT_PIN:   cond_t = !pin_j;
      isa_pkg::COND_MATCH:     cond_t = m_hit;
      isa_pkg::COND_NOT_MATCH: cond_t = !m_hit;
      isa_pkg::COND_TMR_Z:     cond_t = tmr_q == '0;
      default:                 cond_t = 1'b0;   // OSRE, ISRF, CRC_*, RX_BOTH_LOW, STUFF_ERR, IRQ_SET, LTX/LRX: R4/Phase 3
    endcase
  end
  assign jmp_taken = is_jmp && cond_t;

  logic w_impl, w_lvl, w_met, w_to, wait_alt;
  assign w_impl   = is_wait && (w_src == isa_pkg::WAITSRC_PIN || w_src == isa_pkg::WAITSRC_GPIO);
  assign w_lvl    = (w_src == isa_pkg::WAITSRC_PIN) ? pins_in[4'(in_base_q + w_idx[3:0])] : pins_in[w_idx[3:0]];
  assign w_met    = w_lvl == w_pol;
  assign w_to     = w_to_en && tmr_q == '0;
  assign stall_now = w_impl && !w_met && !w_to;
  assign wait_alt  = w_impl && !w_met && w_to;

  // ---- data path: shifter (JTAB, MOV REV, MOV src PINS), MOV, ALU --------------------------------------
  logic [15:0] oe_eff;
  logic [15:0] smask, side_bits, wr_bits, wr_mask;
  logic [31:0] mov_raw, mov_pre, mov_val, sh_v, sh_fill, sh_y;
  logic [5:0]  sh_amt;
  logic        mov_via_sh;
  logic [AW-1:0] jt_addr;
  logic [7:0]  jt_mask;

  // MOV src PINDIRS reads the effective OE: side-set already applied by this very instruction
  assign oe_eff = oe_q | ((side_on_q || side_apply) ? smask : 16'h0000);
  always_comb begin
    case (m_src)
      isa_pkg::MOVREG_PINS:    mov_raw = {pins_in, pins_in};   // bit k = pin (in_base + k) mod 16, via the shifter
      isa_pkg::MOVREG_X:       mov_raw = x_q;
      isa_pkg::MOVREG_Y:       mov_raw = y_q;
      isa_pkg::MOVREG_NULL:    mov_raw = '0;
      isa_pkg::MOVREG_ISR:     mov_raw = isr_q;
      isa_pkg::MOVREG_OSR:     mov_raw = osr_q;
      isa_pkg::MOVREG_PINDIRS: mov_raw = {16'h0000, oe_eff};
      default:                 mov_raw = {{(32-AW){1'b0}}, f_pc};   // MOVREG_PC: the executing instruction's address
    endcase
  end
  assign mov_via_sh = (m_src == isa_pkg::MOVREG_PINS) || (m_op == isa_pkg::MOVOP_REV);
  assign sh_v    = is_jtab ? isr_q : mov_raw;
  assign sh_fill = is_jtab ? 32'h0 : {pins_in, pins_in};
  assign sh_amt  = is_jtab ? {1'b0, t_lo} : (m_src == isa_pkg::MOVREG_PINS) ? {2'b00, in_base_q} : 6'd0;

  shifter u_shift (
      .v(sh_v), .fill(sh_fill), .amt(sh_amt), .rev_in(1'b0),
      .rev_out(!is_jtab && m_op == isa_pkg::MOVOP_REV), .y(sh_y));

  assign mov_pre = mov_via_sh ? sh_y : mov_raw;
  assign mov_val = (m_op == isa_pkg::MOVOP_INV) ? ~mov_pre : mov_pre;

  // JTAB: pc = (base + ISR[lo+width-1:lo]) mod 256, width 0 means 8
  assign jt_mask = (t_w == 3'd0) ? 8'hFF : ((8'd1 << t_w) - 8'd1);
  assign jt_addr = t_base + (sh_y[7:0] & jt_mask);

  logic [31:0] alu_a, alu_b, alu_sum, alu_r;
  logic        alu_sub;
  assign alu_sub = i_op == isa_pkg::OP_SUB;
  assign alu_a   = a_dst_y ? y_q : x_q;
  assign alu_b   = a_use_reg ? (a_dst_y ? x_q : y_q) : {16'h0000, a_imm};
  assign alu_sum = alu_a + (alu_sub ? ~alu_b : alu_b) + {31'd0, alu_sub};
  always_comb begin
    case (i_op)
      isa_pkg::OP_AND: alu_r = alu_a & alu_b;
      isa_pkg::OP_OR:  alu_r = alu_a | alu_b;
      isa_pkg::OP_XOR: alu_r = alu_a ^ alu_b;
      default:         alu_r = alu_sum;   // ADD, SUB
    endcase
  end

  // ---- pins: OUT/SET/MOV writes and side-set ------------------------------------------------------------
  logic        wr_pins, wr_dirs;
  logic [15:0] wr_val;
  logic [3:0]  wr_base;
  logic [4:0]  wr_n;
  assign wr_pins = execute && ((is_set && s_dst == isa_pkg::SETDST_PINS) || (is_mov && m_dst == isa_pkg::MOVREG_PINS));
  assign wr_dirs = execute && ((is_set && s_dst == isa_pkg::SETDST_PINDIRS) || (is_mov && m_dst == isa_pkg::MOVREG_PINDIRS));
  assign wr_val  = is_set ? s_imm : mov_val[15:0];
  assign wr_base = is_set ? set_base_q : out_base_q;
  assign wr_n    = is_set ? set_count_q : out_count_q;

  pin_spread u_wr (.val(wr_val), .base(wr_base), .n(wr_n), .bits(wr_bits), .mask(wr_mask));
  pin_spread u_side (.val({12'h000, i_side}), .base(side_base_q), .n(side_count_q), .bits(side_bits), .mask(smask));

  // line > side > OUT/SET (the line TX lands in Phase 3); side-set pins always have OE forced to 1
  assign pins_out = (out_q & ~smask) | (side_on_q ? side_pins_q : 16'h0000);
  assign pins_oe  = oe_q | (side_on_q ? smask : 16'h0000);

  // ---- host config writes (accepted only while halted and valid, like regmap._e_write) --------------------
  logic running_n, cfg_ok, cfg_valid, div_wr_chg;
  logic [15:0] cw_div_int;
  logic [7:0]  cw_div_frac;
  assign cw_div_int  = cfg_wdata[isa_pkg::REG_E_DIV_DIV_INT_LSB+:16];
  assign cw_div_frac = cfg_wdata[isa_pkg::REG_E_DIV_DIV_FRAC_LSB+:8];
  always_comb begin
    cfg_valid = 1'b1;
    case (cfg_addr)
      isa_pkg::REG_E_PIN_OUT_OFF:
        cfg_valid = cfg_wdata[isa_pkg::REG_E_PIN_OUT_OUT_COUNT_LSB+:5] <= 5'd16;
      isa_pkg::REG_E_PIN_SET_OFF:
        cfg_valid = cfg_wdata[isa_pkg::REG_E_PIN_SET_SET_COUNT_LSB+:5] <= 5'd16;
      isa_pkg::REG_E_PIN_SIDE_OFF:
        cfg_valid = cfg_wdata[isa_pkg::REG_E_PIN_SIDE_SIDE_COUNT_LSB+:5] <= 5'd16;
      isa_pkg::REG_E_SHIFT_OFF:
        cfg_valid = cfg_wdata[isa_pkg::REG_E_SHIFT_PUSH_THRESH_LSB+:6] != 6'd0 &&
                    cfg_wdata[isa_pkg::REG_E_SHIFT_PUSH_THRESH_LSB+:6] <= 6'd32 &&
                    cfg_wdata[isa_pkg::REG_E_SHIFT_PULL_THRESH_LSB+:6] != 6'd0 &&
                    cfg_wdata[isa_pkg::REG_E_SHIFT_PULL_THRESH_LSB+:6] <= 6'd32;
      default: cfg_valid = 1'b1;
    endcase
  end
  // host ctrl order (Chip._apply_host): config writes, then restart, run, halt (wins over run), step (only if
  // halted after that). A refused write (running engine or invalid value) raises cfg_err, which the chip
  // latches into the sticky wr_err.
  assign cfg_ok     = cfg_we && !running_q && cfg_valid;
  assign cfg_err    = cfg_we && (running_q || !cfg_valid);
  assign running_n  = host_halt ? 1'b0 : host_run ? 1'b1 : running_q;
  // a DIV write that differs from the shadow (the model's EngineConfig) re-creates the divider: live period
  // from the write, acc back to 0
  assign div_wr_chg = cfg_ok && cfg_addr == isa_pkg::REG_E_DIV_OFF &&
                      (cw_div_frac != div_cfg_frac_q || cw_div_int != div_cfg_int_q);

  // ---- next-state of X and Y ---------------------------------------------------------------------------
  always_comb begin
    x_n = x_q;
    y_n = y_q;
    if (execute) begin
      if (is_set && s_dst == isa_pkg::SETDST_X)                    x_n = {16'h0000, s_imm};
      else if (is_mov && m_dst == isa_pkg::MOVREG_X)               x_n = mov_val;
      else if (is_alu && !a_dst_y)                                 x_n = alu_r;
      else if (is_jmp && j_cond == isa_pkg::COND_X_DEC)            x_n = x_q - 32'd1;
      if (is_set && s_dst == isa_pkg::SETDST_Y)                    y_n = {16'h0000, s_imm};
      else if (is_mov && m_dst == isa_pkg::MOVREG_Y)               y_n = mov_val;
      else if (is_alu && a_dst_y)                                  y_n = alu_r;
      else if (is_jmp && j_cond == isa_pkg::COND_Y_DEC)            y_n = y_q - 32'd1;
    end
  end

  logic setr_tmr;
  assign setr_tmr = execute && is_setr && r_dst == isa_pkg::SETRDST_TMR;

  always_ff @(posedge clk) begin
    if (clear) begin
      running_q     <= 1'b0;
      step_pend_q   <= 1'b0;
      stalled_q     <= 1'b0;
      illegal_q     <= 1'b0;
      delay_left_q  <= '0;
      x_q           <= '0;
      y_q           <= '0;
      isr_q         <= '0;
      osr_q         <= '0;
      isr_cnt_q     <= '0;
      osr_cnt_q     <= OSR_EMPTY_CNT[5:0];
      tmr_q         <= '0;
      matchv_q      <= '0;
      matchm_q      <= '0;
      out_q         <= '0;
      oe_q          <= '0;
      side_pins_q   <= '0;
      side_on_q     <= 1'b0;
      div_int_q     <= RST_DIV_INT;
      div_frac_q    <= RST_DIV_FRAC;
      div_cfg_int_q <= RST_DIV_INT;
      div_cfg_frac_q <= RST_DIV_FRAC;
      wrap_bottom_q <= isa_pkg::REG_E_WRAP_RST[isa_pkg::REG_E_WRAP_WRAP_BOTTOM_LSB+:AW];
      wrap_top_q    <= isa_pkg::REG_E_WRAP_RST[isa_pkg::REG_E_WRAP_WRAP_TOP_LSB+:AW];
      wrap_en_q     <= isa_pkg::REG_E_WRAP_RST[isa_pkg::REG_E_WRAP_WRAP_EN_LSB];
      in_base_q     <= RST_IN_BASE;
      jmp_pin_q     <= RST_JMP_PIN;
      out_base_q    <= RST_OUT_BASE;
      out_count_q   <= RST_OUT_COUNT;
      set_base_q    <= RST_SET_BASE;
      set_count_q   <= RST_SET_COUNT;
      side_base_q   <= RST_SIDE_BASE;
      side_count_q  <= RST_SIDE_COUNT;
      in_shr_q      <= RST_IN_SHR;
      out_shr_q     <= RST_OUT_SHR;
      autopush_q    <= RST_AUTOPUSH;
      autopull_q    <= RST_AUTOPULL;
      push_thr_q    <= RST_PUSH_THR;
      pull_thr_q    <= RST_PULL_THR;
    end else begin
      running_q <= running_n;
      if (host_restart) begin
        delay_left_q <= '0;
        stalled_q    <= 1'b0;
        step_pend_q  <= 1'b0;
      end else begin
        if (go) begin
          if (delay_left_q != '0)  delay_left_q <= delay_left_q - DW'(1);
          else if (!stall_now)     delay_left_q <= i_delay;
        end
        if (execute) stalled_q <= stall_now;
        if (!running_q) step_pend_q <= 1'b0;   // a pending step is consumed only while halted
      end
      if (host_step && !running_n) step_pend_q <= 1'b1;

      // instruction effects
      x_q <= x_n;
      y_q <= y_n;
      if (execute && illegal) illegal_q <= 1'b1;
      if (execute && is_mov && m_dst == isa_pkg::MOVREG_ISR) begin
        isr_q     <= mov_val;
        isr_cnt_q <= '0;
      end
      if (execute && is_mov && m_dst == isa_pkg::MOVREG_OSR) begin
        osr_q     <= mov_val;
        osr_cnt_q <= '0;
      end
      if (go) begin  // TMR: every tick, unless SETR TMR ran on this tick (SETR wins)
        if (setr_tmr)           tmr_q <= r_imm;
        else if (tmr_q != '0)   tmr_q <= tmr_q - 16'd1;
      end
      if (execute && is_setr && r_dst == isa_pkg::SETRDST_MATCHV) matchv_q <= r_imm;
      if (execute && is_setr && r_dst == isa_pkg::SETRDST_MATCHM) matchm_q <= r_imm;
      if (execute && is_setr && r_dst == isa_pkg::SETRDST_DIV)    div_int_q <= r_imm;   // acc is not touched
      if (wr_pins) out_q <= (out_q & ~wr_mask) | wr_bits;
      if (wr_dirs) oe_q  <= (oe_q & ~wr_mask) | wr_bits;
      if (side_apply) begin
        side_on_q   <= 1'b1;
        side_pins_q <= side_bits;
      end

      // host config writes (halted and valid only): later than the tick, so they win over SETR DIV
      if (cfg_ok) begin
        case (cfg_addr)
          isa_pkg::REG_E_DIV_OFF: begin
            if (div_wr_chg) begin
              div_int_q      <= cw_div_int;
              div_frac_q     <= cw_div_frac;
              div_cfg_int_q  <= cw_div_int;
              div_cfg_frac_q <= cw_div_frac;
            end
          end
          isa_pkg::REG_E_WRAP_OFF: begin
            wrap_bottom_q <= cfg_wdata[isa_pkg::REG_E_WRAP_WRAP_BOTTOM_LSB+:AW];
            wrap_top_q    <= cfg_wdata[isa_pkg::REG_E_WRAP_WRAP_TOP_LSB+:AW];
            wrap_en_q     <= cfg_wdata[isa_pkg::REG_E_WRAP_WRAP_EN_LSB];
          end
          isa_pkg::REG_E_PIN_IN_OFF: begin
            in_base_q <= cfg_wdata[isa_pkg::REG_E_PIN_IN_IN_BASE_LSB+:4];
            jmp_pin_q <= cfg_wdata[isa_pkg::REG_E_PIN_IN_JMP_PIN_LSB+:4];
          end
          isa_pkg::REG_E_PIN_OUT_OFF: begin
            out_base_q  <= cfg_wdata[isa_pkg::REG_E_PIN_OUT_OUT_BASE_LSB+:4];
            out_count_q <= cfg_wdata[isa_pkg::REG_E_PIN_OUT_OUT_COUNT_LSB+:5];
          end
          isa_pkg::REG_E_PIN_SET_OFF: begin
            set_base_q  <= cfg_wdata[isa_pkg::REG_E_PIN_SET_SET_BASE_LSB+:4];
            set_count_q <= cfg_wdata[isa_pkg::REG_E_PIN_SET_SET_COUNT_LSB+:5];
          end
          isa_pkg::REG_E_PIN_SIDE_OFF: begin
            side_base_q  <= cfg_wdata[isa_pkg::REG_E_PIN_SIDE_SIDE_BASE_LSB+:4];
            side_count_q <= cfg_wdata[isa_pkg::REG_E_PIN_SIDE_SIDE_COUNT_LSB+:5];
          end
          isa_pkg::REG_E_SHIFT_OFF: begin
            in_shr_q   <= cfg_wdata[isa_pkg::REG_E_SHIFT_IN_SHIFT_RIGHT_LSB];
            out_shr_q  <= cfg_wdata[isa_pkg::REG_E_SHIFT_OUT_SHIFT_RIGHT_LSB];
            autopush_q <= cfg_wdata[isa_pkg::REG_E_SHIFT_AUTOPUSH_LSB];
            autopull_q <= cfg_wdata[isa_pkg::REG_E_SHIFT_AUTOPULL_LSB];
            push_thr_q <= cfg_wdata[isa_pkg::REG_E_SHIFT_PUSH_THRESH_LSB+:6];
            pull_thr_q <= cfg_wdata[isa_pkg::REG_E_SHIFT_PULL_THRESH_LSB+:6];
          end
          default: ;
        endcase
      end
    end
  end

  logic pc_load;
  logic [AW-1:0] pc_load_val;
  assign pc_load = jmp_taken || is_jtab || (is_mov && m_dst == isa_pkg::MOVREG_PC) || wait_alt;
  always_comb begin
    if (is_jtab)                                   pc_load_val = jt_addr;
    else if (is_mov && m_dst == isa_pkg::MOVREG_PC) pc_load_val = mov_val[AW-1:0];
    else if (is_wait)                              pc_load_val = w_alt;
    else                                           pc_load_val = j_target;
  end

  fetch u_fetch (
      .clk(clk), .clear(clear), .run(running_q), .restart(host_restart), .advance(adv),
      .pc_load(pc_load), .pc_load_val(pc_load_val), .wrap_en(wrap_en_q), .wrap_bottom(wrap_bottom_q),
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
  wire unused_ok = &{1'b0, irq_in, host_exec_valid, host_exec_word, host_tx_push,
                     host_tx_din, host_rx_pop, dm_gnt, dm_rdata, dm_rvalid, div_acc,
                     crc_a, crc_a_res, crc_a_cfg, crc_b, crc_b_res, crc_b_cfg, crc_a_ok,
                     crc_b_ok, txf_dout, rxf_dout, txf_empty, txf_full, rxf_empty, rxf_full,
                     txf_count, rxf_count, out_shr_q, autopush_q, autopull_q, push_thr_q, pull_thr_q,
                     isr_cnt_q, osr_cnt_q, illegal_q, w_alt, sh_y[31:8]};
endmodule
