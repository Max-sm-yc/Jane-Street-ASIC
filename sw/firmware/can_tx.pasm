; Classical CAN base-format TX at 500 kbit/s, P0=TXD and P8=RXD.
; Connect through a CAN transceiver (0 = dominant, 1 = recessive).
; TX commands, one per word: 0 dominant, 1 recessive, 2 arbitration recessive,
; 3 ACK slot, 4 end. The SPI host prepares a complete stuffed frame with CRC
; using can_tx_words and queues it before transmission. RX status: 0 ACKed,
; 1 arbitration lost, 2 missing ACK, 3 bit error. No automatic retry.
.define BAUD 500000
.config {
    baud=BAUD ticks_per_bit=20 jmp_pin=8 set_base=0 set_count=1
    out_shift_right=true
}

    set pins, 1
    set pindirs, 1
.wrap_target
next:
    pull block                   ; first command stays in OSR while bus is busy
    set y, 0
idle:
    wait 1 gpio 8
    setr tmr, 220                ; qualify eleven recessive bit times
qualify:
    jmp !pin idle
    jmp tmr_z dispatch
    jmp qualify

no_ack:
    set y, 2
bit:
    pull block
dispatch:
    out isr, 3
    jtab commands, 0, 3
commands:
    jmp dominant
    jmp recessive
    jmp arbitration
    jmp ack
    jmp done
    jmp bus_error
    jmp bus_error
    jmp bus_error

dominant:
    set pins, 0 [13]
    jmp pin bus_error            ; read back at 70% of the bit time
    jmp bit
recessive:
    set pins, 1 [13]
    jmp !pin bus_error
    jmp bit
arbitration:
    set pins, 1 [13]
    jmp !pin lost
    jmp bit
ack:
    set pins, 1 [13]
    jmp pin no_ack
    jmp bit

lost:
    set y, 1
    jmp abandon
bus_error:
    set y, 3
abandon:
    set pins, 1                  ; release the bus before reporting the status
    mov isr, y
    push block
    set y, 4
discard:
    pull block
    out x, 3
    jmp x!=y discard             ; skip the rest of this frame's commands
    jmp next
done:
    mov isr, y
    push block
.wrap
