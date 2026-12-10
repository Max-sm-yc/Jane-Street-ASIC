; UART TX, 8N1, LSB first. Output pin PIN (default P14 = uo_out[4]).
; One tick = half a bit: div=30 at 60 MHz gives 2 ticks per bit = 1 Mbaud.
; The host pushes one byte per TX FIFO word (low 8 bits).
.define PIN 14

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    div=30                      ; 30 clks per tick
}

    set pins, 1                 ; line high before enabling the pin driver
    set pindirs, 1
next:
    set x, 7                    ; 8 data bits
    pull block                  ; wait for a byte
    set pins, 0 [1]             ; start bit, 2 ticks
bit:
    out pins, 1                 ; data bit (changes the pin)
    jmp x-- bit                 ; holds the bit for the second tick
    set pins, 1 [1]             ; stop bit, 2 ticks
    jmp next
