; I2C 7-bit target, open-drain SDA=P0 and SCL=P1 with pull-ups on both lines.
; The pins must be adjacent, with SCL one above SDA. The target only drives
; SDA low. TX supplies read bytes; an empty TX ring returns 0xff. RX receives
; write data bytes. Fill TX and allocate enough RX space before a transaction.
.define SDA 0
.define SCL SDA+1
.define ADDRESS 0x50
.config {
    div=2 in_base=SDA jmp_pin=SCL out_base=SDA out_count=1
    set_base=SDA set_count=1 in_shift_right=false out_shift_right=true
}

.macro ack_address_or_data
    set pindirs, 1
    wait 1 gpio SCL
    wait 0 gpio SCL
.endm

    set pins, 0
    setr matchm, 0xfe
    setr matchv, ADDRESS << 1
idle:
    set pindirs, 0
hunt:
    wait 1 gpio SDA
    wait 0 gpio SDA
    jmp !pin hunt               ; SDA fell while SCL was low
address:
    set x, 7
    mov isr, null
    wait 0 gpio SCL
address_bit:
    wait 1 gpio SCL
    in pins, 1
    wait 0 gpio SCL
    jmp x-- address_bit
    jmp !match idle
    jtab direction, 0, 1
direction:
    jmp receive
    jmp transmit

receive:
    ack_address_or_data
    set pindirs, 0
    wait 1 gpio SCL
    in pins, 1                  ; first data bit or setup for STOP/repeated START
    jtab first_level, 0, 1
first_level:
    jmp watch_zero
    jmp watch_one

watch_zero:
    in pins, 2
    jtab zero_state, 0, 2
zero_state:
    jmp first_zero              ; SCL fell. Keep the intended first bit.
    jmp first_zero
    jmp watch_zero
    jmp idle                    ; SDA rose while SCL high: STOP

watch_one:
    in pins, 2
    jtab one_state, 0, 2
one_state:
    jmp first_one
    jmp first_one
    jmp address                 ; SDA fell while SCL high: repeated START
    jmp watch_one

first_zero:
    mov isr, null
    jmp remaining
first_one:
    set y, 1
    mov isr, y
remaining:
    set x, 6
read_bit:
    wait 1 gpio SCL
    in pins, 1
    wait 0 gpio SCL
    jmp x-- read_bit
    push noblock
    jmp receive

transmit:
    ack_address_or_data
next_byte:
    set x, 0xff
    pull noblock
    mov osr, ::osr
    out null, 24                ; MSB of the supplied byte will shift out first
    mov osr, ~osr               ; 0 data bit turns on the low driver
    set x, 7
write_bit:
    out pindirs, 1
    wait 1 gpio SCL
    wait 0 gpio SCL
    jmp x-- write_bit
    set pindirs, 0               ; release SDA for the controller's ACK/NACK
    wait 1 gpio SCL
    in pins, 1
    wait 0 gpio SCL
    jtab read_ack, 0, 1
read_ack:
    jmp next_byte
    jmp idle
