# DNS-Server-with-Intelligent-Caching
Build a UDP-based DNS service that accepts DNS queries, returns eligible cached responses while respecting their remaining TTL, and forwards cache misses to an upstream resolver. Evaluate correctness and latency using a custom command-line client and automated tests. This is a proposed team plan to confirm before implementation

## Advanced feature (Member 1): Request coalescing / cache stampede prevention

**Module:** `resolver/request_coalescer.py` (integrated in `resolver/dns_forwarder.py`)

When many clients miss the cache for the same question at the same time, only one
request (the *leader*) is sent upstream. The other clients (*followers*) wait on a
per-key event and reuse the leader's answer, rewritten with their own transaction ID
and question section.

- Per-key synchronization: unrelated domains never wait on each other.
- No global lock is held during network I/O.
- If the upstream lookup fails, every waiter is released with the same error (the server sends SERVFAIL).
- Followers give up after `timeout + 1` s, so no client waits forever.
- Turn it off with `DNSResolver(..., coalesce=False)` (used for the before/after comparison).
- `resolver.stats()` now also returns `upstream_queries`, `coalesce_leaders`,
  `coalesce_followers` and `coalesce_failures`.

**Tests:** `python -m pytest tests/test_request_coalescer.py -v`

**Benchmark:** `python -m benchmarks.coalescing_benchmark`
→ `results/coalescing_benchmark_raw.csv`, `results/coalescing_benchmark_summary.csv`

100 concurrent clients, same cold-cache domain, 200 ms delayed local upstream, 5 trials:

| Server workers | Coalescing | Upstream requests | Success rate | Avg latency | P95 latency |
|---|---|---|---|---|---|
| 8   | off | 8   | 100% | 227.78 ms | 238.23 ms |
| 8   | on  | 1   | 100% | 223.16 ms | 231.94 ms |
| 100 | off | 100 | 100% | 247.55 ms | 266.36 ms |
| 100 | on  | 1   | 100% | 221.00 ms | 231.72 ms |

With 100 worker threads, coalescing cut upstream requests from 100 to 1 (99% fewer).
These are controlled local measurements, not production guarantees. Latency is dominated
by the artificial 200 ms upstream delay, so the latency gain is small.
Known limitation: a request that misses the cache in the instant the leader finishes
can start one extra upstream lookup.
