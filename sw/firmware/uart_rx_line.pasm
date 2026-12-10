; UART RX through the line decoder with edge resync. One firmware, any format.
;
; Protocol : asynchronous serial, LSB first, idle high. Formats by .define:
;            FRAME = start + data + parity + stop bits (10 for 8N1 and 7N2,
;            11 for 8E1), DATA_BITS only affects how the host reads the word.
; Pins     : PIN (default P11 = ui_in[3]) is "pin 0" (in_base).
; Config   : ONE tick per bit (div = fclk/baud). The RX coder (NRZ, idle 1,
;            hunting) decodes one bit per tick; RESYNC (config `resync=1`)
;            hard-resyncs the divider on every input edge, so the tick lands
;            half a bit after the start edge, i.e. mid-bit. Set RESYNC=0 to
;            see it fail: ticks then land at an arbitrary phase.
; Decode   : IN LINE,4 reads a 4-bit window; JTAB on ISR[31:28] (16 entries)
;            finds the oldest 0 = the start bit among those 4 bits, jumps to a
;            case that reads the remaining FRAME-4+k bits. All-ones windows
;            (idle) loop through the table's last entry at 4 bits per 2 ticks,
;            twice the line rate, so the decode backlog drains between frames.
; Host     : one RX word per frame: data in [DATA_BITS-1:0], then parity (if
;            any) and the stop bit(s). A word with the right tail = good frame.
; Cost     : 29 instructions. Wrap: .wrap_target is the JTAB, .wrap the idle
;            entry, so the idle loop (JTAB + IN) costs 2 ticks and no jump.
; Tolerance: measured, test_fw_uart_rx_tol.py (64 bytes incl. 0x00/0xFF, sender bit
;            time vs nominal): every 0.5 % step from -5 % to +5 % decodes at 1M
;            and 115200; the band edges are -5.0 / +5.5 % at 1M and -5.5 / +5.5 %
;            at 115200 (fails at -5.5 / +6.0 % at 1M). Specified tolerance:
;            +-4 % (1 % margin to the measured band). Hard resync on every
;            edge limits the drift to the longest edge-free run (9 bits).
; Errors   : a stop bit of 0 (framing error) shows as a clear stop bit in the
;            pushed word; the next frame is decoded normally, even back to
;            back. A break (line low > 1 frame) is read as consecutive 10-bit
;            all-zero frames with the stop bit clear, one per 10 bit times, until
;            the line returns high. The last partial chunk eats the first idle
;            bits and can look like a valid byte; chunks are aligned to the break
;            start, so the first real frame after a break needs >= 9 idle bits.
;            The host should discard words with a clear stop bit.
.define PIN 11
.define BAUD 115200
.define FRAME 10
.define RESYNC 1

.config {
    in_base=PIN
    baud=BAUD fclk=60000000
    in_shift_right=1
    resync=RESYNC
}
    cfg coder_rx mode=nrz idle en   ; hunting: idle slots give no bits
    jmp idle
.wrap_target
dispatch:
    jtab table, 28, 4           ; window = ISR[31:28], oldest bit in bit 28
table:
    jmp c0                      ; 0000
    jmp c1                      ; 0001
    jmp c0                      ; 0010
    jmp c2                      ; 0011
    jmp c0                      ; 0100
    jmp c1                      ; 0101
    jmp c0                      ; 0110
    jmp c3                      ; 0111
    jmp c0                      ; 1000
    jmp c1                      ; 1001
    jmp c0                      ; 1010
    jmp c2                      ; 1011
    jmp c0                      ; 1100
    jmp c1                      ; 1101
    jmp c0                      ; 1110
idle:
    in line, 4                  ; 1111: all idle, consume 4 more bits
.wrap
c3: in line, FRAME - 1          ; start was the 4th window bit
    jmp fin
c2: in line, FRAME - 2
    jmp fin
c1: in line, FRAME - 3
    jmp fin
c0: in line, FRAME - 4          ; start was the 1st window bit
fin:
    in null, 33 - FRAME         ; shift the frame down: data bit 0 -> ISR[0]
    push block
    jmp idle
