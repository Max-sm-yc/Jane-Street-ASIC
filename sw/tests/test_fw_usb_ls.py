import struct

import pytest

from fw_helpers import Bench, build
from polyglot.firmware import USB_EP0_STALL, usb_ep0_address_instruction, usb_ep0_in_words
from polyglot.refdec import level
from polyglot.regmap import G_IRQ_FLAGS
from polyglot.trace import have_sigrok, sigrok, write_vcd


J, K, SE0 = 1, 2, 0
SETUP, IN, OUT = 0x2D, 0x69, 0xE1
DATA0, DATA1, ACK, NAK, STALL = 0xC3, 0x4B, 0xD2, 0x5A, 0x1E


def reflected_crc(value, size, initial, polynomial):
    crc = initial
    for bit in range(size):
        feedback = (crc ^ (value >> bit)) & 1
        crc = (crc >> 1) ^ (polynomial if feedback else 0)
    return crc ^ initial


def token(pid, addr=0, ep=0):
    address = addr | ep << 7
    crc = reflected_crc(address, 11, 0x1F, 0x14)
    return bytes([pid]) + struct.pack("<H", address | crc << 11)


def data(pid, payload=b""):
    crc = reflected_crc(int.from_bytes(payload, "little"), len(payload) * 8, 0xFFFF, 0xA001)
    return bytes([pid]) + payload + struct.pack("<H", crc)


def symbols(packet):
    """Create the host's physical symbols from decoded bytes (USB 2.0 chapter 7)."""
    line, consecutive = J, 0
    result = []
    for byte in bytes([0x80]) + packet:
        for bit in range(8):
            if byte >> bit & 1:
                consecutive += 1
            else:
                line ^= J | K
                consecutive = 0
            result.append(line)
            if consecutive == 6:
                line ^= J | K
                result.append(line)
                consecutive = 0
    return result + [SE0, SE0, J]


class UsbBench(Bench):
    def __init__(self):
        super().__init__()
        self.ext_uio = J
        self.add_net("oe", lambda b: b.driven(0))
        self.add_net("dm", lambda b: b.pin(0))
        self.add_net("dp", lambda b: b.pin(1))
        self.load(0, build("usb_ls_ep0.pasm"), tx_ring=(0, 64), rx_ring=(64, 64))
        self.host.start(1)
        self.run(400)

    def send(self, packet, gap=240, period=40):
        self.send_symbols(symbols(packet), gap=gap, period=period)

    def send_symbols(self, wave, gap=240, period=40):
        start = self.host.cycle + gap
        self.host_eop_j = start + (len(wave) - 1) * period

        def peer(b, cycle):
            slot = (cycle + 1 - start) // period
            if 0 <= slot < len(wave):
                assert not b.driven(0) and not b.driven(1), "USB bus contention"
                b.ext_uio = wave[slot]
            else:
                b.ext_uio = b.pin(0) | b.pin(1) << 1 if b.driven(0) else J

        self.devices[:] = [peer]
        self.run(gap + len(wave) * period)

    def expect(self, packet):
        wave = symbols(packet)
        self.run((len(wave) + 10) * 40)
        oe = self.rec.changes["oe"]
        replies = [(t, on) for t, on in oe if t >= self.host_eop_j]
        assert len(replies) == 2
        (start, on), (end, off) = replies
        assert on and not off
        assert 80 <= start - self.host_eop_j <= 300
        assert end - start == len(wave) * 40 + 1
        dm, dp = (self.rec.changes[name] for name in ("dm", "dp"))
        assert [level(dm, t) | level(dp, t) << 1 for t in range(start, end)] == [
            symbol for symbol in wave for _ in range(40)
        ] + [J]

    def expect_silence(self):
        self.run(520)
        assert not any(on for when, on in self.rec.changes["oe"] if when >= self.host_eop_j)


def test_usb_ls_control_read_and_status():
    b = UsbBench()
    request = bytes.fromhex("8006000100001200")  # GET_DESCRIPTOR(device), 18 bytes
    descriptor = bytes.fromhex("120100010000000834127856000100000001")
    b.send(token(SETUP))
    b.send(data(DATA0, request), gap=40)
    b.expect(bytes([ACK]))
    assert b.drain_rx(0, 2, limit=1500) == list(struct.unpack("<II", request))

    b.send(token(IN))
    b.expect(bytes([NAK]))
    b.host.tx_push(0, USB_EP0_STALL)
    b.send(token(IN))
    b.expect(bytes([STALL]))
    for i in range(0, len(descriptor), 8):
        is_data1 = i % 16 == 0
        payload = descriptor[i:i + 8]
        b.host.tx_push(0, usb_ep0_in_words(payload, data1=is_data1))
        b.send(token(IN))
        b.expect(data(DATA1 if is_data1 else DATA0, payload))
        b.send(bytes([ACK]))

    b.send(token(OUT))
    b.send(data(DATA1), gap=40)
    b.expect(bytes([ACK]))
    assert not b.chip.wr_err


