from fw_helpers import Bench, build
from polyglot.firmware import swd_raw_words, swd_transfer_words


def test_swd_request_ack_turnaround_and_parity():
    b = Bench()
    responses = []
    clocks = []
    clock = 0

    def tap(b, cycle):
        nonlocal clock
        ck = b.pin(1)
        if ck and not clock:
            clocks.append((b.driven(0), b.pin(0)))
        if not ck and clock:
            b.set_in(0, responses[len(clocks)] if len(clocks) < len(responses) else 1)
        clock = ck

    def bits(value, size):
        return [value >> i & 1 for i in range(size)]

    def host_bits(value, size):
        return [(True, bit) for bit in bits(value, size)]

    def target_bits(size):
        return [(False, 0)] * size

    # Test a full line reset/mode select, DPIDR read, WAIT on an AP read, and DP write.
    raw = swd_raw_words(0xFFFFFFFF, 32) + swd_raw_words(0xFFFFF, 20)
    raw += swd_raw_words(0xE79E, 16)
    raw += swd_raw_words(0xFFFFFFFF, 32) + swd_raw_words(0xFFFFF, 22)
    read = swd_transfer_words(0)
    wait = swd_transfer_words(0xC, ap=True)
    write_data = 0x80000000
    write = swd_transfer_words(0x8, write=write_data)
    dpidr = 0x2BA01477
    parity = dpidr.bit_count() % 2

    # Clock positions where the target drives ACK or read data. Undefined
    # turnaround bits are pulled high. Request values are independently set.
    raw_count = 32 + 20 + 16 + 32 + 22
    responses += [1] * (raw_count + 9) + [1, 0, 0] + bits(dpidr, 32) + [parity, 1]
    responses += [1] * 9 + [0, 1, 0] + [1]
    responses += [1] * 9 + [1, 0, 0] + [1]
    b.devices.append(tap)
    b.ext_uio = 1
    b.load(0, build("swd_ctrl.pasm"), tx_ring=(0, 32), rx_ring=(32, 16))
    b.host.tx_push(0, raw + read + wait + write)
    b.host.start(1)
    assert b.drain_rx(0, 5, limit=15000) == [1, dpidr, parity, 2, 1]
    b.run(3500)  # write ACK is returned before the data phase

    expected = host_bits(0xFFFFFFFF, 32) + host_bits(0xFFFFF, 20)
    expected += host_bits(0xE79E, 16)
    expected += host_bits(0xFFFFFFFF, 32) + host_bits(0xFFFFF, 22)
    expected += host_bits(0xA5, 8) + target_bits(38)
    expected += host_bits(0x9F, 8) + target_bits(5)
    expected += host_bits(0xB1, 8) + target_bits(5) + host_bits(write_data, 32) + [(True, 1)]
    assert clocks == expected
    assert b.pin(1) == 0
