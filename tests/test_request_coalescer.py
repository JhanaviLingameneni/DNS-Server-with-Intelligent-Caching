"""Tests for request coalescing / cache stampede prevention (Member 1)."""

import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import dns.message
import dns.rcode
import dns.rrset
import pytest

from resolver.dns_forwarder import DNSResolver
from resolver.request_coalescer import RequestCoalescer


class DelayedUpstream:
    """Local upstream that sleeps before answering, so requests overlap.

    Each query is answered in its own thread, so a slow answer does not
    block the next query (like a real recursive resolver).
    """

    def __init__(self, delay=0.2, fail=False):
        self.delay = delay
        self.fail = fail          # True -> never answer (forces timeouts)
        self.requests = 0
        self._lock = threading.Lock()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self.running = threading.Event()
        self.running.set()
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        while self.running.is_set():
            try:
                data, addr = self.sock.recvfrom(4096)
            except socket.timeout:
                continue
            except OSError:
                break
            with self._lock:
                self.requests += 1
            threading.Thread(target=self._answer, args=(data, addr),
                             daemon=True).start()

    def _answer(self, data, addr):
        if self.fail:
            return
        time.sleep(self.delay)
        request = dns.message.from_wire(data)
        response = dns.message.make_response(request)
        q = request.question[0]
        value = "192.0.2.20" if q.rdtype == dns.rdatatype.A else "2001:db8::20"
        response.answer.append(dns.rrset.from_text(q.name, 60, "IN", q.rdtype, value))
        try:
            self.sock.sendto(response.to_wire(), addr)
        except OSError:
            pass

    def stop(self):
        self.running.clear()
        self.thread.join(timeout=1)
        self.sock.close()


@pytest.fixture
def delayed_upstream():
    upstream = DelayedUpstream(delay=0.2)
    yield upstream
    upstream.stop()


def _make_query(name="stampede.test", rdtype="A"):
    return dns.message.make_query(name, rdtype)


def _fire_concurrently(resolver, queries):
    """Resolve all queries at the same moment using a barrier."""
    barrier = threading.Barrier(len(queries))

    def task(q):
        barrier.wait()
        try:
            return dns.message.from_wire(resolver.resolve(q.to_wire()))
        except Exception as exc:
            return exc

    with ThreadPoolExecutor(max_workers=len(queries)) as pool:
        return list(pool.map(task, queries))


# ---------------------------------------------------------------- unit tests

def test_single_caller_is_leader():
    c = RequestCoalescer()
    result, is_leader = c.run("k", lambda: 42)
    assert result == 42 and is_leader
    assert c.in_flight() == 0


def test_concurrent_callers_share_one_execution():
    c = RequestCoalescer()
    calls = 0
    lock = threading.Lock()

    def slow():
        nonlocal calls
        with lock:
            calls += 1
        time.sleep(0.2)
        return "answer"

    barrier = threading.Barrier(20)

    def task(_):
        barrier.wait()
        return c.run("same", slow)

    with ThreadPoolExecutor(max_workers=20) as pool:
        results = list(pool.map(task, range(20)))

    assert calls == 1
    assert all(r == "answer" for r, _ in results)
    assert sum(1 for _, leader in results if leader) == 1
    assert c.stats()["coalesce_followers"] == 19


def test_different_keys_do_not_block_each_other():
    c = RequestCoalescer()
    start = time.perf_counter()

    def task(key):
        return c.run(key, lambda: time.sleep(0.3) or key)

    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(task, ["a", "b", "c", "d", "e"]))

    # Five 0.3 s lookups in parallel should take ~0.3 s, not 1.5 s.
    assert time.perf_counter() - start < 1.0
    assert all(leader for _, leader in results)


