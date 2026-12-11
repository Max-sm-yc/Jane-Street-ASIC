; PS/2 keyboard/mouse to host, open-drain CLK on P0 and DATA on P1.
; Requires external pull-ups. This receiver never drives either line.
; RX word: [7:0] byte, [8] received odd parity, [9] received stop bit,
; [10] parity error. An incomplete frame is discarded after a clock timeout.
.define CLK 0
.define DATA 1
.define EDGE_TIMEOUT 160         ; 80 us at a 0.5 us firmware tick
.config {
    div=30 in_base=DATA jmp_pin=DATA pull_thresh=9
    in_shift_right=true out_shift_right=true
}

.wrap_target
idle:
    mov isr, null
    wait 1 gpio CLK
    wait 0 gpio CLK              ; start bit, sampled at the falling edge
    jmp pin idle
    set x, 9
bit:
    setr tmr, EDGE_TIMEOUT
    wait 1 gpio CLK timeout idle
    setr tmr, EDGE_TIMEOUT
    wait 0 gpio CLK timeout idle
    in pins, 1
    jmp x-- bit

    in null, 22
    mov osr, isr
    set x, 0
parity:
    out y, 1
    xor x, y
    jmp osre parity_done
    jmp parity
parity_done:
    jmp !x parity_error
    push noblock
    jmp idle
parity_error:
    mov y, isr
    or y, 0x400
    mov isr, y
    push noblock
.wrap
