import http.client
import ipaddress
import socket
import subprocess  # nosec B404
import threading
import time
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from ..guard import BlockedError, guarded, is_allowed
from .receivers import start_http


def networks(*values):
    return override_settings(NOTIFICATIONS_ALLOWED_NETWORKS=tuple(ipaddress.ip_network(value) for value in values))


@networks()
class AddressTests(SimpleTestCase):
    def test_only_public_addresses(self):
        for host in ("93.184.216.34", "2606:4700:4700::1111", "64:ff9b::5db8:d822"):
            self.assertTrue(is_allowed(host), host)
        for host in (
            "0.0.0.0",  # nosec B104
            "127.0.0.1", "10.1.2.3", "172.16.0.1", "192.168.1.5", "169.254.169.254", "100.64.0.1",
            "224.0.0.1", "255.255.255.255", "::1", "::", "fe80::1%en0", "fc00::1", "fec0::1", "ff02::1",
            "::ffff:127.0.0.1", "::ffff:192.168.1.5", "2002:7f00:1::", "2002:c0a8:105::", "64:ff9b::7f00:1",
            "localhost", "", None, b"/run/x.sock", "/run/x.sock",
        ):
            self.assertFalse(is_allowed(host), host)

    @networks("192.168.1.0/24", "fd00::/8")
    def test_a_named_network(self):
        self.assertTrue(is_allowed("192.168.1.5"))
        self.assertTrue(is_allowed("::ffff:192.168.1.5"))
        self.assertTrue(is_allowed("fd12::1"))
        self.assertFalse(is_allowed("192.168.2.5"))
        self.assertFalse(is_allowed("fe80::1"))

    def test_loopback_and_link_local_have_to_be_named(self):
        with networks("0.0.0.0/0", "::/0"):
            self.assertTrue(is_allowed("10.0.0.1"))
            for host in ("127.0.0.1", "169.254.169.254", "::1", "fe80::1"):
                self.assertFalse(is_allowed(host), host)
        with networks("127.0.0.0/8", "169.254.0.0/16", "::1/128"):
            for host in ("127.0.0.1", "169.254.169.254", "::1"):
                self.assertTrue(is_allowed(host), host)


@networks()
class GuardTests(SimpleTestCase):
    def post(self, port):
        connection = http.client.HTTPConnection("localhost", port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("POST", "/", b"x")
        return connection.getresponse().status

    def test_a_private_address_is_never_reached(self):
        server = start_http(self)
        with guarded(seconds=5) as guard, self.assertRaises(BlockedError):
            self.post(server.port)
        self.assertTrue(guard.blocked)
        self.assertEqual(server.requests, [])

    def test_nothing_is_checked_outside_of_the_block_or_in_other_threads(self):
        server = start_http(self)
        statuses = []
        other = threading.Thread(target=lambda: (inside.wait(5), statuses.append(self.post(server.port))))
        inside = threading.Event()
        other.start()
        with guarded(seconds=10):
            inside.set()
            while other.is_alive():
                time.sleep(0.01)
        self.assertEqual(statuses, [200])
        self.assertEqual(self.post(server.port), 200)

    def test_a_name_that_leads_to_a_private_address(self):
        server = start_http(self)
        answer = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", server.port))]
        with patch("socket.getaddrinfo", return_value=answer), guarded(seconds=5), self.assertRaises(BlockedError):
            http.client.HTTPConnection("public.example", server.port, timeout=5).request("POST", "/")
        self.assertEqual(server.requests, [])

    def test_udp_and_local_sockets(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp, guarded(seconds=5):
            with self.assertRaises(BlockedError):
                udp.sendto(b"x", ("127.0.0.1", 9))
            with self.assertRaises(BlockedError):
                udp.sendmsg([b"x"], [], 0, ("127.0.0.1", 9))
        with socket.socket(socket.AF_UNIX) as local, guarded(seconds=5), self.assertRaises(BlockedError):
            local.connect("/run/x.sock")

    def test_threads_and_processes_are_refused(self):
        with guarded(seconds=5):
            with self.assertRaises(BlockedError):
                threading.Thread(target=print).start()
            with self.assertRaises(BlockedError):
                subprocess.run(["true"], check=False)  # nosec

    def test_only_library_files_can_be_opened(self):
        with guarded(seconds=5) as guard:
            with open(ipaddress.__file__) as file:
                self.assertTrue(file.read(1))
            self.assertFalse(guard.blocked)
            for path in ("/etc/passwd", b"/etc/passwd", __file__, Path(ipaddress.__file__).parent / "../../etc/passwd"):
                with self.assertRaises(BlockedError):
                    open(path)  # noqa: SIM115
            self.assertTrue(guard.blocked)

    def test_a_slow_receiver_is_cut_off(self):
        server = start_http(self, "drip")
        started = time.monotonic()
        with guarded(seconds=0.5, check_addresses=False) as guard:
            with self.assertRaises((OSError, http.client.HTTPException)):
                self.post(server.port)
            # Nothing new can be started after that.
            with self.assertRaises(TimeoutError):
                self.post(server.port)
        self.assertTrue(guard.timed_out)
        self.assertLess(time.monotonic() - started, 5)
