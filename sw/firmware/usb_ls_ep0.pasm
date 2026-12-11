; USB low-speed endpoint-zero transport at 60 MHz. P0 = D-, P1 = D+.
; An external D- pull-up supplies idle J. The firmware releases both pins
; except while replying. The SPI host implements the control request policy.
; RX: two little-endian words per accepted 8-byte SETUP payload.
; TX: one header 0x80 | (DATAx_PID << 8) | (byte_count << 16), followed by
; one word per payload byte. Queue the entire response before the IN token.
; No queued response produces NAK; 0x1e80 sends STALL. ACK_IRQ is set when
; the bus host acknowledges an IN data packet. Address defaults to 0; while the bus is
; idle, the SPI host may write MATCHV with SETR after a completed SET_ADDRESS.
.define USB_ADDR 0
.define RESET_IRQ 0
.define ACK_IRQ 1
.define DM 0
.define BIT_TICKS 40
.define SETUP 0x2d80
.define IN_TOKEN 0x6980
.define OUT_TOKEN 0xe180
.define DATA0 0xc380
.define DATA1 0x4b80
.define ACK 0xd280
.define NAK 0x5a80
.define STALL 0x1e80
.config {
    div=BIT_TICKS in_base=DM out_base=DM out_count=2 resync=1
    in_shift_right=true out_shift_right=true crc_a=CRC5_USB crc_b=CRC16_USB
}

.macro arm_rx bank
    setr div, 1
    cfg crc_ctl bank=\bank
    crc reset
    cfg coder_rx mode=nrzi idle diff stuff=6 en
    wait 1 pin 0
.endm

; WAIT completes in the first K slot (t=0). SYNC and the accepted PIDs
; take exactly 16 slots. Enable CRC on t=16, before that slot's RX sample.
; Poll for SE0 before reading multi-bit chunks.
.macro prefix bad, short
    jmp rx_both_low \bad [1]     ; t=1, 3, 5, 7, 9
    jmp rx_both_low \bad [1]
    jmp rx_both_low \bad [1]
    jmp rx_both_low \bad [1]
    jmp rx_both_low \bad [1]
    in line, 8                   ; t=11
    jmp rx_both_low \bad [1]
    jmp rx_both_low \bad [1]
    crc enable                   ; t=16
    jmp rx_both_low \short [1]
    jmp rx_both_low \short [1]
    jmp rx_both_low \short
    in line, 8                   ; t=22
    jmp rx_both_low \bad
    in null, 16                  ; PID and SYNC in ISR[15:0]
.endm

.macro chunk ticks
    set y, \ticks
\@wait:
    jmp rx_both_low bad_packet
    jmp y-- \@wait
    jmp rx_both_low bad_packet
    in line, 16
    jmp rx_both_low bad_packet
.endm

; Hunt for the leading SE0 slot. Check every other bit so a two-slot EOP
; cannot pass between checks. Bound the wait for a packet with no EOP.
.macro eop done, ticks
    setr tmr, \ticks
\@wait:
    jmp rx_both_low \done
    jmp tmr_z bad_packet
    jmp rx_both_low \done
    jmp \@wait
.endm

; Switch to system-clock ticks once SE0 has stopped the receiver. OSR, X
; and Y are left untouched by the length and CRC checks.
.macro stop_rx
    setr div, 1
    crc disable
    jmp stuff_err bad_fast
    cfg coder_rx mode=nrzi idle diff stuff=6
.endm

.macro check_count bits
    ; Test availability before every IN so truncated packets cannot stall.
    ; TMR decrements every clk; each accepted bit costs exactly four clks.
    setr tmr, \bits * 4 - 2     ; zero before the TMR_Z check on the last bit
\@next:
    jmp lrx_avail \@read
    jmp bad_fast
\@read:
    in line, 1
    jmp tmr_z \@end
    jmp \@next
\@end:
    jmp lrx_avail bad_fast
.endm

.macro check_tail bits
    stop_rx
    jmp !crc_ok bad_fast
    check_count \bits
.endm

; A reply's buffer is primed at system-clock speed. Start it at USB speed
; at least two bit times after the host's EOP J starts. Queue SE0 before
; the buffer drains, including any pending stuffed bit, then one J slot.
.macro start_reply
    wait 1 pin 0
    setr div, BIT_TICKS
    nop [1]
    cfg coder_tx mode=nrzi idle diff stuff=6 en
.endm

.macro end_reply
    cfg line_force en
