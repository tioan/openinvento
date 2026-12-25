import ipaddress
import socket
from unittest.mock import patch

from django.test import SimpleTestCase, override_settings

from ..addresses import is_allowed, resolve
from ..problems import PrintProblem


def networks(*values):
    return override_settings(LABEL_PRINTERS_ALLOWED_NETWORKS=tuple(map(ipaddress.ip_network, values)))


def names(*addresses):
    """A name server that gives these answers one after the other."""
    answers = [[(socket.AF_INET, socket.SOCK_STREAM, 6, "", (address, 0))] for address in addresses]
    return patch("modules.label_printers.addresses.socket.getaddrinfo", side_effect=answers)


@networks()
class AddressTests(SimpleTestCase):
    def test_private_networks(self):
        for address in ("10.1.2.3", "172.31.0.9", "192.168.20.7", "fd12::7", "::ffff:192.168.20.7"):
            self.assertTrue(is_allowed(address), address)

    def test_everything_else(self):
        for address in (
            "8.8.8.8", "2606:4700::1111", "127.0.0.1", "::1", "::ffff:127.0.0.1", str(ipaddress.IPv4Address(0)), "::", "169.254.169.254",
            "fe80::1", "fe80::1%en0", "::ffff:169.254.169.254", "64:ff9b::a9fe:a9fe", "2002:7f00:1::", "224.0.0.251",
            "ff02::fb", "255.255.255.255", "100.64.0.1", "172.32.0.1", "printer", "",
        ):
            self.assertFalse(is_allowed(address), address)

    def test_the_server_itself(self):
        with patch("modules.label_printers.addresses.socket.socket") as sock:
            sock.return_value.__enter__.return_value.getsockname.return_value = ("192.168.20.2", 1)
            self.assertFalse(is_allowed("192.168.20.2"))
            self.assertTrue(is_allowed("192.168.20.7"))

    def test_named_networks_replace_the_private_ones(self):
        with networks("192.168.20.0/24", "203.0.113.0/24"):
            self.assertTrue(is_allowed("192.168.20.7") and is_allowed("203.0.113.5"))
            self.assertFalse(is_allowed("192.168.21.7") or is_allowed("10.1.2.3"))
        with networks("0.0.0.0/0"):
            self.assertTrue(is_allowed("8.8.8.8"))
            self.assertFalse(is_allowed("127.0.0.1") or is_allowed("169.254.169.254") or is_allowed("224.0.0.1"))
        with networks("127.0.0.0/8"):
            self.assertTrue(is_allowed("127.0.0.1"))

    def test_a_name_that_changes_its_address(self):
        with names("192.168.20.7", "127.0.0.1"):
            # Looked up once, and the connection goes to what comes back here.
            self.assertEqual(resolve("printer.lan"), "192.168.20.7")
            with self.assertRaises(PrintProblem) as caught:
                resolve("printer.lan")
        self.assertEqual(caught.exception.code, "address_refused")

    def test_other_ways_to_write_the_own_server(self):
        for host in ("127.1", "2130706433", "0x7f000001", "localhost"):
            with self.subTest(host=host), self.assertRaises(PrintProblem):
                resolve(host)

    def test_no_such_name(self):
        for host in ("nowhere.invalid", "a" * 70, "ä..b"):
            with self.assertRaises(PrintProblem) as caught:
                resolve(host)
            self.assertEqual(caught.exception.code, "unknown_host")
