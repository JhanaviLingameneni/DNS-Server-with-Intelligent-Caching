"""Tests for intelligent DNS cache prefetching."""

import threading
import time

import dns.message
import dns.rcode
import dns.rrset

from resolver.dns_cache import DNSCache
from resolver.dns_forwarder import DNSResolver
from resolver.prefetcher import DNSPrefetcher
from tests.test_integration import LocalUpstream


def wait_until(condition, timeout=3):
    """Wait for an asynchronous operation to complete."""
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.01)

    return condition()


def make_response(name="example.test.", ttl=60):
    """Create a deterministic DNS response."""
    request = dns.message.make_query(name, "A")
    response = dns.message.make_response(request)

    response.answer.append(
        dns.rrset.from_text(
            name, ttl, "IN", "A", "192.0.2.10"
        )
    )

    return response.to_wire()


def test_prefetch_disabled():
    resolver = DNSResolver(prefetch_enabled=False)

    assert resolver.prefetcher is None
    assert "prefetch_scheduled" not in resolver.stats()

    resolver.close()


def test_popular_record_prefetched():
    manager = DNSPrefetcher(min_hits=3)

    try:
        for _ in range(2):
            assert not manager.observe(
                "example", 10, 60, lambda: True
            )

        assert manager.observe(
            "example", 10, 60, lambda: True
        )

        assert wait_until(
            lambda: manager.stats()["prefetch_success"] == 1
        )
    finally:
        manager.close()


def test_unpopular_record_not_prefetched():
    manager = DNSPrefetcher(min_hits=5)

    try:
        for _ in range(4):
            assert not manager.observe(
                "example", 5, 60, lambda: True
            )

        assert manager.stats()["prefetch_scheduled"] == 0
    finally:
        manager.close()


def test_ttl_threshold():
    manager = DNSPrefetcher(
        min_hits=1,
        ttl_threshold=0.20,
    )

    try:
        assert not manager.observe(
            "example", 30, 60, lambda: True
        )

        assert manager.observe(
            "example", 12, 60, lambda: True
        )

        assert wait_until(
            lambda: manager.stats()["prefetch_success"] == 1
        )
    finally:
        manager.close()


def test_duplicate_prefetch_prevention():
    manager = DNSPrefetcher(min_hits=1)
    started = threading.Event()
    release = threading.Event()

    def refresh():
        started.set()
        return release.wait(timeout=3)

    try:
        assert manager.observe("example", 5, 60, refresh)
        assert started.wait(timeout=2)

        for _ in range(20):
            assert not manager.observe(
                "example", 5, 60, refresh
            )

        stats = manager.stats()

        assert stats["prefetch_scheduled"] == 1
        assert stats["prefetch_duplicates_prevented"] == 20
    finally:
        release.set()
        manager.close()


def test_failed_refresh_preserves_cache():
    resolver = DNSResolver(prefetch_enabled=True)
    key = ("example.test.", 1, 1)

    try:
        resolver.cache.put(key, make_response())

        metadata = resolver.cache.get_metadata(key)

        def fail(*args):
            raise TimeoutError("Simulated upstream failure")

        resolver._query_upstream = fail

        assert resolver.prefetcher.observe(
            key,
            5,
            60,
            lambda: resolver._refresh_cached_record(
                key, metadata["generation"]
            ),
        ) is False

        for _ in range(4):
            resolver.prefetcher.observe(
                key,
                5,
                60,
                lambda: resolver._refresh_cached_record(
                    key, metadata["generation"]
                ),
            )

        assert wait_until(
            lambda: resolver.stats()["prefetch_failed"] == 1
        )

        assert resolver.cache.get_metadata(key) == metadata or (
            resolver.cache.get_metadata(key)["generation"]
            == metadata["generation"]
        )

        assert resolver.cache.get(key, 1234) is not None
    finally:
        resolver.close()


def test_evicted_record_not_reinserted():
    cache = DNSCache(max_entries=1)

    first = ("first.test.", 1, 1)
    second = ("second.test.", 1, 1)

    cache.put(first, make_response("first.test."))
    metadata = cache.get_metadata(first)

    cache.put(second, make_response("second.test."))

    assert not cache.refresh_if_current(
        first,
        make_response("first.test."),
        metadata["generation"],
    )

    assert cache.get_metadata(first) is None
    assert cache.get_metadata(second) is not None
    assert cache.stats()["cache_entries"] == 1


