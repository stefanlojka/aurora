"""When the certificates of AURORA's servers end (docs/security/internal-tls.md).

Asks each server for the certificate it shows now, not for the file with a newer one: a server uses
a renewed certificate only after a restart. Nothing is checked or sent here, so it also works for a
certificate that has ended or that comes from an authority this process doesn't know.
"""

from __future__ import annotations

import logging
import socket
import ssl
import threading
import time
from datetime import UTC
from pathlib import Path
from urllib.parse import urlsplit

from cryptography import x509

log = logging.getLogger(__name__)

LOOK_AGAIN_SECONDS = 600
AFTER_A_FAILURE_SECONDS = 60  # the API starts before the web server
TIMEOUT_SECONDS = 1.0  # the answer to Prometheus waits for this
# How a PostgreSQL client asks for encryption: the message's length and a fixed number.
SSL_REQUEST = (8).to_bytes(4, "big") + (80877103).to_bytes(4, "big")


DEFAULT_PORTS = {"https": 443, "postgresql": 5432}


def read_end(address: str) -> float:
    """The end of the certificate at postgresql://host[:port], https://host[:port] or file:///path."""
    url = urlsplit(address)
    if url.scheme == "file":
        return _end(x509.load_pem_x509_certificate(Path(url.path).read_bytes()))
    if url.scheme not in DEFAULT_PORTS or not url.hostname:
        raise ValueError(f"unsupported certificate address: {address!r}")
    port = url.port or DEFAULT_PORTS[url.scheme]
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    with socket.create_connection((url.hostname, port), TIMEOUT_SECONDS) as plain:
        if url.scheme == "postgresql":
            plain.sendall(SSL_REQUEST)
            if plain.recv(1) != b"S":
                raise OSError("the database offers no encryption")
        with context.wrap_socket(plain, server_hostname=url.hostname) as connection:
            return _end(x509.load_der_x509_certificate(connection.getpeercert(binary_form=True) or b""))


def _end(certificate: x509.Certificate) -> float:
    return certificate.not_valid_after_utc.astimezone(UTC).timestamp()


class CertificateEnds:
    """Remembers what it read for ten minutes. A server that doesn't answer keeps its last value:
    other alerts say that it is down."""

    def __init__(self) -> None:
        self._ends: dict[str, float] = {}
        self._next_look: dict[str, float] = {}
        self._lock = threading.Lock()

    def read(self, addresses: list[str]) -> dict[str, float]:
        """Server name (for a file: its name without the ending) -> the end, as a Unix timestamp."""
        with self._lock:
            for address in addresses:
                if time.monotonic() < self._next_look.get(address, 0):
                    continue
                self._next_look[address] = time.monotonic() + LOOK_AGAIN_SECONDS
                try:
                    self._ends[address] = read_end(address)
                except (OSError, ValueError) as exc:
                    self._next_look[address] = time.monotonic() + AFTER_A_FAILURE_SECONDS
                    log.warning("certificate not read", extra={"address": address, "error": str(exc)})
            hosts = [urlsplit(a).hostname for a in addresses if urlsplit(a).hostname]
            duplicate_hosts = {h for h in hosts if hosts.count(h) > 1}

            def _label(addr: str) -> str:
                u = urlsplit(addr)
                if not u.hostname:
                    return Path(u.path).stem
                if u.hostname in duplicate_hosts:
                    return f"{u.hostname}:{u.port or DEFAULT_PORTS.get(u.scheme, '')}"
                return u.hostname

            return {_label(a): end for a, end in self._ends.items() if a in addresses}


certificate_ends = CertificateEnds()
