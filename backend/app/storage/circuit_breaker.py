"""
Pulse Control Engine — Database Write Circuit Breaker (Phase 5.2)

Prevents out-of-memory kills during sustained TimescaleDB outages.

WITHOUT a circuit breaker, _flush_buffer_locked() on failure re-queues
rows back into self._raw_buffer. After ~5 minutes of DB downtime at
100 containers × 3-second interval, the buffer grows to:
    100 containers × 20 cycles/min × 5 min = 10,000 rows × ~2 KB/row ≈ 20 MB
At 200 containers this doubles. Eventually Python is OOM-killed.

The circuit breaker adds a hard backpressure gate in front of DB writes:

State machine:
  CLOSED (normal):
    Every flush attempt passes through. Tracks consecutive failures.
    After `failure_threshold` (5) consecutive failures → OPEN.

  OPEN (failing):
    All flush attempts are REJECTED immediately (rows dropped with a warning).
    No DB calls are made. After `recovery_timeout` (30s) elapses → HALF_OPEN.
    This prevents the buffer from growing during sustained DB outage.

  HALF_OPEN (recovering):
    ONE trial flush is allowed through per recovery window.
    If it succeeds: consecutive_successes incremented.
    After `success_threshold` (2) consecutive successes → CLOSED (healed).
    If it fails: back to OPEN, recovery_timeout resets.

Transitions:
  CLOSED  → OPEN       after 5 consecutive flush failures
  OPEN    → HALF_OPEN  after 30 seconds since circuit opened
  HALF_OPEN → CLOSED   after 2 consecutive successful trial flushes
  HALF_OPEN → OPEN     on any trial flush failure

Prometheus metric (Phase 3.1 integration):
  pulse_circuit_breaker_state{component="timescale"}
    0 = CLOSED, 1 = OPEN, 2 = HALF_OPEN
"""

import asyncio
import time
import logging
from enum import IntEnum
from typing import Callable, Awaitable, Any

logger = logging.getLogger("pulse.storage.circuit_breaker")


class CircuitState(IntEnum):
    CLOSED    = 0   # Normal — writes pass through
    OPEN      = 1   # Failing — writes rejected immediately
    HALF_OPEN = 2   # Recovering — one trial write allowed


