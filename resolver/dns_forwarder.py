
import socket
import threading

import dns.flags
import dns.message
import dns.opcode
import dns.rdataclass
import dns.rdatatype

from resolver.dns_cache import DNSCache
from resolver.prefetcher import DNSPrefetcher
from resolver.request_coalescer import RequestCoalescer


class DNSResolver:
    def __init__(
        self,
        upstream_host="8.8.8.8",
        upstream_port=53,
        timeout=2.0,
        prefetch_enabled=False,
        prefetch_min_hits=5,
        prefetch_threshold=0.20,
        prefetch_workers=2,
        coalesce=True,
    ):
        self.upstream_host = upstream_host
        self.upstream_port = upstream_port
        self.timeout = timeout
        self.cache = DNSCache()

        # Request coalescing for concurrent foreground cache misses.
        self.coalesce = coalesce
        self.coalescer = RequestCoalescer(
            wait_timeout=timeout + 1.0
        )
        self._upstream_queries = 0
        self._counter_lock = threading.Lock()

        self.prefetcher = (
            DNSPrefetcher(
                min_hits=prefetch_min_hits,
                ttl_threshold=prefetch_threshold,
                workers=prefetch_workers,
            )
            if prefetch_enabled
            else None
        )

    def resolve(self, query: bytes) -> bytes:
        """Resolve a DNS query using the cache or upstream DNS server."""

        # Parse and validate the incoming query.
        try:
            request = dns.message.from_wire(query)
        except Exception as exc:
            raise ValueError("Invalid DNS query") from exc

        if request.flags & dns.flags.QR:
            raise ValueError("Expected a DNS query, received a response")

        if request.opcode() != dns.opcode.QUERY:
            raise ValueError("Unsupported DNS opcode")

        if len(request.question) != 1:
            raise ValueError("Exactly one DNS question is required")

        question = request.question[0]

        if question.rdclass != dns.rdataclass.IN:
            raise ValueError("Only IN class queries are supported")

        if question.rdtype not in (
            dns.rdatatype.A,
            dns.rdatatype.AAAA,
        ):
            raise ValueError("Only A and AAAA queries are supported")

        # Build a unique cache key for this DNS question.
        key = (
            question.name.canonicalize().to_text(),
            question.rdtype,
            question.rdclass,
        )

        # Check the cache first.
        cached_response = self.cache.get(key, request.id)

        if cached_response is not None:
            if self.prefetcher is not None:
                metadata = self.cache.get_metadata(key)

                if metadata is not None:
                    self.prefetcher.observe(
                        key,
                        metadata["remaining_ttl"],
                        metadata["original_ttl"],
                        lambda: self._refresh_cached_record(
                            key,
                            metadata["generation"],
                        ),
                    )

            return cached_response

        if not self.coalesce:
            return self._fetch_and_cache(query, request, key)

        response, is_leader = self.coalescer.run(
            key,
            lambda: self._fetch_and_cache(
                query, request, key, recheck=True
            ),
        )

        if is_leader:
            return response

        return self._rewrite_for_request(response, request)

    def _fetch_and_cache(self, query, request, key, recheck=False):
        """Resolve a foreground miss and cache eligible answers."""
        if recheck:
            metadata = self.cache.get_metadata(key)
            if metadata is not None:
                cached = self.cache.get(key, request.id)
                if cached is not None:
                    return self._rewrite_for_request(cached, request)

        response = self._query_upstream(query, request)
        self.cache.put(key, response)
        return response

    @staticmethod
    def _rewrite_for_request(response_bytes, request):
        """Preserve each client's transaction ID and question."""
        response = dns.message.from_wire(response_bytes)
        response.id = request.id
        response.question = list(request.question)
        return response.to_wire()

    def _query_upstream(self, query, request):
        """Send a DNS query upstream and validate its response."""

        with self._counter_lock:
            self._upstream_queries += 1

        # Forward the query to the upstream DNS server.
        try:
            with socket.socket(
                socket.AF_INET,
                socket.SOCK_DGRAM,
            ) as sock:
                sock.settimeout(self.timeout)
                sock.sendto(
                    query,
                    (self.upstream_host, self.upstream_port),
                )

                response, _ = sock.recvfrom(4096)

        except socket.timeout as exc:
            raise TimeoutError("Upstream DNS server timed out") from exc

        except OSError as exc:
            raise ConnectionError(
                f"Could not contact upstream DNS server: {exc}"
            ) from exc

        # Parse and validate the upstream response.
        try:
            answer = dns.message.from_wire(response)
        except Exception as exc:
            raise ValueError("Invalid response from upstream DNS server") from exc

        if not answer.flags & dns.flags.QR:
            raise ValueError("Upstream packet is not a DNS response")

        if answer.id != request.id:
            raise ValueError("Upstream transaction ID mismatch")

        if answer.question != request.question:
            raise ValueError("Upstream question does not match the query")

        if answer.opcode() != dns.opcode.QUERY:
            raise ValueError("Unexpected upstream DNS opcode")

        if answer.flags & dns.flags.TC:
            raise ValueError("Upstream response was truncated")

        return response

    def _refresh_cached_record(self, key, expected_generation):
        """Fetch a fresh DNS response in a background worker."""
        metadata = self.cache.get_metadata(key)

        if metadata is None:
            return False

        if metadata["generation"] != expected_generation:
            return False

        name, rdtype, rdclass = key

        request = dns.message.make_query(
            name,
            rdtype,
            rdclass,
        )

        response = self._query_upstream(
            request.to_wire(),
            request,
        )

        return self.cache.refresh_if_current(
            key,
            response,
            expected_generation,
        )

    def stats(self):
        """Return cache statistics."""
        stats = self.cache.stats()

        with self._counter_lock:
            stats["upstream_queries"] = self._upstream_queries

        stats.update(self.coalescer.stats())

        if self.prefetcher is not None:
            stats.update(self.prefetcher.stats())

        return stats

    def close(self):
        """Shut down background prefetch workers."""
        if self.prefetcher is not None:
            self.prefetcher.close()
