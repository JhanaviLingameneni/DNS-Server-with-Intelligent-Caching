"""Intelligent background DNS cache prefetching."""

import threading
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor


class DNSPrefetcher:
    """Refresh frequently accessed DNS records before expiration."""

    def __init__(
        self,
        min_hits=5,
        ttl_threshold=0.20,
        workers=2,
        max_tracked=1000,
        max_pending=16,
    ):
        if min_hits < 1 or not 0 < ttl_threshold < 1:
            raise ValueError("Invalid prefetch configuration")

        if min(workers, max_tracked, max_pending) < 1:
            raise ValueError("Limits must be positive")

        self.min_hits = min_hits
        self.ttl_threshold = ttl_threshold
        self.max_tracked = max_tracked
        self.max_pending = max_pending

        self._access_counts = OrderedDict()
        self._inflight = set()
        self._lock = threading.Lock()
        self._closed = False

        self._executor = ThreadPoolExecutor(
            max_workers=workers,
            thread_name_prefix="dns-prefetch",
        )

        self._stats = {
            "prefetch_scheduled": 0,
            "prefetch_success": 0,
            "prefetch_failed": 0,
            "prefetch_duplicates_prevented": 0,
            "prefetch_capacity_skipped": 0,
        }

    def observe(
        self,
        key,
        remaining_ttl,
        original_ttl,
        refresh_callback,
    ):
        """Record a cache hit and schedule a refresh if eligible."""

        with self._lock:
            if self._closed:
                return False

            count = self._access_counts.get(key, 0) + 1
            self._access_counts[key] = count
            self._access_counts.move_to_end(key)

            if len(self._access_counts) > self.max_tracked:
                self._access_counts.popitem(last=False)

            if count < self.min_hits:
                return False

            if original_ttl <= 0 or remaining_ttl <= 0:
                return False

            ttl_ratio = remaining_ttl / original_ttl

            if ttl_ratio > self.ttl_threshold:
                return False

            if key in self._inflight:
                self._stats[
                    "prefetch_duplicates_prevented"
                ] += 1
                return False

            if len(self._inflight) >= self.max_pending:
                self._stats[
                    "prefetch_capacity_skipped"
                ] += 1
                return False

            self._inflight.add(key)

            try:
                self._executor.submit(
                    self._refresh,
                    key,
                    refresh_callback,
                )
            except RuntimeError:
                self._inflight.discard(key)
                return False

            self._stats["prefetch_scheduled"] += 1
            return True

    def _refresh(self, key, refresh_callback):
        """Execute a refresh without blocking the client."""

        success = False

        try:
            success = bool(refresh_callback())
        except Exception:
            success = False
        finally:
            with self._lock:
                if success:
                    self._stats["prefetch_success"] += 1
                    if key in self._access_counts:
                        self._access_counts[key] = 0
                else:
                    self._stats["prefetch_failed"] += 1

                self._inflight.discard(key)

    def stats(self):
        """Return a thread-safe snapshot of prefetch statistics."""

        with self._lock:
            return {
                **self._stats,
                "prefetch_inflight": len(self._inflight),
                "prefetch_tracked_keys": len(
                    self._access_counts
                ),
            }

    def close(self):
        """Stop accepting work and finish pending refreshes."""

        with self._lock:
            self._closed = True

        self._executor.shutdown(wait=True)
