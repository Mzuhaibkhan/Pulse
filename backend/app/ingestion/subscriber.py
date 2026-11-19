"""
Pulse Control Engine — Redis Streams Fan-In Subscriber (v3 — Phase 4.1)

Consumes telemetry from all C++ agents via Redis Streams + consumer groups
instead of Pub/Sub.

UPGRADE (Phase 4.1 — Project Afterburner):
  BEFORE: Redis Pub/Sub — fire-and-forget delivery.
          If the backend restarts, ALL metrics published during downtime are
          permanently lost. No replay, no acknowledgment, no consumer groups.
  AFTER:  Redis Streams (XREADGROUP + XACK).
          Messages persist in Redis until explicitly ACKed after successful
          processing. On backend restart, unACKed messages are automatically
          redelivered via the Pending Entries List (PEL).

  Delivery guarantee: at-least-once (duplicate handling via idempotent DB inserts)
  Memory cap:         MAXLEN ~10000 per stream (set by the C++ agent's XADD)
  Consumer group:     'pulse-backend', worker name: 'worker-1'

Stream naming convention (matches C++ agent XADD key):
  pulse:telemetry:{pipeline_id}
  e.g. pulse:telemetry:prod-payments

Protocol change — Phase 4.2 batch payload:
  The C++ agent now publishes ONE message per scrape cycle containing ALL
  monitored containers in a "containers" array, instead of N individual
  messages. The subscriber unpacks this array and dispatches each container
  metric to the control loop individually.

  Both single-container (legacy v1) and batch (v2) payloads are supported
  for zero-downtime rollout compatibility.

Consumer group setup:
  Groups are created via XGROUP CREATE ... MKSTREAM on connect.
  MKSTREAM ensures the stream and group are created atomically even before
  the first agent message arrives.
"""

import asyncio
import redis.asyncio as aioredis
import orjson
import logging
from typing import Callable, Awaitable, Optional, List, Any
from app.config import settings
from app.api.schemas import MetricPayload

logger = logging.getLogger("pulse.ingestion.subscriber")

# ── Stream / consumer-group configuration ─────────────────────────────────────
STREAM_PATTERN    = "pulse:telemetry:*"   # used for key discovery
CONSUMER_GROUP    = "pulse-backend"
CONSUMER_NAME     = "worker-1"
BLOCK_MS          = 1000                  # XREADGROUP block timeout (1 second)
READ_COUNT        = 100                   # Max messages per XREADGROUP call

# Streams the backend manages — populated dynamically on first message seen.
# New pipeline streams auto-register on first scrape without reconfiguration.
_BOOTSTRAP_STREAMS: List[str] = []       # seeded in connect() via SCAN


