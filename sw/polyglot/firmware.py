"""Host-side word formats for the reference pasm firmware."""

from .crc import CRC15_CAN, Crc
from .isa import Instr, Op, SetrDst, encode

USB_EP0_STALL = 0x1E80


def ethernet_tx_words(frame: bytes) -> list[int]:
    """Pack a 14–1514 byte untagged Ethernet frame for ethernet_tx.pasm.

    Supply the destination through the payload. The host pads short frames;
    firmware supplies the preamble, start-frame delimiter, and FCS.
    """
    if not 14 <= len(frame) <= 1514:
        raise ValueError("Ethernet frame must contain 14–1514 bytes before FCS")
    frame = frame.ljust(60, b"\x00")
    full_words, tail_index = divmod(len(frame) - 1, 4)
    header = full_words | (tail_index << 16)
    return [header, *(
        int.from_bytes(frame[index:index + 4], "little")
        for index in range(0, len(frame), 4)
    )]


def usb_ep0_in_words(payload: bytes, *, data1: bool) -> list[int]:
    """Queue one DATA0/DATA1 reply for usb_ls_ep0.pasm (eight bytes maximum)."""
    if len(payload) > 8:
        raise ValueError("Low-speed endpoint zero supports at most eight bytes per packet")
    pid = 0x4B if data1 else 0xC3
    return [0x80 | pid << 8 | len(payload) << 16, *payload]


def usb_ep0_address_instruction(address: int) -> int:
    """Build the host EXEC word to apply an address after the status ACK."""
    if not 0 <= address <= 127:
        raise ValueError("USB addresses are 7 bits")
    return encode(Instr(Op.SETR, args={"dst": SetrDst.MATCHV, "imm": address}))


def jtag_scan_words(tms: int, tdi: int, count: int) -> list[int]:
    """Pack one 1–16 clock JTAG command, with bit zero clocked first."""
    if not 1 <= count <= 16 or not 0 <= tms < 1 << count or not 0 <= tdi < 1 << count:
        raise ValueError("TMS and TDI must fit the JTAG scan length (1–16 bits)")
    pairs = 0
    for i in range(count):
        pairs |= ((tms >> i & 1) | (tdi >> i & 1) << 1) << (2 * i)
    return [count - 1, pairs]


def can_tx_words(identifier: int, payload: bytes) -> list[int]:
    """Build the commands for a Classical CAN base-format data frame."""
    if not 0 <= identifier <= 0x7FF or len(payload) > 8:
        raise ValueError("Classical CAN requires an 11-bit ID and up to 8 data bytes")

    def bits(value: int, width: int) -> list[int]:
        return [(value >> shift) & 1 for shift in reversed(range(width))]

    # SOF, identifier, RTR, IDE, r0, DLC, then data (MSB first).
    frame = [0, *bits(identifier, 11), 0, 0, 0, *bits(len(payload), 4)]
    for byte in payload:
        frame.extend(bits(byte, 8))
    crc = Crc(CRC15_CAN)
    for bit in frame:
        crc.feed_bit(bit)
    frame.extend(bits(crc.value(), 15))

    commands = []
    previous, run = None, 0
    for index, bit in enumerate(frame):
        in_arbitration = index <= 12  # SOF through RTR inclusive
        commands.append(2 if bit and in_arbitration else bit)
        run = run + 1 if bit == previous else 1
        previous = bit
        if run == 5:
            previous, run = bit ^ 1, 1
            commands.append(2 if previous and in_arbitration else previous)

    # CRC delimiter, ACK slot/delimiter, EOF (7), intermission (3), end.
    return [*commands, 1, 3, 1, *([1] * 10), 4]


def swd_transfer_words(addr: int, *, ap: bool = False, write: int | None = None) -> list[int]:
    """Pack an SWD AP/DP read, or a write when *write* is supplied."""
    if addr not in (0, 4, 8, 12) or (write is not None and not 0 <= write < 1 << 32):
        raise ValueError("SWD requires a word address in 0..12 and 32-bit write data")
    control = int(ap) | ((write is None) << 1) | addr
    request = 0x81 | control << 1 | (control.bit_count() & 1) << 5
    return [request, 0 if write is None else write]


def swd_raw_words(bits: int, count: int) -> list[int]:
    """Pack 1–32 output bits for SWD line reset and mode selection."""
    if not 1 <= count <= 32 or not 0 <= bits < 1 << count:
        raise ValueError("Raw SWD sequence must fit the count (1–32 bits)")
    return [0x100 | (count - 1) << 9, bits]
