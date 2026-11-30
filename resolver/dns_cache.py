
import threading
import time
from collections import OrderedDict
import dns.message
import dns.rcode


class DNSCache:
    def __init__(self, max_entries=1000):
        if max_entries <= 0:
            raise ValueError("max_entries must be positive")

        self._cache = OrderedDict()
        self._max_entries = max_entries
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0
        self._evictions = 0
        self._generation = 0

    def _cleanup_expired(self):
        """Remove all expired cache entries."""
        now = time.monotonic()

        expired_keys = [
            key
            for key, (_, stored_at, original_ttl, _) in self._cache.items()
            if now - stored_at >= original_ttl
        ]

        for key in expired_keys:
            del self._cache[key]

    def get(self, key, query_id):
        """Return a cached response with updated TTLs and transaction ID."""
        with self._lock:
            entry = self._cache.get(key)

            if entry is None:
                self._misses += 1
                return None

            response_bytes, stored_at, original_ttl, _ = entry
            elapsed = time.monotonic() - stored_at

            if elapsed >= original_ttl:
                del self._cache[key]
                self._misses += 1
                return None

            elapsed_seconds = int(elapsed)

            response = dns.message.from_wire(response_bytes)

            # Update every resource record set's remaining TTL.
            for section in (
                response.answer,
                response.authority,
                response.additional,
            ):
                for rrset in section:
                    rrset.ttl = max(0, rrset.ttl - elapsed_seconds)

            # The cached response must use the current query's ID.
            response.id = query_id

            # Mark this entry as recently used.
            self._cache.move_to_end(key)
            self._hits += 1
            return response.to_wire()

    def put(self, key, response_bytes):
        """Store an eligible successful DNS response."""
        try:
            response = dns.message.from_wire(response_bytes)

            # Do not cache errors, NXDOMAIN, or responses without answers.
            if response.rcode() != dns.rcode.NOERROR:
                return

            if not response.answer:
                return

            ttl_values = [rrset.ttl for rrset in response.answer]

            if not ttl_values:
                return

            original_ttl = min(ttl_values)

            # A zero-TTL response must not be cached.
            if original_ttl <= 0:
                return

            with self._lock:
                self._generation += 1
                entry = (
                    response_bytes,
                    time.monotonic(),
                    original_ttl,
                    self._generation,
                )
                self._cleanup_expired()
                # Refresh an existing entry's position.
                if key in self._cache:
                    self._cache.move_to_end(key)
                else:
                    # Evict the least recently used entry if full.
                    if len(self._cache) >= self._max_entries:
                        self._cache.popitem(last=False)
                        self._evictions += 1

                self._cache[key] = entry

        except Exception:
            # Invalid or uncacheable responses are simply not stored.
            return

    def get_metadata(self, key):
        """Return TTL metadata without changing LRU order or counters."""
        with self._lock:
            entry = self._cache.get(key)

            if entry is None:
                return None

            _, stored_at, original_ttl, generation = entry

            elapsed = time.monotonic() - stored_at
            remaining_ttl = original_ttl - elapsed

            if remaining_ttl <= 0:
                return None

            return {
                "original_ttl": original_ttl,
                "remaining_ttl": remaining_ttl,
                "elapsed": elapsed,
                "stored_at": stored_at,
                "generation": generation,
            }

    def refresh_if_current(self, key, response_bytes, expected_generation):
        """Refresh an entry only if it has not been replaced or evicted."""
        try:
            response = dns.message.from_wire(response_bytes)

            if response.rcode() != dns.rcode.NOERROR:
                return False

            if not response.answer:
                return False

            original_ttl = min(rrset.ttl for rrset in response.answer)

            if original_ttl <= 0:
                return False

            with self._lock:
                current = self._cache.get(key)

                if current is None:
                    return False

                if current[3] != expected_generation:
                    return False

                self._generation += 1
                self._cache[key] = (
                    response_bytes,
                    time.monotonic(),
                    original_ttl,
                    self._generation,
                )

                return True

        except Exception:
            return False

    def stats(self):
        """Return cache statistics."""
        with self._lock:
            return {
                "cache_hits": self._hits,
                "cache_misses": self._misses,
                "cache_entries": len(self._cache),
                "cache_evictions": self._evictions,
            }

    def clear(self):
        """Clear all cached entries and reset counters."""
        with self._lock:
            self._cache.clear()
            self._hits = 0
            self._misses = 0
            self._evictions = 0
