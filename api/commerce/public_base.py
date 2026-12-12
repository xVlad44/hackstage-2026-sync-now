"""The address a phone can open: the base of every QR code and of the licence page's printed link.

`SYNC_NOW_PUBLIC_BASE` wins when it is set (for example "http://192.168.1.20:8000"). Otherwise the request's own
base is used, except when it is the laptop itself (localhost, 127.0.0.1, ::1): a juror's phone cannot open that,
so this machine's LAN address takes its place, with the request's scheme and port. The LAN address is found
without sending anything: a UDP socket is "connected" to a private address (UDP sends no packet on connect) and
its own address is read back. When that fails the request's base is kept.

    .venv/bin/python -m api.commerce.public_base 8000     prints the phone address scripts/dev.sh shows
"""
from __future__ import annotations

import os
import socket
import sys
from urllib.parse import urlsplit, urlunsplit

PUBLIC_BASE_ENV = "SYNC_NOW_PUBLIC_BASE"
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
# Private addresses to "connect" to. Nothing is sent: only the route the system would pick is read back.
_PROBES = ("10.255.255.255", "192.168.255.255", "172.31.255.255")


def lan_address() -> str | None:
    """This machine's IPv4 address on the local network, or None. Sends no packet."""
    for probe in _PROBES:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect((probe, 9))
                ip = s.getsockname()[0]
        except OSError:
            continue
        if ip and not ip.startswith("127.") and ip != "0.0.0.0":
            return ip
    return None


def _is_loopback(host: str | None) -> bool:
    host = (host or "").strip("[]").lower()
    return host in LOOPBACK_HOSTS or host.startswith("127.")


def _env_base() -> str | None:
    value = (os.environ.get(PUBLIC_BASE_ENV) or "").strip()
    if not value:
        return None
    if "://" not in value:
        value = "http://" + value
    return value.rstrip("/")


def public_base(request_base: str) -> str:
    """The base URL (no trailing slash) a phone can open, from the request's base URL."""
    env = _env_base()
    if env:
        return env
    base = (request_base or "").rstrip("/")
    parts = urlsplit(base)
    if not _is_loopback(parts.hostname):
        return base
    ip = lan_address()
    if not ip:
        return base
    netloc = ip + (f":{parts.port}" if parts.port else "")
    return urlunsplit((parts.scheme or "http", netloc, parts.path.rstrip("/"), "", "")).rstrip("/")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    port = args[0] if args else "8000"
    print(public_base(f"http://localhost:{port}"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
