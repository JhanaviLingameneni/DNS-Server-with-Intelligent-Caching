"""Integration test for all three advanced DNS caching features."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import dns.message
import dns.rcode

from resolver.dns_cache import DNSCache
from resolver.dns_forwarder import DNSResolver
from tests.test_request_coalescer import DelayedUpstream
from tests.test_prefetcher import make_response, wait_until


def test_all_advanced_features():
    upstream = DelayedUpstream(delay=0.2)

    resolver = DNSResolver(
        upstream_host="127.0.0.1",
        upstream_port=upstream.port,
        timeout=2.0,
        coalesce=True,
        prefetch_enabled=True,
        prefetch_min_hits=2,
        prefetch_threshold=0.50,
    )

    resolver.cache = DNSCache(max_entries=2)

    try:
        # Phase 1: Concurrent cold-cache requests.
        barrier = threading.Barrier(20)

        def resolve_concurrently(_):
            query = dns.message.make_query("stampede.test.", "A")
            barrier.wait(timeout=5)

            response = dns.message.from_wire(
                resolver.resolve(query.to_wire())
            )

            assert response.id == query.id
            assert response.question == query.question
            assert response.rcode() == dns.rcode.NOERROR
            assert response.answer

        with ThreadPoolExecutor(max_workers=20) as pool:
            list(pool.map(resolve_concurrently, range(20)))

        assert upstream.requests == 1
        assert resolver.stats()["coalesce_followers"] > 0

        print("\nPhase 1 PASS: Request coalescing")

        # Phase 2: Background prefetching.
        key = ("stampede.test.", 1, 1)

        resolver.cache.put(
            key,
            make_response("stampede.test.", ttl=4),
        )

        query = dns.message.make_query("stampede.test.", "A")

        resolver.resolve(query.to_wire())

        time.sleep(2.1)

        response = dns.message.from_wire(
            resolver.resolve(query.to_wire())
        )

        assert response.id == query.id

        assert wait_until(
            lambda: resolver.stats()["prefetch_success"] == 1,
            timeout=3,
        )

        assert upstream.requests == 2

        print("Phase 2 PASS: Intelligent prefetching")

        # Phase 3: Bounded LRU eviction.
        second = ("second.test.", 1, 1)
        third = ("third.test.", 1, 1)

        resolver.cache.put(
            second,
            make_response("second.test."),
        )

        # Make the first entry most recently used.
        assert resolver.cache.get(key, 1234) is not None

        resolver.cache.put(
            third,
            make_response("third.test."),
        )

        assert resolver.cache.get_metadata(second) is None
        assert resolver.cache.get_metadata(key) is not None
        assert resolver.cache.get_metadata(third) is not None

        stats = resolver.stats()

        assert stats["cache_entries"] == 2
        assert stats["cache_evictions"] == 1

        print("Phase 3 PASS: Bounded LRU eviction")

        print("\nFinal statistics:")
        for name, value in stats.items():
            print(f"  {name}: {value}")

    finally:
        resolver.close()
        upstream.stop()