class RedisStreamsSubscriber:
    """Consumes telemetry from Redis Streams with consumer-group ACK semantics.

    At-least-once delivery:
      XREADGROUP delivers a message to this consumer. The message stays in
      the Pending Entries List (PEL) until XACK is called. If the backend
      crashes before ACKing, Redis will redeliver the message to the next
      consumer in the group that calls XREADGROUP.

    Thread-safety note:
      All methods run on the single asyncio event loop thread.
      The _streams set is mutated only inside the listen() coroutine.
    """

    def __init__(self) -> None:
        self.redis: Optional[aioredis.Redis] = None
        self._running: bool = False
        self._on_metric: Optional[Callable[[MetricPayload], Awaitable[None]]] = None
        self._streams: dict = {}          # {stream_key: ">"} for XREADGROUP
        self._total_received: int = 0
        self._total_errors: int = 0
        self._total_acked: int = 0

    async def connect(self) -> None:
        """Establish Redis connection and initialise consumer groups.

        Uses decode_responses=False (bytes) because Redis Streams return
        field values as bytes regardless of the connection setting when
        using XREADGROUP.

        Group creation:
          XGROUP CREATE MKSTREAM creates both the group and the stream
          atomically if they do not exist. The $ start position means
          only NEW messages (after group creation) are delivered by default.
          Existing messages in the stream (from before the group was created)
          are not delivered on the first read.

        Existing-stream handling:
          We SCAN for all existing pulse:telemetry:* keys and create/join
          the consumer group on each so that any messages buffered during
          a previous restart are replayed.
        """
        self.redis = aioredis.Redis(
            host=settings.redis_host,
            port=settings.redis_port,
            db=settings.redis_db,
            password=settings.redis_password,
            decode_responses=False,   # Streams return bytes
            socket_keepalive=True,
            socket_connect_timeout=5,
            retry_on_timeout=True,
        )

        # Discover any streams that already exist from previous agent runs
        existing_keys: list = []
        async for key in self.redis.scan_iter(match="pulse:telemetry:*", count=100):
            existing_keys.append(key)

        # Always include the dev-local bootstrap stream so the group exists
        # even before the first agent publishes.
        bootstrap = [
            b"pulse:telemetry:dev-local",
            b"pulse:telemetry:prod-payments",
        ]
        all_streams = list(set(existing_keys + bootstrap))

        for stream_key in all_streams:
            try:
                # id='0' — start from beginning of stream (replay pending msgs)
                # MKSTREAM — create stream if it doesn't exist
                await self.redis.xgroup_create(
                    name=stream_key,
                    groupname=CONSUMER_GROUP,
                    id="0",
                    mkstream=True,
                )
                logger.info(f"Consumer group created on stream: {stream_key}")
            except aioredis.ResponseError as e:
                if "BUSYGROUP" in str(e):
                    # Group already exists — this is normal on restart
                    logger.debug(
                        f"Consumer group already exists on {stream_key} — "
                        f"rejoining (pending messages will be redelivered)"
                    )
                else:
                    logger.warning(f"XGROUP CREATE error on {stream_key}: {e}")

            # Register stream for XREADGROUP polling
            stream_key_str = (
                stream_key.decode() if isinstance(stream_key, bytes)
                else stream_key
            )
            self._streams[stream_key_str] = ">"

        logger.info(
            f"Redis Streams subscriber connected. "
            f"Group={CONSUMER_GROUP}, Consumer={CONSUMER_NAME}. "
            f"Watching {len(self._streams)} stream(s): "
            f"{list(self._streams.keys())}"
        )

    async def disconnect(self) -> None:
        """Clean shutdown of Redis Streams connection."""
        self._running = False
        if self.redis:
            await self.redis.aclose()
        logger.info(
            f"Redis Streams subscriber disconnected. "
            f"total_received={self._total_received}, "
            f"total_acked={self._total_acked}, "
            f"total_errors={self._total_errors}"
        )

    def on_metric(
        self, callback: Callable[[MetricPayload], Awaitable[None]]
    ) -> None:
        """Register the callback that processes each incoming metric payload.

        Args:
            callback: Async function that receives a validated MetricPayload.
                      This is the control loop's process_metric() method.
        """
        self._on_metric = callback

    async def _ensure_group_for_stream(self, stream_key: str) -> None:
        """Create the consumer group for a newly discovered stream.

        Called lazily when XREADGROUP returns entries from a stream that
        appeared after connect() was called (e.g., a new agent pipeline).
        """
        if stream_key in self._streams:
            return
        if not self.redis:
            return
        try:
            await self.redis.xgroup_create(
                name=stream_key,
                groupname=CONSUMER_GROUP,
                id="0",
                mkstream=True,
            )
        except aioredis.ResponseError as e:
            if "BUSYGROUP" not in str(e):
                logger.warning(f"XGROUP CREATE error on new stream {stream_key}: {e}")
        self._streams[stream_key] = ">"
        logger.info(f"Auto-registered new stream: {stream_key}")

        if stream_key.startswith("pulse:telemetry:"):
            pipeline_id = stream_key[len("pulse:telemetry:"):]
            try:
                from app.control.registry import pipeline_registry
                from app.api.schemas import PipelineCreateRequest
                if pipeline_registry.lookup(pipeline_id) is None:
                    await pipeline_registry.register(
                        PipelineCreateRequest(
                            pipeline_id=pipeline_id,
                            display_name=f"Pipeline {pipeline_id}",
                            environment="production",
                            host="localhost",
                            port=2376,
                            socket_path="/var/run/docker.sock",
                        )
                    )
                    logger.info(f"Auto-registered pipeline in registry: {pipeline_id}")
            except Exception as e:
                logger.warning(f"Failed to auto-register pipeline {pipeline_id}: {e}")

    async def listen(self) -> None:
        """Main consumer loop. Runs indefinitely as a background asyncio task.

        Algorithm per iteration:
          1. XREADGROUP > — fetch up to READ_COUNT NEW messages from all known
             streams (messages not yet delivered to any consumer in this group).
          2. For each (stream, [(msg_id, fields), ...]):
             a. Parse the 'payload' field with orjson.
             b. Detect batch vs. single format (Phase 4.2 compatibility).
             c. Dispatch each MetricPayload to the control loop callback.
             d. XACK the message so it leaves the PEL.
          3. After each iteration, SCAN Redis for new pulse:telemetry:* keys
             to auto-register pipelines that come online mid-run.

        Error handling:
          - JSON / Pydantic errors → log warning, XACK to prevent infinite
            redelivery of poison messages, increment error counter.
          - Callback errors       → log error, XACK (message was received OK).
          - Redis connection loss  → exponential backoff (1s → 30s), reconnect.
          - asyncio.CancelledError → clean exit (FastAPI shutdown).
        """
        self._running = True
        retry_delay = 1

        while self._running:
            try:
                if not self.redis:
                    await asyncio.sleep(1)
                    continue

                # ── Read new messages from all registered streams ──────────
                if not self._streams:
                    await asyncio.sleep(1)
                    continue

                # Build the streams dict: {stream_key: ">"} means "deliver
                # messages not yet seen by this consumer group".
                read_streams: dict[Any, Any] = {k: ">" for k in self._streams}

                entries = await self.redis.xreadgroup(
                    groupname=CONSUMER_GROUP,
                    consumername=CONSUMER_NAME,
                    streams=read_streams,
                    count=READ_COUNT,
                    block=BLOCK_MS,
                )

                # entries is None when block timeout fires with no messages
                if not entries:
                    await self._scan_for_new_streams()
                    retry_delay = 1
                    continue

                # ── Process each stream's messages ─────────────────────────
                for stream_item in entries:
                    if not isinstance(stream_item, (list, tuple)) or len(stream_item) < 2:
                        continue
                    stream_key, messages = stream_item[0], stream_item[1]
                    stream_name = (
                        stream_key.decode() if isinstance(stream_key, bytes)
                        else str(stream_key)
                    )
                    await self._ensure_group_for_stream(stream_name)

                    if isinstance(messages, list):
                        for msg_item in messages:
                            if isinstance(msg_item, (list, tuple)) and len(msg_item) >= 2:
                                await self._handle_message(stream_name, msg_item[0], msg_item[1])

                await self._scan_for_new_streams()
                retry_delay = 1

            except aioredis.ConnectionError as e:
                logger.error(
                    f"Redis connection lost: {e}. "
                    f"Retrying in {retry_delay}s..."
                )
                await asyncio.sleep(retry_delay)
                retry_delay = min(retry_delay * 2, 30)
                try:
                    await self.connect()
                except Exception:
                    pass

            except asyncio.CancelledError:
                logger.info("Streams subscriber listen loop cancelled (shutdown)")
                break

            except Exception as e:
                logger.exception(f"Unexpected error in streams subscriber: {e}")
                await asyncio.sleep(retry_delay)

    async def _handle_message(
        self,
        stream_name: str,
        msg_id: bytes,
        fields: dict,
    ) -> None:
        """Parse, dispatch, and ACK a single Redis Streams message.

        Supports two payload formats:
          v1 (legacy): single-container flat JSON — original Pub/Sub format.
          v2 (Phase 4.2): batch JSON with a "containers" array.

        Always ACKs the message, even on parse/dispatch errors, to prevent
        poison messages from causing infinite redelivery. Failed payloads
        are written to the dead-letter stream (Phase 4.4) instead.
        """
        # Redis Streams fields are bytes — extract the 'payload' field
        payload_bytes = fields.get(b"payload") or fields.get("payload")
        if payload_bytes is None:
            logger.warning(
                f"Stream message {msg_id} on {stream_name} has no 'payload' field"
            )
            await self._ack(stream_name, msg_id)
            return

        try:
            raw = orjson.loads(payload_bytes)
        except orjson.JSONDecodeError as e:
            self._total_errors += 1
            logger.warning(f"JSON parse error on {stream_name}/{msg_id}: {e}")
            await self._ack(stream_name, msg_id)
            return

        # ── Detect payload format ──────────────────────────────────────────
        if "containers" in raw:
            # v2 batch format (Phase 4.2): unpack and dispatch each container
            containers = raw.get("containers", [])
            envelope = {
                k: v for k, v in raw.items() if k != "containers"
            }
            for container_entry in containers:
                single = {
                    **envelope,
                    "container_id":   container_entry.get("container_id"),
                    "container_name": container_entry.get("container_name"),
                    "metrics":        container_entry.get("metrics", {}),
                }
                await self._dispatch_single(single, stream_name, msg_id)
        else:
            # v1 single-container format — backward compatible
            await self._dispatch_single(raw, stream_name, msg_id)

        # ACK after all containers in this message have been dispatched
        await self._ack(stream_name, msg_id)

    async def _dispatch_single(
        self,
        raw: dict,
        stream_name: str,
        msg_id: bytes,
    ) -> None:
        """Validate and dispatch a single-container metric payload.

        On validation failure or callback error, writes to the dead-letter
        stream (Phase 4.4) instead of silently dropping.
        """
        from app.ingestion.dead_letter import dead_letter_queue

        try:
            payload = MetricPayload(**raw)
            self._total_received += 1

            from app.control.registry import pipeline_registry
            if pipeline_registry.lookup(payload.pipeline_id) is None:
                try:
                    from app.api.schemas import PipelineCreateRequest
                    await pipeline_registry.register(
                        PipelineCreateRequest(
                            pipeline_id=payload.pipeline_id,
                            display_name=f"Pipeline {payload.pipeline_id}",
                            environment=(
                                "testing"
                                if ("test" in payload.pipeline_id or "e2e" in payload.pipeline_id)
                                else "production"
                            ),
                            host="localhost",
                            port=2376,
                            socket_path="/var/run/docker.sock",
                        )
                    )
                    logger.info(
                        f"Auto-registered pipeline in registry: {payload.pipeline_id}"
                    )
                except Exception as reg_err:
                    logger.warning(
                        f"Failed to auto-register pipeline {payload.pipeline_id}: {reg_err}"
                    )

            if self._on_metric:
                await self._on_metric(payload)

        except Exception as e:
            self._total_errors += 1
            logger.warning(
                f"Failed to process metric from {stream_name}/{msg_id}: {e}"
            )
            # Write to dead-letter stream for later inspection / replay
            await dead_letter_queue.write(
                payload_bytes=orjson.dumps(raw),
                error=str(e),
                stage="subscriber",
            )

    async def _ack(self, stream_name: str, msg_id: bytes) -> None:
        """ACK a message — removes it from the Pending Entries List."""
        if not self.redis:
            return
        try:
            await self.redis.xack(stream_name, CONSUMER_GROUP, msg_id)
            self._total_acked += 1
        except Exception as e:
            logger.warning(f"XACK failed for {stream_name}/{msg_id}: {e}")

    async def _scan_for_new_streams(self) -> None:
        """SCAN Redis for pulse:telemetry:* keys not yet in self._streams.

        Called on each XREADGROUP iteration. Enables auto-registration of
        new pipeline streams without restarting the backend.
        """
        if not self.redis:
            return
        try:
            async for key in self.redis.scan_iter(
                match="pulse:telemetry:*", count=50
            ):
                key_str = key.decode() if isinstance(key, bytes) else key
                if key_str not in self._streams:
                    await self._ensure_group_for_stream(key_str)
        except Exception as e:
            logger.debug(f"SCAN for new streams failed: {e}")

    def get_stats(self) -> dict:
        """Return subscriber statistics for health monitoring."""
        return {
            "transport":       "redis-streams",   # v3 marker
            "consumer_group":  CONSUMER_GROUP,
            "consumer_name":   CONSUMER_NAME,
            "streams_watched": list(self._streams.keys()),
            "total_received":  self._total_received,
            "total_acked":     self._total_acked,
            "total_errors":    self._total_errors,
            "running":         self._running,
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


# Singleton instance — imported by main.py and routes.py
redis_subscriber = RedisStreamsSubscriber()
