"""Local receivers for the tests. Nothing here leaves the machine."""

import http.server
import socketserver
import threading
import time


class _Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    block_on_close = False


def _start(test, handler, **attributes):
    server = _Server(("127.0.0.1", 0), handler)
    for name, value in attributes.items():
        setattr(server, name, value)
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    test.addCleanup(server.server_close)
    test.addCleanup(server.shutdown)
    server.port = server.server_address[1]
    return server


class _HTTPHandler(http.server.BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.requests.append((self.path, dict(self.headers), body))
        answer = self.server.answers.pop(0) if self.server.answers else 200
        if answer == "drip":
            # One byte at a time, so a timeout between two bytes never runs out.
            try:
                for _ in range(300):
                    self.wfile.write(b"H")
                    time.sleep(0.05)
            except OSError:
                return
        status, headers = answer if isinstance(answer, tuple) else (answer, {})
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()

    do_GET = do_PUT = do_POST

    def log_message(self, *args):
        pass


def start_http(test, *answers):
    """Answers are a status, (status, headers) or "drip". After the last one it says 200."""
    return _start(test, _HTTPHandler, answers=list(answers), requests=[])


class _SMTPHandler(socketserver.StreamRequestHandler):
    def reply(self, text):
        self.wfile.write(text.encode() + b"\r\n")

    def handle(self):
        self.reply("220 test")
        while line := self.rfile.readline().decode().strip():
            command = line.split()[0].upper()
            if command == "EHLO":
                self.reply("250-test\r\n250 AUTH PLAIN" if self.server.wrong_login else "250 test")
            elif command == "AUTH":
                self.reply("535 wrong password")
            elif command == "RCPT" and self.server.answers:
                self.reply(self.server.answers.pop(0))
            elif command == "DATA":
                self.reply("354 go on")
                lines = []
                while (data := self.rfile.readline()) != b".\r\n":
                    lines.append(data)
                self.server.messages.append(b"".join(lines))
                self.reply("250 taken")
            elif command == "QUIT":
                return self.reply("221 bye")
            else:
                self.reply("250 ok")


def start_smtp(test, *answers, wrong_login=False):
    """Answers are replies to RCPT TO, like "550 unknown". After the last one it takes everything."""
    return _start(test, _SMTPHandler, answers=list(answers), messages=[], wrong_login=wrong_login)
