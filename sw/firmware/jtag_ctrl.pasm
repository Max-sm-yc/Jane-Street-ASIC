; JTAG controller, TMS=P0, TDI=P1, TCK=P2, TDO=P8.
; TX ring: two words, a count minus one (0..15), then interleaved TMS/TDI
; pairs (first pair in [1:0], TMS low bit). RX: right-aligned TDO bits,
; first bit in bit 0. TCK idles low. A long scan can span multiple commands.
.side_set 1
.define DIV 4
.config {
    div=DIV side_base=2 in_base=8 out_base=0 out_count=2
    set_base=0 set_count=2 in_shift_right=true out_shift_right=true
}

    set pins, 1
    set pindirs, 3
.wrap_target
    pull block side 0
    out x, 4 side 0
    mov y, x side 0
    pull block side 0
scan:
    out pins, 2 side 0 [1]
    in pins, 1 side 1
    jmp x-- scan side 1
    ; Right-align the N sampled bits. First shift 16, then 16-N more.
    in null, 16 side 0
    mov x, ~y side 0
    and x, 15 side 0
    jmp !x done side 0
align:
    in null, 1 side 0
    sub x, 1 side 0
    jmp !x done side 0
    jmp align side 0
done:
    push block side 0
.wrap
