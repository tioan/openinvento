"""Keeps messages to addresses that people entered away from the server's own network.

The check sits where a connection is opened, on the address that is really used. So it also covers
redirects, DNS answers that change between two lookups, and libraries that open their own
connections. It is an audit hook of Python, which can't be removed again, so it does nothing outside
of guarded().

The same goes for files: some services take the path of a template in their URL and would send the
content of any file on the server. Only the files of Python and its packages can be opened.

It only sees the thread that called guarded(). Starting a thread or a process in there is refused,
because it would escape the check.
"""

import contextlib
import ipaddress
import os
import socket
import sys
import sysconfig
import threading
from functools import cache
from importlib.util import find_spec
from pathlib import Path

from django.conf import settings

_NAT64 = ipaddress.ip_network("64:ff9b::/96")
_ADDRESS_EVENTS = {"socket.connect", "socket.sendto", "socket.sendmsg"}
_ESCAPE_EVENTS = {
    "_thread.start_new_thread", "_thread.start_joinable_thread", "subprocess.Popen", "os.system", "os.posix_spawn",
    "os.exec", "os.fork", "os.forkpty", "pty.spawn",
}

_local = threading.local()
_install_lock = threading.Lock()
_installed = False


class BlockedError(PermissionError):
    """An address that messages may not go to."""


class Guard:
    """What happened inside one guarded() block."""

    def __init__(self, check_addresses):
        self.check_addresses = check_addresses
        self.blocked = False
        self.timed_out = False
        self._sockets = []
        self._lock = threading.Lock()

    def _connecting(self, sock):
        # A duplicate, because the library may close its socket at any time and the number of a closed
        # one is used again for something else.
        with self._lock:
            if self.timed_out:
                raise TimeoutError("The time for this message is over.")
            with contextlib.suppress(OSError):
                self._sockets.append(socket.socket(fileno=os.dup(sock.fileno())))

    def _abort(self):
        """Break all connections, whatever the library is waiting for."""
        with self._lock:
            self.timed_out = True
            for sock in self._sockets:
                with contextlib.suppress(OSError):
                    sock.shutdown(socket.SHUT_RDWR)

    def _close(self):
        with self._lock:
            for sock in self._sockets:
                sock.close()
            self._sockets.clear()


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


def is_allowed(host):
    """Whether messages may go to this IP address."""
    try:
        address = _embedded_ipv4(ipaddress.ip_address(host.split("%")[0]))
    except (AttributeError, TypeError, ValueError):
        return False
    for network in settings.NOTIFICATIONS_ALLOWED_NETWORKS:
        if network.version != address.version or address not in network:
            continue
        # The server itself and the metadata service of cloud providers have to be named on purpose. A
        # wide network like 10.0.0.0/8 or 0.0.0.0/0 doesn't include them by accident.
        if (address.is_loopback and not network.is_loopback) or (address.is_link_local and not network.is_link_local):
            continue
        return True
    return address.is_global and not (
        address.is_multicast or address.is_reserved or getattr(address, "is_site_local", False)
    )


@cache
def _library_directories():
    directories = {Path(sysconfig.get_path(name)) for name in ("stdlib", "platstdlib", "purelib", "platlib")}
    for package in ("apprise", "certifi"):
        directories.add(Path(find_spec(package).origin).parent)
    return tuple(directory.resolve() for directory in directories)


def _may_open(path):
    if isinstance(path, int):
        # An already open file, like a socket that is read as a file.
        return True
    path = Path(os.fsdecode(path)).resolve()
    return any(path.is_relative_to(directory) for directory in _library_directories())


def _audit(event, args):
    guard = getattr(_local, "guard", None)
    if guard is None:
        return
    if event in _ADDRESS_EVENTS:
        sock, address = args[0], args[1]
        if event == "socket.connect":
            guard._connecting(sock)
        # Local sockets have a path as their address, and is_allowed() refuses anything but an IP address.
        if guard.check_addresses and not is_allowed(address[0] if isinstance(address, tuple) else None):
            guard.blocked = True
            raise BlockedError("Messages may not go to this address.")
    elif guard.check_addresses and event == "open" and not _may_open(args[0]):
        # requests looks for a login in ~/.netrc on its own and goes on without it. Everything else was
        # asked for by the URL.
        if os.path.basename(os.fsdecode(args[0])) not in {".netrc", "_netrc"}:
            guard.blocked = True
        raise BlockedError("Files can't be sent.")
    elif guard.check_addresses and event in _ESCAPE_EVENTS:
        guard.blocked = True
        raise BlockedError("Not possible while sending a message.")


def _install():
    global _installed
    with _install_lock:
        if not _installed:
            sys.addaudithook(_audit)
            _installed = True


@contextlib.contextmanager
def guarded(*, seconds, check_addresses=True):
    """Everything this thread connects to in the block is checked, and cut off after the given time.

    The time limit is needed as well as the timeouts of the libraries: those start again with every
    byte that arrives, so a slow receiver could hold a thread for hours.
    """
    _install()
    # Looks for packages, which must not happen inside the hook.
    _library_directories()
    guard = Guard(check_addresses)
    timer = threading.Timer(seconds, guard._abort)
    timer.daemon = True
    timer.start()
    _local.guard = guard
    try:
        yield guard
    finally:
        _local.guard = None
        timer.cancel()
        guard._close()
