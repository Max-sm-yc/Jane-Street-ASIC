; 1-Wire controller (master), standard speed: reset/presence, write and read of
; single bits and bytes.
;
; Protocol : Dallas/Maxim 1-Wire, standard speed. The host sends command words,
;            the firmware does the microsecond timing. Word = cmd << 8 | byte:
;              0 RESET            -> pushes 0 if a device answered (line low at
;                                    the presence sample), 1 if nobody did
;              1 WRITE8 (byte)    -                       LSB first
;              2 READ8            -> pushes the byte
;              3 WRITE1 (bit 0)   -
;              4 READ1            -> pushes the bit (0/1)
; Pins     : DQ = P0 (uio[0]), open drain via SET PINDIRS (pin value stays 0);
;            read back through IN PINS (in_base=0). An external pull-up makes
;            the high level.
; Config   : one tick = 1 us (div = 60 at 60 MHz). Long waits are
;            "SETR TMR n" then a JMP TMR_Z loop; the loop is checked every 2
;            ticks, so a wait is n+3 .. n+4 us (compensated in the macro).
; Timing   : reset low 490 us, presence sample 70 us after release, reset
;            slot 960 us. Write-1: low 6 us; write-0: low 62 us; slot 70 us.
;            Read: low 6 us, sample 11 us after the falling edge, slot 70 us.
; Features : JTAB command dispatch, TMR timing, open drain through PINDIRS.
; Cost     : 77 instructions (delay_us expands to 3) (of 256). Limit: standard speed only.
.define PIN 0

.config {
    set_base=PIN set_count=1
    in_base=PIN
    div=60
    out_shift_right=1 in_shift_right=1
}

; wait n us (n >= 4): TMR loaded with n-4, the loop adds ~3-4 ticks
.macro delay_us n
    setr tmr, \n - 4
\@lp:
    jmp tmr_z \@done
    jmp \@lp
\@done:
.endm

    set pins, 0                     ; pin value 0: drive means "pull low"
    set pindirs, 0                  ; released
.wrap_target
cmd:
    pull block
    mov isr, osr                    ; command code to ISR[10:8]
    jtab ctable, 8, 3
ctable:
    jmp c_reset
    jmp c_write8
    jmp c_read8
    jmp c_write1
    jmp c_read1
    jmp cmd
    jmp cmd
    jmp cmd

c_reset:
    set pindirs, 1                  ; pull low
    delay_us 490
    set pindirs, 0                  ; release
    delay_us 68
    mov isr, null
    in pins, 1                      ; presence sample: 0 = a device pulls low
    in null, 31                     ; bit 31 -> bit 0
    delay_us 400                    ; finish the 960 us slot
    push block
    jmp cmd

c_write8:
    set x, 7
    jmp wbit
c_write1:
    set x, 0
wbit:
    out y, 1                        ; next data bit, LSB first
    set pindirs, 1                  ; pull low
    jmp !y wzero
    delay_us 6                      ; write 1: short low
    set pindirs, 0
    delay_us 62
    jmp wnext
wzero:
    delay_us 62                     ; write 0: long low
    set pindirs, 0
    delay_us 6
wnext:
    jmp x-- wbit
    jmp cmd

c_read8:
    set y, 1
    set x, 7
    jmp rinit
c_read1:
    set y, 0
    set x, 0
rinit:
    mov isr, null
rbit:
    set pindirs, 1                  ; start the slot: pull low
    delay_us 6
    set pindirs, 0                  ; release, the device drives the bit
    delay_us 4
    in pins, 1                      ; sample ~11 us after the falling edge
    delay_us 56
    jmp x-- rbit
    jmp !y r_bit
    in null, 24                     ; 8 bits LSB first: byte -> ISR[7:0]
    push block
    jmp cmd
r_bit:
    in null, 31                     ; 1 bit -> ISR[0]
    push block
.wrap
