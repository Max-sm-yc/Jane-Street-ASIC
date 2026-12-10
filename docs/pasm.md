# pasm: the Polyglot assembler

`pasm` assembles PIO-style source into ISA v1.1 words (`docs/isa.md` is the binding spec; every word is built by `polyglot.isa.encode`, so the assembler can never disagree with the golden model). Code lives in `sw/polyglot/asm/`.

```
python -m polyglot.asm prog.pasm -o prog.json      # assemble (JSON: words, config, labels, origin)
python -m polyglot.asm --disasm prog.json          # disassemble to stdout
python -m polyglot.asm prog.pasm -D PIN=13 -o p.json   # -D overrides .define PIN
```

```python
from polyglot.asm import assemble, disassemble, AsmError
prog = assemble(src, origin=0, defines={"PIN": 13})   # Program(words, config, labels, source_map, origin)
chip = Chip([prog.config], [prog.words])
text = disassemble(prog.words, labels=prog.labels)   # re-assembles to the identical words
```

Errors are `AsmError(msg, line, col)`; the CLI prints `file: line N, col M: message` plus the source line. Every error carries a line number. Errors inside a macro expansion report the invocation line.

## Lexical rules

- Comments: `;` or `//` to end of line.
- Labels: `name:` (own line or before an instruction). Forward references are fine. Names are case-sensitive; mnemonics and keywords are not.
- Numbers: `42`, `0x2A`, `0b101010`. Expressions: `+ - * / << >> & | ^ ~ ( )` with C precedence (`/` is integer division). Operands may use numbers, labels and `.define` names.
- Suffixes, after the operands, in this order: `side N` then `[delay]` (delay 0-31 extra ticks).

```
    jmp x-- loop side 1 [3]
```

## Directives

| Directive | Meaning |
|---|---|
| `.define NAME expr` | Constant. A value passed through `assemble(defines=...)` or `-D` overrides the `.define` default. |
| `.macro name a, b` ... `.endm` | Macro. `\a` is replaced by the call argument; `\@` by a number unique to each expansion (`\@loop:` is a local label). Macros may call macros (no recursion). Invoke with `name arg1, arg2`; a label may precede the call. |
| `.side_set n` | Side-set width, 0-4 bits (sets `side_count`). Without it, `side` is an error (except `side 0`). **`opt` is not supported**: ISA v1.1 has no side-set enable bit, so every instruction drives side; an omitted `side` is 0. |
| `.origin n` | Load address of the first word. Must precede the first instruction. `assemble(origin=)` is the default. Labels are absolute addresses. |
| `.word expr` | One raw 32-bit word. |
| `.config { key=value ... }` | Engine configuration (may span lines). See below. |
| `.wrap_target`, `.wrap` | ISA v1.2 hardware wrap. `.wrap_target` marks the next instruction as `wrap_bottom`, `.wrap` marks the previous instruction as `wrap_top`; both set `wrap_en` in `Program.config`. Each at most once. Missing `.wrap_target` = origin, missing `.wrap` = last instruction. After the `.wrap` instruction completes (no taken jump or other pc write) the pc goes to `wrap_bottom` at zero cost. |

## `.config`

Keys are the `EngineConfig` field names: `div_int div_frac side_count in_base out_base out_count set_base set_count side_base jmp_pin autopush autopull push_thresh pull_thresh in_shift_right out_shift_right resync fifo_depth`. Booleans accept `true/false/yes/no/on/off/0/1`. Conveniences:

- `div=<float>`: clks per tick, stored as 16.8 fixed point (16-bit integer part, 8-bit fraction), rounded: `div=520.83` gives `div_int=520 div_frac=212`. The period is `div_int*256 + div_frac`. A `div` below 1.0 is an error (the divider cannot tick faster than every clk).
- `baud=<int>` with `fclk=<int>` (default 60 000 000) and `ticks_per_bit=<int>` (default 1): `div = fclk / (baud * ticks_per_bit)`, computed in exact integer arithmetic and rounded half up. `baud=115200 fclk=60000000` gives 520 + 213/256; `baud=1000000 ticks_per_bit=2` gives 30. `div` and `baud` are mutually exclusive, and `ticks_per_bit` needs `baud`.
- `crc_a=NAME`, `crc_b=NAME`: a preset from `polyglot.crc` (`CRC5_USB CRC16_USB CRC32_ETH CRC15_CAN CRC8_MAXIM INERT_CRC`).
- Initial coder state: `coder_tx.enc=NRZI`, `coder_tx.stuff_len=6`, `coder_rx.diff=1` (fields `stuff_len enc manch_inv diff invert idle`; `enc` is `NRZ`, `NRZI` or `MANCH`).

An unknown key is an error that lists the valid keys. A key may be set once.

## Instructions

