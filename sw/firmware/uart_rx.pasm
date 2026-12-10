; UART RX, 8N1, LSB first. Input pin P11 (ui_in[3]): in_base = 11, so "pin 0".
; Four ticks per bit: baud=1000000 at fclk=60 MHz gives div = 15 clks per tick.
; The start edge is seen within one tick; the first sample lands 6..7 ticks after
; the edge (middle of data bit 0 at tick 6), then one sample every 4 ticks.
; Each received byte is pushed right-justified (ISR[7:0]) into the RX FIFO.
; With rx_dest set by the host the word moves to another engine (UART bridge).
.config {
    in_base=11
    baud=1000000 fclk=60000000 ticks_per_bit=4   ; div = 15 clks per tick
}

.wrap_target
    wait 0 pin 0                ; start bit
    set x, 7 [5]                ; skip to the middle of data bit 0
bit:
    in pins, 1 [2]              ; sample, then 2 more ticks
    jmp x-- bit                 ; 4 ticks per bit
    in null, 24                 ; shift the byte down to ISR[7:0]
    push block
.wrap
