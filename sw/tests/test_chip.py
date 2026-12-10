"""P7a chip model core: pins, sync, merge, IRQ, control, EXEC, host edges."""
import pytest

from polyglot.chip import Chip
from polyglot.crc import CRC16_USB, INERT_CRC, Crc
from polyglot.engine import Engine, EngineConfig
from polyglot.isa import Cond, Instr, Op, SetDst, WaitSrc, encode

NS = pytest.mark.parametrize("n", [2, 3])


def I(opc, /, delay=0, side=0, **args):
    return encode(Instr(opc, delay=delay, side=side, args=args))


def set_(dst, imm, **kw):
    return I(Op.SET, dst=dst, imm=imm, **kw)


def jmp(cond, target, **kw):
    return I(Op.JMP, cond=cond, target=target, **kw)


def toggler(delay=3):
    """P(set_base): output, toggle forever."""
    return [set_(SetDst.PINDIRS, 1), set_(SetDst.PINS, 1, delay=delay),
            set_(SetDst.PINS, 0, delay=delay), jmp(Cond.ALWAYS, 1)]


def mk(n, progs, cfgs=None, **kw):
    cfgs = cfgs or [EngineConfig(set_base=e, set_count=1, div_int=1) for e in range(n)]
    return Chip(cfgs, progs, n_engines=n, **kw)


# -- construction / reset ---------------------------------------------------
@NS
def test_reset_snapshot_contract(n):
    c = Chip(n_engines=n)
    s = c.snapshot()
    assert set(s) == {"cycle", "flags", "wr_err", "host_ovf", "host_unf", "running",
                      "sync_ui", "sync_uio", "engines"}
    assert s["cycle"] == 0 and s["flags"] == 0 and s["running"] == 0
    assert not s["wr_err"] and s["host_ovf"] == (False,) * n and s["host_unf"] == (False,) * n
    assert len(s["engines"]) == n and s["sync_ui"] == (0, 0) and s["sync_uio"] == (0, 0)
    assert c.f_clk == 60_000_000
    assert c.step() == (0, 0, 0)
    assert c.snapshot()["cycle"] == 1


def test_n_engines_range():
    for bad in (0, 5):
        with pytest.raises(ValueError):
            Chip(n_engines=bad)
    assert Chip(n_engines=1).snapshot()["running"] == 0
    assert Chip(n_engines=4, f_clk=48_000_000).f_clk == 48_000_000


@NS
def test_engines_halted_until_run(n):
    c = mk(n, [toggler()] * n)
    for _ in range(20):
        assert c.step() == (0, 0, 0)
    assert all(e["pc"] == 0 for e in c.snapshot()["engines"])


# -- simultaneous start -----------------------------------------------------
@NS
def test_simultaneous_start_lockstep(n):
    cfgs = [EngineConfig(set_base=e, set_count=1, div_int=3) for e in range(n)]
    c = mk(n, [toggler()] * n, cfgs)
    c.step()
    c.ctrl(run=(1 << n) - 1)
    c.step()  # ctrl applies at the end of this clk; engines have not stepped yet
    assert c.snapshot()["running"] == (1 << n) - 1
    assert all(e["pc"] == 0 and e["acc"] == 0 for e in c.snapshot()["engines"])
    seen = set()
    for _ in range(80):
        _, uio, oe = c.step()
        bits = [(uio >> e) & 1 for e in range(n)]
        assert len(set(bits)) == 1  # all pins toggle on the same clk
        seen.add(bits[0])
        snaps = c.snapshot()["engines"]
        for k in ("pc", "acc", "delay_left", "pins_out"):
            vals = {s[k] >> (e if k == "pins_out" else 0) & (1 if k == "pins_out" else -1)
                    for e, s in enumerate(snaps)}
            assert len(vals) == 1, (k, snaps)
    assert seen == {0, 1}


@NS
def test_halt_and_restart_masks(n):
    c = mk(n, [toggler()] * n)
    c.ctrl(run=(1 << n) - 1)
    c.step()
    for _ in range(30):
        c.step()
    c.ctrl(halt=0b01)
    c.step()
    frozen = c.snapshot()["engines"][0]
    for _ in range(10):
        c.step()
    s = c.snapshot()["engines"]
    assert s[0] == frozen  # halted engine is frozen (divider included)
    now = c.snapshot()["engines"][1]
    c.step()
    assert c.snapshot()["engines"][1] != now  # the other engine keeps running
    assert c.snapshot()["running"] == (1 << n) - 1 & ~1
    c.push_tx(0, 0xAB)
    c.ctrl(restart=0b01)
    c.step()
    e0 = c.snapshot()["engines"][0]
    assert e0["pc"] == 0 and e0["tx_fifo"] == () and e0["delay_left"] == 0 and not e0["stalled"]
    c.ctrl(run=1, halt=1)  # halt wins over run in the same write
    c.step()
    assert c.snapshot()["running"] & 1 == 0