Mnemonics and operand keywords are the lowercase names of the enums in `polyglot.isa`; a new enum value is accepted automatically. `x`/`y` are the scratch registers.

| Mnemonic | Syntax | Example |
|---|---|---|
| `jmp` | `jmp [cond] target` | `jmp x-- loop` |
| `wait` | `wait pol src idx [timeout alt]` | `wait 1 pin 3 timeout fail` |
| `in` | `in src, count` | `in pins, 8` |
| `out` | `out dst, count` | `out line, 1` |
| `push` | `push [iffull] [block\|noblock]` | `push iffull noblock` |
| `pull` | `pull [ifempty] [block\|noblock]` | `pull block` |
| `mov` | `mov dst, [~\|!\|::]src` | `mov x, ::osr` |
| `nop` | `nop` (pseudo-op for `mov y, y`) | `nop [7]` |
| `irq` | `irq [set\|clear\|wait] idx` | `irq wait 2` |
| `set` | `set dst, imm16` | `set pindirs, 1` |
| `setr` | `setr reg, imm16` | `setr tmr, 50000` |
| `cfg` | `cfg sel, imm` or `cfg sel field=value ...` | `cfg coder_tx mode=nrzi stuff=6 en` |
| `crc` | `crc op` | `crc emit` |
| `jtab` | `jtab base, lo, width` | `jtab table, 0, 3` |
| `add sub and or xor` | `op x\|y, imm16` or `op x, y` / `op y, x` | `add x, 1`, `xor y, x` |

Operand keywords:

- **jmp cond** (`Cond`; omitted means `always`). Spellings: `always`, `!x` (`not_x`), `x--` (`x_dec`), `!y`, `y--`, `x!=y` (`x_ne_y`), `pin`, `!pin`, `osre`, `isrf`, `match`, `!match`, `crc_ok`, `!crc_ok`, `rx_both_low`, `stuff_err`, `tmr_z`, `irq_set`, `ltx_empty`, `lrx_avail`, `!ltx_empty`. `x--` and `y--` decrement whether or not the jump is taken.
- **wait**: `pol` is 0 or 1. `pin`/`gpio` `idx` is 0-15 (16 pins; 16-31 would silently alias 0-15 so they are rejected); `irq` `idx` is 0-7. `src`: `pin`, `gpio`, `irq`, `edge`. For `edge`, `idx` is `any`, `rising` or `falling` (or 0-2). With `timeout alt` the wait branches to `alt` when `tmr` reaches 0 (load it with `setr tmr, n`).
- **in src**: `pins x y null isr osr line crc`. **out dst**: `pins x y null pindirs pc isr line`. Count is 1-32.
- **mov dst/src**: `pins x y null isr osr pindirs pc`. `~` or `!` inverts, `::` bit-reverses.
- **set dst**: `pins pindirs x y`. **setr reg**: `tmr matchv matchm div` (16 bits each; `setr div` writes the integer part).
- **crc op**: `reset enable disable emit`.
- **cfg sel**: `coder_tx coder_rx crc_ctl resync div_frac line_force`. Named fields (1-bit fields are bare flags): `coder_tx`/`coder_rx`: `mode` (`nrz nrzi manchester manchester_inv`, short `manch manch_inv`), `invert`, `idle`, `stuff` (alias `stuff_len`), `diff`, `en` (alias `line_en`); `crc_ctl`: `bank` (`a`, `b`, 0, 1); `resync`: `max_corr`, `hard_sync_on_first_edge`; `div_frac`: `frac`; `line_force`: `en p n release_oe`. Reserved encodings are errors.
- **jtab**: width is 1-8, and `lo + width` must be at most 32 (isa.md reads bits past ISR[31] as 0, which is almost never intended, so the assembler rejects it).

## What each op does

One line each; the binding text is in [isa.md](isa.md).

