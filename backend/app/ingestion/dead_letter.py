"""
Pulse Control Engine — Dead Letter Queue (Phase 4.4)

When a metric payload fails all processing stages (subscriber parse error,
Pydantic validation failure, or catastrophic control loop failure), it is
written to a Redis Stream dead-letter queue instead of being silently dropped.

Design:
  Stream key:  pulse:dead-letter
  Max length:  5,000 entries (MAXLEN ~5000 — approximate trimming)
  Fields:      payload, error, stage, timestamp

  The MAXLEN cap prevents unbounded Redis memory growth during sustained
  failures (e.g. a badly formatted agent deployment flooding the subscriber
  with invalid payloads).

Admin API:
  GET /api/debug/dead-letters — returns recent dead-letter entries for inspection.
  These entries can be replayed manually or used to diagnose agent bugs.

Usage in the subscriber (Phase 4.1):
  On any payload parse/dispatch failure, the subscriber calls:
    await dead_letter_queue.write(
        payload_bytes=<raw bytes>,
        error=<exception string>,
        stage="subscriber",
    )

  This ensures failed metrics are preserved for debugging instead of
  silently vanishing at 330 msgs/sec.
"""

import orjson
import logging
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any
import redis.asyncio as aioredis
from app.config import settings

logger = logging.getLogger("pulse.ingestion.dead_letter")

DEAD_LETTER_STREAM = "pulse:dead-letter"
MAX_LEN            = 5000   # Approximate cap (MAXLEN ~) — prevents OOM during sustained failure


class DeadLetterQueue:
    """Writes failed metric payloads to a bounded Redis Stream.

    Provides read access for the admin API endpoint.
    Thread-safety: all methods are async and run on the event loop thread.
    """

    def __init__(self) -> None:
        self.redis: Optional[aioredis.Redis] = None
        self._total_written: int = 0

    async def connect(self) -> None:
        """Create a dedicated Redis connection for the dead-letter stream.

        Separate from the subscriber's connection so dead-letter writes
        don't interfere with the subscriber's XREADGROUP calls.
        """
        self.redis = aioredis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            password=settings.redis_password,
            decode_responses=False,
            socket_keepalive=True,
            socket_connect_timeout=5,
        )
        logger.info(
            f"Dead-letter queue connected "
            f"(stream={DEAD_LETTER_STREAM}, maxlen={MAX_LEN})"
        )

    async def disconnect(self) -> None:
        """Close the dead-letter Redis connection."""
        if self.redis:
            await self.redis.aclose()
            self.redis = None
        logger.info(
            f"Dead-letter queue disconnected. "
            f"total_written={self._total_written}"
        )

    async def write(
        self,
        payload_bytes: bytes,
        error: str,
        stage: str,
    ) -> None:
        """Write a failed payload to the dead-letter stream.

        Args:
            payload_bytes: The raw JSON bytes of the metric payload.
                           Stored as-is for potential later replay.
            error:         The exception message describing why it failed.
            stage:         Which processing stage failed: 'subscriber',
                           'feature_engine', 'classifier', 'storage', etc.

        On write failure (e.g. Redis down), logs a warning and returns —
        dead-letter writes are best-effort; we must not crash the subscriber
        loop trying to preserve a failed message.
        """
        if not self.redis:
            logger.warning(
                "Dead-letter write skipped: no Redis connection. "
                f"stage={stage}, error={error}"
            )
            return

        fields: dict[Any, Any] = {
            b"payload":   payload_bytes,
            b"error":     error.encode("utf-8", errors="replace"),
            b"stage":     stage.encode("utf-8"),
            b"timestamp": datetime.now(timezone.utc).isoformat().encode(),
        }

        try:
            await self.redis.xadd(
                name=DEAD_LETTER_STREAM,
                fields=fields,
                maxlen=MAX_LEN,
                approximate=True,  # ~MAXLEN — amortised O(1) trimming
            )
            self._total_written += 1
            logger.warning(
                f"Dead-letter entry written: stage={stage}, error={error[:120]}"
            )
        except Exception as e:
            # Never raise — dead-letter failure must not crash the subscriber
            logger.error(f"Failed to write to dead-letter stream: {e}")

    async def read_recent(self, count: int = 50) -> List[Dict]:
        """Read the most recent `count` dead-letter entries.

        Used by GET /api/debug/dead-letters.

        Returns:
            List of dicts with keys: id, payload, error, stage, timestamp.
            Ordered from oldest to newest (Redis Streams natural order).
            Returns [] if Redis is unavailable.
        """
        if not self.redis:
            return []

        try:
            # XREVRANGE returns newest-first; we reverse for chronological order
            raw_entries = await self.redis.xrevrange(
                DEAD_LETTER_STREAM, count=count
            )
        except Exception as e:
            logger.warning(f"Failed to read dead-letter stream: {e}")
            return []

        if not raw_entries:
            return []

        results = []
        for entry_id, fields in reversed(raw_entries):  # chronological order
            if not fields:
                continue
            entry_id_str = (
                entry_id.decode() if isinstance(entry_id, bytes) else str(entry_id)
            )

            # Decode fields — stored as bytes
            def _decode(v: Any) -> str:
                return v.decode("utf-8", errors="replace") if isinstance(v, bytes) else str(v or "")

            payload_raw = fields.get(b"payload") or fields.get("payload", b"")
            try:
                payload_obj = orjson.loads(payload_raw)
            except Exception:
                payload_obj = _decode(payload_raw)

            results.append({
                "id":        entry_id_str,
                "payload":   payload_obj,
                "error":     _decode(fields.get(b"error", b"")),
                "stage":     _decode(fields.get(b"stage", b"")),
                "timestamp": _decode(fields.get(b"timestamp", b"")),
            })

        return results

    async def get_length(self) -> int:
        """Return the current number of entries in the dead-letter stream."""
        if not self.redis:
            return 0
        try:
            return await self.redis.xlen(DEAD_LETTER_STREAM)
        except Exception:
            return 0

    def get_stats(self) -> dict:
        """Return dead-letter queue statistics."""
        return {
            "stream":        DEAD_LETTER_STREAM,
            "max_len":       MAX_LEN,
            "total_written": self._total_written,
        }

    async def health_check(self) -> bool:
        """Ping Redis to verify the dead-letter connection is alive."""
        try:
            if self.redis:
                await self.redis.ping()
                return True
            return False
        except Exception:
            return False


# Singleton instance — imported by subscriber.py and routes.py
dead_letter_queue = DeadLetterQueue()
