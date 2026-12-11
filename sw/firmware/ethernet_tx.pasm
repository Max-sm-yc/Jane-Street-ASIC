; 10BASE-T transmit at a 60 MHz system clock. P13/P14 are the positive/negative
; digital inputs to an external line driver: 10 = +V, 01 = -V, 00 = zero.
; TX ring: nonzero header, followed by little-endian packed frame words (no FCS).
; Header low 16 = count of full words BEFORE the last; high 16 = last byte count
; minus one. Queue the complete padded frame before sending its header to the
; engine (e.g. fill the ring before START). See ethernet_tx_words in Python.
.define NLP_TICKS 64000           ; five of these intervals = 16 ms
.config {
    div=3 out_base=13 out_count=2 out_shift_right=true crc_a=CRC32_ETH
}

    cfg line_force en
    cfg coder_tx mode=manch diff en
.wrap_target
idle:
    set y, 4
interval:
    setr tmr, NLP_TICKS
poll:
    set x, 0
    pull noblock
    mov x, osr
    jmp !x no_frame
    out x, 16
    out y, 16
    jmp transmit
no_frame:
    jmp tmr_z interval_end
    jmp poll
interval_end:
    jmp y-- interval
    cfg line_force en p [1]      ; positive normal link pulse, 100 ns
    cfg line_force en
    jmp idle

transmit:
    ; Seven 0x55 octets followed by the 0xd5 start-frame delimiter.
    crc reset
    ; Keep the frame count in X, move tail length to ISR to free Y.
    mov isr, y
    set y, 0x5555
    mov osr, y
    out line, 16
    cfg line_force 0
    mov osr, y
    out line, 16
    mov osr, y
    out line, 16
    set y, 0xd555
    mov osr, y
    out line, 16
    crc enable
    jmp !x last_word
word_loop:
    pull block
    out line, 32
    sub x, 1
    jmp !x last_word
    jmp word_loop
last_word:
    pull block
    jtab tail, 0, 2
tail:
    jmp last_8
    jmp last_16
    jmp last_24
    out line, 32
    jmp fcs
last_8:
    out line, 8
    jmp fcs
last_16:
    out line, 16
    jmp fcs
last_24:
    out line, 24
fcs:
    crc emit
    crc disable
    cfg line_force en p         ; queue the positive transmit end pulse
drain:
    jmp !ltx_empty drain
    nop [2]
    cfg line_force en           ; zero between frames, minimum 96-bit gap
    set x, 6
gap:
    jmp x-- gap [28]
.wrap