def test_failure_releases_all_waiters():
    c = RequestCoalescer()

    def failing():
        time.sleep(0.2)
        raise TimeoutError("upstream down")

    barrier = threading.Barrier(10)

    def task(_):
        barrier.wait()
        try:
            c.run("k", failing)
            return None
        except TimeoutError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(task, range(10)))

    assert all(isinstance(r, TimeoutError) for r in results)
    assert c.in_flight() == 0
    assert c.stats()["coalesce_failures"] == 1

    # The key is usable again after a failure.
    assert c.run("k", lambda: "ok") == ("ok", True)


def test_follower_wait_timeout():
    c = RequestCoalescer(wait_timeout=0.1)
    started = threading.Event()

    def slow():
        started.set()
        time.sleep(0.5)
        return "late"

    leader = threading.Thread(target=c.run, args=("k", slow))
    leader.start()
    started.wait()
    with pytest.raises(TimeoutError):
        c.run("k", slow)
    leader.join()


# --------------------------------------------------- resolver integration

def test_resolver_sends_one_upstream_query_for_100_clients(delayed_upstream):
    resolver = DNSResolver("127.0.0.1", delayed_upstream.port, timeout=2.0)
    queries = [_make_query() for _ in range(100)]

    responses = _fire_concurrently(resolver, queries)

    assert delayed_upstream.requests == 1
    for q, r in zip(queries, responses):
        assert isinstance(r, dns.message.Message), r
        assert r.id == q.id                      # each client keeps its own ID
        assert r.question == q.question
        assert r.rcode() == dns.rcode.NOERROR
        assert r.answer[0][0].to_text() == "192.0.2.20"

    stats = resolver.stats()
    assert stats["upstream_queries"] == 1
    assert stats["coalesce_leaders"] == 1
    assert stats["coalesce_followers"] == 99


def test_without_coalescing_every_miss_goes_upstream(delayed_upstream):
    resolver = DNSResolver("127.0.0.1", delayed_upstream.port,
                           timeout=2.0, coalesce=False)
    responses = _fire_concurrently(resolver, [_make_query() for _ in range(20)])

    assert all(isinstance(r, dns.message.Message) for r in responses)
    assert delayed_upstream.requests == 20


def test_a_and_aaaa_are_separate_keys(delayed_upstream):
    resolver = DNSResolver("127.0.0.1", delayed_upstream.port, timeout=2.0)
    queries = [_make_query(rdtype="A") for _ in range(10)] + \
              [_make_query(rdtype="AAAA") for _ in range(10)]

    responses = _fire_concurrently(resolver, queries)

    assert delayed_upstream.requests == 2
    for q, r in zip(queries, responses):
        assert r.question[0].rdtype == q.question[0].rdtype


def test_letter_case_is_coalesced_and_preserved(delayed_upstream):
    resolver = DNSResolver("127.0.0.1", delayed_upstream.port, timeout=2.0)
    queries = [_make_query("Stampede.Test"), _make_query("stampede.test"),
               _make_query("STAMPEDE.TEST")] * 5

    responses = _fire_concurrently(resolver, queries)

    assert delayed_upstream.requests == 1
    for q, r in zip(queries, responses):
        assert r.question[0].name.to_text() == q.question[0].name.to_text()


def test_upstream_failure_releases_waiters():
    upstream = DelayedUpstream(fail=True)
    try:
        resolver = DNSResolver("127.0.0.1", upstream.port, timeout=0.5)
        start = time.perf_counter()
        results = _fire_concurrently(resolver, [_make_query() for _ in range(10)])
        elapsed = time.perf_counter() - start

        assert all(isinstance(r, TimeoutError) for r in results)
        assert upstream.requests == 1
        assert elapsed < 2.0                    # nobody hangs forever
        assert resolver.coalescer.in_flight() == 0
    finally:
        upstream.stop()


def test_later_requests_use_cache(delayed_upstream):
    resolver = DNSResolver("127.0.0.1", delayed_upstream.port, timeout=2.0)
    _fire_concurrently(resolver, [_make_query() for _ in range(10)])
    resolver.resolve(_make_query().to_wire())

    assert delayed_upstream.requests == 1
    assert resolver.stats()["cache_hits"] >= 1
