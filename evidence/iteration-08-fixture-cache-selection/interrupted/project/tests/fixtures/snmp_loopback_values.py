"""Small independent BER value fixture, bound exclusively to IPv4 loopback.

This is test data plumbing, not a replacement runtime SNMP implementation.
The separately built real snmpd exercises v1/v2c/v3 interoperability and USM.
Here, fixed test OIDs provide exact scalar boundary values and writable types
that a production agent's actual MIB might legitimately expose read-only.
"""
import socket
import threading


def element(tag, contents):
    size = len(contents)
    if size < 128:
        length = bytes([size])
    else:
        encoded = size.to_bytes((size.bit_length() + 7) // 8, "big")
        length = bytes([0x80 | len(encoded)]) + encoded
    return bytes([tag]) + length + contents


def integer(number):
    for width in range(1, 10):
        try:
            return number.to_bytes(width, "big", signed=True)
        except OverflowError:
            continue
    raise ValueError("fixture integer is out of range")


def base128(value):
    result = [value & 127]
    value >>= 7
    while value:
        result.insert(0, 128 | (value & 127))
        value >>= 7
    return bytes(result)


def oid_bytes(dotted):
    arcs = [int(part) for part in dotted.split(".")]
    return base128(40 * arcs[0] + arcs[1]) + b"".join(base128(arc) for arc in arcs[2:])


def read_element(data, offset=0):
    if offset + 2 > len(data):
        raise ValueError("short fixture message")
    tag, length = data[offset:offset + 2]
    offset += 2
    if length & 128:
        count = length & 127
        if not 1 <= count <= 4 or offset + count > len(data):
            raise ValueError("invalid fixture message length")
        length = int.from_bytes(data[offset:offset + count], "big")
        offset += count
    end = offset + length
    if end > len(data):
        raise ValueError("truncated fixture message")
    return tag, data[offset:end], end


def children(data):
    result, offset = [], 0
    while offset < len(data):
        tag, value, offset = read_element(data, offset)
        result.append((tag, value))
    return result


class SnmpValues:
    prefix = "1.3.6.1.4.1.8072.9999."

    def __init__(self):
        self.socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.socket.bind(("127.0.0.1", 0))
        self.socket.settimeout(0.05)
        self.port = self.socket.getsockname()[1]
        self.stop = threading.Event()
        self.lock = threading.Lock()
        self.reset()
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def reset(self):
        with self.lock:
            self.errors = []
            self.set_types = set()
            self.values = {
                oid_bytes(self.prefix + "1.0"): (2, integer(-17)),
                oid_bytes(self.prefix + "2.0"): (65, integer(4294967295)),
                oid_bytes(self.prefix + "3.0"): (66, integer(4000000000)),
                oid_bytes(self.prefix + "4.0"): (67, integer(123456)),
                oid_bytes(self.prefix + "5.0"): (4, b"A\x00B\xff"),
                oid_bytes(self.prefix + "6.0"): (6, oid_bytes("1.3.6.1.4.1.8072.9999.0")),
                oid_bytes(self.prefix + "7.0"): (70, integer(18446744073709551615)),
                oid_bytes(self.prefix + "8.0"): (64, bytes([127, 0, 0, 42])),
                oid_bytes(self.prefix + "9.0"): (68, b"x\x00y"),
                oid_bytes(self.prefix + "10.0"): (5, b""),
                oid_bytes(self.prefix + "11.0"): (129, b""),
                oid_bytes(self.prefix + "12.0"): (130, b""),
                oid_bytes(self.prefix + "13.0"): (4, b"z" * 64001),
            }

    def close(self):
        self.stop.set()
        self.socket.close()
        self.thread.join(timeout=1)

    def response(self, packet):
        outer_tag, outer, end = read_element(packet)
        if outer_tag != 48 or end != len(packet):
            raise ValueError("expected a single SNMP message")
        message = children(outer)
        if len(message) != 3 or message[0] != (2, b"\x01") or message[1] != (4, b"fixture-values"):
            raise ValueError("unexpected test version/community")
        kind, body = message[2]
        if kind not in (160, 163):
            raise ValueError("fixture accepts GET or SET only")
        pdu = children(body)
        if len(pdu) != 4 or [part[0] for part in pdu] != [2, 2, 2, 48]:
            raise ValueError("invalid test PDU")
        varbinds = children(pdu[3][1])
        if len(varbinds) != 1 or varbinds[0][0] != 48:
            raise ValueError("fixture expects one varbind")
        parts = children(varbinds[0][1])
        if len(parts) != 2 or parts[0][0] != 6:
            raise ValueError("invalid test varbind")
        oid = parts[0][1]
        expected = self.values.get(oid, (128, b""))
        if kind == 163:
            if parts[1][0] != expected[0]:
                raise ValueError(f"SET encoded unexpected ASN.1 tag {parts[1][0]} instead of {expected[0]}")
            self.set_types.add(parts[1][0])
            self.values[oid] = expected = parts[1]
        encoded_varbind = element(48, element(6, oid) + element(*expected))
        reply = element(162, element(2, pdu[0][1]) + element(2, b"\0") +
                        element(2, b"\0") + element(48, encoded_varbind))
        return element(48, element(*message[0]) + element(*message[1]) + reply)

    def run(self):
        while not self.stop.is_set():
            try:
                packet, peer = self.socket.recvfrom(65535)
                if peer[0] != "127.0.0.1":
                    continue
                with self.lock:
                    response = self.response(packet)
                self.socket.sendto(response, peer)
            except socket.timeout:
                continue
            except OSError:
                if not self.stop.is_set():
                    self.errors.append("unexpected fixture socket failure")
                return
            except ValueError as error:
                self.errors.append(str(error))
