import binascii
import ipaddress
import struct

import pytest

from fw_helpers import Bench, build
from polyglot.firmware import ethernet_tx_words
from polyglot.refdec import level


def udp_frame(payload):
    """Build an Ethernet/IPv4/UDP input frame independently of pasm."""
    udp = struct.pack("!HHHH", 1024, 2048, 8 + len(payload), 0) + payload
    ip = bytearray(struct.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(udp), 0, 0,
                               64, 17, 0, ipaddress.IPv4Address("192.0.2.1").packed,
                               ipaddress.IPv4Address("192.0.2.2").packed))
    checksum = sum(struct.unpack("!10H", ip))
    while checksum >> 16:
        checksum = (checksum & 0xFFFF) + (checksum >> 16)
    ip[10:12] = struct.pack("!H", checksum ^ 0xFFFF)
    return bytes.fromhex("0200000000020200000000010800") + ip + udp


def read_frame(trace, start, size):
    data = bytearray()
    for i in range(size):
        value = 0
        for bit in range(8):
            first = level(trace, start + i * 48 + bit * 6 + 1)
            second = level(trace, start + i * 48 + bit * 6 + 4)
            assert (first, second) in ((1, 2), (2, 1))
            value |= (second == 1) << bit
        data.append(value)
    return data


def record_tx(b):
    b.add_net("p", lambda b: b.pin(13))
    b.add_net("n", lambda b: b.pin(14))


def differential_trace(b):
    p, n = (b.rec.changes[name] for name in ("p", "n"))
    return [(t, level(p, t) | level(n, t) << 1) for t in sorted({t for t, _ in p + n})]


@pytest.fixture(scope="module")
def ethernet_capture():
    # Exercise short-frame padding, all four last-word lengths and full MTU.
    frames = [udp_frame(bytes(i % 251 for i in range(n)))
              for n in (0, 19, 20, 21, 22, 1472)]
    b = Bench()
    record_tx(b)
    b.load(0, build("ethernet_tx.pasm"), tx_ring=(0, 512))
    for frame in frames:
        b.host.tx_push(0, ethernet_tx_words(frame))
    b.host.start(1)
    b.run(sum((len(frame) + 24) * 48 + 620 for frame in frames))
    assert not b.chip.wr_err
    return frames, differential_trace(b)


def frame_starts(trace):
    return [t for (_, prev), (t, value) in zip(trace, trace[1:]) if prev == 0 and value != 0]


def test_ethernet_frames_from_spi_host(ethernet_capture):
    frames, trace = ethernet_capture
    starts = frame_starts(trace)
    assert len(starts) == len(frames)
    previous_end = 0
    for t, frame in zip(starts, frames):
        assert t - previous_end >= 96 * 6
        padded = frame.ljust(60, b"\x00")
        expected = b"\x55" * 7 + b"\xd5" + padded + struct.pack("<I", binascii.crc32(padded))
        assert read_frame(trace, t, len(expected)) == expected
        previous_end = t + len(expected) * 48
        assert level(trace, previous_end + 1) == 1  # positive start of TP_IDL
        assert level(trace, previous_end + 22) == 0


def test_ethernet_udp_pcap(ethernet_capture, tmp_path):
    scapy = pytest.importorskip("scapy.all")
    frames, trace = ethernet_capture
    t = frame_starts(trace)[-1]
    # Export MAC through payload as DLT_EN10MB. Typical Ethernet captures
    # omit the preamble and FCS, which the waveform test checks separately.
    mac = read_frame(trace, t + 8 * 48, len(frames[-1]))
    capture = tmp_path / "polyglot-udp.pcap"
    header = struct.pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
    record = struct.pack("<IIII", 0, 0, len(mac), len(mac))
    capture.write_bytes(header + record + mac)
    packet, = scapy.rdpcap(str(capture))
    assert packet[scapy.Ether].dst == "02:00:00:00:00:02"
    assert packet[scapy.IP].src == "192.0.2.1" and packet[scapy.IP].dst == "192.0.2.2"
    assert (packet[scapy.UDP].sport, packet[scapy.UDP].dport) == (1024, 2048)
    assert bytes(packet[scapy.UDP].payload) == bytes(i % 251 for i in range(1472))


@pytest.mark.slow
def test_ethernet_normal_link_pulses():
    b = Bench()
    record_tx(b)
    b.load(0, build("ethernet_tx.pasm"), tx_ring=(0, 16))
    b.host.start(1)
    b.run(round(b.f_clk * 0.033))
    trace = differential_trace(b)
    assert [v for _, v in trace] == [0, 1, 0, 1, 0]
    (_, _), (a, _), (b_end, _), (c, _), (d, _) = trace
    assert b_end - a == d - c == 6
    assert abs(c - a - b.f_clk * 0.016) < 200
