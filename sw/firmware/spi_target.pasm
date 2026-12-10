; SPI target (slave), modes 0 and 3, MSB- or LSB-first, any frame length.
;
; Protocol : CS low, FRAME clocks driven by an external master, CS high. One
;            received word is pushed per frame; the reply word is pulled
;            from the TX FIFO at the start of the frame (zeros if the host has
;            not queued one). Modes 0 and 3 differ only in the idle SCK level:
;            both launch MISO on the falling edge and sample MOSI on the
;            rising edge, so the same code serves both (mode 0 launches bit 0
;            as soon as CS falls, because SCK is already low; mode 3 waits for
;            the first falling edge).
; Pins     : MOSI = P8 (in_base, ui_in[0], "pin 0"), SCK = P9 ("pin 1"),
;            CS = P10 ("pin 2", ui_in[2]), MISO = P13 (uo_out[3], OUT PINS).
; Config   : .define FRAME (1-32) and LSB. div = 1: one instruction per clk.
; Speed    : master SCK up to clk/8. A falling edge reaches the engine 2 clks
;            after the master drives it, WAIT completes on that clk and the
;            OUT one clk later, so MISO is on the pin 3 clks after the edge:
;            a master that samples at its next rising edge (4 clks later at
;            clk/8) has one clk to spare. Faster than clk/8 would sample the
;            previous bit (the sync flops cost 2 clks).
; Cost     : 28 instructions. The bit loop is wait / out / wait / in / jmp.
; Limits   : CS-low to first SCK edge >= 4 clks. PULL and alignment of the next
;            reply run while CS is high after a frame: a CS-high gap of
;            >= 2*(32-FRAME) + 12 clks (60 clks for 8-bit MSB-first words,
;            12 for 32-bit or LSB-first) is required between frames.
.define FRAME 8
.define LSB 0
.define PAD_OUT ((1 - LSB) * (32 - FRAME))   ; MSB-first: left-align the TX word
.define PAD_IN (LSB * (32 - FRAME))          ; LSB-first: right-align the RX word

.config {
    in_base=8 jmp_pin=10
    out_base=13 out_count=1
    set_base=13 set_count=1
    in_shift_right=LSB out_shift_right=LSB
}
    set pins, 0
    set pindirs, 1                  ; drive MISO
.wrap_target
    pull noblock                    ; next reply word (X = 0 if the FIFO is empty),
                                    ; fetched and aligned while CS is still high
    set y, PAD_OUT
    jmp !y o_done
    sub y, 1
o_loop:
    out null, 1
    jmp y-- o_loop
o_done:
    set x, FRAME - 1
    wait 0 pin 2                    ; CS asserted
bit:
    wait 0 pin 1                    ; SCK low: mode 0 passes at once, mode 3 waits
    out pins, 1                     ; launch the next MISO bit
    wait 1 pin 1                    ; rising edge
    in pins, 1                      ; sample MOSI
    jmp x-- bit
    set y, PAD_IN
    jmp !y i_done
    sub y, 1
i_loop:
    in null, 1
    jmp y-- i_loop
i_done:
    push block
    wait 1 pin 2                    ; CS released
.wrap
