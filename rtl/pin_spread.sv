// Mirrors: EngineOps._spread (sw/polyglot/engine_ops.py) and the mask it implies (`_write_pins`, `_calc_smask`):
// the low `n` bits of `val` (n = 0..16) land on pins (base + k) mod 16. `bits` is the spread value (zero outside
// the mask), `mask` the 16-bit pin mask. Used for SET/OUT/MOV pin writes (n = set_count / out_count) and for
// side-set (n = side_count); a rotate left of the thermometer-masked value by `base`.
module pin_spread (
    input  logic [15:0] val,
    input  logic [3:0]  base,
    input  logic [4:0]  n,
    output logic [15:0] bits,
    output logic [15:0] mask
);
  logic [15:0] therm;
  logic [31:0] dv, dm;
  assign therm = (n >= 5'd16) ? 16'hFFFF : ((16'd1 << n[3:0]) - 16'd1);
  assign dv    = {val & therm, val & therm} << base;
  assign dm    = {therm, therm} << base;
  assign bits  = dv[31:16];
  assign mask  = dm[31:16];
  wire unused_ok = &{1'b0, dv[15:0], dm[15:0]};
endmodule
