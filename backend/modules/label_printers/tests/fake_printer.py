"""A PT-P900W made of two sockets: it reads the commands and turns them back into pictures.

It shares no code with the driver, so a mistake there can't hide here. Started on its own it is a printer for the
UI tests: python fake_printer.py <port> <port of the state> <directory for the pictures>
"""

import contextlib
import json
import socket
import struct
import sys
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image

PINS = 560
LEFT = {9: 219, 12: 197, 18: 155, 24: 112, 36: 45}
PRINTED = {9: 106, 12: 150, 18: 234, 24: 320, 36: 454}


@dataclass
class Page:
    image: Image.Image
    width_mm: int
    number: int
    half_cut: bool
    auto_cut: bool
    last: bool


@dataclass
class State:
    """What the printer says about itself, and how it behaves."""

    width_mm: int = 36
    kind: int = 0x01
    error_1: int = 0
    error_2: int = 0
    tells: bool = True
    # Breaks the connection after so many labels.
    hangs_up_after: int | None = None
    # Seconds before each label is read.
    slow: float = 0
    # Set once this many labels are printed: (error_1, error_2).
    error_after: tuple | None = None
    pages: list = field(default_factory=list)
    connections: int = 0
    questions: int = 0

    def status(self):
        data = bytearray(32)
        data[:6] = b"\x80\x20B0q0"
        data[8], data[9], data[10], data[11] = self.error_1, self.error_2, self.width_mm, self.kind
        return bytes(data)


class HangUpError(Exception):
    pass


def expect(fact, message):
    if not fact:
        raise AssertionError(message)


class Reader:
    """Reads the commands of one connection."""

    def __init__(self, connection, state, on_page):
        self.connection, self.state, self.on_page, self.buffer = connection, state, on_page, b""

    def take(self, count):
        while len(self.buffer) < count:
            data = self.connection.recv(65536)
            if not data:
                raise EOFError
            self.buffer += data
        data, self.buffer = self.buffer[:count], self.buffer[count:]
        return data

    def run(self):
        rows, info, mode, advanced = [], None, 0, 0
        while True:
            command = self.take(1)
            if command == b"\x00":
                continue
            if command == b"\x1b":
                kind = self.take(1)
                if kind == b"@":
                    rows, info = [], None
                    continue
                expect(kind == b"i", f"Unknown command {kind!r}")
                name = self.take(1)
                if name == b"z":
                    info = self.take(10)
                elif name == b"M":
                    mode = self.take(1)[0]
                elif name == b"K":
                    advanced = self.take(1)[0]
                elif name == b"d":
                    expect(self.take(2) == b"\x0e\x00", "Not what a PT-P900W is told.")
                else:
                    expect(name in (b"a", b"A"), f"Unknown command {name!r}")
                    expect(self.take(1) == b"\x01", "Not what a PT-P900W is told.")
            elif command == b"M":
                expect(self.take(1) == b"\x00", "Not what a PT-P900W is told.")
            elif command == b"G":
                expect(self.take(2) == b"\x46\x00", "Not what a PT-P900W is told.")
                rows.append(self.take(70))
            elif command in (b"\x0c", b"\x1a"):
                self.finish(rows, info, mode, advanced, last=command == b"\x1a")
                rows = []
            else:
                raise AssertionError(f"Unknown command {command!r}")

    def finish(self, rows, info, mode, advanced, last):
        if self.state.slow:
            time.sleep(self.state.slow)
        expect(int.from_bytes(info[4:8], "little") == len(rows) >= 57, "Not what a PT-P900W is told.")
        width = info[2]
        image = Image.new("1", (len(rows), PRINTED[width]), 1)
        for x, row in enumerate(rows):
            for pin in range(PINS):
                # The last bit is pin 0, the lower edge of the tape.
                if row[69 - pin // 8] >> pin % 8 & 1:
                    y = PRINTED[width] - 1 - (pin - LEFT[width])
                    expect(0 <= y < PRINTED[width], f"Pin {pin} is next to the tape.")
                    image.putpixel((x, y), 0)
        self.state.pages.append(Page(image, width, info[8], bool(advanced & 4), bool(mode & 0x40), last))
        self.on_page(self.state.pages[-1])
        if self.state.error_after and len(self.state.pages) >= self.state.error_after[0]:
            _, self.state.error_1, self.state.error_2 = self.state.error_after
        if len(self.state.pages) == self.state.hangs_up_after:
            raise HangUpError


class FakePrinter:
    def __init__(self, port=0, status_port=0, on_page=lambda page: None):
        self.state, self.on_page, self.problems = State(), on_page, []
        self.labels = socket.create_server(("127.0.0.1", port))
        # Everywhere: without root, macOS only gives low ports to such a socket.
        self.questions = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.questions.bind(("127.0.0.1" if status_port in range(1024, 65536) or not status_port else "", status_port))
        self.port, self.status_port = self.labels.getsockname()[1], self.questions.getsockname()[1]
        for work in (self._print, self._answer):
            threading.Thread(target=work, daemon=True).start()

    def close(self):
        for sock in (self.labels, self.questions):
            with contextlib.suppress(OSError):
                sock.shutdown(socket.SHUT_RDWR)
            sock.close()

    def _print(self):
        while True:
            try:
                connection, _ = self.labels.accept()
            except OSError:
                return
            self.state.connections += 1
            with connection:
                try:
                    Reader(connection, self.state, self.on_page).run()
                except EOFError:
                    pass
                except HangUpError:
                    # Closing with a reset, like a printer that is switched off.
                    connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                except (AssertionError, OSError) as error:
                    self.problems.append(error)

    def _answer(self):
        while True:
            try:
                question, sender = self.questions.recvfrom(2048)
            except OSError:
                return
            # No question. On Linux the shutdown in close() ends the wait like this.
            if not question:
                continue
            self.state.questions += 1
            if self.state.tells:
                self.questions.sendto(answer(question, self.state.status()), sender)


# The one question a printer gets, as SNMP tools send it: GetRequest, version 1, community "public".
QUESTION_NAME = bytes.fromhex("060e2b06010401930303030901060100")


def answer(question, value):
    """The GetResponse with the value, put together by hand."""
    start = question.index(b"\x04\x06public") + 8
    expect(question[start] == 0xA0, "Only questions.")
    # Its number comes first and has to be in the answer.
    request = question[start + 2:start + 4 + question[start + 3]]
    expect(QUESTION_NAME in question, "Another value.")

    def wrap(tag, *parts):
        content = b"".join(parts)
        return bytes([tag, len(content)]) + content

    values = wrap(0x30, wrap(0x30, QUESTION_NAME, wrap(0x04, value)))
    response = wrap(0xA2, request, b"\x02\x01\x00\x02\x01\x00", values)
    return wrap(0x30, b"\x02\x01\x00", b"\x04\x06public", response)


def main():
    port, status_port, folder = int(sys.argv[1]), int(sys.argv[2]), Path(sys.argv[3])
    folder.mkdir(parents=True, exist_ok=True)

    def store(page):
        number = len(printer.state.pages)
        page.image.save(folder / f"{number:03}.png")
        (folder / "printed.json").write_text(json.dumps({"labels": number}))

    printer = FakePrinter(port, status_port, store)
    settings = folder / "state.json"
    while True:
        # The tests change what the printer says by writing this file.
        if settings.exists():
            for key, value in json.loads(settings.read_text() or "{}").items():
                setattr(printer.state, key, value)
        time.sleep(0.2)


if __name__ == "__main__":
    main()
