// Mirrors: sw/polyglot/crc.py class Crc / CrcConfig and the register layout of sw/polyglot/regmap.py
// (crc_raw: ctl = width | refin<<8 | refout<<9, plus POLY, INIT, XOROUT, RESIDUE; all stored raw as 32 bits,
// used masked to width). One bank = host-loaded parameters + its own CRC register; the engine has two
// (crc_a, crc_b) selected by CFG CRC_CTL. `step` consumes one data bit; `load_init` is CRC RESET; `ok` is
// CRC_OK (poly != 0 and raw register == residue). cfg_sel: 0 CTL, 1 POLY, 2 INIT, 3 XOROUT, 4 RESIDUE.
// Shell: ports final, logic arrives in R4.
module crc_bank (
    input  logic        clk,
    input  logic        clear,
    input  logic        cfg_we,
    input  logic [2:0]  cfg_sel,
    input  logic [31:0] cfg_wdata,
    input  logic        step,
    input  logic        bit_in,
    input  logic        load_init,
    output logic [31:0] crc,
    output logic        ok,
    output logic [31:0] result,
    output logic [31:0] cfg_rdata
);
  assign crc       = '0;
  assign ok        = 1'b0;
  assign result    = '0;
  assign cfg_rdata = '0;
  wire unused_ok = &{1'b0, clk, clear, cfg_we, cfg_sel, cfg_wdata, step, bit_in, load_init};
endmodule
