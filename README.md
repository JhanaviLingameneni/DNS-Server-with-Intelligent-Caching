# DNS Server with Intelligent Caching

CSCI 651 - Foundations of Computer Networks
Rochester Institute of Technology | Fall 2026

## Project Overview

This project implements a UDP-based DNS server that resolves
domain names using an upstream DNS resolver and stores eligible
responses in a TTL-aware cache.

The system improves DNS performance through three advanced features:
bounded LRU caching, request coalescing for cache stampede prevention,
and intelligent background prefetching of frequently accessed records.

## Features

- UDP-based DNS communication
- IPv4 (A) and IPv6 (AAAA) record resolution
- Concurrent client handling using a thread pool
- DNS packet and transaction ID validation
- Configurable upstream DNS resolver
- TTL-aware caching and expiration
- Thread-safe bounded LRU cache
- Request coalescing for concurrent cache misses
- Cache stampede prevention
- Intelligent background prefetching
- Duplicate background refresh prevention
- DNS error and timeout handling
- Command-line DNS client
- Automated testing and performance benchmarking

## System Architecture

```text
DNS Client
    |
UDP DNS Server (Thread Pool)
    |
DNS Resolver
    |
Bounded LRU Cache
    |
    +-- Cache Hit --> Return Cached Response
    |                     |
    |                Optional Prefetch
    |                     |
    +-- Cache Miss --> Request Coalescer
                          |
                    Upstream DNS Server
```

The server receives and validates DNS queries before passing
them to the resolver. The resolver checks the cache and returns
a valid cached response when available. Otherwise, it forwards
the request through the request coalescer. Concurrent misses for
the same DNS key share one active foreground upstream lookup.

When prefetching is enabled, frequently accessed records
approaching expiration are refreshed in the background.

## Project Structure

- server/     : UDP server and packet validation
- resolver/   : DNS forwarding, caching, coalescing and prefetching
- client/     : Command-line DNS client
- tests/      : Unit and integration tests
- benchmarks/ : Performance evaluation scripts
- results/    : Experimental CSV files and figures
- docs/       : Sphinx documentation source
- code_documentation.pdf : Generated API documentation

## Installation

The project was tested using Python 3.14.3.

Create and activate a virtual environment:

    python3 -m venv .venv
    source .venv/bin/activate

Install dependencies:

    python -m pip install -r requirements.txt

## Running the Server

Start the standard DNS caching server:

    python -m server.dns_server

Start the server with intelligent prefetching:

    python -m server.dns_server --prefetch

Start with custom configuration:

    python -m server.dns_server --host 127.0.0.1 --port 8053 --workers 8 --upstream 8.8.8.8:53 --prefetch

### Default Server Configuration

| Parameter | Default |
|---|---|
| Host | 127.0.0.1 |
| Port | 8053 |
| Protocol | UDP |
| Upstream DNS | 8.8.8.8:53 |
| Upstream timeout | 2 seconds |
| Server workers | 8 |
| Cache capacity | 1000 entries |
| Request coalescing | Enabled |
| Prefetching | Disabled |
| Prefetch minimum hits | 5 |
| Prefetch TTL threshold | 20% |
| Prefetch workers | 2 |

Display all available server options:

    python -m server.dns_server --help

## Running the Client

Open a separate terminal and activate the virtual environment.

Resolve an IPv4 address:

    python -m client.dns_client example.com --type A

Resolve an IPv6 address:

    python -m client.dns_client google.com --type AAAA

Query a custom server endpoint:

    python -m client.dns_client example.com --host 127.0.0.1 --port 8053

Repeat a query to observe the effect of caching.

## Request Coalescing

Request coalescing prevents a cache stampede when multiple clients
request the same uncached DNS record concurrently.

One request becomes the leader and performs the upstream lookup.
Other requests become followers and wait for the shared result.

Each follower receives a response with its own transaction ID and
question section. If the upstream lookup fails, waiting followers
are released and receive the failure.

Synchronization is performed per DNS key. Network I/O takes place
outside the coalescer lock, allowing unrelated domains to be
resolved concurrently.

Coalescing is enabled by default and can be disabled programmatically
using DNSResolver(coalesce=False).

## Intelligent Prefetching

The prefetching mechanism tracks cache accesses and remaining
TTL values. When a record reaches the minimum access threshold
and its remaining TTL falls below or reaches the configured
fraction of its original TTL, a background refresh is scheduled.

