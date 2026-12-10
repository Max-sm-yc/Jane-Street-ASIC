// Persistent Verilator process for the lockstep harness (test/lockstep/harness.py). One command per line on
// stdin; replies (JSON dump lines only) on stdout, flushed per command. Nothing else may print to stdout.
//
//   R [seed]        reset: rst_n low for 4 clks, then released; returns with clear==0 (the next clk is
//                   model cycle 0). Pins and one-shots are cleared. With a seed, first does Z <seed>.
//   Z <seed>        re-randomize ALL state (every flop and SRAM word) from <seed>: a fresh model instance
//                   built with that random-reset seed, so the same seed always gives the same state.
//   P <ui> <uio>    set the input pins (held until changed)
//   X <run> <halt> <step> <restart>   host ctrl masks, one-shot: applied on the next clk only
//   C <eng> <addr> <word>             engine config register write, one-shot: next clk only
//   S <n>           step n clks (one-shots apply to the first); with M 1 a dump line follows every clk
//   M <0|1>         dump after every clk of S
//   D               dump the debug bundle as one JSON line
//   W <eng> <addr> <word>   back-door IMEM write (zero time, sim RAM model)
//   Q               quit
// argv[1] = seed for the random initial value of every flop and memory word (x-initial unique).
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>

#include "Vpolyglot_dbg.h"
#include "Vpolyglot_dbg___024root.h"
#include "verilated.h"

static Vpolyglot_dbg* top;
static VerilatedContext* ctx;
static bool dump_each = false;

// (Re)build the model with every flop and memory word randomized from `seed` (x-initial unique).
static void rebuild(unsigned seed) {
  if (top) {
    top->final();
    delete top;
    delete ctx;
  }
  ctx = new VerilatedContext;
  ctx->randReset(2);
  ctx->randSeed((int)seed);
  top = new Vpolyglot_dbg{ctx};
  top->rst_n = 0;
  top->ui_in = top->uio_in = 0;
  top->dbg_run = top->dbg_halt = top->dbg_step = top->dbg_restart = 0;
  top->dbg_cfg_we = 0;
  top->clk = 0;
  top->eval();
}

static void clk_once() {
  top->clk = 0;
  top->eval();
  top->clk = 1;
  top->eval();
  top->clk = 0;
  top->eval();
}

static void clear_oneshots() {
  top->dbg_run = top->dbg_halt = top->dbg_step = top->dbg_restart = 0;
  top->dbg_cfg_we = 0;
}

static void dump() {
  printf("{");
  const char* sep = "";
#define DBG_KEY(name, width)                                              \
  printf("%s\"%s\":%llu", sep, #name, (unsigned long long)top->name);     \
  sep = ",";
#define DBG_IMEM(e, mem)
#include "dbg_map.h"
#undef DBG_KEY
#undef DBG_IMEM
  printf("}\n");
  fflush(stdout);
}

static bool imem_write(int eng, unsigned addr, uint32_t word) {
  auto* rootp = top->rootp;
  addr &= 255;
  switch (eng) {
#define DBG_KEY(name, width)
#define DBG_IMEM(e, mem) \
  case e:                \
    mem[addr] = word;    \
    return true;
#include "dbg_map.h"
#undef DBG_KEY
#undef DBG_IMEM
    default:
      return false;
  }
}

int main(int argc, char** argv) {
  unsigned seed = argc > 1 ? (unsigned)strtoul(argv[1], nullptr, 0) : 1;
  rebuild(seed);

  char line[256];
  while (fgets(line, sizeof line, stdin)) {
    char cmd = line[0];
    unsigned long long a = 0, b = 0, c = 0, d = 0;
    if (cmd == 'Q') break;
    if (cmd == 'Z') {
      sscanf(line + 1, "%llu", &a);
      rebuild((unsigned)a);
    } else if (cmd == 'R') {
      if (sscanf(line + 1, "%llu", &a) == 1) rebuild((unsigned)a);
      clear_oneshots();
      top->ui_in = top->uio_in = 0;
      top->rst_n = 0;
      for (int i = 0; i < 4; i++) clk_once();
      top->rst_n = 1;
      for (int i = 0; i < 16 && top->clear_o; i++) clk_once();
      if (top->clear_o) fprintf(stderr, "vproc: clear stuck after reset release\n");
    } else if (cmd == 'P') {
      sscanf(line + 1, "%llu %llu", &a, &b);
      top->ui_in = (uint8_t)a;
      top->uio_in = (uint8_t)b;
    } else if (cmd == 'X') {
      sscanf(line + 1, "%llu %llu %llu %llu", &a, &b, &c, &d);
      top->dbg_run = a & 3, top->dbg_halt = b & 3, top->dbg_step = c & 3, top->dbg_restart = d & 3;
    } else if (cmd == 'C') {
      sscanf(line + 1, "%llu %llu %llu", &a, &b, &c);
      top->dbg_cfg_we = 1, top->dbg_cfg_eng = a & 3, top->dbg_cfg_addr = b & 255;
      top->dbg_cfg_wdata = (uint32_t)c;
    } else if (cmd == 'S') {
      sscanf(line + 1, "%llu", &a);
      for (unsigned long long i = 0; i < a; i++) {
        clk_once();
        clear_oneshots();
        if (dump_each) dump();
      }
    } else if (cmd == 'M') {
      sscanf(line + 1, "%llu", &a);
      dump_each = a != 0;
    } else if (cmd == 'D') {
      dump();
    } else if (cmd == 'W') {
      sscanf(line + 1, "%llu %llu %llu", &a, &b, &c);
      if (!imem_write((int)a, (unsigned)b, (uint32_t)c)) fprintf(stderr, "vproc: bad engine %llu\n", a);
    } else if (cmd != '\n') {
      fprintf(stderr, "vproc: unknown command: %s", line);
    }
  }
  top->final();
  delete top;
  delete ctx;
  return 0;
}
