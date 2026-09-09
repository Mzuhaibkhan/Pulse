"""
Pulse Control Engine — Redis Pub/Sub Fan-In Subscriber

Subscribes to all telemetry channels from all C++ agents via pattern:
  pulse:telemetry:*

This matches ALL pipeline channels:
  - pulse:telemetry:prod-payments
  - pulse:telemetry:staging-checkout
  - pulse:telemetry:dev-local
  - etc.

Any new pipeline automatically starts flowing through this subscriber
without any reconfiguration — just deploy a new agent with a new pipeline_id.

Message format (from C++ agent):
  {
    "pipeline_id": "prod-payments",
    "container_id": "a1b2c3d4e5f6",
    "container_name": "payments-web-3",
    "timestamp": "2026-08-15T01:15:03.412Z",
    "agent_version": "1.0.0",       // v2 field
    "host_hostname": "worker-01",   // v2 field
    "collection_duration_ms": 4,    // v2 field
    "metrics": { ... }
  }
"""

import asyncio
import redis.asyncio as aioredis
import orjson
import logging
from typing import Callable, Awaitable, Optional
from app.config import settings
from app.api.schemas import MetricPayload

logger = logging.getLogger("pulse.ingestion.subscriber")


class RedisSubscriber:
    """Subscribes to all pulse:telemetry:* channels via Redis Pub/Sub.

    Acts as the fan-in listener, receiving tagged metric streams
    from all C++ telemetry agents across the fleet.
    """

    def __init__(self):
        self.redis: Optional[aioredis.Redis] = None
        self.pubsub: Optional[aioredis.client.PubSub] = None
        self._running: bool = False
        self._on_metric: Optional[Callable[[MetricPayload], Awaitable[None]]] = None
        self._total_received: int = 0
        self._total_errors: int = 0

    async def connect(self) -> None:
        """Establish Redis connection and subscribe to telemetry pattern.

        Connection settings:
          decode_responses=True      — auto-decode bytes to str
          socket_keepalive=True      — detect dead connections via TCP keepalive
          socket_connect_timeout=5   — 5-second timeout on initial connect
          retry_on_timeout=True      — auto-retry on timeout errors
        """
        self.redis = aioredis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            decode_responses=True,
            socket_keepalive=True,
            socket_connect_timeout=5,
            retry_on_timeout=True,
        )
        self.pubsub = self.redis.pubsub()
        await self.pubsub.psubscribe("pulse:telemetry:*")
        logger.info(
            f"Subscribed to pattern: pulse:telemetry:* "
            f"(Redis: {settings.redis_host}:{settings.redis_port})"
        )

    async def disconnect(self) -> None:
        """Clean shutdown of Redis Pub/Sub connection."""
        self._running = False
        if self.pubsub:
            await self.pubsub.punsubscribe("pulse:telemetry:*")
            await self.pubsub.close()
        if self.redis:
            await self.redis.close()
        logger.info(
            f"Redis subscriber disconnected. "
            f"Total received: {self._total_received}, "
            f"Total errors: {self._total_errors}"
        )

    def on_metric(
        self, callback: Callable[[MetricPayload], Awaitable[None]]
    ) -> None:
        """Register the callback that processes each incoming metric.

        Args:
            callback: Async function that receives a validated MetricPayload.
                      This is the control loop's process_metric() method.
        """
        self._on_metric = callback

    async def listen(self) -> None:
        """Main listener loop. Runs indefinitely as a background asyncio task.

        For each message received:
          1. Validate it is a 'pmessage' (pattern-matched message)
          2. Parse JSON payload using orjson (3-10x faster than stdlib json)
          3. Validate against MetricPayload Pydantic model
          4. Dispatch to the registered callback (control loop)

        Error handling:
          - JSON parse error        → log warning, skip message, continue
          - Pydantic validation     → log warning, skip message, continue
          - Callback error          → log error, skip message, continue
          - Redis connection loss   → reconnect with exponential backoff (max 30s)
          - Task cancellation       → clean exit (FastAPI shutdown)
        """
        self._running = True
        retry_delay = 1  # seconds, doubles on each failure up to 30s

        while self._running:
            try:
                async for message in self.pubsub.listen():
                    if not self._running:
                        break

                    # Only process pattern-matched messages.
                    # Other types: 'psubscribe', 'punsubscribe' confirmations.
                    if message["type"] != "pmessage":
                        continue

                    try:
                        # orjson is 3-10x faster than json.loads
                        raw_data = orjson.loads(message["data"])
                        payload = MetricPayload(**raw_data)
                        self._total_received += 1

                        if self._on_metric:
                            await self._on_metric(payload)

                    except orjson.JSONDecodeError as e:
                        self._total_errors += 1
                        logger.warning(
                            f"Invalid JSON from channel "
                            f"{message.get('channel')}: {e}"
                        )
                    except Exception as e:
                        self._total_errors += 1
                        logger.warning(f"Failed to process metric: {e}")

                # Successful loop exit → reset backoff
                retry_delay = 1

            except aioredis.ConnectionError as e:
                logger.error(
                    f"Redis connection lost: {e}. "
                    f"Retrying in {retry_delay}s..."
                )
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 30)  # max 30s backoff
                try:
                    await self.connect()
                except Exception:
                    pass  # Will retry on next loop iteration

            except asyncio.CancelledError:
                logger.info("Subscriber listen loop cancelled (shutdown)")
                break

            except Exception as e:
                logger.exception(f"Unexpected error in subscriber: {e}")
                await asyncio.sleep(retry_delay)

    def get_stats(self) -> dict:
        """Return subscriber statistics for health monitoring."""
        return {
            "total_received": self._total_received,
            "total_errors":   self._total_errors,
            "running":        self._running,
        }

    async def health_check(self) -> bool:
        """Ping Redis to verify the connection is alive."""
        try:
            if self.redis:
                await self.redis.ping()
                return True
            return False
        except Exception:
            return False


# Singleton instance
redis_subscriber = RedisSubscriber()
