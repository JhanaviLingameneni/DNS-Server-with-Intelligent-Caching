"""Request coalescing for cache stampede prevention (Member 1).

When many clients miss the cache for the same DNS question at the same
time, only ONE of them (the "leader") contacts the upstream server. The
others ("followers") wait for the leader's result and reuse it.

Design rules (from the team plan):
  * Per-key synchronization: each in-flight question has its own Event,
    so unrelated domains never block each other.
  * No global lock during network I/O: the coalescer's lock only guards
    the small in-flight dictionary; the upstream call runs outside it.
  * Release waiters on failure: if the leader raises, every follower is
    woken up and receives the same exception (-> SERVFAIL to the client).
  * Transaction IDs are NOT handled here; the resolver rewrites each
    follower's response with that follower's own ID.
"""
import threading


class _InFlightCall:
    """One upstream lookup that is currently running."""

    __slots__ = ("done", "result", "error", "waiters")

    def __init__(self):
        self.done = threading.Event()
        self.result = None
        self.error = None
        self.waiters = 0


class RequestCoalescer:
    def __init__(self, wait_timeout=None):
        """
        wait_timeout: maximum seconds a follower waits for the leader.
                      None = wait until the leader finishes (the leader is
                      itself bounded by the upstream socket timeout).
        """
        self.wait_timeout = wait_timeout
        self._lock = threading.Lock()
        self._in_flight = {}

        # Counters for evaluation.
        self._leaders = 0
        self._followers = 0
        self._failures = 0

    def run(self, key, fn):
        """Run fn() once per key among concurrent callers.

        Returns (result, is_leader). is_leader is True for the caller that
        actually executed fn(), False for callers that reused its result.
        Raises whatever fn() raised (for leader and followers alike).
        """
        with self._lock:
            call = self._in_flight.get(key)
            if call is None:
                call = _InFlightCall()
                self._in_flight[key] = call
                self._leaders += 1
                is_leader = True
            else:
                call.waiters += 1
                self._followers += 1
                is_leader = False

        if is_leader:
            return self._lead(key, call, fn), True
        return self._follow(call), False

    def _lead(self, key, call, fn):
        try:
            # Network I/O happens here, with NO lock held.
            call.result = fn()
            return call.result
        except BaseException as exc:
            call.error = exc
            with self._lock:
                self._failures += 1
            raise
        finally:
            # Remove the key first so later requests start a fresh lookup
            # (or hit the cache, which the leader already filled), then
            # wake every waiter - on success AND on failure.
            with self._lock:
                self._in_flight.pop(key, None)
            call.done.set()

    def _follow(self, call):
        if not call.done.wait(self.wait_timeout):
            raise TimeoutError("Timed out waiting for coalesced upstream lookup")
        if call.error is not None:
            raise call.error
        return call.result

    def in_flight(self):
        """Number of keys currently being resolved upstream."""
        with self._lock:
            return len(self._in_flight)

    def stats(self):
        with self._lock:
            return {
                "coalesce_leaders": self._leaders,
                "coalesce_followers": self._followers,
                "coalesce_failures": self._failures,
            }

    def reset_stats(self):
        with self._lock:
            self._leaders = 0
            self._followers = 0
            self._failures = 0