def test_usb_ls_host_assisted_address_configuration_and_reset():
    b = UsbBench()

    def no_data_request(address, request):
        b.send(token(SETUP, addr=address))
        b.send(data(DATA0, request), gap=40)
        b.expect(bytes([ACK]))
        assert b.drain_rx(0, 2, limit=1500) == list(struct.unpack("<II", request))
        b.host.tx_push(0, usb_ep0_in_words(b"", data1=True))
        b.send(token(IN, addr=address))
        b.expect(data(DATA1))
        b.send(bytes([ACK]))
        assert b.host.read_reg(G_IRQ_FLAGS) & 2
        b.host.write_reg(G_IRQ_FLAGS, 2)

    no_data_request(0, bytes.fromhex("0005090000000000"))  # SET_ADDRESS 9
    b.host.exec(0, usb_ep0_address_instruction(9))
    no_data_request(9, bytes.fromhex("0009010000000000"))  # SET_CONFIGURATION 1
    b.send_symbols([SE0] * 32 + [J])  # exceeds the firmware's reset detection threshold
    assert b.host.read_reg(G_IRQ_FLAGS) & 1
    b.send(token(IN, addr=9))
    b.expect_silence()
    b.send(token(IN, addr=0))
    b.expect(bytes([NAK]))


@pytest.mark.parametrize("period", [39, 40, 41])
def test_usb_ls_bad_packets_and_address(period):
    b = UsbBench()
    b.host.exec(0, usb_ep0_address_instruction(7))
    b.send(token(IN, addr=0), period=period)
    b.expect_silence()
    b.send(token(IN, addr=7, ep=1), period=period)
    b.expect_silence()
    corrupt_token = token(SETUP, addr=7)
    b.send(corrupt_token[:2] + bytes([corrupt_token[2] ^ 0x80]), period=period)
    b.expect_silence()
    b.send(token(SETUP, addr=7), period=period)
    packet = data(DATA0, b"\xff" * 8)
    b.send(packet[:-1] + bytes([packet[-1] ^ 1]), period=period)
    b.expect_silence()
    b.send(token(SETUP, addr=7), period=period)
    b.send(data(DATA0, b"\xff" * 8), period=period)
    b.expect(bytes([ACK]))
    assert b.drain_rx(0, 2, limit=1500) == [0xFFFFFFFF, 0xFFFFFFFF]


def test_usb_ls_setup_length_and_missing_data_recover():
    b = UsbBench()
    b.send(token(SETUP))
    b.run(36 * 40)  # give the follow-up DATA0 wait time to expire
    for length in range(8):
        b.send(token(SETUP))
        b.send(data(DATA0, bytes(length)))
        b.expect_silence()
    b.send(token(SETUP))
    b.send(data(DATA0, bytes(8)))
    b.expect(bytes([ACK]))
    assert b.drain_rx(0, 2, limit=1500) == [0, 0]


@pytest.mark.skipif(not have_sigrok(), reason="sigrok-cli missing")
def test_usb_ls_sigrok_packets(tmp_path):
    b = UsbBench()
    b.add_net("usb_dm", lambda b: b.ext_uio & 1)
    b.add_net("usb_dp", lambda b: b.ext_uio >> 1 & 1)
    start = b.host.cycle
    b.send(token(SETUP))
    b.send(data(DATA0, bytes.fromhex("8006000100000200")))
    b.expect(bytes([ACK]))
    response = b"\x12\x01"
    b.host.tx_push(0, usb_ep0_in_words(response, data1=True))
    b.send(token(IN))
    b.expect(data(DATA1, response))

    vcd = tmp_path / "usb-ls.vcd"
    write_vcd(vcd, b.rec, ["usb_dm", "usb_dp"], real=True, start=start)
    decoder = "usb_signalling:dm=usb_dm:dp=usb_dp:signalling=low-speed,usb_packet:signalling=low-speed"
    rules = "usb_packet=pid:crc5-ok:crc5-err:crc16-ok:crc16-err"
    annotations = [message for _, message in sigrok(vcd, decoder, rules)]
    assert [entry.split()[-1] for entry in annotations if entry.startswith("PID:")] == [
        "SETUP", "DATA0", "ACK", "IN", "DATA1"
    ]
    assert sum(entry.startswith("CRC5:") for entry in annotations) == 2
    assert sum(entry.startswith("CRC16:") for entry in annotations) == 2
    assert not any("ERROR" in entry for entry in annotations)