The implementation prevents duplicate background refreshes,
limits pending work and protects newer or evicted cache entries
from being incorrectly overwritten.

## Testing

Run the complete automated test suite:

    python -m pytest -q

Latest verified result: 56 tests passed in 20.15 seconds.

Tests cover DNS packet validation, forwarding, cache expiration,
LRU eviction, concurrent requests, error handling, request
coalescing and intelligent prefetching.

| Test category | Passed |
|---|---:|
| DNS server | 8 |
| DNS cache and LRU | 10 |
| DNS forwarder | 4 |
| End-to-end integration | 9 |
| Intelligent prefetching | 13 |
| Request coalescing | 11 |
| Combined advanced features | 1 |
| Total | 56 |

The combined test verified that 20 concurrent cold-cache requests
required one foreground upstream lookup, followed by one successful
background refresh and correct LRU eviction.

## Performance Benchmarks

Run the cache benchmark:

    python -m benchmarks.cache_benchmark

Run the concurrent load benchmark:

    python -m benchmarks.load_benchmark

Run the TTL benchmark:

    python -m benchmarks.ttl_benchmark

Run the prefetch benchmark:

    python -m benchmarks.prefetch_benchmark

Run the request coalescing benchmark:

    python -m benchmarks.coalescing_benchmark

To reproduce the integrated evaluation without overwriting
the original benchmark results:

    python -c 'from pathlib import Path; from benchmarks import coalescing_benchmark as b; b.RESULTS_DIR = Path("results/integrated"); b.main()'

Generate performance graphs:

    python -m benchmarks.generate_graphs
    python -m benchmarks.generate_prefetch_graphs
    python -m benchmarks.generate_coalescing_graphs

Experimental results are stored in results/.
Performance graphs are stored in results/figures/.

## Experimental Results

| Metric | Observed Result |
|---|---|
| Cache miss average latency | 1.277 ms |
| Cache hit average latency | 0.440 ms |
| Cache latency reduction | 65.54% |
| Peak observed throughput | 2535.62 queries/sec |
| Concurrent load success rate | 100% |
| Traditional cache hit ratio | 96.00% |
| Prefetch cache hit ratio | 99.33% |
| Prefetch average latency reduction | 63.59% |
| Prefetch P99 latency reduction | 97.55% |
| Automated tests passed | 56 |
| Performance figures | 16 |

### Integrated Request Coalescing Results

Each configuration was evaluated using five trials, 100 concurrent
clients per trial and a simulated upstream delay of 200 ms.
Prefetching was disabled to isolate the effect of coalescing.

| Metric | 8 workers OFF | 8 workers ON | 100 workers OFF | 100 workers ON |
|---|---:|---:|---:|---:|
| Average upstream requests | 8 | 1 | 100 | 1 |
| Average latency (ms) | 227.95 | 230.33 | 238.86 | 230.59 |
| Average P95 latency (ms) | 236.34 | 239.22 | 249.57 | 238.98 |
| Success rate | 100% | 100% | 100% | 100% |

Coalescing reduced upstream requests by 87.5% with eight workers
and 99% with 100 workers. All 2,000 client requests succeeded.

Average latency increased by approximately 1.04% with eight workers
and decreased by approximately 3.46% with 100 workers.

Original coalescing results are retained in results/.
The reproduced results are stored in results/integrated/.

The cache, load, TTL and prefetch results above were obtained
before the final coalescing integration. All 56 regression tests
were subsequently passed on the integrated implementation.

The results were obtained from controlled local experiments.
Actual performance may vary depending on network conditions,
hardware and workload.

## Limitations

- Supports UDP-based A and AAAA queries.
- Cache contents are stored in memory.
- Cache capacity is measured in entries rather than bytes.
- Prefetching may increase upstream DNS traffic.
- Foreground coalescing and background prefetching use separate
  synchronization mechanisms. Overlapping foreground misses and
  background refreshes may generate duplicate upstream requests.
- Negative DNS responses are not cached.
- DNS over TCP fallback is not implemented.
- Performance measurements are not production-scale guarantees.

## Conclusion

The project demonstrates how TTL-aware caching, bounded LRU
eviction, request coalescing and intelligent prefetching can
improve DNS performance, reduce redundant upstream requests
and support concurrent clients.

The integrated implementation passed all 56 automated tests,
including a combined test covering all three advanced features.
