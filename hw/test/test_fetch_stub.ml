open Hardcaml

(* Program: [0]=nop, [1]=jmp 5, [5]=jmp 1. Loaded over the pins. *)
let%expect_test "fetch loop pc sequence" =
  let circuit = Fetch_stub.circuit ~use_macro:false ~name:"fetch_stub" () in
  let sim = Cyclesim.create circuit in
  let port n = Cyclesim.in_port sim n in
  let ui_in = port "ui_in"
  and uio_in = port "uio_in"
  and rst_n = port "rst_n" in
  let uo_out = Cyclesim.out_port sim "uo_out" in
  let set r v = r := Bits.of_int ~width:8 v in
  let cycle ?(log = false) mode v acc =
    set ui_in (mode lsl 6);
    set uio_in v;
    Cyclesim.cycle sim;
    if log then Bits.to_int !uo_out :: acc else acc
  in
  rst_n := Bits.gnd;
  for _ = 1 to 3 do
    ignore (cycle 1 0 [])
  done;
  rst_n := Bits.vdd;
  let write_word addr w =
    ignore (cycle 1 addr []);
    for b = 3 downto 0 do
      ignore (cycle 2 ((w lsr (8 * b)) land 0xFF) [])
    done;
    ignore (cycle 3 0 [])
  in
  write_word 1 0x80000005;
  write_word 5 0x80000001;
  let trace = ref [] in
  for _ = 1 to 16 do
    trace := cycle ~log:true 0 0 !trace
  done;
  print_endline (String.concat " " (List.map string_of_int (List.rev !trace)));
  [%expect {| 0 0 1 5 1 5 1 5 1 5 1 5 1 5 1 5 |}]
;;
