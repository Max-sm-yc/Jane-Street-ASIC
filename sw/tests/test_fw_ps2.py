import pytest

from fw_helpers import Bench, build, stim_device


@pytest.mark.parametrize("half_period", [1800, 3000])
def test_ps2_frames_errors_and_timeout(half_period):
    b = Bench()
    b.ext_uio = 3  # both lines pulled up during idle
    b.load(0, build("ps2_rx.pasm"), rx_ring=(0, 16))
    b.host.start(1)
    clocks, values = [], []
    t = b.host.cycle + half_period

    def send(bits):
        nonlocal t
        for bit in bits:
            values.append((t, bit))
            clocks.extend([(t + half_period // 2, 0), (t + half_period * 3 // 2, 1)])
            t += 2 * half_period
        values.append((t, 1))
        t += 3 * half_period  # idle long enough for the timeout on a short frame

    def frame(byte, parity, stop):
        return [0, *[byte >> i & 1 for i in range(8)], parity, stop]

    send([1])            # clock without a valid start bit
    send([0, 1, 0])      # truncated frame recovers when the clock returns
    send(frame(0x5A, 1, 1))
    send(frame(0x00, 0, 1))
    send(frame(0xFF, 1, 0))
    send(frame(0x02, 0, 1))
    b.devices += [stim_device(clocks, 0), stim_device(values, 1)]
    b.run(t - b.host.cycle)
    assert b.drain_rx(0, 4, limit=1500) == [0x35A, 0x600, 0x1FF, 0x202]
    assert b.oe == 0
