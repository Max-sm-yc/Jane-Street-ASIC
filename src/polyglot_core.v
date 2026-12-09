module polyglot_core (
    uio_in,
    rst_n,
    clk,
    ui_in,
    uo_out,
    uio_out,
    uio_oe
);

    input [7:0] uio_in;
    input rst_n;
    input clk;
    input [7:0] ui_in;
    output [7:0] uo_out;
    output [7:0] uio_out;
    output [7:0] uio_oe;

    wire _30;
    wire _28;
    reg _31;
    wire _32;
    wire [7:0] _33;
    wire [7:0] _125;
    wire [7:0] _124;
    wire [7:0] _126;
    wire [7:0] _123;
    wire [7:0] _127;
    wire [1:0] _117;
    wire _118;
    wire _119;
    wire [31:0] _116;
    reg [31:0] _120;
    wire [1:0] _111;
    wire _112;
    wire _113;
    reg [31:0] _114;
    wire [1:0] _105;
    wire _106;
    wire _107;
    reg [31:0] _108;
    wire [1:0] _99;
    wire [1:0] _35;
    reg [1:0] _42;
    wire [1:0] _2;
    wire _100;
    wire _40;
    wire _41;
    wire _101;
    reg [31:0] _102;
    wire _49;
    wire _50;
    wire _47;
    wire _48;
    wire _51;
    wire [1:0] _44;
    reg [1:0] _52;
    wire [1:0] _3;
    reg [31:0] _121;
    wire [7:0] _122;
    wire [7:0] _128;
    wire [7:0] _93;
    wire [7:0] _92;
    wire [7:0] _94;
    wire [7:0] _91;
    wire [7:0] _95;
    wire _55;
    wire _56;
    reg [31:0] _57;
    wire [31:0] _4;
    wire _62;
    wire _61;
    wire _63;
    wire [31:0] _65;
    wire [30:0] _58;
    wire [31:0] _60;
    wire [31:0] _66;
    reg [31:0] _69;
    wire [31:0] _5;
    wire [7:0] _90;
    wire [7:0] _96;
    wire [7:0] _129;
    wire [7:0] _86;
    wire [7:0] _85;
    wire [7:0] _87;
    wire [7:0] _84;
    wire [7:0] _88;
    wire _39;
    wire _74;
    wire _73;
    wire _75;
    wire _72;
    wire _76;
    wire _71;
    wire _77;
    wire [30:0] _70;
    wire [31:0] _78;
    wire [31:0] _79;
    reg [31:0] _82;
    wire [31:0] _6;
    wire [7:0] _83;
    wire [7:0] _89;
    wire [7:0] _130;
    wire [7:0] _176;
    wire [7:0] _160;
    wire [7:0] _158;
    wire [7:0] _159;
    wire gnd;
    wire [31:0] _164;
    wire _139;
    wire [23:0] _131;
    wire [31:0] _135;
    reg [31:0] _140;
    wire [31:0] _8;
    wire _149;
    wire _150;
    wire [7:0] _144;
    reg [7:0] _134;
    wire [7:0] _145;
    reg [7:0] _151;
    wire [7:0] _10;
    wire [7:0] _163;
    wire _155;
    wire _142;
    reg _154;
    wire [31:0] _169;
    wire [31:0] _11;
    wire [31:0] _12;
    wire _157;
    wire [7:0] _161;
    wire _36;
    wire _27;
    reg _172;
    wire _14;
    wire [7:0] _162;
    wire vdd;
    wire [1:0] _19;
    reg [1:0] _23;
    wire _25;
    wire _26;
    wire [7:0] _174;
    reg [7:0] _177;
    wire [7:0] _17;
    assign _30 = 1'b0;
    assign _28 = ui_in[0:0];
    always @(posedge clk) begin
        _31 <= _28;
    end
    assign _32 = _27 & _31;
    assign _33 = { _32,
                   _32,
                   _32,
                   _32,
                   _32,
                   _32,
                   _32,
                   _32 };
    assign _125 = _121[7:0];
    assign _124 = _121[15:8];
    assign _126 = _124 ^ _125;
    assign _123 = _121[23:16];
    assign _127 = _123 ^ _126;
    assign _117 = 2'b11;
    assign _118 = _2 == _117;
    assign _119 = _41 & _118;
    assign _116 = 32'b00000000000000000000000000000000;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _120 <= _116;
        else
            if (_119)
                _120 <= _12;
    end
    assign _111 = 2'b10;
    assign _112 = _2 == _111;
    assign _113 = _41 & _112;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _114 <= _116;
        else
            if (_113)
                _114 <= _12;
    end
    assign _105 = 2'b01;
    assign _106 = _2 == _105;
    assign _107 = _41 & _106;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _108 <= _116;
        else
            if (_107)
                _108 <= _12;
    end
    assign _99 = 2'b00;
    assign _35 = _2 + _105;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _42 <= _99;
        else
            if (_41)
                _42 <= _35;
    end
    assign _2 = _42;
    assign _100 = _2 == _99;
    assign _40 = _12[29:29];
    assign _41 = _39 & _40;
    assign _101 = _41 & _100;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _102 <= _116;
        else
            if (_101)
                _102 <= _12;
    end
    assign _49 = _12[29:29];
    assign _50 = ~ _49;
    assign _47 = _12[28:28];
    assign _48 = _39 & _47;
    assign _51 = _48 & _50;
    assign _44 = _3 + _105;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _52 <= _99;
        else
            if (_51)
                _52 <= _44;
    end
    assign _3 = _52;
    always @* begin
        case (_3)
        0:
            _121 <= _102;
        1:
            _121 <= _108;
        2:
            _121 <= _114;
        default:
            _121 <= _120;
        endcase
    end
    assign _122 = _121[31:24];
    assign _128 = _122 ^ _127;
    assign _93 = _5[7:0];
    assign _92 = _5[15:8];
    assign _94 = _92 ^ _93;
    assign _91 = _5[23:16];
    assign _95 = _91 ^ _94;
    assign _55 = _12[30:30];
    assign _56 = _39 & _55;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _57 <= _116;
        else
            if (_56)
                _57 <= _12;
    end
    assign _4 = _57;
    assign _62 = _12[0:0];
    assign _61 = _5[31:31];
    assign _63 = _61 ^ _62;
    assign _65 = _63 ? _4 : _116;
    assign _58 = _5[30:0];
    assign _60 = { _58,
                   gnd };
    assign _66 = _60 ^ _65;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _69 <= _116;
        else
            if (_39)
                _69 <= _66;
    end
    assign _5 = _69;
    assign _90 = _5[31:24];
    assign _96 = _90 ^ _95;
    assign _129 = _96 ^ _128;
    assign _86 = _6[7:0];
    assign _85 = _6[15:8];
    assign _87 = _85 ^ _86;
    assign _84 = _6[23:16];
    assign _88 = _84 ^ _87;
    assign _39 = _14 & _27;
    assign _74 = _6[0:0];
    assign _73 = _6[1:1];
    assign _75 = _73 ^ _74;
    assign _72 = _6[21:21];
    assign _76 = _72 ^ _75;
    assign _71 = _6[31:31];
    assign _77 = _71 ^ _76;
    assign _70 = _6[30:0];
    assign _78 = { _70,
                   _77 };
    assign _79 = _78 ^ _12;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _82 <= _116;
        else
            if (_39)
                _82 <= _79;
    end
    assign _6 = _82;
    assign _83 = _6[31:24];
    assign _89 = _83 ^ _88;
    assign _130 = _89 ^ _129;
    assign _176 = 8'b00000000;
    assign _160 = _12[7:0];
    assign _158 = 8'b00000001;
    assign _159 = _17 + _158;
    assign gnd = 1'b0;
    assign _164 = 32'b11111111111111111111111111111111;
    assign _139 = _23 == _111;
    assign _131 = _8[23:0];
    assign _135 = { _131,
                    _134 };
    always @(posedge clk or posedge _36) begin
        if (_36)
            _140 <= _116;
        else
            if (_139)
                _140 <= _135;
    end
    assign _8 = _140;
    assign _149 = _23 == _105;
    assign _150 = _149 | _142;
    assign _144 = _10 + _158;
    always @(posedge clk) begin
        _134 <= uio_in;
    end
    assign _145 = _142 ? _144 : _134;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _151 <= _176;
        else
            if (_150)
                _151 <= _145;
    end
    assign _10 = _151;
    assign _163 = _26 ? _10 : _162;
    assign _155 = ~ _142;
    assign _142 = _23 == _117;
    always @(posedge clk) begin
        _154 <= rst_n;
    end
    RM_IHPSG13_1P_256x32_c2_bm_bist
        imem0
        ( .A_CLK(clk),
          .A_MEN(_154),
          .A_WEN(_142),
          .A_REN(_155),
          .A_ADDR(_163),
          .A_DIN(_8),
          .A_DLY(vdd),
          .A_BM(_164),
          .A_BIST_CLK(gnd),
          .A_BIST_EN(gnd),
          .A_BIST_MEN(gnd),
          .A_BIST_WEN(gnd),
          .A_BIST_REN(gnd),
          .A_BIST_ADDR(_176),
          .A_BIST_DIN(_116),
          .A_BIST_BM(_116),
          .A_DOUT(_169[31:0]) );
    assign _11 = _169;
    assign _12 = _11;
    assign _157 = _12[31:31];
    assign _161 = _157 ? _160 : _159;
    assign _36 = ~ rst_n;
    assign _27 = ~ _26;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _172 <= _30;
        else
            _172 <= _27;
    end
    assign _14 = _172;
    assign _162 = _14 ? _161 : _176;
    assign vdd = 1'b1;
    assign _19 = ui_in[7:6];
    always @(posedge clk) begin
        _23 <= _19;
    end
    assign _25 = _23 == _99;
    assign _26 = ~ _25;
    assign _174 = _26 ? _176 : _162;
    always @(posedge clk or posedge _36) begin
        if (_36)
            _177 <= _176;
        else
            _177 <= _174;
    end
    assign _17 = _177;
    assign uo_out = _17;
    assign uio_out = _130;
    assign uio_oe = _33;

endmodule
