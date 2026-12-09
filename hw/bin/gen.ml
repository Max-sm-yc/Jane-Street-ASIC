(* Writes the Verilog of the polyglot_core (SRAM macro variant) to stdout. *)
open Hardcaml

let () =
  let circuit = Fetch_stub.circuit ~use_macro:true ~name:"polyglot_core" () in
  Rtl.print Verilog circuit
;;
