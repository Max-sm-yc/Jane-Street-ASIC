// Mirrors: the shift, rotate and bit-reverse needs of sw/polyglot/engine_ops.py (docs/isa.md "IN / OUT", "JTAB",
// "MOV", "Model decisions: IN PINS / MOV src PINS read 32 bits: bit k is pin (in_base + k) mod 16").
// The ONE shifter of an engine (R0 area ruling "shift_ro": one shared right-only funnel shifter, no X/Y
// shifters). It is a 64-to-32 right funnel: y = ({fill, v} >> amt)[31:0], amt 0..32, with optional bit reversal
// of the two input halves (`rev_in`) and of the 32-bit result (`rev_out`). A left shift is the same datapath
// with rev_in = rev_out = 1 (reverse, shift right, reverse); a plain bit reverse is amt = 0 with rev_out = 1.
// R3 users: JTAB (v = ISR, fill = 0, amt = lo), MOV REV (amt = 0, rev_out) and the MOV src PINS gather
// (v = fill = {pins, pins}, amt = in_base: a 16-pin ring rotate). R4 users (same instance, no second shifter):
// IN (v = ISR, fill = source bits, amt = count, rev for shift-left) and OUT (v = OSR, fill = 0).
// Note for R4: IN PINS needs the pin gather AND the ISR shift in one instruction, so the gather rotator is a
// separate 16-bit rotator at that point (this shifter carries the ISR shift); R3's MOV PINS uses this one
// because MOV has no second shift. Timing: JTAB puts this shifter between imem_q and imem_addr (the fetch path).
module shifter (
    input  logic [31:0] v,
    input  logic [31:0] fill,
    input  logic [5:0]  amt,
    input  logic        rev_in,
    input  logic        rev_out,
    output logic [31:0] y
);
  logic [31:0] v_r, f_r, t_r;
  logic [63:0] w, t;
  for (genvar k = 0; k < 32; k++) begin : g_rev
    assign v_r[k] = v[31-k];
    assign f_r[k] = fill[31-k];
    assign t_r[k] = t[31-k];
  end
  assign w = rev_in ? {f_r, v_r} : {fill, v};
  assign t = w >> amt;
  assign y = rev_out ? t_r : t[31:0];
  wire unused_ok = &{1'b0, t[63:32]};
endmodule
