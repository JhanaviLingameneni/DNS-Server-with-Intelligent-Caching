
import time

import dns.message
import dns.rrset

from resolver.dns_cache import DNSCache
from concurrent.futures import ThreadPoolExecutor

def make_response(domain="example.com.", ttl=30):
    query = dns.message.make_query(domain, "A")
    response = dns.message.make_response(query)

    response.answer.append(
        dns.rrset.from_text(
            domain, ttl, "IN", "A", "93.184.216.34"
        )
    )

    return response.to_wire()


def test_cache_hit_and_transaction_id():
    cache = DNSCache()
    key = ("example.com.", 1, 1)

    cache.put(key, make_response())

    result = cache.get(key, 5678)

    assert result is not None

    response = dns.message.from_wire(result)
    assert response.id == 5678


def test_cache_miss():
    cache = DNSCache()

    result = cache.get(("example.com.", 1, 1), 1234)

    assert result is None
    assert cache.stats()["cache_misses"] == 1


def test_ttl_decreases():
    cache = DNSCache()
    key = ("example.com.", 1, 1)

    cache.put(key, make_response(ttl=30))

    time.sleep(2)

    result = cache.get(key, 1234)
    response = dns.message.from_wire(result)

    assert response.answer[0].ttl < 30


def test_expired_entry():
    cache = DNSCache()
    key = ("example.com.", 1, 1)

    cache.put(key, make_response(ttl=1))

    time.sleep(1.2)

    assert cache.get(key, 1234) is None


def test_nxdomain_not_cached():
    cache = DNSCache()

    query = dns.message.make_query("missing.example.com", "A")
    response = dns.message.make_response(query)
    response.set_rcode(dns.rcode.NXDOMAIN)

    cache.put(("missing.example.com.", 1, 1), response.to_wire())

    assert cache.get(("missing.example.com.", 1, 1), 1234) is None

def test_cache_capacity():
    cache = DNSCache(max_entries=2)

    cache.put(("a.com.", 1, 1), make_response("a.com."))
    cache.put(("b.com.", 1, 1), make_response("b.com."))
    cache.put(("c.com.", 1, 1), make_response("c.com."))

    assert cache.stats()["cache_entries"] == 2
    assert cache.stats()["cache_evictions"] == 1


def test_lru_eviction_order():
    cache = DNSCache(max_entries=2)

    key_a = ("a.com.", 1, 1)
    key_b = ("b.com.", 1, 1)
    key_c = ("c.com.", 1, 1)

    cache.put(key_a, make_response("a.com."))
    cache.put(key_b, make_response("b.com."))

    # Access A, making it recently used.
    assert cache.get(key_a, 1111) is not None

    # Insert C. B should be evicted.
    cache.put(key_c, make_response("c.com."))

    assert cache.get(key_a, 2222) is not None
    assert cache.get(key_b, 3333) is None
    assert cache.get(key_c, 4444) is not None


def test_existing_entry_update_does_not_evict():
    cache = DNSCache(max_entries=2)

    key_a = ("a.com.", 1, 1)
    key_b = ("b.com.", 1, 1)

    cache.put(key_a, make_response("a.com."))
    cache.put(key_b, make_response("b.com."))

    # Updating A should not cause an eviction.
    cache.put(key_a, make_response("a.com.", ttl=60))

    assert cache.stats()["cache_entries"] == 2
    assert cache.stats()["cache_evictions"] == 0

def test_expired_entries_cleaned_during_insert():
    cache = DNSCache(max_entries=2)

    cache.put(("a.com.", 1, 1), make_response("a.com.", ttl=1))

    time.sleep(1.2)

    cache.put(("b.com.", 1, 1), make_response("b.com."))

    assert cache.stats()["cache_entries"] == 1
    assert cache.stats()["cache_evictions"] == 0


def test_concurrent_cache_access():
    cache = DNSCache(max_entries=50)

    common_key = ("example.com.", 1, 1)
    cache.put(common_key, make_response())

    def worker(i):
        cache.get(common_key, i)
        key = (f"domain{i}.com.", 1, 1)
        cache.put(key, make_response(f"domain{i}.com."))

    with ThreadPoolExecutor(max_workers=20) as executor:
        list(executor.map(worker, range(200)))

    stats = cache.stats()

    assert stats["cache_entries"] <= 50
    assert stats["cache_evictions"] >= 150