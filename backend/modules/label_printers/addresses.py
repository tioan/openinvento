"""Which addresses the server may connect to for a printer.

Printers are in the own network, so unlike for notifications, private addresses are what is allowed. The host is
looked up once and the connection goes to exactly the address that was checked, so a DNS answer that changes
doesn't help anybody.
"""

import ipaddress
import socket

from django.conf import settings

from .problems import ADDRESS_REFUSED, UNKNOWN_HOST, PrintProblem

PRIVATE_NETWORKS = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")))
_NAT64 = ipaddress.ip_network("64:ff9b::/96")


def _embedded_ipv4(address):
    """The IPv4 address that an IPv6 address leads to, or the address itself."""
    if address.version == 6:
        if address.ipv4_mapped:
            return address.ipv4_mapped
        if address.sixtofour:
            return address.sixtofour
        if address in _NAT64:
            return ipaddress.IPv4Address(int(address) & 0xFFFFFFFF)
    return address


def _is_own(address):
    """Whether this is an address of the server itself. Connecting a UDP socket sends nothing."""
    family = socket.AF_INET6 if address.version == 6 else socket.AF_INET
    with socket.socket(family, socket.SOCK_DGRAM) as sock:
        try:
            sock.connect((str(address), 9))
            return ipaddress.ip_address(sock.getsockname()[0].split("%")[0]) == address
        except OSError:
            # No way there, so the connection fails as well.
            return False


def is_allowed(value):
    """Whether a printer may have this IP address."""
    try:
        address = _embedded_ipv4(ipaddress.ip_address(value))
    except ValueError:
        return False
    if getattr(address, "scope_id", None) or address.is_unspecified or address.is_multicast:
        return False
    for network in settings.LABEL_PRINTERS_ALLOWED_NETWORKS or PRIVATE_NETWORKS:
        if network.version != address.version or address not in network:
            continue
        # A wide network like 0.0.0.0/0 doesn't include these by accident. They have to be named on purpose.
        if address.is_loopback or address.is_link_local:
            if (address.is_loopback and network.is_loopback) or (address.is_link_local and network.is_link_local):
                return True
            continue
        return not _is_own(address)
    return False


def resolve(host):
    """The IP address to connect to. Raises PrintProblem if there is none or none that is allowed."""
    try:
        found = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError):
        raise PrintProblem(UNKNOWN_HOST) from None
    for *_, address in found:
        if is_allowed(address[0]):
            return address[0]
    raise PrintProblem(ADDRESS_REFUSED)
