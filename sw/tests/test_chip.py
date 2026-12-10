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
                      "sync_ui", "sync_uio", "engines",
                      "slot", "rings", "rx_dest", "slot_prio", "dmem_rd_pend",
                      "dmem_wr", "hostq", "hostq_ovf", "dmem_hash", "host_rdata",
                      "host_rvalid", "host_rq", "host_rd_pend",
                          "host_rq_ok", "irq_out_mask", "spi"}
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
    c.step()  # queued op applied at the end of this clk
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
    c.step()
    s = c.snapshot()["engines"][0]
    assert s["y"] == 9 and s["pc"] == 0
    c.exec(0, jmp(Cond.ALWAYS, 5))
    c.step()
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
    c.step()
    c.exec(0, set_(SetDst.X, 5))
    c.step()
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
    assert c.engines[0].imem[3] == 0  # queued until the end of the clk
    c.step()
    assert c.engines[0].imem[3] == 0x1234 and not c.snapshot()["wr_err"]
    c.ctrl(run=1)
    c.step()
    c.step()
    c.write_imem(0, 3, 0x9999)
    c.step()
    assert c.engines[0].imem[3] == 0x1234
    assert c.snapshot()["wr_err"]
    c.ctrl(halt=1)
    c.step()
    c.write_imem(0, 3, 0x9999)
    c.step()
    assert c.engines[0].imem[3] == 0x9999
    assert c.snapshot()["wr_err"]  # sticky


@pytest.mark.parametrize("depth", [2, 4])
@NS
def test_tx_fifo_full_sets_host_ovf(n, depth):
    cfgs = [EngineConfig(fifo_depth=depth) for _ in range(n)]
    c = mk(n, [[]] * n, cfgs)
    for w in range(depth):
        c.push_tx(1, 100 + w)
    c.step()
    assert not c.snapshot()["host_ovf"][1]
    c.push_tx(1, 999)
    c.step()
    s = c.snapshot()
    assert s["host_ovf"][1] and not s["host_ovf"][0]
    assert s["engines"][1]["tx_fifo"] == tuple(100 + w for w in range(depth))


@NS
def test_rx_pop_empty_sets_host_unf_and_no_result(n):
    c = mk(n, [[]] * n)
    c.pop_rx(0)
    c.step()
    assert c.snapshot()["host_unf"][0] and not c.snapshot()["host_unf"][1]
    assert c.host_read_result() is None
    c.engines[1].rx_fifo.extend([7, 8])
    c.pop_rx(1)
    c.pop_rx(1)
    assert c.engines[1].rx_fifo  # not popped until the end of the clk
    c.step()
    assert not c.engines[1].rx_fifo and not c.snapshot()["host_unf"][1]
    s = c.snapshot()
    assert s["host_rq"] == (7, 8) and s["host_rdata"] == 7 and s["host_rvalid"]
    assert (c.host_read_result(), c.host_read_result(), c.host_read_result()) == (7, 8, None)
    assert not c.snapshot()["host_rvalid"]
    c.pop_rx(1)
    c.step()
    assert c.snapshot()["host_unf"][1]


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


# -- host-op timing (fix round 1) ---------------------------------------------
def test_ctrl_calls_or_together():
    c = mk(3, [[], [], []])
    c.ctrl(run=1)
    c.ctrl(run=4)
    c.step()
    assert c.snapshot()["running"] == 0b101


@NS
def test_exec_and_ctrl_take_effect_on_same_next_clk(n):
    # e0 halted + EXEC; e1 halted + run: both act in the same clk (k+1)
    p1 = [set_(SetDst.X, 4), jmp(Cond.ALWAYS, 1)]
    c = mk(n, [[], p1] + [[]] * (n - 2))
    c.exec(0, set_(SetDst.X, 9))
    c.ctrl(run=2)
    c.step()
    s = c.snapshot()["engines"]
    assert s[0]["x"] == 0 and s[1]["x"] == 0 and s[1]["pc"] == 0
    c.step()
    s = c.snapshot()["engines"]
    assert s[0]["x"] == 9 and s[1]["x"] == 4


