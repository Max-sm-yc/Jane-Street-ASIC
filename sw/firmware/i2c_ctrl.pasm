; I2C controller (master): START / repeated START, address + R/W, ACK/NACK,
; write and read bytes, STOP, clock stretching with a timeout.
;
; Protocol : the host (or another engine) sends command words, the firmware does
;            all bus timing. Word = cmd << 8 | byte:
;              0 START (also repeated START)      -
;              1 WRITE byte (address+R/W or data) -> pushes 0 = ACK, 1 = NACK
;              2 READ byte + ACK                  -> pushes the byte
;              3 READ byte + NACK (last byte)     -> pushes the byte
;              4 STOP                             -
;            A stretch longer than TMO ticks pushes 0xFFFFFFFF, releases both
;            lines and returns to the command loop (the host should retry).
; Pins     : SCL = P0 (uio[0]), SDA = P1 (uio[1]); both are open drain, an
;            external pull-up makes the high level. Pin VALUES stay 0; the
;            output-enable is the open-drain switch: SET PINDIRS on SCL
;            (set_base=0), MOV/OUT PINDIRS on SDA (out_base=1). SCL is read
;            back with WAIT GPIO 0, SDA with IN PINS (in_base=1).
; Config   : .define SCL_HZ (nominal bus rate), TLOW / THIGH = ticks of the SCL
;            low / high phase (each >= 4), TMO = stretch timeout in ticks.
;            div = fclk / (SCL_HZ * (TLOW + THIGH)), so one SCL period is
;            TLOW + THIGH ticks. The split is asymmetric on purpose (UM10204
;            tLOW > tHIGH): 100 kHz uses 11/9 (5.5 / 4.5 us at 60 MHz), 400 kHz
;            uses 12/8 ticks of 125 ns (tLOW 1.5 us >= 1.3, tHIGH 1.0 us >= 0.6;
;            the period is exactly 2.5 us). MSB first both ways (shift left).
; Timing   : START: SDA falls THIGH+2 ticks after SCL rose (tSU;STA) and SCL
;            falls THIGH+1 ticks later (tHD;STA). STOP: SDA rises THIGH ticks
;            after SCL rose (tSU;STO); the next START is >= TLOW+THIGH ticks
;            later (tBUF). SDA changes 2 ticks after SCL fell (tHD;DAT) and is
;            stable TLOW-2 ticks before SCL rises (tSU;DAT).
;            Verified from the pin trace against UM10204 in test_fw_i2c.py.
; Features : WAIT + TMR timeout (stretch), JTAB command dispatch, side-less
;            open-drain via PINDIRS, .wrap on the last handler.
; Cost     : see docs/protocols.md.
.define SCL_HZ 100000
.define TLOW 11
.define THIGH 9
.define TMO 3000

.config {
    set_base=0 set_count=1
    out_base=1 out_count=1
    in_base=1
    baud=SCL_HZ ticks_per_bit=TLOW+THIGH fclk=60000000
    out_shift_right=0 in_shift_right=0
}
    set pins, 0                     ; SCL value 0 (never changes)
    mov pins, null                  ; SDA value 0 (never changes)
    set pindirs, 0                  ; release SCL
    mov pindirs, null               ; release SDA
.wrap_target
cmd:
    pull block
    mov isr, osr                    ; command code to ISR[10:8] for JTAB
    jtab ctable, 8, 3
ctable:
    jmp c_start
    jmp c_write
    jmp c_read_ack
    jmp c_read_nack
    jmp c_stop
    jmp cmd
    jmp cmd
    jmp cmd

c_start:                            ; from idle (SCL/SDA high) or after a byte (SCL low)
    mov pindirs, null [TLOW - 2]    ; release SDA
    setr tmr, TMO
    set pindirs, 0                  ; release SCL
    wait 1 gpio 0 timeout err       ; clock stretching
    nop [THIGH - 1]                 ; setup (tSU;STA), THIGH+2 ticks
    mov pindirs, ~null [THIGH]      ; SDA falls while SCL high = START; hold (tHD;STA)
    set pindirs, 1                  ; SCL low
    jmp cmd

c_write:
    out null, 24                    ; byte -> OSR[31:24], MSB first
    mov osr, ~osr                   ; output-enable = not data (0 -> drive low)
    set x, 7
wbit:
    out pindirs, 1                  ; SDA = data bit (SCL is low)
    setr tmr, TMO [TLOW - 4]        ; low time, reload the stretch timer
    set pindirs, 0                  ; SCL released
    wait 1 gpio 0 timeout err
    nop [THIGH - 3]                 ; high time
    set pindirs, 1                  ; SCL low
    jmp x-- wbit
    mov isr, null
    mov pindirs, null               ; release SDA for the ACK bit
    setr tmr, TMO [TLOW - 4]
    set pindirs, 0
    wait 1 gpio 0 timeout err
    in pins, 1 [THIGH - 3]          ; sample ACK (0 = ACK) while SCL is high
    set pindirs, 1
    push block
    jmp cmd

c_read_ack:
    set y, 0
    jmp rd
c_read_nack:
    set y, 1
rd:
    mov isr, null
    mov pindirs, null               ; SDA released: the target drives it
    set x, 7
rbit:
    setr tmr, TMO [TLOW - 2]
    set pindirs, 0
    wait 1 gpio 0 timeout err
    in pins, 1 [THIGH - 3]          ; sample SDA, hold high time
    set pindirs, 1
    jmp x-- rbit
    jmp !y r_ack
    jmp r_clk                       ; NACK: SDA stays released
r_ack:
    mov pindirs, ~null              ; ACK: drive SDA low
r_clk:
    setr tmr, TMO [TLOW - 3]
    set pindirs, 0
    wait 1 gpio 0 timeout err
    nop [THIGH - 3]
    set pindirs, 1
    mov pindirs, null               ; release SDA
    push block                      ; byte in ISR[7:0]
    jmp cmd

err:
    set pindirs, 0                  ; stretch timeout: release both lines
    mov pindirs, null
    mov isr, ~null
    push block                      ; 0xFFFFFFFF = bus error
    jmp cmd

c_stop:
    mov pindirs, ~null [TLOW - 3]   ; SDA low while SCL is low
    setr tmr, TMO
    set pindirs, 0
    wait 1 gpio 0 timeout err
    nop [THIGH - 3]                 ; tSU;STO
    mov pindirs, null               ; SDA rises while SCL high = STOP
    nop [TLOW - 2]                  ; bus free time (wrap_top: the loop closes here)
.wrap