# -- IRQ ---------------------------------------------------------------------
@NS
def test_irq_handshake_between_engines(n):
    prod = [I(Op.SET, dst=SetDst.X, imm=0, delay=6), I(Op.IRQ, clr=0, wait=0, idx=1),
            jmp(Cond.ALWAYS, 2)]
    cons = [I(Op.WAIT, pol=1, src=WaitSrc.IRQ, idx=1, timeout_en=0, alt=0),
            set_(SetDst.PINDIRS, 1), set_(SetDst.PINS, 1), jmp(Cond.ALWAYS, 3)]
    c = mk(n, [prod, cons] + [[]] * (n - 2))
    c.ctrl(run=(1 << n) - 1)
    c.step()
    flag_seen = False
    out_at = None
    for t in range(60):
        _, uio, _ = c.step()
        f = c.snapshot()["flags"]
        flag_seen |= bool(f & 2)
        if uio & 2 and out_at is None:
            out_at = t
    assert flag_seen and out_at is not None
    assert c.snapshot()["flags"] & 2 == 0  # WAIT IRQ pol=1 cleared it


@NS
def test_irq_clear_wins_over_set(n):
    setter = [I(Op.IRQ, clr=0, wait=0, idx=3), jmp(Cond.ALWAYS, 0)]
    clearer = [I(Op.IRQ, clr=1, wait=0, idx=3), jmp(Cond.ALWAYS, 0)]
    c = mk(n, [setter, clearer] + [[]] * (n - 2))
    c.ctrl(run=3)
    for _ in range(10):
        c.step()
        assert c.snapshot()["flags"] == 0


@NS
def test_irq_out_pin(n):
    prog = [I(Op.IRQ, clr=0, wait=0, idx=4), jmp(Cond.ALWAYS, 1)]
    c = mk(n, [prog] + [[]] * (n - 1))
    c.irq_out_mask = 0x10
    c.ctrl(run=1)
    c.step()
    uo = 0
    for _ in range(4):
        uo, _, _ = c.step()
    assert uo & 0x40 and c.snapshot()["flags"] == 0x10
    c.irq_out_mask = 0x20
    assert c.step()[0] & 0x40 == 0
    c.irq_out_mask = 0
    assert c.irq_out == 0


# -- pins --------------------------------------------------------------------
def test_pin_map_outputs_and_reads():
    # engine 0 drives P13..P15 (uo_out[3..5]) and P0 (uio_out[0]); P8-12 output ignored
    prog = [set_(SetDst.PINDIRS, 0xFFFF), set_(SetDst.PINS, 0xFFFF), jmp(Cond.ALWAYS, 2)]
    c = Chip([EngineConfig(set_base=0, set_count=16)], [prog], n_engines=1)
    c.ctrl(run=1)
    for _ in range(6):
        uo, uio, oe = c.step()
    assert uo == 0b00111000 and uio == 0xFF and oe == 0xFF  # no MISO, no IRQ, uo[0..2]=0


@NS
def test_host_pins_not_routed_and_miso_zero(n):
    c = mk(n, [[]] * n)
    uo, _, _ = c.step(ui_in=0xE0)  # SCK, CS_n, MOSI set
    assert uo & 0x80 == 0


def test_p13_read_returns_driven_value():
    # JMP PIN on P13: output P13 (in_base 13 region) read back as its driven value
    prog = [set_(SetDst.PINDIRS, 1), set_(SetDst.PINS, 1), jmp(Cond.PIN, 4),
            set_(SetDst.PINS, 0), set_(SetDst.X, 7), jmp(Cond.ALWAYS, 5)]
    cfg = EngineConfig(set_base=13, set_count=1, jmp_pin=13)
    c = Chip([cfg], [prog], n_engines=1)
    c.ctrl(run=1)
    for _ in range(12):
        c.step()
    assert c.snapshot()["engines"][0]["x"] == 7  # saw its own driven 1