def test_host_op_order_imem_fifo_exec_ctrl():
    c = mk(2, [[jmp(Cond.ALWAYS, 0)], []])
    # write_imem applies before ctrl: accepted while still halted
    c.write_imem(0, 5, 0x77)
    c.ctrl(run=1)
    c.step()
    assert c.engines[0].imem[5] == 0x77 and not c.snapshot()["wr_err"]
    # halt applies after write_imem: the write sees a running engine, ignored
    c.write_imem(0, 5, 0x88)
    c.ctrl(halt=1)
    c.step()
    assert c.engines[0].imem[5] == 0x77 and c.snapshot()["wr_err"]
    # push applies before restart, restart clears it
    c.push_tx(0, 1)
    c.ctrl(restart=1)
    c.step()
    assert c.snapshot()["engines"][0]["tx_fifo"] == ()
    # exec applies before ctrl restart: restart drops the pending EXEC
    c.exec(0, set_(SetDst.X, 3))
    c.ctrl(restart=1)
    c.step()
    assert c.snapshot()["engines"][0]["exec_valid"] == 0


def test_snapshot_has_step_pend_and_inj_started():
    c = mk(2, [[], []])
    c.ctrl(step=1)
    c.step()
    e = c.snapshot()["engines"][0]
    assert e["step_pend"] == 1 and e["inj_started"] == 0
    c.step()
    assert c.snapshot()["engines"][0]["step_pend"] == 0
    c.exec(1, I(Op.WAIT, pol=1, src=WaitSrc.IRQ, idx=2, timeout_en=0, alt=0))
    c.step()
    c.step()
    e = c.snapshot()["engines"][1]
    assert e["inj_started"] == 1 and e["exec_valid"] == 1


@NS
def test_restart_realigns_divider_phase(n):
    cfgs = [EngineConfig(set_base=e, set_count=1, div_int=3) for e in range(n)]
    c = mk(n, [toggler()] * n, cfgs)
    c.ctrl(run=1)
    c.step()
    for _ in range(4):
        c.step()
    c.ctrl(run=2)  # engine 1 starts later: different divider phase
    c.step()
    for _ in range(4):
        c.step()
    c.ctrl(halt=3)
    c.step()
    s = c.snapshot()["engines"]
    assert s[0]["acc"] != s[1]["acc"]
    c.ctrl(restart=3)
    c.step()
    assert [e["acc"] for e in c.snapshot()["engines"][:2]] == [0, 0]
    c.ctrl(run=3)
    c.step()
    for _ in range(40):
        c.step()
        a, b = c.snapshot()["engines"][:2]
        assert (a["pc"], a["acc"], a["delay_left"]) == (b["pc"], b["acc"], b["delay_left"])


def test_rs_prev_tracked_while_halted():
    cfg = EngineConfig(in_base=8)
    c = Chip([cfg], [[]], n_engines=1)
    for _ in range(4):
        c.step(ui_in=1)
    assert c.snapshot()["engines"][0]["rs_prev"] == 1
    for _ in range(4):
        c.step(ui_in=0)
    assert c.snapshot()["engines"][0]["rs_prev"] == 0


def test_write_imem_address_wraps_mod_256():
    c = mk(2, [[], []])
    c.write_imem(0, 256 + 3, 0xABCD)
    c.step()
    assert c.engines[0].imem[3] == 0xABCD


def test_exec_on_halted_engine_ignores_divider():
    c = mk(2, [[], []], [EngineConfig(div_int=5), EngineConfig(div_int=5)])
    c.exec(0, set_(SetDst.X, 5))
    c.step()
    c.step()  # exactly one clk after it was applied
    e = c.snapshot()["engines"][0]
    assert e["x"] == 5 and e["exec_valid"] == 0