class CircuitBreaker:
    """Database write circuit breaker — 3-state finite state machine.

    Wrap an async flush function with .call() to gate it behind the
    circuit breaker. Use .record_success() / .record_failure() in the
    flush implementation to update state.

    Usage in TimescaleWriter._flush_buffer_locked():
        allowed = await db_circuit_breaker.call(self._do_flush, rows)
        if not allowed:
            # Rows dropped — DB is down, circuit is OPEN
            self._total_dropped += len(rows)

    Thread-safety: all methods run on the asyncio event loop thread.
    """

    def __init__(
        self,
        component:         str = "timescale",
        failure_threshold: int = 5,
        recovery_timeout:  float = 30.0,
        success_threshold: int = 2,
    ) -> None:
        """
        Args:
            component:         Label for log messages and Prometheus metric.
            failure_threshold: Consecutive failures before OPEN. Default: 5.
            recovery_timeout:  Seconds OPEN before allowing a trial. Default: 30.
            success_threshold: Consecutive trial successes before CLOSED. Default: 2.
        """
        self.component          = component
        self.failure_threshold  = failure_threshold
        self.recovery_timeout   = recovery_timeout
        self.success_threshold  = success_threshold

        self._state:                CircuitState = CircuitState.CLOSED
        self._consecutive_failures: int          = 0
        self._consecutive_successes: int         = 0
        self._opened_at:            float        = 0.0   # monotonic time circuit opened
        self._total_rejected:       int          = 0     # total writes rejected (OPEN)
        self._total_trips:          int          = 0     # total times circuit opened

    # ── State query ──────────────────────────────────────────────────────────

    @property
    def state(self) -> CircuitState:
        """Return current circuit state (may auto-transition OPEN→HALF_OPEN)."""
        if self._state == CircuitState.OPEN:
            if time.monotonic() - self._opened_at >= self.recovery_timeout:
                logger.info(
                    f"[CircuitBreaker:{self.component}] Recovery timeout elapsed — "
                    f"transitioning OPEN → HALF_OPEN"
                )
                self._state = CircuitState.HALF_OPEN
                self._consecutive_successes = 0
        return self._state

    @property
    def is_closed(self) -> bool:
        return self.state == CircuitState.CLOSED

    @property
    def is_open(self) -> bool:
        return self.state == CircuitState.OPEN

    @property
    def is_half_open(self) -> bool:
        return self.state == CircuitState.HALF_OPEN

    # ── State updates ─────────────────────────────────────────────────────────

    def record_success(self) -> None:
        """Record a successful DB write.

        CLOSED:    reset failure counter (minor transient errors are forgotten).
        HALF_OPEN: increment success counter; close circuit at threshold.
        OPEN:      no-op (shouldn't happen; OPEN rejects before calling DB).
        """
        if self._state == CircuitState.CLOSED:
            self._consecutive_failures = 0

        elif self._state == CircuitState.HALF_OPEN:
            self._consecutive_successes += 1
            logger.info(
                f"[CircuitBreaker:{self.component}] Trial flush succeeded "
                f"({self._consecutive_successes}/{self.success_threshold})"
            )
            if self._consecutive_successes >= self.success_threshold:
                self._state = CircuitState.CLOSED
                self._consecutive_failures = 0
                self._consecutive_successes = 0
                logger.info(
                    f"[CircuitBreaker:{self.component}] Circuit CLOSED — "
                    f"database connection restored ✅"
                )

    def record_failure(self) -> None:
        """Record a failed DB write.

        CLOSED:    increment failure counter; trip circuit at threshold.
        HALF_OPEN: trial failed — reopen circuit, reset recovery timeout.
        OPEN:      no-op (rejected before reaching DB).
        """
        if self._state == CircuitState.CLOSED:
            self._consecutive_failures += 1
            logger.warning(
                f"[CircuitBreaker:{self.component}] DB write failure "
                f"({self._consecutive_failures}/{self.failure_threshold})"
            )
            if self._consecutive_failures >= self.failure_threshold:
                self._state    = CircuitState.OPEN
                self._opened_at = time.monotonic()
                self._total_trips += 1
                logger.error(
                    f"[CircuitBreaker:{self.component}] Circuit OPEN 🔴 "
                    f"— too many consecutive failures ({self._consecutive_failures}). "
                    f"DB writes will be rejected for {self.recovery_timeout}s. "
                    f"Total trips: {self._total_trips}"
                )

        elif self._state == CircuitState.HALF_OPEN:
            # Trial failed — reopen the circuit
            self._state    = CircuitState.OPEN
            self._opened_at = time.monotonic()
            self._consecutive_successes = 0
            logger.warning(
                f"[CircuitBreaker:{self.component}] Trial flush failed — "
                f"Circuit back to OPEN. Retrying in {self.recovery_timeout}s."
            )

    # ── Gate function ─────────────────────────────────────────────────────────

    async def call(
        self,
        fn: Callable[..., Awaitable[Any]],
        *args: Any,
        **kwargs: Any,
    ) -> bool:
        """Gate an async function call behind the circuit breaker.

        Returns:
            True  — fn was called (circuit CLOSED or HALF_OPEN trial).
            False — fn was rejected (circuit OPEN).

        Callers should check the return value and handle the False case
        (e.g. increment dropped counter, log warning).

        The caller is responsible for calling record_success() / record_failure()
        inside fn based on the actual DB outcome. This design allows the flush
        function to have fine-grained control over what counts as a failure.
        """
        current_state = self.state   # property — may auto-transition OPEN→HALF_OPEN

        if current_state == CircuitState.OPEN:
            self._total_rejected += 1
            if self._total_rejected % 10 == 1:  # Log every 10th rejection to avoid spam
                logger.warning(
                    f"[CircuitBreaker:{self.component}] Write REJECTED (circuit OPEN). "
                    f"Total rejected: {self._total_rejected}. "
                    f"Recovery in "
                    f"{max(0, self.recovery_timeout - (time.monotonic() - self._opened_at)):.0f}s"
                )
            return False

        # CLOSED or HALF_OPEN: allow the call through
        await fn(*args, **kwargs)
        return True

    # ── Observability ─────────────────────────────────────────────────────────

    def get_stats(self) -> dict:
        """Return circuit breaker state for /api/debug/stats and Prometheus."""
        return {
            "component":             self.component,
            "state":                 self.state.name,
            "state_code":            int(self.state),   # 0=CLOSED, 1=OPEN, 2=HALF_OPEN
            "consecutive_failures":  self._consecutive_failures,
            "consecutive_successes": self._consecutive_successes,
            "total_trips":           self._total_trips,
            "total_rejected":        self._total_rejected,
            "failure_threshold":     self.failure_threshold,
            "recovery_timeout_sec":  self.recovery_timeout,
            "success_threshold":     self.success_threshold,
        }


# ── Singleton ─────────────────────────────────────────────────────────────────
# Imported by timescale.py (_flush_buffer_locked uses it as a gate).

db_circuit_breaker = CircuitBreaker(
    component="timescale",
    failure_threshold=5,
    recovery_timeout=30.0,
    success_threshold=2,
)