@NS
def test_oe_priority_lowest_engine_wins(n):
    p0 = [set_(SetDst.PINDIRS, 1), set_(SetDst.PINS, 0, delay=7), set_(SetDst.PINDIRS, 0),
          jmp(Cond.ALWAYS, 3)]
    p1 = [set_(SetDst.PINDIRS, 1), set_(SetDst.PINS, 1), jmp(Cond.ALWAYS, 2)]
    cfgs = [EngineConfig(set_base=0, set_count=1) for _ in range(n)]
    c = mk(n, [p0, p1] + [[]] * (n - 2), cfgs)
    c.ctrl(run=3)
    c.step()
    hist = []
    for _ in range(14):
        _, uio, oe = c.step()
        hist.append((uio & 1, oe & 1))
    assert (0, 1) in hist and (1, 1) in hist  # e0 wins, then e1 once e0 releases OE
    assert hist.index((1, 1)) > hist.index((0, 1))
    assert all(h != (0, 0) for h in hist[3:])


def test_sync_latency_is_two_cycles():
    prog = [set_(SetDst.PINDIRS, 1),
            I(Op.WAIT, pol=1, src=WaitSrc.PIN, idx=0, timeout_en=0, alt=0),
            set_(SetDst.PINS, 1), jmp(Cond.ALWAYS, 3)]
    cfg = EngineConfig(set_base=0, set_count=1, in_base=8)  # P8 = ui_in[0]
    c = Chip([cfg], [prog], n_engines=1)
    c.ctrl(run=1)
    c.step()
    for _ in range(4):
        c.step()
    k = c.snapshot()["cycle"]  # input first presented in step number k
    first = None
    for t in range(8):
        _, uio, _ = c.step(ui_in=1)
        if t == 0:
            assert c.snapshot()["sync_ui"] == (1, 0)
        if t == 1:
            assert c.snapshot()["sync_ui"] == (1, 1)
        if uio & 1 and first is None:
            first = t
    # WAIT sees the pin 2 steps later (t=2), the following SET runs at t=3
    assert first == 3
    assert k == c.snapshot()["cycle"] - 8


def test_uio_input_synced():
    c = Chip(n_engines=2)
    c.step(uio_in=0x5A)
    assert c.snapshot()["sync_uio"] == (0x5A, 0)
    c.step(uio_in=0)
    assert c.snapshot()["sync_uio"] == (0, 0x5A)


# -- EXEC --------------------------------------------------------------------
@NS
def test_exec_jmp_on_halted_engine(n):
    c = mk(n, [[set_(SetDst.X, 1), set_(SetDst.X, 2), set_(SetDst.X, 3)]] + [[]] * (n - 1))
    c.exec(0, jmp(Cond.ALWAYS, 2))
    assert c.snapshot()["engines"][0]["pc"] == 0
    c.step()
    assert c.snapshot()["engines"][0]["pc"] == 2
    assert c.snapshot()["running"] == 0
    c.step()
    assert c.snapshot()["engines"][0]["pc"] == 2  # executed once, nothing more


@NS
def test_exec_non_jump_keeps_pc_and_running_engine(n):
    loop = [jmp(Cond.ALWAYS, 0)]
    c = mk(n, [loop] + [[]] * (n - 1))
    c.ctrl(run=1)
    c.step()
    c.exec(0, set_(SetDst.Y, 9))
    c.step()
    s = c.snapshot()["engines"][0]
    assert s["y"] == 9 and s["pc"] == 0
    c.exec(0, jmp(Cond.ALWAYS, 5))
    c.step()
    assert c.snapshot()["engines"][0]["pc"] == 5


def test_exec_stalls_and_retries():
    c = mk(2, [[], []])
    c.exec(0, I(Op.WAIT, pol=1, src=WaitSrc.IRQ, idx=2, timeout_en=0, alt=0))
    for _ in range(5):
        c.step()
    s = c.snapshot()["engines"][0]
    assert s["stalled"] and s["exec_valid"] == 1
    c.irq_flags = 0x04
    c.step()
    s = c.snapshot()["engines"][0]
    assert not s["stalled"] and s["exec_valid"] == 0 and s["pc"] == 0
    assert c.snapshot()["flags"] == 0  # WAIT IRQ pol=1 cleared it


def test_second_exec_while_pending_is_ignored_with_wr_err():
    c = mk(2, [[], []])
    c.exec(0, I(Op.WAIT, pol=1, src=WaitSrc.IRQ, idx=2, timeout_en=0, alt=0))
    c.exec(0, set_(SetDst.X, 5))
    assert c.snapshot()["wr_err"]
    for _ in range(3):
        c.step()
    assert c.snapshot()["engines"][0]["x"] == 0


