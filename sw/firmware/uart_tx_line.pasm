; UART TX through the line coder. One firmware, any frame format.
;
; Protocol : asynchronous serial, LSB first, idle high. Formats by .define:
;              DATA_BITS (5-8), PARITY (0 none, 1 even), STOP_BITS (1-2).
; Pins     : PIN (default P14 = uo_out[4]), driven by the TX line coder.
; Config   : div = fclk/baud, one tick per bit (ticks_per_bit=1): the coder
;            emits one NRZ slot per tick, so no per-bit instruction timing.
;            CRC bank A = CRC1_PARITY (width 1, poly x+1 = even parity).
; Host     : one TX word per byte (low DATA_BITS bits), push via ring/FIFO.
; Cost     : 16 instructions (of 256 IMEM). The loop is 10 instructions for
;            8N1 and 7N2, 11 for 8E1 = exactly the frame length in ticks, so
;            back-to-back frames are gapless while the FIFO is fed; an empty
;            FIFO simply idles high.
; Wrap     : ISA v1.2 .wrap/.wrap_target closes the byte loop at zero cost.
; Limits   : line_unf is set (sticky, harmless) on every gap between frames.
.define PIN 14
.define BAUD 115200
.define DATA_BITS 8
.define PARITY 0
.define STOP_BITS 1

.config {
    out_base=PIN out_count=1
    set_base=PIN set_count=1
    baud=BAUD fclk=60000000
    out_shift_right=1
    crc_a=CRC1_PARITY
}
    set pins, 1                 ; line high before enabling the driver
    set pindirs, 1
    cfg coder_tx mode=nrz idle en   ; TX coder drives PIN, idle level 1
    set x, PARITY               ; x = parity enable (kept)
    crc enable                  ; stays on: CRC taps OUT LINE bits only, and the
                                ; emitted parity bit does not feed it
.wrap_target
    pull block                  ; OSR = byte
    in null, 1                  ; build ISR = byte << 1 (bit 0 = start bit 0):
    in osr, DATA_BITS           ;   the coder drains 1 bit per tick, so the whole
    in null, 31 - DATA_BITS     ;   start+data run must reach the buffer in ONE out
    mov osr, isr
    crc reset                   ; parity of THIS frame (start bit 0 does not change it)
    out line, DATA_BITS + 1     ; start + data, LSB first
    jmp !x nopar
    crc emit                    ; even-parity bit = the 1-bit CRC register
nopar:
    mov osr, ~null
    out line, STOP_BITS         ; stop bit(s) = 1
.wrap