\@drain:
    jmp !ltx_empty \@drain
    cfg line_force en p
    setr div, 1                  ; after one J slot, rearm RX at system-clock speed
    cfg coder_tx mode=nrzi idle diff stuff=6
    cfg line_force 0
.endm

    setr matchm, 0x07ff         ; address and endpoint in the low 11 token bits
    setr matchv, USB_ADDR
listen:
    set x, 0
listen_armed:
    arm_rx a
    setr div, BIT_TICKS
    wait 0 pin 0
    prefix bad_packet, short_token
    mov osr, isr                 ; save SYNC/PID across token body/CRC
    jmp rx_both_low bad_packet [1]
    jmp rx_both_low bad_packet [1]
    jmp rx_both_low bad_packet
    in line, 8                   ; at least 8 destuffed token bits are available
    ; A token has 16 body bits, at most three stuff slots, then SE0. Check
    ; each slot so SETUP/OUT can rearm before the minimum interpacket gap.
    jmp rx_both_low bad_packet  ; t=32: any earlier EOP means a short token
    jmp rx_both_low token_end   ; t=33, first possible complete token
    jmp rx_both_low token_end
    jmp rx_both_low token_end
    jmp rx_both_low token_end
    jmp rx_both_low token_end
    jmp bad_packet
token_end:
    check_tail 8
    jmp !match bad_fast
    mov y, osr
    set x, SETUP
    jmp x!=y try_in
    set x, 1
    jmp follow_up
try_in:
    set x, IN_TOKEN
    jmp x!=y try_out
    jmp send_in
try_out:
    set x, OUT_TOKEN
    jmp x!=y bad_fast
    set x, 0

follow_up:
    arm_rx b
    setr tmr, 32
    setr div, BIT_TICKS
    wait 0 pin 0 timeout bad_packet
    prefix bad_packet, bad_packet
    jmp rx_both_low bad_packet
    jmp !x status_data
    jmp rx_both_low bad_packet
    mov x, isr
    jmp rx_both_low bad_packet
    set y, DATA0
    jmp rx_both_low bad_packet
    jmp x!=y bad_packet
    jmp rx_both_low bad_packet
    chunk 1                      ; t=40: first two bytes
    chunk 6                      ; t=58: next two bytes
    mov x, isr
    jmp rx_both_low bad_packet
    chunk 6                      ; t=78: next two bytes
    chunk 5                      ; t=94: last two bytes
    mov y, isr
    eop setup_end, 26
setup_end:
    check_tail 16                ; only the 16 CRC bits remain in the line buffer
    ; Keep X and Y until both words have been transferred to the RX ring.
    mov isr, x
    push noblock
    mov isr, y
    push noblock
    jmp send_ack

status_data:
    mov osr, isr
    eop status_end, 24
status_end:
    check_tail 16
    mov y, osr
    set x, DATA1
    jmp x!=y bad_fast
send_ack:
    set y, ACK
    jmp handshake

send_in:
    set x, 0
    pull noblock
    mov x, osr
    jmp !x send_nak
    set y, STALL
    jmp x!=y send_data
    jmp handshake
send_data:
    out line, 16                 ; SYNC and DATA PID
    out x, 16                    ; payload byte count
    cfg crc_ctl bank=b
    crc reset
    crc enable
    start_reply
    jmp !x in_crc
in_byte:
    pull block
    out line, 8
    sub x, 1
    jmp !x in_crc
    jmp in_byte
in_crc:
    crc emit
    crc disable
    set x, 1                    ; only this path awaits an ACK from the bus host
    end_reply
    jmp listen_armed

send_nak:
    set y, NAK
handshake:
    mov osr, y
    out line, 16
    start_reply
    end_reply
    jmp listen

short_token:
    stop_rx
    jmp !x bad_fast
    check_count 8
    in null, 16
    mov x, isr
    set y, ACK
    jmp x!=y bad_fast
    irq set ACK_IRQ
    jmp listen

bad_packet:
    setr div, 1
bad_fast:
    crc disable
    cfg coder_rx mode=nrzi idle diff stuff=6
flush:
    jmp lrx_avail discard
    wait 0 pin 1                 ; D+ low, then D- high: wait for idle J
    setr tmr, 600                ; 10 us at div=1 distinguishes reset from EOP
    wait 1 pin 0 timeout bus_reset
    jmp listen
discard:
    in line, 1
    jmp flush
bus_reset:
    setr matchv, USB_ADDR
    irq set RESET_IRQ            ; tell the SPI host to discard endpoint state
    wait 1 pin 0
    jmp listen