# -- step mode ---------------------------------------------------------------
@NS
def test_step_mode_runs_exactly_one_tick(n):
    prog = [set_(SetDst.X, 1), set_(SetDst.X, 2), set_(SetDst.X, 3)]
    cfgs = [EngineConfig(div_int=5, set_base=e, set_count=1) for e in range(n)]
    c = mk(n, [prog] + [[]] * (n - 1), cfgs)
    c.ctrl(step=1)
    c.step()  # applied at end of this clk
    assert c.snapshot()["engines"][0]["pc"] == 0
    c.step()  # one tick regardless of divider
    assert c.snapshot()["engines"][0]["pc"] == 1 and c.snapshot()["engines"][0]["x"] == 1
    for _ in range(10):
        c.step()
    assert c.snapshot()["engines"][0]["pc"] == 1
    c.ctrl(step=1)
    c.step()
    c.step()
    assert c.snapshot()["engines"][0]["x"] == 2
    assert c.snapshot()["engines"][1]["pc"] == 0  # mask: only engine 0


def test_step_mask_ignored_for_running_engine():
    c = mk(2, [[jmp(Cond.ALWAYS, 0)], []])
    c.ctrl(run=1)
    c.step()
    c.ctrl(step=1)
    c.step()
    assert c.snapshot()["running"] == 1


# -- host edge cases ---------------------------------------------------------
@NS
def test_imem_write_while_running_ignored_sets_wr_err(n):
    c = mk(n, [[jmp(Cond.ALWAYS, 0)]] + [[]] * (n - 1))
    c.write_imem(0, 3, 0x1234)
    assert c.engines[0].imem[3] == 0x1234 and not c.snapshot()["wr_err"]
    c.ctrl(run=1)
    c.step()
    c.step()
    c.write_imem(0, 3, 0x9999)
    assert c.engines[0].imem[3] == 0x1234
    assert c.snapshot()["wr_err"]
    c.ctrl(halt=1)
    c.step()
    c.write_imem(0, 3, 0x9999)
    assert c.engines[0].imem[3] == 0x9999
    assert c.snapshot()["wr_err"]  # sticky


@pytest.mark.parametrize("depth", [2, 4])
@NS
def test_tx_fifo_full_sets_host_ovf(n, depth):
    cfgs = [EngineConfig(fifo_depth=depth) for _ in range(n)]
    c = mk(n, [[]] * n, cfgs)
    for w in range(depth):
        c.push_tx(1, 100 + w)
    assert not c.snapshot()["host_ovf"][1]
    c.push_tx(1, 999)
    s = c.snapshot()
    assert s["host_ovf"][1] and not s["host_ovf"][0]
    assert s["engines"][1]["tx_fifo"] == tuple(100 + w for w in range(depth))


@NS
def test_rx_pop_empty_returns_zero_sets_host_unf(n):
    c = mk(n, [[]] * n)
    assert c.pop_rx(0) == 0
    assert c.snapshot()["host_unf"][0] and not c.snapshot()["host_unf"][1]
    c.engines[1].rx_fifo.extend([7, 8])
    assert c.pop_rx(1) == 7 and c.pop_rx(1) == 8 and not c.snapshot()["host_unf"][1]
    assert c.pop_rx(1) == 0 and c.snapshot()["host_unf"][1]


def test_pushed_word_reaches_engine_through_pull():
    prog = [I(Op.PUSHPULL, dir=1, if_fullempty=0, block=1), I(Op.OUT, dst=1, count=0),
            jmp(Cond.ALWAYS, 2)]
    c = mk(2, [prog, []])
    c.push_tx(0, 0xCAFE)
    c.ctrl(run=1)
    for _ in range(6):
        c.step()
    assert c.snapshot()["engines"][0]["x"] == 0xCAFE


# -- CRC_OK with inert banks -------------------------------------------------
def test_inert_bank_crc_ok_false():
    assert not Crc(INERT_CRC).ok()
    assert Crc(CRC16_USB).ok() is False  # init != residue
    # raw == residue but poly == 0: still false
    assert not Crc(INERT_CRC).ok() and Crc(INERT_CRC).raw == INERT_CRC.residue


@NS
def test_crc_ok_cond_false_with_inert_banks(n):
    prog = [jmp(Cond.CRC_OK, 3), set_(SetDst.X, 1), jmp(Cond.ALWAYS, 4),
            set_(SetDst.X, 2), jmp(Cond.ALWAYS, 4)]
    c = mk(n, [prog] + [[]] * (n - 1))
    c.ctrl(run=1)
    for _ in range(8):
        c.step()
    assert c.snapshot()["engines"][0]["x"] == 1  # not taken
    e = Engine(EngineConfig(), [jmp(Cond.NOT_CRC_OK, 3), set_(SetDst.X, 1), 0,
                                set_(SetDst.X, 2)])
    for _ in range(3):
        e.step(0, 0)
    assert e.x == 2
