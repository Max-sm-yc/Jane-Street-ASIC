(* Fetch-loop timing/area proxy for the Polyglot core. NOT the ISA.

   IMEM 256x32. The SRAM address is combinational from next_pc, which is computed
   from the SRAM's registered A_DOUT in the same cycle:
     next_pc = dout[31] ? dout[7:0] : pc + 1
   Host loads IMEM through a byte-serial pin protocol while the core is halted:
     ui_in[7:6] = 00 run, 01 set addr (uio_in), 10 shift data byte, 11 write+addr++ *)
open Hardcaml
open Signal

let k w v =
  of_bit_string
    (String.init w (fun i -> if (v lsr (w - 1 - i)) land 1 = 1 then '1' else '0'))
;;

let fold32 x =
  select x 31 24 ^: select x 23 16 ^: select x 15 8 ^: select x 7 0
;;

let circuit ~use_macro ~name () =
  let clk = input "clk" 1 in
  let rst_n = input "rst_n" 1 in
  let ui_in = input "ui_in" 8 in
  let uio_in = input "uio_in" 8 in
  let spec = Reg_spec.create ~clock:clk ~reset:(~:rst_n) () in
  let nr = Reg_spec.create ~clock:clk () in
  (* registered inputs *)
  let mode_q = reg nr ~enable:vdd (select ui_in 7 6) in
  let ui0_q = reg nr ~enable:vdd (bit ui_in 0) in
  let data_q = reg nr ~enable:vdd uio_in in
  let men_q = reg nr ~enable:vdd rst_n in
  let halted = mode_q <>: k 2 0 in
  let is_run = ~:halted in
  let is_addr = mode_q ==: k 2 1 in
  let is_shift = mode_q ==: k 2 2 in
  let is_wr = mode_q ==: k 2 3 in
  (* load interface *)
  let ld_addr = wire 8 in
  ld_addr <== reg spec ~enable:(is_addr |: is_wr) (mux2 is_wr (ld_addr +: k 8 1) data_q);
  let wlatch = wire 32 in
  wlatch <== reg spec ~enable:is_shift (concat_msb [ select wlatch 23 0; data_q ]);
  (* fetch loop *)
  let pc = wire 8 in
  let valid = wire 1 in
  let dout = wire 32 in
  let jump = bit dout 31 in
  let run_addr = mux2 valid (mux2 jump (select dout 7 0) (pc +: k 8 1)) (zero 8) in
  pc <== reg spec ~enable:vdd (mux2 halted (zero 8) run_addr);
  valid <== reg spec ~enable:vdd is_run;
  let sram_addr = mux2 halted ld_addr run_addr in
  let wen = is_wr in
  let ren = ~:wen in
  (* IMEM *)
  let dout_src =
    if use_macro
    then (
      let inst =
        Instantiation.create
          ~name:"RM_IHPSG13_1P_256x32_c2_bm_bist"
          ~instance:"imem0"
          ~inputs:
            [ "A_CLK", clk
            ; "A_MEN", men_q
            ; "A_WEN", wen
            ; "A_REN", ren
            ; "A_ADDR", sram_addr
            ; "A_DIN", wlatch
            ; "A_DLY", vdd
            ; "A_BM", ones 32
            ; "A_BIST_CLK", gnd
            ; "A_BIST_EN", gnd
            ; "A_BIST_MEN", gnd
            ; "A_BIST_WEN", gnd
            ; "A_BIST_REN", gnd
            ; "A_BIST_ADDR", zero 8
            ; "A_BIST_DIN", zero 32
            ; "A_BIST_BM", zero 32
            ]
          ~outputs:[ "A_DOUT", 32 ]
          ()
      in
      Instantiation.output inst "A_DOUT")
    else (
      let wp =
        { Write_port.write_clock = clk
        ; write_address = ld_addr
        ; write_enable = men_q &: wen
        ; write_data = wlatch
        }
      in
      let rd = (multiport_memory 256 ~write_ports:[| wp |] ~read_addresses:[| sram_addr |]).(0) in
      reg nr ~enable:(men_q &: ren) rd)
  in
  dout <== dout_src;
  (* keep-alive logic, only advances on a valid fetched word *)
  let active = valid &: is_run in
  let lfsr = wire 32 in
  let fb = bit lfsr 31 ^: bit lfsr 21 ^: bit lfsr 1 ^: bit lfsr 0 in
  lfsr <== reg spec ~enable:active (concat_msb [ select lfsr 30 0; fb ] ^: dout);
  let poly = wire 32 in
  poly <== reg spec ~enable:(active &: bit dout 30) dout;
  let crc = wire 32 in
  let cfb = bit crc 31 ^: bit dout 0 in
  crc
  <== reg
        spec
        ~enable:active
        (concat_msb [ select crc 30 0; gnd ] ^: mux2 cfb poly (zero 32));
  let fifo_we = active &: bit dout 29 in
  let wp = wire 2 in
  wp <== reg spec ~enable:fifo_we (wp +: k 2 1);
  let entries =
    List.init 4 (fun i -> reg spec ~enable:(fifo_we &: (wp ==: k 2 i)) dout)
  in
  let rp = wire 2 in
  rp <== reg spec ~enable:(active &: bit dout 28 &: ~:(bit dout 29)) (rp +: k 2 1);
  let head = mux rp entries in
  let uio_out = fold32 lfsr ^: fold32 crc ^: fold32 head in
  let oe = is_run &: ui0_q in
  let uio_oe = concat_msb (List.init 8 (fun _ -> oe)) in
  Circuit.create_exn
    ~name
    [ output "uo_out" pc; output "uio_out" uio_out; output "uio_oe" uio_oe ]
;;
