// Mirrors: sw/polyglot/spi_target.py class SpiTarget (step(sck, csn, mosi), snapshot()) and the frame rules of
// docs/host.md "SPI target (P7c)": mode 0, MSB first, big-endian fields, SCK <= clk/4, MISO launched at the
// synced rising edge one bit ahead, CS_n high resets the frame, an op commits when its last bit is seen. Inputs
// are already 2-flop synchronized by the chip. It issues one decoded op per commit (`op_valid`, `op_cmd` =
// SPI_CMD_*, engine, 16-bit address, 32-bit data) and consumes the host read-data path (`rd_*`, the result
// queue of docs/isa.md "Host read path"). Shell: ports final, logic arrives in R6.
module spi_target (
    input  logic        clk,
    input  logic        clear,
    input  logic        sck,
    input  logic        cs_n,
    input  logic        mosi,
    output logic        miso,
    output logic        op_valid,
    output logic [7:0]  op_cmd,
    output logic [1:0]  op_eng,
    output logic [15:0] op_addr,
    output logic [31:0] op_wdata,
    input  logic [31:0] reg_rdata,
    input  logic [31:0] status,
    input  logic [31:0] rd_data,
    input  logic        rd_valid,
    input  logic        rd_ok,
    output logic        rd_req,
    output logic        wr_err_set
);
  assign miso       = 1'b0;
  assign op_valid   = 1'b0;
  assign op_cmd     = '0;
  assign op_eng     = '0;
  assign op_addr    = '0;
  assign op_wdata   = '0;
  assign rd_req     = 1'b0;
  assign wr_err_set = 1'b0;
  wire unused_ok = &{1'b0, clk, clear, sck, cs_n, mosi, reg_rdata, status, rd_data, rd_valid, rd_ok};
endmodule
