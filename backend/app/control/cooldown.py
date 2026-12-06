"""
Pulse Control Engine — Redis TTL Cooldown Manager

Prevents catastrophic remediation loops by enforcing a cooldown period
after each action on a (pipeline_id, container_id) pair.

Key format:  cooldown:{pipeline_id}:{container_id}

CRITICAL:  Keys are scoped by BOTH pipeline_id AND container_id.
Without this, a cooldown on Pipeline A's checkout service could
suppress a legitimate action on Pipeline B's payments service.

Mechanism:  Redis SET NX EX — the slot is claimed atomically and the key
expires automatically when the cooldown period ends. No cleanup needed.

Storm guard:  every claim made by this process is mirrored in memory.
When Redis is unreachable, the mirror decides instead of failing open on
every metric — otherwise a Redis outage would restart the same container
on every scrape interval for the whole outage.
"""

import time
import logging
import redis.asyncio as aioredis
from typing import Dict, Optional
from app.config import settings

logger = logging.getLogger("pulse.control.cooldown")


class CooldownManager:
    """Manages cooldown windows using Redis TTL keys."""

    def __init__(self):
        self.redis: Optional[aioredis.Redis] = None
        # In-process mirror of live cooldowns: key -> monotonic expiry.
        # Bounded by one entry per (pipeline, container) seen within its TTL.
        self._local_claims: Dict[str, float] = {}

    def _key(self, pipeline_id: str, container_id: str) -> str:
        """Build the Redis key for a cooldown entry."""
        return f"cooldown:{pipeline_id}:{container_id}"

    def _client(self) -> aioredis.Redis:
        """Return the live Redis client, or raise if connect() hasn't run.

        Every public method below wraps its Redis call in `try/except
        Exception`, so this RuntimeError surfaces as that method's
        documented fail-open default plus a logged error — matching the
        behavior we already have for a mid-flight Redis outage.
        """
        if self.redis is None:
            raise RuntimeError(
                "CooldownManager is not connected — call connect() first"
            )
        return self.redis

    # ── In-process mirror ──────────────────────────────────────────

    def _prune_local(self) -> None:
        """Drop expired mirror entries."""
        now = time.monotonic()
        for key in [k for k, expiry in self._local_claims.items() if expiry <= now]:
            del self._local_claims[key]

    def _local_remaining(self, key: str) -> int:
        """Whole seconds left on the in-process claim for `key` (0 when none)."""
        self._prune_local()
        remaining = self._local_claims.get(key, 0.0) - time.monotonic()
        return max(0, int(remaining))

    def _remember_local(self, key: str, ttl: int) -> None:
        """Record a claim in the mirror so it survives a Redis outage."""
        self._prune_local()
        self._local_claims[key] = time.monotonic() + ttl

    async def try_claim(self, pipeline_id: str, container_id: str, ttl: int) -> bool:
        """Atomically claim the remediation slot for a (pipeline, container) pair.

        Uses Redis SET NX EX — one round-trip that checks and sets the cooldown
        together. The former EXISTS → execute → SETEX sequence left a window
        between the check and the set in which two predictions for the same
        container could both start a restart.

        Args:
            pipeline_id:  The pipeline that owns the container.
            container_id: The container about to be acted upon.
            ttl:          Cooldown duration in seconds.

        Returns:
            True  — the slot was free and is now held for `ttl` seconds.
            False — a cooldown is already active; the action must be suppressed.

        If Redis is unreachable the mirror decides and a free slot is still
        claimed (fail open, as before) — but the mirror then blocks repeat
        claims locally, so the outage cannot turn into a restart loop.
        """
        key = self._key(pipeline_id, container_id)
        if self._local_remaining(key) > 0:
            return False
        try:
            claimed = bool(await self._client().set(key, "1", ex=ttl, nx=True))
        except Exception as e:
            logger.error(f"Cooldown claim failed, using local mirror: {e}")
            self._remember_local(key, ttl)
            return True
        if claimed:
            self._remember_local(key, ttl)
        return claimed

    async def connect(self) -> None:
        """Initialize a dedicated Redis connection for cooldowns.

        Uses a separate connection from the Pub/Sub subscriber because
        Pub/Sub connections can't execute regular commands while subscribed.
        """
        self.redis = aioredis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            password=settings.redis_password,
            decode_responses=True,
            socket_keepalive=True,
            socket_connect_timeout=5,
            retry_on_timeout=True,
        )
        logger.info(
            f"Cooldown manager connected "
            f"(Redis: {settings.redis_host}:{settings.redis_port})"
        )

    async def disconnect(self) -> None:
        """Close the Redis connection."""
        if self.redis:
            await self.redis.close()
            logger.info("Cooldown manager disconnected")

    async def is_cooling_down(
        self, pipeline_id: str, container_id: str
    ) -> bool:
        """Check if a (pipeline, container) pair is in cooldown.

        Uses Redis EXISTS — O(1) operation, < 1ms latency.

        Returns True if a cooldown is active, False otherwise.
        """
        key = self._key(pipeline_id, container_id)
        if self._local_remaining(key) > 0:
            return True
        try:
            return bool(await self._client().exists(key))
        except Exception as e:
            logger.error(f"Cooldown check failed: {e}")
            # Fail OPEN: if we can't check cooldown, allow the action.
            # Failing CLOSED would suppress legitimate remediations.
            # The mirror still holds any claim made during this outage.
            return self._local_remaining(key) > 0

    async def set_cooldown(
        self, pipeline_id: str, container_id: str, ttl: int
    ) -> None:
        """Set a cooldown on a (pipeline, container) pair.

        Uses Redis SETEX — the key automatically expires after ttl seconds.

        Args:
            pipeline_id:  The pipeline that owns the container.
            container_id: The container that was acted upon.
            ttl:          Cooldown duration in seconds.

        Also mirrored in-process; use try_claim() on the remediation path,
        since that cannot race.
        """
        key = self._key(pipeline_id, container_id)
        self._remember_local(key, ttl)
        try:
            await self._client().setex(key, ttl, "1")
            logger.info(
                f"Cooldown set: {pipeline_id}/{container_id} "
                f"for {ttl}s"
            )
        except Exception as e:
            logger.error(f"Failed to set cooldown: {e}")

    async def get_remaining_ttl(
        self, pipeline_id: str, container_id: str
    ) -> int:
        """Get remaining cooldown time in seconds.

        Returns:
            Positive int: seconds remaining
            -1:           no cooldown set
            -2:           key exists but has no TTL (shouldn't happen)
        """
        key = self._key(pipeline_id, container_id)
        try:
            return await self._client().ttl(key)
        except Exception as e:
            logger.error(f"Failed to get TTL: {e}")
            remaining = self._local_remaining(key)
            return remaining if remaining > 0 else -1

    async def clear_cooldown(
        self, pipeline_id: str, container_id: str
    ) -> bool:
        """Clear a cooldown (admin override).

        Returns True if the cooldown existed and was removed.
        """
        key = self._key(pipeline_id, container_id)
        self._local_claims.pop(key, None)
        try:
            removed = await self._client().delete(key)
            if removed:
                logger.info(
                    f"Cooldown cleared (admin): {pipeline_id}/{container_id}"
                )
            return bool(removed)
        except Exception as e:
            logger.error(f"Failed to clear cooldown: {e}")
            return False

    async def get_active_count(self) -> int:
        """Count all currently active cooldowns.

        Uses SCAN with pattern matching — KEYS would block the single Redis
        thread on a large keyspace. Acceptable for dashboard status where an
        exact count isn't latency-critical.
        """
        count = 0
        try:
            async for _ in self._client().scan_iter(match="cooldown:*", count=100):
                count += 1
            return count
        except Exception as e:
            logger.error(f"Failed to count cooldowns: {e}")
            return 0

    async def health_check(self) -> bool:
        """Ping Redis to verify the cooldown connection is alive."""
        try:
            if self.redis:
                await self.redis.ping()
                return True
            return False
        except Exception:
            return False


# Singleton instance
cooldown_manager = CooldownManager()
