"""
Pulse Control Engine — Metric Dispatcher (sharded worker queues)

Decouples the Redis Streams listener from the control loop.

BEFORE: the subscriber awaited control_loop.process_metric() for every
        payload. Each metric paid for feature engineering, a thread-pool
        inference, a DB insert and a WebSocket fan-out (up to 500ms per slow
        client) before the listener could read the next message. One slow
        dashboard client stalled ingestion for every pipeline.
AFTER:  the listener only enqueues. Sharded workers run the control loop, so
        a slow stage delays its own shard and nothing else.

ORDERING — why shards instead of one shared queue:
  The feature engine keeps per-(pipeline, container) history and resets it
  when a timestamp goes backwards. With several workers pulling from one
  queue, two metrics of the same container could be processed out of order
  and silently wipe that container's features. Each (pipeline, container) is
  therefore hashed to exactly one shard with exactly one worker.

BACKPRESSURE:
  Each shard is bounded (settings.processing_queue_size). submit() blocks
  when its shard is full, which pauses the subscriber's XREADGROUP loop; the
  stream itself keeps buffering in Redis. Nothing is dropped in-process.
"""

import asyncio
import logging
import zlib
from typing import Optional

from app.api.schemas import MetricPayload
from app.config import settings
from app.control.loop import control_loop

logger = logging.getLogger("pulse.control.dispatch")


class MetricDispatcher:
    """Fans metric payloads out to ordered, bounded per-shard worker queues."""

    def __init__(
        self,
        queue_size: Optional[int] = None,
        worker_count: Optional[int] = None,
    ) -> None:
        """
        Args:
            queue_size:   Max queued payloads per shard.
                          Defaults to settings.processing_queue_size.
            worker_count: Number of shards (and workers).
                          Defaults to settings.processing_workers.
        """
        worker_count = worker_count if worker_count is not None else settings.processing_workers
        if worker_count < 1:
            raise ValueError("worker_count must be at least 1")
        queue_size = queue_size if queue_size is not None else settings.processing_queue_size
        if queue_size < 1:
            raise ValueError("queue_size must be at least 1")

        self._queues: list[asyncio.Queue[MetricPayload]] = [
            asyncio.Queue(maxsize=queue_size) for _ in range(worker_count)
        ]
        self._workers: list[asyncio.Task[None]] = []

    def _shard(self, payload: MetricPayload) -> int:
        """Stable shard index for a payload's (pipeline, container) pair.

        crc32 is used rather than hash(): the latter is randomised per
        process, and a stable mapping keeps ordering reasoning simple.
        """
        key = f"{payload.pipeline_id}:{payload.container_id}".encode()
        return zlib.crc32(key) % len(self._queues)

    async def submit(self, payload: MetricPayload) -> None:
        """Enqueue a payload for its shard. Blocks while that shard is full.

        Registered as the subscriber's metric callback, so it must never
        raise on a full queue — it waits instead (backpressure).
        """
        await self._queues[self._shard(payload)].put(payload)

    def start(self) -> None:
        """Start one worker task per shard. Must run inside the event loop."""
        if self._workers:
            return
        for index, queue in enumerate(self._queues):
            self._workers.append(
                asyncio.create_task(self._run(index, queue), name=f"pulse-worker-{index}")
            )
        logger.info(f"Metric dispatcher started: {len(self._workers)} worker(s)")

    async def _run(self, index: int, queue: "asyncio.Queue[MetricPayload]") -> None:
        """Consume one shard in FIFO order until cancelled by stop()."""
        while True:
            payload = await queue.get()
            try:
                await control_loop.process_metric(payload)
            except Exception as e:
                # process_metric isolates its own stages; this only guards the
                # worker itself so one payload can never take the shard down.
                logger.exception(f"[Worker {index}] Metric processing raised: {e}")
            finally:
                queue.task_done()

    async def stop(self) -> None:
        """Cancel every worker and wait for them to finish.

        A metric mid-flight when the cancel lands is not completed; its
        buffered DB rows are flushed afterwards by the shutdown drain.
        """
        for worker in self._workers:
            worker.cancel()
        await asyncio.gather(*self._workers, return_exceptions=True)
        self._workers.clear()
        logger.info("Metric dispatcher stopped")

    @property
    def pending(self) -> int:
        """Total payloads queued across all shards (for diagnostics)."""
        return sum(queue.qsize() for queue in self._queues)
