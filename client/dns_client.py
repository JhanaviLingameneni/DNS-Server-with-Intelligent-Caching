"""Command-line DNS client for the caching DNS server."""

import argparse
import socket
import time

import dns.exception
import dns.message
import dns.rcode
import dns.rdatatype


def query_dns(domain, record_type="A", host="127.0.0.1",
              port=8053, timeout=5.0):
    """Send a DNS query and return the response and latency in ms."""

    query = dns.message.make_query(domain, record_type)
    query_bytes = query.to_wire()

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.connect((host, port))

        start = time.perf_counter()

        sock.send(query_bytes)
        response_bytes = sock.recv(65535)

        latency = (time.perf_counter() - start) * 1000

    response = dns.message.from_wire(response_bytes)

    if not query.is_response(response):
        raise ValueError("DNS response does not match the query")

    return response, latency


def display_response(response, latency):
    """Display DNS response details."""

    print("\n========== DNS RESPONSE ==========")
    print(f"Transaction ID : {response.id}")
    print(f"Status         : {dns.rcode.to_text(response.rcode())}")
    print(f"Response time  : {latency:.3f} ms")

    print("\nAnswer section:")

    if not response.answer:
        print("No answer records returned.")

    for rrset in response.answer:
        print(f"\nDomain : {rrset.name}")
        print(f"Type   : {dns.rdatatype.to_text(rrset.rdtype)}")
        print(f"TTL    : {rrset.ttl} seconds")

        for record in rrset:
            print(f"Value  : {record.to_text()}")

    print("\n==================================")


def main():
    """Parse command-line arguments and execute a DNS query."""

    parser = argparse.ArgumentParser(
        description="DNS client for the intelligent caching server"
    )

    parser.add_argument("domain", help="Domain name to resolve")
    parser.add_argument("--type", default="A", choices=["A", "AAAA"])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8053)
    parser.add_argument("--timeout", type=float, default=5.0)

    args = parser.parse_args()

    try:
        response, latency = query_dns(
            args.domain,
            args.type,
            args.host,
            args.port,
            args.timeout,
        )

        display_response(response, latency)

    except socket.timeout:
        print("Error: DNS request timed out.")
        return 1

    except (OSError, ValueError, dns.exception.DNSException) as exc:
        print(f"Error: {exc}")
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())