import pytest

from fw_helpers import Bench, build
from test_fw_i2c import RACK, RNACK, RATES, START, STOP, WRITE, cmd


@pytest.mark.parametrize("hz", RATES)
def test_i2c_target_address_write_read_repeated_start(hz):
    b = Bench()

    def connect(b, cycle):
        for group in ((0, 3), (1, 2)):
            assert all(not b.driven(pin) or b.pin(pin) == 0 for pin in group)
            level = int(not any(b.driven(pin) for pin in group))
            for pin in group:
                b.set_in(pin, level)

    b.devices.append(connect)
    tlow, thigh = RATES[hz]
    controller = build("i2c_ctrl.pasm", SCL_HZ=hz, TLOW=tlow, THIGH=thigh)
    b.load(0, controller, tx_ring=(0, 32), rx_ring=(32, 32))
    b.load(1, build("i2c_target.pasm", SDA=2), tx_ring=(64, 16), rx_ring=(80, 16))
    b.host.tx_push(1, [0xA5, 0x23])
    script = [cmd(START), cmd(WRITE, 0xA2), cmd(STOP),  # wrong address: NACK
              cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x80), cmd(WRITE, 0x7F),
              cmd(START), cmd(WRITE, 0xA1), cmd(RACK), cmd(RACK), cmd(RNACK), cmd(STOP),
              cmd(START), cmd(WRITE, 0xA0), cmd(WRITE, 0x00), cmd(STOP)]
    b.host.tx_push(0, script)
    b.host.start(3)
    b.run(len(script) * 11 * b.f_clk / hz)
    assert b.drain_rx(0, 10, limit=3000) == [1, 0, 0, 0, 0, 0xA5, 0x23, 0xFF, 0, 0]
    assert b.drain_rx(1, 3, limit=3000) == [0x80, 0x7F, 0x00]
    assert b.ext_uio & 0xF == 0xF
