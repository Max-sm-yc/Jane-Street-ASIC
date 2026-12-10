; UART -> I2C bridge on ONE engine (engine 0); engine 1 runs i2c_ctrl.pasm and
; receives this engine's RX words through the chip's rx_dest chaining. No host in the loop.
;
; Protocol : UART 8N1 in (decode as in uart_rx_line.pasm). The byte stream is
;            [N][b1]..[bN]. For each packet this engine emits I2C controller
;            command words (docs: i2c_ctrl.pasm): START, WRITE addr<<1|0,
;            then WRITE b1..bN, then STOP. A received word {stop=1, byte} is
;            already the WRITE command word (cmd 1 sits in bit 8), so payload
;            bytes are forwarded as they are.
; Pins     : UART RX = PIN (default P11).
; Config   : as uart_rx_line.pasm (1 tick per bit, resync on); host sets
;            rx_dest=1 on this engine.
; Cost     : 46 instructions. Limits: a framing error (stop bit 0) turns a
;            payload word into a START command; N=0 packets are dropped.
.define PIN 11
.define BAUD 115200
.define FRAME 10
.define RESYNC 1
.define ADDR 0x50           ; 7-bit I2C target address

.config {
    in_base=PIN
    baud=BAUD fclk=60000000
    in_shift_right=1
    resync=RESYNC
}
    cfg coder_rx mode=nrz idle en   ; hunting: idle slots give no bits
    set x, 0                    ; x = payload bytes still to forward (0: next byte is a header)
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
    in null, 33 - FRAME         ; ISR = {stop, byte}
    jmp !x header
    push block                  ; payload byte: {stop=1, byte} = I2C WRITE word
    sub x, 1
    jmp !x send_stop
    jmp idle
send_stop:
    set y, 0x400                ; I2C command 4 = STOP
    mov isr, y
    push block
    jmp idle
header:
    mov x, isr
    and x, 0xFF                 ; x = N
    jmp !x idle
    mov isr, null               ; I2C command 0 = START
    push block
    set y, 0x100 | (ADDR << 1)  ; I2C command 1 = WRITE, byte = address + W
    mov isr, y
    push block
    jmp idle