- `jmp`: if `cond` holds, `pc = target`; `x--`/`y--` test then decrement either way ([JMP](isa.md#jmp)).
- `wait`: stall until the source equals `pol`; with `timeout alt`, branch to `alt` once `tmr` is 0 and the condition is still false ([WAIT](isa.md#wait)).
- `in` / `out`: shift `count` bits between ISR/OSR and the source/destination; `line` is the line-coder port ([IN / OUT](isa.md#in--out)).
- `push` / `pull`: move ISR to the RX FIFO / the TX FIFO to OSR. `iffull` / `ifempty` make it a no-op below `push_thresh` / `pull_thresh`; `noblock` never stalls (pull on empty copies X into OSR) ([PUSHPULL](isa.md#pushpull)).
- `mov`: `dst = op(src)`, with `~` invert or `::` bit-reverse ([MOV](isa.md#mov)).
- `irq`: set, clear, or set-and-wait on shared flag `idx` 0-7 ([IRQ](isa.md#irq)).
- `set` / `setr`: load a 16-bit immediate into pins/pindirs/x/y, or into `tmr`/`matchv`/`matchm`/`div` ([SET / SETR](isa.md#set--setr)).
- `cfg`: runtime mode switch for the coders, CRC bank, resync, divider fraction and line force ([CFG](isa.md#cfg)).
- `crc`: reset, enable, disable or emit the active CRC bank ([CRC](isa.md#crc)).
- `jtab`: `pc = base + ISR[lo+width-1:lo]`, a table dispatch on a received symbol ([JTAB](isa.md#jtab)).
- `add sub and or xor`: `dst = dst OP (imm or the other register)`, 32-bit ([ALU](isa.md#add--sub--and--or--xor)).

## Examples, one per op

```
.side_set 1
.define N 8
start:
    jmp !x start                 ; JMP, conditional (always if no cond)
    wait 1 edge rising timeout start   ; WAIT
    in pins, 8                   ; IN
    out pins, 1 side 1 [3]       ; OUT with side-set and delay
    push iffull noblock          ; PUSH
    pull block                   ; PULL
    mov x, ~y                    ; MOV (invert)
    nop                          ; pseudo: mov y, y
    irq set 0                    ; IRQ (also: clear, wait)
    set x, N-1                   ; SET
    setr tmr, 1000               ; SETR
    cfg crc_ctl bank=b           ; CFG (named fields)
    crc reset                    ; CRC
    jtab start, 0, 3             ; JTAB: pc = start + ISR[2:0]
    add x, 1                     ; ADD (sub, and, or, xor the same)
    xor y, x
```

## Rejected syntax

| You write | Result |
|---|---|
| `.wrap_target`, `.wrap` given twice, `.wrap` before any instruction, or no instruction in the wrapped range | Error. |
| `.side_set n opt` | Error: ISA v1.1 has no side-set enable bit. |
| `wait 1 pin 16` | Error: pin index is 0-15 (16 pins). |
| `jtab base, 30, 3` | Error: `lo + width` exceeds 32. |
| `div=0.5`, or a `baud` that makes div below 1.0 | Error: the divider cannot tick faster than every clk. |
| `side N` without `.side_set` (N non-zero), or N too wide | Error. |
| `[delay]` before `side`, delay above 31 | Error. |
| `in x, 0` (count 0), count above 32 | Error: write 32 for a full word. |
| `add x, x` | Error: the register operand must be the other register. |
| `pull iffull` or `push ifempty` | Error: use `ifempty` for pull, `iffull` for push. |
| Reserved encodings (`cfg` bad bits, `irq` clr+wait, cond > 20, ...) | Error from `isa.encode`. |
| A macro named like a mnemonic or directive | Error. |
| `loop set x, 1` (label without `:`) | Error: unknown mnemonic, with a hint. |
| `jmp xx target` where `xx` is not a condition | Error: unknown condition, with the valid list. |
| Fractional numbers outside `div=` | Error. |

## Disassembler

`disassemble(words, labels=None)` prints one instruction per line, emits `.side_set n` if any side value is non-zero, and names jump targets (`labels` if given, else `L<addr>`). A word with no canonical spelling (reserved encoding, non-zero unused bits, WAIT `alt` without a timeout, WAIT pin index above 15, a JTAB window past bit 31, ALU `imm` with `use_reg`) is printed as `.word 0x...`, so the output always re-assembles to the identical words.

## UART example, annotated

`sw/firmware/uart_tx.pasm`: an 8N1 transmitter, 1 Mbaud at 60 MHz, pin P14 (`uo_out[4]`). `sw/tests/test_asm_roundtrip.py` assembles it for two engines (P14 and P13 via `defines={"PIN": 13}`), runs it on `Chip`, and decodes the pins.

```
.define PIN 14                  ; default pin; assemble(defines=...) / -D PIN=13 overrides
.config {
    out_base=PIN out_count=1    ; OUT PINS drives 1 pin at PIN
    set_base=PIN set_count=1    ; SET PINS/PINDIRS act on the same pin
    baud=1000000 fclk=60000000 ticks_per_bit=2   ; div = 60e6/(1e6*2) = 30 clks per tick
}
    set pins, 1                 ; idle level first, so enabling the driver cannot glitch low
    set pindirs, 1              ; enable the output driver
next:
    set x, 7                    ; 8 data bits (jmp x-- loops while x != 0, then falls through)
    pull block                  ; stall until the host pushes a byte; OSR shifts right, LSB first
    set pins, 0 [1]             ; start bit: 1 tick + 1 delay tick = 2 ticks = 1 bit
bit:
    out pins, 1                 ; next data bit onto the pin (tick 1 of the bit)
    jmp x-- bit                 ; tick 2 of the bit; loops 8 times
    set pins, 1 [1]             ; stop bit, 2 ticks
    jmp next                    ; ready for the next byte (line stays high while waiting)
```

