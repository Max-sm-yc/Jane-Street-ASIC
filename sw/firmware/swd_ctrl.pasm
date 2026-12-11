; Arm SWD controller: SWDIO=P0 (bidir), SWCLK=P1. Use an external SWDIO pull-up.
; TX: two words per command, formatted by swd_transfer_words/swd_raw_words.
; RX: ACK (1 OK, 2 WAIT, 4 FAULT, otherwise invalid), plus data and received
; parity for a successful read. The host verifies parity and handles WAIT.
; Raw sequences (line reset, mode select) have no RX entry. Turnaround is
; one clock; overrun detection with a data phase after WAIT/FAULT is off.
.side_set 1
.define DIV 8
.config {
    div=DIV side_base=1 in_base=0 out_base=0 out_count=1
    set_base=0 set_count=1 out_shift_right=true in_shift_right=true
}

.macro turnaround
    nop side 0 [1]
    nop side 1 [1]
.endm

    set pins, 0 side 0
    set pindirs, 1 side 0
.wrap_target
next:
    pull block side 0
    out isr, 16 side 0
    jtab type, 8, 1 side 0
type:
    jmp request side 0
    jmp raw side 0

raw:
    mov osr, isr side 0
    out null, 9 side 0
    out x, 5 side 0
    pull block side 0
raw_bit:
    out pins, 1 side 0 [1]
    jmp x-- raw_bit side 1 [1]
    jmp next side 0

request:
    mov osr, isr side 0
    out null, 2 side 0
    out y, 1 side 0             ; read direction
    mov osr, isr side 0
    set x, 7 side 0
request_bit:
    out pins, 1 side 0 [1]
    jmp x-- request_bit side 1 [1]
    set pindirs, 0 side 0 [1]    ; host-to-target turnaround
    set x, 2 side 1 [1]
ack_bit:
    nop side 0 [1]
    in pins, 1 side 1
    jmp x-- ack_bit side 1
    in null, 29 side 0
    jtab ack_table, 0, 3 side 0
ack_table:
    jmp no_data side 0
    jmp okay side 0
    jmp no_data side 0
    jmp no_data side 0
    jmp no_data side 0
    jmp no_data side 0
    jmp no_data side 0
    jmp no_data side 0

no_data:
    turnaround
    set pins, 0 side 0
    set pindirs, 1 side 0
    pull block side 0            ; consume data word even on non-OK ACK
    push block side 0
    jmp next side 0

okay:
    push block side 0
    pull block side 0
    jmp !y write side 0
    set x, 31 side 0
read_bit:
    nop side 0 [1]
    in pins, 1 side 1
    jmp x-- read_bit side 1
    push block side 0
    nop side 0
    in pins, 1 side 1 [1]        ; read parity
    turnaround
    set pins, 0 side 0
    set pindirs, 1 side 0
    in null, 31 side 0
    push block side 0
    jmp next side 0

write:
    turnaround
    set pins, 0 side 0
    set pindirs, 1 side 0
    mov isr, osr side 0          ; save write data while computing even parity
    set x, 0 side 0
write_parity:
    out y, 1 side 0
    xor x, y side 0
    jmp osre write_ready side 0
    jmp write_parity side 0
write_ready:
    mov y, x side 0
    mov osr, isr side 0
    set x, 31 side 0
write_bit:
    out pins, 1 side 0 [1]
    jmp x-- write_bit side 1 [1]
    mov osr, y side 0
    out pins, 1 side 0 [1]
    nop side 1 [1]
    set pins, 0 side 0
.wrap
