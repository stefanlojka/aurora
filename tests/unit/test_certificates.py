"""Reading when a server's certificate ends (backend/app/core/certificates.py)."""

from __future__ import annotations

import socket
import ssl
import subprocess
import threading
import time

import pytest

from app.core import certificates
from app.core.certificates import CertificateEnds, read_end


@pytest.fixture(scope="module")
def made(tmp_path_factory):
    """A certificate that no one trusts, for 20 days."""
    folder = tmp_path_factory.mktemp("certificate")
    subprocess.run(  # noqa: S603
        ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "20",  # noqa: S607
         "-subj", "/CN=other.example", "-keyout", str(folder / "key.pem"), "-out", str(folder / "ca.pem")],
        check=True, capture_output=True)
    return folder


@pytest.fixture
def server(made):
    """Starts a server that answers one connection: directly, or like PostgreSQL with `answer`."""
    listening = []

    def start(answer: bytes = b"") -> int:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(made / "ca.pem", made / "key.pem")
        sock = socket.create_server(("127.0.0.1", 0))
        listening.append(sock)

        def serve():
            try:
                connection, _ = sock.accept()
                if answer:
                    assert connection.recv(8) == certificates.SSL_REQUEST
                    connection.sendall(answer)
                context.wrap_socket(connection, server_side=True).close()
            except OSError:
                pass

        threading.Thread(target=serve, daemon=True).start()
        return sock.getsockname()[1]

    yield start
    for sock in listening:
        sock.close()


def days_left(address: str) -> float:
    return (read_end(address) - time.time()) / 86400


def test_it_reads_the_end_from_a_web_server_a_database_and_a_file(server, made):
    for address in (f"https://127.0.0.1:{server()}", f"postgresql://127.0.0.1:{server(b'S')}",
                    f"file://{made}/ca.pem"):
        assert 19.9 < days_left(address) <= 20, address


def test_a_database_without_encryption_has_none(server):
    with pytest.raises(OSError, match="no encryption"):
        read_end(f"postgresql://127.0.0.1:{server(b'N')}")


def test_a_server_that_is_down_keeps_its_last_value_and_is_asked_again_soon(monkeypatch):
    answers = iter([100.0, OSError("down"), 300.0])
    clock = [1000.0]

    def answer(_address):
        value = next(answers)
        if isinstance(value, Exception):
            raise value
        return value

    monkeypatch.setattr(certificates, "read_end", answer)
    monkeypatch.setattr(certificates.time, "monotonic", lambda: clock[0])
    ends = CertificateEnds()
    for later, expected in ((0, 100.0), (599, 100.0), (2, 100.0), (59, 100.0), (2, 300.0)):
        clock[0] += later
        assert ends.read(["https://minio:9000"]) == {"minio": expected}


def test_one_that_never_answered_is_left_out():
    assert CertificateEnds().read(["https://127.0.0.1:1", "file:///missing/ca.pem"]) == {}


def test_portless_and_duplicate_host_addresses_are_handled_safely(monkeypatch):
    seen = []

    def fake_read(address: str) -> float:
        seen.append(address)
        return 100.0 if "8443" in address else 200.0

    # Unsupported scheme raises ValueError (caught by CertificateEnds.read, never crashes /metrics).
    assert CertificateEnds().read(["http://example.com"]) == {}
    monkeypatch.setattr(certificates, "read_end", fake_read)
    ends = CertificateEnds().read(["https://localhost:8443", "https://localhost:9000"])
    assert ends == {"localhost:8443": 100.0, "localhost:9000": 200.0}
