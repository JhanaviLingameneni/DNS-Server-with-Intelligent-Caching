# DNS Server with Intelligent Caching

CSCI 651 - Foundations of Computer Networks
Rochester Institute of Technology | Fall 2026

## Project Overview

This project implements a UDP-based DNS server that resolves
domain names using an upstream DNS resolver and stores eligible
responses in a TTL-aware cache.

The system improves DNS performance through bounded LRU caching
and intelligent background prefetching of frequently accessed
DNS records.

## Features

- UDP-based DNS communication
- IPv4 (A) and IPv6 (AAAA) record resolution
- Concurrent client handling using a thread pool
- DNS packet and transaction ID validation
- Configurable upstream DNS resolver
- TTL-aware caching and expiration
- Thread-safe bounded LRU cache
- Intelligent background prefetching
- Duplicate background refresh prevention
- DNS error and timeout handling
- Command-line DNS client
- Automated testing and performance benchmarking

## System Architecture

Client -> UDP DNS Server -> DNS Resolver -> DNS Cache
                                 |
                                 v
                         Upstream DNS Server

The server receives and validates DNS queries before passing
them to the resolver. The resolver checks the cache and returns
a valid cached response when available. Otherwise, it forwards
the request to the upstream DNS server.

When prefetching is enabled, frequently accessed records
approaching expiration are refreshed in the background.

## Project Structure

- server/     : UDP server and packet validation
- resolver/   : DNS forwarding, caching and prefetching
- client/     : Command-line DNS client
- tests/      : Unit and integration tests
- benchmarks/ : Performance evaluation scripts
- results/    : Experimental CSV files and figures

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

Latest verified result: 44 tests passed.

Tests cover DNS packet validation, forwarding, cache expiration,
LRU eviction, concurrent requests, error handling and
intelligent prefetching.

## Performance Benchmarks

Run the cache benchmark:

    python -m benchmarks.cache_benchmark

Run the concurrent load benchmark:

    python -m benchmarks.load_benchmark

Run the TTL benchmark:

    python -m benchmarks.ttl_benchmark

Run the prefetch benchmark:

    python -m benchmarks.prefetch_benchmark

Generate performance graphs:

    python -m benchmarks.generate_graphs
    python -m benchmarks.generate_prefetch_graphs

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
| Automated tests passed | 44 |
| Performance figures | 13 |

The results were obtained from controlled local experiments.
Actual performance may vary depending on network conditions,
hardware and workload.

## Limitations

- Supports UDP-based A and AAAA queries.
- Cache contents are stored in memory.
- Cache capacity is measured in entries rather than bytes.
- Prefetching may increase upstream DNS traffic.
- Foreground cache misses are not coalesced.
- Performance measurements are not production-scale guarantees.

## Conclusion

The project demonstrates how TTL-aware caching, bounded LRU
eviction and intelligent prefetching can improve DNS response
latency while maintaining correct DNS resolution and supporting
concurrent clients.
