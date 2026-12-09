# SPDX-FileCopyrightText: © 2026 Tiny Tapeout B.V.
# SPDX-License-Identifier: Apache-2.0

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles

MODE_RUN = 0b00
MODE_ADDR = 0b01
MODE_SHIFT = 0b10
MODE_WRITE = 0b11

# Program: [0] = nop, [1] = jmp 5, [5] = jmp 1
PROGRAM = {0: 0x00000000, 1: 0x80000005, 5: 0x80000001}


async def start(dut):
    cocotb.start_soon(Clock(dut.clk, 10, unit="us").start())
    dut.ena.value = 1
    dut.ui_in.value = MODE_ADDR << 6  # halted during reset
    dut.uio_in.value = 0
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 10)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 1)


async def drive(dut, mode, value=0, ui0=0):
    dut.ui_in.value = (mode << 6) | ui0
    dut.uio_in.value = value
    await ClockCycles(dut.clk, 1)


async def write_word(dut, addr, word):
    await drive(dut, MODE_ADDR, addr)
    for shift in (24, 16, 8, 0):
        await drive(dut, MODE_SHIFT, (word >> shift) & 0xFF)
    await drive(dut, MODE_WRITE)


async def load_program(dut):
    for addr, word in PROGRAM.items():
        await write_word(dut, addr, word)


@cocotb.test()
async def test_fetch_loop_pc_sequence(dut):
    await start(dut)
    await load_program(dut)
    assert dut.uo_out.value.to_unsigned() == 0, "pc must hold at 0 while halted"
    trace = []
    for _ in range(20):
        await drive(dut, MODE_RUN)
        trace.append(dut.uo_out.value.to_unsigned())
    dut._log.info(f"pc trace: {trace}")
    # One startup cycle at pc 0 (plus input registration), then the loop.
    first = next(i for i, v in enumerate(trace) if v != 0)
    assert first <= 4, f"startup took {first} cycles: {trace}"
    assert trace[first:] == [1, 5] * ((len(trace) - first) // 2) + [1, 5][: (len(trace) - first) % 2], trace
    # expected visible sequence: 0, 1, 5, 1, 5, ...
    assert [0] + trace[first:first + 4] == [0, 1, 5, 1, 5]


@cocotb.test()
async def test_halt_and_uio_oe(dut):
    await start(dut)
    await load_program(dut)
    await drive(dut, MODE_RUN, ui0=1)
    await ClockCycles(dut.clk, 3)
    assert dut.uio_oe.value.to_unsigned() == 0xFF
    await drive(dut, MODE_RUN, ui0=0)
    await ClockCycles(dut.clk, 2)
    assert dut.uio_oe.value.to_unsigned() == 0x00
    # Back to load mode: pc returns to 0 and holds
    await drive(dut, MODE_ADDR, 0)
    await ClockCycles(dut.clk, 3)
    assert dut.uo_out.value.to_unsigned() == 0
