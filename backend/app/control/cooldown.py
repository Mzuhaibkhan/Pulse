"""
Pulse Control Engine — Redis TTL Cooldown Manager

Prevents catastrophic remediation loops by enforcing a cooldown period
after each action on a (pipeline_id, container_id) pair.

Key format:  cooldown:{pipeline_id}:{container_id}

CRITICAL:  Keys are scoped by BOTH pipeline_id AND container_id.
Without this, a cooldown on Pipeline A's checkout service could
suppress a legitimate action on Pipeline B's payments service.

Mechanism:  Redis SETEX with TTL — the key automatically expires
when the cooldown period ends. No cleanup needed.
"""

import redis.asyncio as aioredis
from typing import Optional
from app.config import settings
import logging

logger = logging.getLogger("pulse.control.cooldown")


class CooldownManager:
    """Manages cooldown windows using Redis TTL keys."""

    def __init__(self):
        self.redis: Optional[aioredis.Redis] = None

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
        try:
            key = self._key(pipeline_id, container_id)
            return bool(await self._client().exists(key))
        except Exception as e:
            logger.error(f"Cooldown check failed: {e}")
            # Fail OPEN: if we can't check cooldown, allow the action.
            # Failing CLOSED would suppress legitimate remediations.
            return False

    async def set_cooldown(
        self, pipeline_id: str, container_id: str, ttl: int
    ) -> None:
        """Set a cooldown on a (pipeline, container) pair.

        Uses Redis SETEX — the key automatically expires after ttl seconds.

        Args:
            pipeline_id:  The pipeline that owns the container.
            container_id: The container that was acted upon.
            ttl:          Cooldown duration in seconds.
        """
        try:
            key = self._key(pipeline_id, container_id)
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
        try:
            key = self._key(pipeline_id, container_id)
            ttl = await self._client().ttl(key)
            return ttl
        except Exception as e:
            logger.error(f"Failed to get TTL: {e}")
            return -1

    async def clear_cooldown(
        self, pipeline_id: str, container_id: str
    ) -> bool:
        """Clear a cooldown (admin override).

        Returns True if the cooldown existed and was removed.
        """
        try:
            key = self._key(pipeline_id, container_id)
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

        Uses Redis KEYS with pattern matching — acceptable for
        dashboard status where exact count isn't latency-critical.
        """
        try:
            keys = await self._client().keys("cooldown:*")
            return len(keys)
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
