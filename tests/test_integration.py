"""End-to-end integration tests for the DNS caching service."""

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import dns.message
import dns.rcode
import dns.rrset
import pytest

from client.dns_client import query_dns
from resolver.dns_forwarder import DNSResolver
from server.dns_server import DNSServer


class LocalUpstream:
    """Controlled upstream DNS server for repeatable experiments."""

    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self.requests = 0
        self.running = threading.Event()
        self.running.set()

        self.thread = threading.Thread(
            target=self.serve,
            daemon=True,
        )
        self.thread.start()

    def serve(self):
        """Receive queries and return deterministic DNS responses."""

        while self.running.is_set():
            try:
                data, address = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break

            self.requests += 1

            request = dns.message.from_wire(data)
            response = dns.message.make_response(request)
            question = request.question[0]

            name = question.name.to_text()

            if name == "missing.test.":
                response.set_rcode(dns.rcode.NXDOMAIN)

            elif name == "timeout.test.":
                continue

            else:
                record_type = question.rdtype

                value = (
                    "192.0.2.10"
                    if record_type == dns.rdatatype.A
                    else "2001:db8::10"
                )

                ttl = 2 if name == "expiry.test." else 60

                response.answer.append(
                    dns.rrset.from_text(
                        name,
                        ttl,
                        "IN",
                        record_type,
                        value,
                    )
                )

            self.sock.sendto(response.to_wire(), address)

    def stop(self):
        """Stop the local upstream server."""

        self.running.clear()
        self.thread.join(timeout=1)
        self.sock.close()


@pytest.fixture
def dns_system():
    """Start the complete DNS service on available local ports."""

    upstream = LocalUpstream()

    resolver = DNSResolver(
        upstream_host="127.0.0.1",
        upstream_port=upstream.port,
        timeout=0.5,
    )

    server = DNSServer(
        resolver=resolver,
        host="127.0.0.1",
        port=0,
        workers=8,
    )

    server.start()

    thread = threading.Thread(
        target=server.serve_forever,
        daemon=True,
    )
    thread.start()

    yield server, resolver, upstream

    server.stop()
    thread.join(timeout=2)
    upstream.stop()


def test_ipv4_resolution(dns_system):
    """Verify complete IPv4 resolution."""

    server, _, _ = dns_system

    response, latency = query_dns(
        "example.test",
        port=server.port,
    )

    assert response.rcode() == dns.rcode.NOERROR
    assert response.answer[0][0].to_text() == "192.0.2.10"
    assert latency >= 0


def test_ipv6_resolution(dns_system):
    """Verify complete IPv6 resolution."""

    server, _, _ = dns_system

    response, _ = query_dns(
        "example.test",
        "AAAA",
        port=server.port,
    )

    assert response.rcode() == dns.rcode.NOERROR
    assert response.answer[0][0].to_text() == "2001:db8::10"


def test_cache_avoids_upstream_request(dns_system):
    """Verify that repeated queries do not contact upstream."""

    server, _, upstream = dns_system

    query_dns("cache.test", port=server.port)
    assert upstream.requests == 1

    for _ in range(5):
        response, _ = query_dns(
            "cache.test",
            port=server.port,
        )
        assert response.rcode() == dns.rcode.NOERROR

    assert upstream.requests == 1


def test_separate_record_types(dns_system):
    """Verify that A and AAAA records are cached separately."""

    server, _, upstream = dns_system

    query_dns("example.test", "A", port=server.port)
    query_dns("example.test", "AAAA", port=server.port)

    assert upstream.requests == 2

    query_dns("example.test", "A", port=server.port)
    query_dns("example.test", "AAAA", port=server.port)

    assert upstream.requests == 2


def test_nonexistent_domain(dns_system):
    """Verify NXDOMAIN response handling."""

    server, _, _ = dns_system

    response, _ = query_dns(
        "missing.test",
        port=server.port,
    )

    assert response.rcode() == dns.rcode.NXDOMAIN


def test_unsupported_record_type(dns_system):
    """Verify unsupported DNS query handling."""

    server, _, _ = dns_system

    response, _ = query_dns(
        "example.test",
        "MX",
        port=server.port,
    )

    assert response.rcode() == dns.rcode.NOTIMP


def test_upstream_timeout(dns_system):
    """Verify graceful handling of upstream failure."""

    server, _, _ = dns_system

    response, _ = query_dns(
        "timeout.test",
        port=server.port,
    )

    assert response.rcode() == dns.rcode.SERVFAIL


def test_ttl_expiration(dns_system):
    """Verify expired records trigger another upstream lookup."""

    server, _, upstream = dns_system

    query_dns("expiry.test", port=server.port)
    assert upstream.requests == 1

    query_dns("expiry.test", port=server.port)
    assert upstream.requests == 1

    time.sleep(2.2)

    response, _ = query_dns(
        "expiry.test",
        port=server.port,
    )

    assert response.rcode() == dns.rcode.NOERROR
    assert upstream.requests == 2


def test_concurrent_clients(dns_system):
    """Verify simultaneous DNS requests are handled correctly."""

    server, _, upstream = dns_system

    query_dns("concurrent.test", port=server.port)

    def send_query(_):
        response, _ = query_dns(
            "concurrent.test",
            port=server.port,
        )

        return (
            response.rcode() == dns.rcode.NOERROR
            and response.answer[0][0].to_text() == "192.0.2.10"
        )

    with ThreadPoolExecutor(max_workers=10) as executor:
        results = list(executor.map(send_query, range(50)))

    assert all(results)
    assert upstream.requests == 1