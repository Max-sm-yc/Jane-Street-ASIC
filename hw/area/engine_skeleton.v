// Throwaway area-estimate skeleton of ONE Polyglot engine (ISA v1.1).
// Not functionally exact; contains the area-dominant state and datapath.
// Variants (via -D): ONE_BANK = 1 CRC bank instead of 2; FIFO_DEPTH=2 (default 4).
// R0 variants: NO_XY (drop the X/Y shifters, which have no ISA instruction),
// SHARED_SHIFT (one ISR/OSR shifter instance), SHARED_SHIFT_RO (same, right-only funnel
// shifter with bit-reversal muxes; implies NO_XY), CRC_LEAN (left-justified CRC bank, no width
// mask/tap mux, one aligner per engine), CRC_NORES (also drop `residue`, informational),
// DIV_LEAN (one subtract serves compare and update).
`ifdef SHARED_SHIFT
`define NO_XY
`endif
`ifdef SHARED_SHIFT_RO
`define NO_XY
`endif
`ifndef FIFO_DEPTH
`define FIFO_DEPTH 4
`endif

`ifdef CRC_LEAN
// Left-justified bank: crc/poly/init/xorout/residue live in bits [31:32-width]; tap is always bit 31.
module crc_bank (
    input clk, input rst,
    input cfg_we, input [2:0] cfg_sel, input [31:0] cfg_data,
    input step, input bit_in, input load_init,
    output reg [31:0] crc, output ok, output [31:0] result,
    output [5:0] width_o, output [31:0] poly_o, output [31:0] init_o,
    output [31:0] xorout_o, output [31:0] residue_o, output [1:0] ref_o
);
    reg [5:0] width; reg [31:0] poly, init, xorout, residue; reg refin, refout;
`ifdef LATCH_CRC
    // informational: host-written parameters as level-sensitive latches (no enable mux, no reset gate on data path)
    wire we = cfg_we;
    always @* if (rst | (we & cfg_sel == 3'd0)) width = rst ? 6'd32 : cfg_data[5:0];
    always @* if (rst | (we & cfg_sel == 3'd1)) poly = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd2)) init = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd3)) xorout = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd4)) residue = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd5)) begin refin = rst ? 1'b0 : cfg_data[0]; refout = rst ? 1'b0 : cfg_data[1]; end
`else
    always @(posedge clk) begin
        if (rst) begin
            width <= 6'd32; poly <= 0; init <= 0; xorout <= 0; residue <= 0;
            refin <= 0; refout <= 0;
        end else if (cfg_we) begin
            case (cfg_sel)
                3'd0: width <= cfg_data[5:0];
                3'd1: poly <= cfg_data;
                3'd2: init <= cfg_data;
                3'd3: xorout <= cfg_data;
`ifndef CRC_NORES
                3'd4: residue <= cfg_data;
`endif
                3'd5: begin refin <= cfg_data[0]; refout <= cfg_data[1]; end
                default: ;
            endcase
        end
    end
