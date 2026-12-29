"""Asks a printer for one value over SNMP, and nothing else.

Brother printers don't answer on the port that takes the labels. Their state is one value of SNMP, with the same
bytes as the answer to a status request over USB (Brother's FAQ for developers). For one fixed question a small
request of our own is enough.
"""

import secrets
import socket
import time

PORT = 161
STATUS_OID = (1, 3, 6, 1, 4, 1, 2435, 3, 3, 9, 1, 6, 1, 0)
TIMEOUT_SECONDS = 1.5
TRIES = 2

_INTEGER, _OCTET_STRING, _NULL, _OBJECT_ID, _SEQUENCE, _GET_REQUEST, _GET_RESPONSE = 0x02, 0x04, 0x05, 0x06, 0x30, 0xA0, 0xA2


def _field(tag, content):
    # Everything in the request is shorter than 128 bytes, so its length is one byte.
    return bytes([tag, len(content)]) + content


def _object_id(numbers):
    content = bytearray([numbers[0] * 40 + numbers[1]])
    for number in numbers[2:]:
        groups = [number & 0x7F]
        while number := number >> 7:
            groups.append(number & 0x7F | 0x80)
        content += bytes(reversed(groups))
    return bytes(content)


def request_bytes(request_id):
    """A GetRequest of SNMP version 1 for the state."""
    zero = _field(_INTEGER, b"\x00")
    question = _field(_SEQUENCE, _field(_OBJECT_ID, _object_id(STATUS_OID)) + _field(_NULL, b""))
    request = _field(_INTEGER, request_id.to_bytes(4, "big")) + zero + zero + _field(_SEQUENCE, question)
    return _field(_SEQUENCE, zero + _field(_OCTET_STRING, b"public") + _field(_GET_REQUEST, request))


def _read(data, tag):
    """The content of the first field, which has to have this tag, and what comes after it."""
    if len(data) < 2 or data[0] != tag:
        raise ValueError("Another field was expected.")
    length, start = data[1], 2
    if length & 0x80:
        size = length & 0x7F
        if not 1 <= size <= 2:
            raise ValueError("A length that doesn't fit into a packet.")
        length, start = int.from_bytes(data[2:2 + size], "big"), 2 + size
    if len(data) < start + length:
        raise ValueError("The packet is too short.")
    return data[start:start + length], data[start + length:]


def read_response(data, request_id):
    """The value in the answer to this request. Raises ValueError for anything else."""
    message, _ = _read(data, _SEQUENCE)
    _version, rest = _read(message, _INTEGER)
    _community, rest = _read(rest, _OCTET_STRING)
    response, _ = _read(rest, _GET_RESPONSE)
    answered, rest = _read(response, _INTEGER)
    error, rest = _read(rest, _INTEGER)
    _index, rest = _read(rest, _INTEGER)
    if int.from_bytes(answered, "big") != request_id or any(error):
        raise ValueError("Not the answer to this request.")
    values, _ = _read(rest, _SEQUENCE)
    first, _ = _read(values, _SEQUENCE)
    name, rest = _read(first, _OBJECT_ID)
    if name != _object_id(STATUS_OID):
        raise ValueError("The value of something else.")
    return _read(rest, _OCTET_STRING)[0]


def ask(address):
    """The bytes with the state of the printer at this IP address, or None if it doesn't tell."""
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    for _ in range(TRIES):
        # Positive in 4 bytes.
        request_id = secrets.randbelow(2**30) + 2**24
        until = time.monotonic() + TIMEOUT_SECONDS
        try:
            with socket.socket(family, socket.SOCK_DGRAM) as sock:
                # Connected, so only answers from this address and port arrive.
                sock.connect((address, PORT))
                sock.send(request_bytes(request_id))
                while (left := until - time.monotonic()) > 0:
                    sock.settimeout(left)
                    try:
                        return read_response(sock.recv(2048), request_id)
                    except ValueError:
                        continue
        except OSError:
            continue
    return None
