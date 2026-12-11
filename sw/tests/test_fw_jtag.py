from fw_helpers import Bench, build
from polyglot.firmware import jtag_scan_words


def test_jtag_tap_reset_idcode_and_tdi():
    idcode = 0x149511C3
    state, reg, clock = "reset", idcode, 0
    transitions = {
        "reset": ("idle", "reset"), "idle": ("idle", "select"),
        "select": ("capture", "reset"), "capture": ("shift", "exit"),
        "shift": ("shift", "exit"), "exit": ("pause", "update"),
        "pause": ("pause", "exit"), "update": ("idle", "select"),
    }
    shifted = []

    def tap(b, cycle):
        nonlocal state, reg, clock
        tck = b.pin(2)
        if tck and not clock:
            if state == "capture":
                reg = idcode
            if state == "shift":
                tdi = b.pin(1)
                shifted.append(tdi)
                reg = reg >> 1 | tdi << 31
            state = transitions[state][b.pin(0)]
        if clock and not tck:
            b.set_in(8, reg & 1 if state == "shift" else 0)
        clock = tck

    b = Bench()
    b.devices.append(tap)
    b.load(0, build("jtag_ctrl.pasm"), tx_ring=(0, 32), rx_ring=(32, 32))
    b.host.start(1)
    # Five ones reset the TAP. Then Idle -> Select-DR -> Capture-DR -> Shift-DR.
    b.host.tx_push(0, jtag_scan_words(0b001011111, 0, 9))
    in_word = 0xB42A19C6
    b.host.tx_push(0, jtag_scan_words(0, in_word & 0xFFFF, 16))
    b.host.tx_push(0, jtag_scan_words(1 << 15, in_word >> 16, 16))
    b.host.tx_push(0, jtag_scan_words(1, 0, 2))  # Update-DR and then Idle
    assert b.drain_rx(0, 4, limit=2000) == [0, idcode & 0xFFFF, idcode >> 16, 0]
    assert shifted == [in_word >> i & 1 for i in range(32)]
    assert state == "idle" and b.pin(2) == 0