def test_newer_entry_not_overwritten(monkeypatch):
    monkeypatch.setattr(
        "resolver.dns_cache.time.monotonic",
        lambda: 1000.0,
    )
    cache = DNSCache()
    key = ("example.test.", 1, 1)

    cache.put(key, make_response(ttl=60))
    old = cache.get_metadata(key)

    cache.put(key, make_response(ttl=120))

    assert not cache.refresh_if_current(
        key,
        make_response(ttl=30),
        old["generation"],
    )

    assert cache.get_metadata(key)["original_ttl"] == 120


def test_bounded_tracking():
    manager = DNSPrefetcher(
        min_hits=5,
        max_tracked=10,
    )

    try:
        for i in range(100):
            manager.observe(
                f"domain-{i}", 30, 60, lambda: True
            )

        assert manager.stats()["prefetch_tracked_keys"] == 10
    finally:
        manager.close()


def test_pending_task_limit():
    manager = DNSPrefetcher(
        min_hits=1,
        workers=1,
        max_pending=2,
    )

    release = threading.Event()

    def refresh():
        return release.wait(timeout=3)

    try:
        assert manager.observe("first", 5, 60, refresh)
        assert manager.observe("second", 5, 60, refresh)

        assert not manager.observe(
            "third", 5, 60, refresh
        )

        assert manager.stats()["prefetch_inflight"] == 2
        assert manager.stats()["prefetch_capacity_skipped"] == 1
    finally:
        release.set()
        manager.close()


def test_graceful_shutdown():
    manager = DNSPrefetcher(min_hits=1)

    assert manager.observe(
        "example", 5, 60, lambda: True
    )

    manager.close()

    assert manager.stats()["prefetch_inflight"] == 0
    assert manager.stats()["prefetch_success"] == 1

    assert not manager.observe(
        "another", 5, 60, lambda: True
    )


def test_background_refresh_nonblocking():
    resolver = DNSResolver(
        prefetch_enabled=True,
        prefetch_min_hits=1,
        prefetch_threshold=0.90,
    )

    request = dns.message.make_query("example.test.", "A")
    key = ("example.test.", 1, 1)

    resolver.cache.put(key, make_response(ttl=2))

    started = threading.Event()
    release = threading.Event()

    def delayed_upstream(query, parsed_request):
        started.set()

        if not release.wait(timeout=3):
            raise TimeoutError("Refresh blocked")

        return make_response(ttl=60)

    resolver._query_upstream = delayed_upstream

    try:
        time.sleep(0.3)

        response = dns.message.from_wire(
            resolver.resolve(request.to_wire())
        )

        assert response.id == request.id
        assert response.rcode() == dns.rcode.NOERROR
        assert started.wait(timeout=1)
        assert resolver.stats()["prefetch_inflight"] == 1

        release.set()

        assert wait_until(
            lambda: resolver.stats()["prefetch_success"] == 1
        )

        assert resolver.cache.get_metadata(key)["original_ttl"] == 60
    finally:
        release.set()
        resolver.close()


def test_real_upstream_prefetch():
    upstream = LocalUpstream()

    resolver = DNSResolver(
        upstream_host="127.0.0.1",
        upstream_port=upstream.port,
        timeout=0.5,
        prefetch_enabled=True,
        prefetch_min_hits=2,
        prefetch_threshold=0.50,
    )

    request = dns.message.make_query("expiry.test.", "A")

    try:
        resolver.resolve(request.to_wire())
        assert upstream.requests == 1

        resolver.resolve(request.to_wire())

        time.sleep(1.1)

        resolver.resolve(request.to_wire())

        assert wait_until(
            lambda: resolver.stats()["prefetch_success"] == 1
        )

        assert upstream.requests == 2
        assert resolver.stats()["cache_misses"] == 1
        assert resolver.stats()["cache_hits"] == 2

    finally:
        resolver.close()
        upstream.stop()
