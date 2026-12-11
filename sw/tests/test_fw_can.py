import pytest

from fw_helpers import Bench, build
from polyglot.firmware import can_tx_words


BIT_CLKS = 120


def decode_data_frame(wire):
    """Check CAN's stuff rules, fixed suffix and CRC by polynomial division."""
    assert wire[-13:] == [1, 0, 1] + [1] * 10
    unstuffed = []
    prev, run = None, 0
    for bit in wire[:-13]:
        if run == 5:
            assert bit != prev
            run = 1
        else:
            unstuffed.append(bit)
            run = 1 if bit != prev else run + 1
        prev = bit
    assert run < 5
    raw = int("".join(map(str, unstuffed)), 2)
    remainder = raw
    for shift in range(remainder.bit_length() - 16, -1, -1):
        if remainder >> (shift + 15) & 1:
            remainder ^= 0xC599 << shift
    assert remainder == 0
    assert unstuffed[0] == 0 and unstuffed[12:15] == [0, 0, 0]
    body = raw >> 15
    size = (len(unstuffed) - 34) // 8
    identifier, dlc = body >> (8 * size + 7), (body >> (8 * size)) & 15
    assert dlc == size
    return identifier, (body & ((1 << (8 * size)) - 1)).to_bytes(size, "big")


@pytest.mark.parametrize("payload", [b"", b"\x00\xff\x3c", b"\xff" * 8])
def test_can_transmit(payload):
    identifier = 0x42A
    words = can_tx_words(identifier, payload)
    start = None
    wire = []

    def transceiver(b, cycle):
        nonlocal start
        tx = b.pin(0) if b.driven(0) else 1
        if start is None and tx == 0:
            start = cycle
        if start is not None:
            bit, offset = divmod(cycle - start, BIT_CLKS)
            if bit < len(words) - 1:
                bus = 0 if bit == len(words) - 13 else tx
                b.set_in(8, bus)
                if offset == 60:
                    wire.append(bus)
                return
        b.set_in(8, tx)

    b = Bench()
    b.devices.append(transceiver)
    b.load(0, build("can_tx.pasm"), tx_ring=(0, 256), rx_ring=(256, 16))
    b.host.tx_push(0, words)
    b.host.start(1)
    assert b.drain_rx(0, 1, limit=24000) == [0]
    assert decode_data_frame(wire) == (identifier, payload)


def test_can_lost_arbitration_discards_only_current_frame():
    frame = can_tx_words(0x400, b"\xff")
    start = None
    checked = []

    def transceiver(b, cycle):
        nonlocal start
        tx = b.pin(0) if b.driven(0) else 1
        if start is None and tx == 0:
            start = cycle
        age = cycle - start if start is not None else -1
        # Another node wins arbitration on the very first ID bit. Keep the
        # bus busy for longer so we can check that the losing TXD remains high.
        competitor = 0 if BIT_CLKS <= age < 7 * BIT_CLKS else 1
        if 2 * BIT_CLKS <= age < 7 * BIT_CLKS:
            checked.append(tx)
        b.set_in(8, tx & competitor)

    b = Bench()
    b.devices.append(transceiver)
    b.load(0, build("can_tx.pasm"), tx_ring=(0, 256), rx_ring=(256, 16))
    b.host.tx_push(0, frame + frame)
    b.host.start(1)
    assert b.drain_rx(0, 2, limit=24000) == [1, 2]  # next frame gets no peer ACK
    assert checked and all(checked)