`endif
    wire fb = crc[31] ^ (bit_in ^ refin);
    wire [31:0] nxt = {crc[30:0], 1'b0} ^ (fb ? poly : 32'd0);
    always @(posedge clk) begin
        if (rst || load_init) crc <= init;
        else if (step) crc <= nxt;
    end
    reg [31:0] rev; integer i;
    always @* for (i = 0; i < 32; i = i + 1) rev[i] = crc[31-i];
    assign result = (refout ? rev : crc) ^ xorout;
`ifdef CRC_NORES
    assign ok = (crc == 32'd0);
`else
    assign ok = (crc == residue);
`endif
    assign width_o = width; assign poly_o = poly; assign init_o = init;
    assign xorout_o = xorout; assign residue_o = residue; assign ref_o = {refout, refin};
endmodule
`else
module crc_bank (
    input clk, input rst,
    input cfg_we, input [2:0] cfg_sel, input [31:0] cfg_data,
    input step, input bit_in, input load_init,
    output reg [31:0] crc, output ok, output [31:0] result,
    output [5:0] width_o, output [31:0] poly_o, output [31:0] init_o,
    output [31:0] xorout_o, output [31:0] residue_o, output [1:0] ref_o
);
    reg [5:0] width; reg [31:0] poly, init, xorout, residue; reg refin, refout;
`ifdef LATCH_CRC
    // informational: host-written parameters as level-sensitive latches (no enable mux, no reset gate on data path)
    wire we = cfg_we;
    always @* if (rst | (we & cfg_sel == 3'd0)) width = rst ? 6'd32 : cfg_data[5:0];
    always @* if (rst | (we & cfg_sel == 3'd1)) poly = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd2)) init = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd3)) xorout = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd4)) residue = rst ? 32'd0 : cfg_data;
    always @* if (rst | (we & cfg_sel == 3'd5)) begin refin = rst ? 1'b0 : cfg_data[0]; refout = rst ? 1'b0 : cfg_data[1]; end
`else
    always @(posedge clk) begin
        if (rst) begin
            width <= 6'd32; poly <= 0; init <= 0; xorout <= 0; residue <= 0;
            refin <= 0; refout <= 0;
        end else if (cfg_we) begin
            case (cfg_sel)
                3'd0: width <= cfg_data[5:0];
                3'd1: poly <= cfg_data;
                3'd2: init <= cfg_data;
                3'd3: xorout <= cfg_data;
                3'd4: residue <= cfg_data;
                3'd5: begin refin <= cfg_data[0]; refout <= cfg_data[1]; end
                default: ;
            endcase
        end
    end
`endif
    wire [5:0] wm1 = width - 6'd1;
    wire fb = crc[wm1[4:0]] ^ (bit_in ^ refin);
    wire [31:0] mask = (width >= 6'd32) ? 32'hFFFFFFFF : ((32'd1 << width[4:0]) - 32'd1);
    wire [31:0] nxt = (((crc << 1) ^ (fb ? poly : 32'd0))) & mask;
    always @(posedge clk) begin
        if (rst || load_init) crc <= init;
        else if (step) crc <= nxt;
    end
    // reflect-out via bit reverse mux
    reg [31:0] rev; integer i;
    always @* for (i = 0; i < 32; i = i + 1) rev[i] = crc[31-i];
    assign result = (refout ? rev : crc) ^ xorout;
    assign ok = (crc == residue);
    assign width_o = width; assign poly_o = poly; assign init_o = init;
    assign xorout_o = xorout; assign residue_o = residue; assign ref_o = {refout, refin};
endmodule
`endif

module fifo32 (
    input clk, input rst, input push, input [31:0] din, input pop,
    output [31:0] dout, output empty, output full, output [2:0] count
);
    localparam D = `FIFO_DEPTH;
    reg [31:0] mem [0:D-1];
    reg [1:0] wp, rp; reg [2:0] cnt;
    assign empty = (cnt == 0); assign full = (cnt == D);
    assign dout = mem[rp[$clog2(D)-1:0]];
    assign count = cnt;
    wire do_push = push & ~full, do_pop = pop & ~empty;
`ifdef LATCH_FIFO
    // informational: storage words as latches, enabled by the write-pointer decode
    genvar gi;
    generate for (gi = 0; gi < D; gi = gi + 1) begin : g_mem
        always @* if (do_push & (wp == gi)) mem[gi] = din;
    end endgenerate
`endif
    always @(posedge clk) begin
        if (rst) begin wp <= 0; rp <= 0; cnt <= 0; end
        else begin
            if (do_push) begin
`ifndef LATCH_FIFO
                mem[wp[$clog2(D)-1:0]] <= din;
`endif
                wp <= (wp == D-1) ? 2'd0 : wp + 2'd1; end
            if (do_pop) rp <= (rp == D-1) ? 2'd0 : rp + 2'd1;
            cnt <= cnt + {2'b0, do_push} - {2'b0, do_pop};
        end
    end
endmodule

// bit-per-tick line encoder (TX): NRZ / NRZI / Manchester, bit stuffing, force.
module line_tx (
    input clk, input rst, input tick,
    input [3:0] mode, input inv, input idle, input [3:0] stuff_len, input diff,
    input load, input [31:0] load_data, input [5:0] load_cnt,
    input force_en, input force_p, input force_n,
    output reg [31:0] buf_o, output reg [5:0] cnt, output reg lvl,
    output reg [3:0] stuff_cnt, output reg half, output p, output n, output busy
);
    wire bitv = buf_o[0];
    wire do_stuff = (stuff_len != 0) && (stuff_cnt == stuff_len);
    wire cur = do_stuff ? 1'b0 : bitv;
    wire man = mode[1];
    wire nrzi_next = cur ? lvl : ~lvl;
    wire line_nrz = cur;
    reg out_lvl;
    always @* begin
        if (man) out_lvl = half ? ~(cur ^ mode[0]) : (cur ^ mode[0]);
        else if (mode[0]) out_lvl = nrzi_next;
        else out_lvl = line_nrz;
    end
    always @(posedge clk) begin
        if (rst) begin buf_o <= 0; cnt <= 0; lvl <= 1'b1; stuff_cnt <= 0; half <= 0; end
        else if (load) begin buf_o <= load_data; cnt <= load_cnt; end
        else if (tick && cnt != 0) begin
            if (man && !half) half <= 1'b1;
            else begin
                half <= 1'b0; lvl <= out_lvl;
                if (do_stuff) stuff_cnt <= 0;
                else begin
                    buf_o <= {1'b0, buf_o[31:1]}; cnt <= cnt - 6'd1;
                    stuff_cnt <= bitv ? stuff_cnt + 4'd1 : 4'd0;
                end
            end
        end
    end
    wire pv = (force_en ? force_p : out_lvl) ^ inv;
    assign p = (cnt != 0 || force_en) ? pv : idle;
    assign n = force_en ? force_n : (diff ? ~p : 1'b0);
    assign busy = (cnt != 0) | half | force_en;
endmodule

module line_rx (
    input clk, input rst, input tick,
    input [3:0] mode, input inv, input idle, input [3:0] stuff_len, input diff,
    input p_in, input n_in,
    output reg [31:0] buf_o, output reg [5:0] cnt, output reg prev,
    output reg [3:0] stuff_cnt, output reg stuff_err, output reg both_low
);
    wire pi = p_in ^ inv;
    wire man = mode[1];
    reg dec;
    always @* begin
        if (man) dec = pi ^ mode[0];
        else if (mode[0]) dec = ~(pi ^ prev);
        else dec = pi;
    end
    wire skip = (stuff_len != 0) && (stuff_cnt == stuff_len);
    always @(posedge clk) begin
        if (rst) begin buf_o <= 0; cnt <= 0; prev <= idle; stuff_cnt <= 0; stuff_err <= 0; both_low <= 0; end
        else if (tick) begin
            prev <= pi;
            both_low <= diff & ~p_in & ~n_in;
            if (skip) begin stuff_cnt <= 0; if (dec) stuff_err <= 1'b1; end
            else begin
                buf_o <= {dec, buf_o[31:1]}; if (cnt != 6'd32) cnt <= cnt + 6'd1;
                stuff_cnt <= dec ? stuff_cnt + 4'd1 : 4'd0;
            end
        end
    end
endmodule

module engine_skeleton (
    input clk, input rst,
    input [31:0] instr,
    input [15:0] pins_in, input jmp_pin, input [7:0] irq_in,
    input cfg_we, input [3:0] cfg_sel, input [31:0] cfg_data,
    input tx_push, input [31:0] tx_din, input rx_pop,
    input ltx_pop_host,
    output [7:0] pc_o,
    output [15:0] pins_out, output [15:0] pins_oe,
    output [31:0] x_o, output [31:0] y_o, output [31:0] isr_o, output [31:0] osr_o,
    output [5:0] isr_cnt_o, output [5:0] osr_cnt_o,
    output [4:0] dly_o, output [15:0] tmr_o, output [15:0] matchv_o, output [15:0] matchm_o,
    output [31:0] alu_o, output [23:0] div_acc_o, output tick_o,
    output [31:0] crc_a_o, output [31:0] crc_res_o, output crc_ok_o,
    output [5:0] crca_width_o, output [31:0] crca_poly_o, output [31:0] crca_init_o,
    output [31:0] crca_xorout_o, output [31:0] crca_residue_o, output [1:0] crca_ref_o,
`ifndef ONE_BANK
    output [31:0] crc_b_o,
    output [5:0] crcb_width_o, output [31:0] crcb_poly_o, output [31:0] crcb_init_o,
    output [31:0] crcb_xorout_o, output [31:0] crcb_residue_o, output [1:0] crcb_ref_o,
`endif
    output [31:0] ltx_buf_o, output [5:0] ltx_cnt_o, output ltx_lvl_o, output [3:0] ltx_stuff_o,
    output [31:0] lrx_buf_o, output [5:0] lrx_cnt_o, output [3:0] lrx_stuff_o, output lrx_err_o,
    output [31:0] txf_dout, output [2:0] txf_count, output txf_empty, output txf_full,
    output [31:0] rxf_dout, output [2:0] rxf_count, output rxf_empty, output rxf_full,
    output [31:0] cfg_tx_o, output [31:0] cfg_rx_o, output [15:0] side_o
);
    // ---- decode ----
    wire [4:0] op   = instr[31:27];
    wire [4:0] delay = instr[26:22];
    wire [4:0] sidev = instr[21:17];
    wire [15:0] imm = instr[15:0];
    wire [5:0] amt = {1'b0, instr[4:0]} + 6'd1;           // shift 1..32
    wire [4:0] cond = instr[20:16];
    wire [2:0] src  = instr[11:9];
    wire [1:0] dst  = instr[8:7];
    wire [2:0] aluop = instr[14:12];
    wire dir = instr[5];

    // ---- registers ----
    reg [31:0] X, Y, ISR, OSR;
    reg [5:0] isr_cnt, osr_cnt;
    reg [7:0] pc; reg [4:0] dly; reg [15:0] tmr, matchv, matchm;
    reg [15:0] div_int_r; reg [7:0] div_frac;
    reg [31:0] cfg_tx, cfg_rx; reg [15:0] side_r; reg [4:0] lf; reg [15:0] jtab_base;
    reg crc_bank_sel;
    reg [15:0] pin_out_r, pin_oe_r;

    wire stall = (dly != 0);

    // ---- divider 16.8 ----
    reg [23:0] div_acc;
    wire [23:0] div_per = {div_int_r, div_frac};
    wire [23:0] acc_n = div_acc + 24'd256;
`ifdef DIV_LEAN
    wire [24:0] acc_d = {1'b0, acc_n} - {1'b0, div_per};
    wire tick = ~acc_d[24];
    always @(posedge clk) begin
        if (rst) div_acc <= 0;
        else div_acc <= tick ? acc_d[23:0] : acc_n;
    end
`else
    wire tick = (acc_n >= div_per);
    always @(posedge clk) begin
        if (rst) div_acc <= 0;
        else div_acc <= tick ? (acc_n - div_per) : acc_n;
    end
`endif
    assign div_acc_o = div_acc; assign tick_o = tick;

    // ---- source mux & ALU ----
    reg [31:0] a, b;
    always @* begin
        case (src)
            4'd0: a = X; 3'd1: a = Y; 3'd2: a = ISR; 3'd3: a = OSR;
            4'd4: a = {16'd0, pins_in}; 3'd5: a = {16'd0, tmr}; default: a = {24'd0, pc};
        endcase
        b = instr[6] ? {16'd0, imm} : Y;
    end
    reg [31:0] alu;
    always @* begin
        case (aluop)
            4'd0: alu = a + b; 3'd1: alu = a - b; 3'd2: alu = a & b;
            4'd3: alu = a | b; default: alu = a ^ b;
        endcase
    end
    assign alu_o = alu;

    // ---- shifters (both directions, 1..32) ----
    wire [63:0] xs_r = {32'd0, X}, ys_r = {32'd0, Y};
    function [31:0] shf(input [31:0] v, input [31:0] fill, input d, input [5:0] n);
        reg [63:0] t;
        begin
            if (d) begin t = {fill, v} >> n; shf = t[31:0]; end
            else   begin t = {v, fill} << n; shf = t[63:32]; end
        end
    endfunction
    wire in_shift_right = cfg_rx[14], out_shift_right = cfg_tx[14];
`ifndef NO_XY
    wire [31:0] X_sh = shf(X, Y, dir, amt);
    wire [31:0] Y_sh = shf(Y, X, dir, amt);
`endif
`ifdef SHARED_SHIFT_RO
    // one right-only funnel shifter; left shifts bit-reverse the inputs and the result
    function [31:0] rv(input [31:0] x); integer j; begin for (j = 0; j < 32; j = j + 1) rv[j] = x[31-j]; end endfunction
    wire sh_in = (op == 5'd2);
    wire [31:0] sh_v = sh_in ? ISR : OSR;
    wire [31:0] sh_f = sh_in ? a : 32'd0;
    wire sh_r = sh_in ? in_shift_right : out_shift_right;
    wire [63:0] sh_w = sh_r ? {sh_f, sh_v} : {rv(sh_f), rv(sh_v)};
    wire [63:0] sh_t = sh_w >> amt;
    wire [31:0] SH = sh_r ? sh_t[31:0] : rv(sh_t[31:0]);
    wire [31:0] ISR_sh = SH, OSR_sh = SH;
`elsif SHARED_SHIFT
    wire sh_in = (op == 5'd2);
    wire [31:0] SH = shf(sh_in ? ISR : OSR, sh_in ? a : 32'd0, sh_in ? in_shift_right : out_shift_right, amt);
    wire [31:0] ISR_sh = SH, OSR_sh = SH;
`else
    wire [31:0] ISR_sh = shf(ISR, a, in_shift_right, amt);
    wire [31:0] OSR_sh = shf(OSR, 32'd0, out_shift_right, amt);
`endif

    // ---- FIFOs ----
    wire pull_fifo = (op == 5'd7) & ~stall;
    wire push_fifo = (op == 5'd6) & ~stall;
    wire [31:0] txf_q, rxf_q;
    wire txf_e, txf_f, rxf_e, rxf_f; wire [2:0] txf_c, rxf_c;
    fifo32 txf (.clk(clk), .rst(rst), .push(tx_push), .din(tx_din), .pop(pull_fifo),
                .dout(txf_q), .empty(txf_e), .full(txf_f), .count(txf_c));
    fifo32 rxf (.clk(clk), .rst(rst), .push(push_fifo), .din(ISR), .pop(rx_pop),
                .dout(rxf_q), .empty(rxf_e), .full(rxf_f), .count(rxf_c));
    assign txf_dout = txf_q; assign txf_count = txf_c; assign txf_empty = txf_e; assign txf_full = txf_f;
    assign rxf_dout = rxf_q; assign rxf_count = rxf_c; assign rxf_empty = rxf_e; assign rxf_full = rxf_f;

    // ---- CRC banks ----
    wire crc_step = (op == 5'd14) & ~stall;
`ifdef CRC_LEAN
    // one aligner per engine: host/CFG data is right-aligned, the banks store left-justified
    wire [5:0] crc_w = crc_bank_sel ? crcb_width_o : crca_width_o;
    wire crc_cfg_raw = (cfg_sel[2:0] == 3'd0) | (cfg_sel[2:0] == 3'd5);
    wire [31:0] crc_cfg_d = crc_cfg_raw ? cfg_data : (cfg_data << (6'd32 - crc_w));
`else
    wire [31:0] crc_cfg_d = cfg_data;
`endif
    wire crc_bit = a[0];
    wire [31:0] crca, crcb, resa, resb; wire oka, okb;
    crc_bank bank_a (.clk(clk), .rst(rst), .cfg_we(cfg_we & cfg_sel[3] & ~crc_bank_sel), .cfg_sel(cfg_sel[2:0]),
        .cfg_data(crc_cfg_d), .step(crc_step & ~crc_bank_sel), .bit_in(crc_bit), .load_init(instr[26] & crc_step),
        .crc(crca), .ok(oka), .result(resa), .width_o(crca_width_o), .poly_o(crca_poly_o),
        .init_o(crca_init_o), .xorout_o(crca_xorout_o), .residue_o(crca_residue_o), .ref_o(crca_ref_o));
`ifndef ONE_BANK
    crc_bank bank_b (.clk(clk), .rst(rst), .cfg_we(cfg_we & cfg_sel[3] & crc_bank_sel), .cfg_sel(cfg_sel[2:0]),
        .cfg_data(crc_cfg_d), .step(crc_step & crc_bank_sel), .bit_in(crc_bit), .load_init(instr[26] & crc_step),
        .crc(crcb), .ok(okb), .result(resb), .width_o(crcb_width_o), .poly_o(crcb_poly_o),
        .init_o(crcb_init_o), .xorout_o(crcb_xorout_o), .residue_o(crcb_residue_o), .ref_o(crcb_ref_o));
    assign crc_b_o = crcb;
    wire crc_ok = crc_bank_sel ? okb : oka;
    assign crc_res_o = crc_bank_sel ? resb : resa;
`else
    wire crc_ok = oka;
    assign crc_res_o = resa;
`endif
    assign crc_a_o = crca; assign crc_ok_o = crc_ok;

    // ---- line coder ----
    wire ltx_load = (op == 5'd15) & ~stall;
    wire [31:0] ltx_b; wire [5:0] ltx_c; wire ltx_l; wire [3:0] ltx_s; wire ltx_half, ltx_p, ltx_n, ltx_busy;
    line_tx ltx (.clk(clk), .rst(rst), .tick(tick), .mode(cfg_tx[3:0]), .inv(cfg_tx[4]), .idle(cfg_tx[5]),
        .stuff_len(cfg_tx[9:6]), .diff(cfg_tx[10]), .load(ltx_load), .load_data(OSR), .load_cnt(osr_cnt),
        .force_en(lf[0]), .force_p(lf[1]), .force_n(lf[2]),
        .buf_o(ltx_b), .cnt(ltx_c), .lvl(ltx_l), .stuff_cnt(ltx_s), .half(ltx_half), .p(ltx_p), .n(ltx_n), .busy(ltx_busy));
    wire [31:0] lrx_b; wire [5:0] lrx_c; wire lrx_prev; wire [3:0] lrx_s; wire lrx_err, lrx_bl;
    line_rx lrx (.clk(clk), .rst(rst), .tick(tick), .mode(cfg_rx[3:0]), .inv(cfg_rx[4]), .idle(cfg_rx[5]),
        .stuff_len(cfg_rx[9:6]), .diff(cfg_rx[10]), .p_in(pins_in[cfg_rx[15:12]]), .n_in(pins_in[cfg_rx[15:12] + 4'd1]),
        .buf_o(lrx_b), .cnt(lrx_c), .prev(lrx_prev), .stuff_cnt(lrx_s), .stuff_err(lrx_err), .both_low(lrx_bl));
    assign ltx_buf_o = ltx_b; assign ltx_cnt_o = ltx_c; assign ltx_lvl_o = ltx_l; assign ltx_stuff_o = ltx_s;
    assign lrx_buf_o = lrx_b; assign lrx_cnt_o = lrx_c; assign lrx_stuff_o = lrx_s; assign lrx_err_o = lrx_err;

    // ---- conditions ----
    reg cond_t;
    always @* begin
        case (cond)
            5'd0: cond_t = 1'b1;
            5'd1: cond_t = (X == 0);
            5'd2: cond_t = (X != 0);
            5'd3: cond_t = (Y == 0);
            5'd4: cond_t = (Y != 0);
            5'd5: cond_t = (X != Y);
            5'd6: cond_t = jmp_pin;
            5'd7: cond_t = ~jmp_pin;
            5'd8: cond_t = (osr_cnt >= cfg_tx[21:16]);
            5'd9: cond_t = (isr_cnt >= cfg_rx[21:16]);
            5'd10: cond_t = ((in_shift_right ? ISR[31:16] : ISR[15:0]) & matchm) == matchv;
            5'd11: cond_t = ((in_shift_right ? ISR[31:16] : ISR[15:0]) & matchm) != matchv;
            5'd12: cond_t = crc_ok;
            5'd13: cond_t = ~crc_ok;
            5'd14: cond_t = lrx_bl;
            5'd15: cond_t = lrx_err;
            5'd16: cond_t = (tmr == 0);
            5'd17: cond_t = |irq_in;
            5'd18: cond_t = ~ltx_busy;
            5'd19: cond_t = (lrx_c != 0);
            default: cond_t = ltx_busy;
        endcase
    end

    // ---- sequencing / writes ----
    wire jmp_taken = (op == 5'd0) & cond_t & ~stall;
    wire [7:0] jt_pc = jtab_base[7:0] + {3'd0, instr[4:0]};
    always @(posedge clk) begin
        if (rst) begin
            X <= 0; Y <= 0; ISR <= 0; OSR <= 0; isr_cnt <= 0; osr_cnt <= 0;
            pc <= 0; dly <= 0; tmr <= 0; matchv <= 0; matchm <= 0;
            div_int_r <= 16'd1; div_frac <= 0; cfg_tx <= 0; cfg_rx <= 0; side_r <= 0; lf <= 0;
            jtab_base <= 0; crc_bank_sel <= 0; pin_out_r <= 0; pin_oe_r <= 0;
        end else begin
            if (cfg_we) begin
                case (cfg_sel)
                    4'd0: cfg_tx <= cfg_data;
                    4'd1: cfg_rx <= cfg_data;
                    4'd2: crc_bank_sel <= cfg_data[0];
                    4'd3: div_frac <= cfg_data[7:0];
                    4'd5: lf <= cfg_data[4:0];
                    4'd6: jtab_base <= cfg_data[15:0];
                    default: ;
                endcase
            end
            if (stall) begin
                if (tick) dly <= dly - 5'd1;
            end else if (tick) begin
                dly <= delay;
                pc <= jmp_taken ? imm[7:0] : (op == 5'd13) ? jt_pc : pc + 8'd1;
                side_r <= {11'd0, sidev};
                case (op)
`ifndef NO_XY
                    5'd1: begin if (instr[8]) X <= X_sh; else Y <= Y_sh; end   // shifts
`endif
                    5'd2: begin ISR <= ISR_sh; isr_cnt <= (isr_cnt + amt > 6'd32) ? 6'd32 : isr_cnt + amt; end
                    5'd3: begin OSR <= OSR_sh; osr_cnt <= (osr_cnt + amt > 6'd32) ? 6'd32 : osr_cnt + amt; end
                    5'd4: begin if (dst == 2'd0) X <= alu; else if (dst == 2'd1) Y <= alu;
                                else if (dst == 2'd2) ISR <= alu; else OSR <= alu; end
                    5'd5: begin pin_out_r <= alu[15:0]; pin_oe_r <= a[15:0]; end
                    5'd6: begin isr_cnt <= 0; ISR <= 0; end
                    5'd7: begin OSR <= txf_q; osr_cnt <= 0; end
                    5'd8: tmr <= imm;
                    5'd9: matchv <= imm;
                    5'd10: matchm <= imm;
                    5'd11: begin div_int_r <= imm; end
                    5'd12: begin if (cond_t && tmr != 0) tmr <= tmr - 16'd1; end
                    5'd16: begin
                        case (dst) 2'd0: tmr <= imm; 2'd1: matchv <= imm; 2'd2: matchm <= imm; default: div_int_r <= imm; endcase
                    end
                    default: ;
                endcase
                if (jmp_taken && cond == 5'd2) X <= X - 32'd1;
                if (jmp_taken && cond == 5'd4) Y <= Y - 32'd1;
            end
        end
    end

    // ---- pins: priority line, then side, then OUT/SET ----
    wire [3:0] out_base = cfg_tx[15:12];
    reg [15:0] po, pe; integer k;
    always @* begin
        po = pin_out_r; pe = pin_oe_r;
        for (k = 0; k < 16; k = k + 1) if (side_r[k]) begin po[k] = side_r[k]; pe[k] = 1'b1; end
        if (cfg_tx[11]) begin
            po[out_base] = ltx_p; pe[out_base] = 1'b1;
            if (cfg_tx[10]) begin po[out_base + 4'd1] = ltx_n; pe[out_base + 4'd1] = 1'b1; end
        end
    end
    assign pins_out = po; assign pins_oe = pe;

    assign pc_o = pc; assign x_o = X; assign y_o = Y; assign isr_o = ISR; assign osr_o = OSR;
    assign isr_cnt_o = isr_cnt; assign osr_cnt_o = osr_cnt; assign dly_o = dly;
    assign tmr_o = tmr; assign matchv_o = matchv; assign matchm_o = matchm;
    assign cfg_tx_o = cfg_tx; assign cfg_rx_o = cfg_rx; assign side_o = side_r;
endmodule
