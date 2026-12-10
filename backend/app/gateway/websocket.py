"""
Pulse Control Engine — WebSocket Manager (v2 — Concurrent Broadcast)

Manages real-time connections to dashboard clients.
Pushes metrics, predictions, and actions.

UPGRADES (Phase 1.2 + 1.4 — Project Afterburner):

  1.2 — Concurrent broadcast with asyncio.gather():
    BEFORE: Sequential `for conn in set: await send_json(message)` — each
            client's network round-trip blocks the next. O(clients) latency.
    AFTER:  asyncio.gather() fans out to all clients simultaneously. All N
            network sends run concurrently. O(1) latency regardless of count.
    Per-client 500ms send timeout prevents a slow client from stalling others.

  1.4 — Single orjson pre-serialisation:
    BEFORE: FastAPI send_json() calls json.dumps() (stdlib) once per client.
            At 5 clients × 330 msgs/sec = 1,650 slow serialisations/sec.
    AFTER:  orjson.dumps() once per message → bytes. send_bytes() to every
            client. N serialisations → 1 serialisation.
            orjson is 5–10× faster than stdlib json.

  Combined effect at 5 clients × 330 msgs/sec:
    Serialisations:  1,650/sec  →   330/sec  (-80%)
    Broadcast model: sequential →   concurrent (O(1) latency)
    Slow-client safety: blocks ALL → isolated per-client 500ms timeout
"""

import asyncio
import time
import orjson
from fastapi import WebSocket
from typing import Set, Dict, Any
import logging
from app.api.schemas import MetricPayload, PredictionResult, ActionEvent
from app.config import settings
from app.observability.metrics import (
    websocket_broadcast_seconds,
    websocket_messages_sent_total,
)

logger = logging.getLogger("pulse.gateway.websocket")


class WebSocketManager:
    """Manages WebSocket connections and concurrent broadcasting.

    Thread-safety note:
      All methods are called from the single asyncio event loop thread.
      The active_connections set is mutated only inside awaited coroutines,
      so no additional locking is required.
    """

    def __init__(self) -> None:
        self.active_connections: Set[WebSocket] = set()
        # Internal stats (Phase 3.1 will expose these via Prometheus)
        self._total_messages_sent:  int = 0
        self._total_clients_evicted: int = 0

    async def connect(self, ws: WebSocket) -> bool:
        """Accept a new WebSocket connection unless the client cap is reached.

        Returns True when accepted, False when refused with close code 1013.
        """
        if self.connection_count >= settings.max_websocket_connections:
            logger.warning(
                f"WebSocket connection refused: limit {settings.max_websocket_connections} reached"
            )
            try:
                await ws.close(code=1013)
            except Exception as e:
                logger.debug(f"Closing refused WebSocket failed: {e}")
            return False

        await ws.accept()
        self.active_connections.add(ws)
        logger.info(
            f"WebSocket connected. Total: {self.connection_count}"
        )
        return True

    def disconnect(self, ws: WebSocket) -> None:
        """Remove a connection (called on WebSocketDisconnect exception)."""
        self.active_connections.discard(ws)
        logger.info(
            f"WebSocket disconnected. Total: {self.connection_count}"
        )

    @property
    def connection_count(self) -> int:
        """Number of currently active WebSocket connections."""
        return len(self.active_connections)

    # ── Core Broadcast (Phase 1.2 + 1.4) ──────────────────────────────

    async def _broadcast(self, message: Dict[str, Any]) -> None:
        """Concurrent fan-out to all connected dashboard clients.

        Implementation:
          1. Serialise the message ONCE with orjson (Phase 1.4)
          2. asyncio.gather() sends to ALL clients concurrently (Phase 1.2)
          3. Each send has a 500ms timeout — slow clients don't block fast ones
          4. Failed / timed-out connections are evicted after the gather

        Args:
            message: Dict that will be serialised to JSON bytes.
        """
        if not self.active_connections:
            return

        # ── Phase 1.4: Single serialisation with orjson ────────────────
        # orjson handles datetime, UUID, Enum natively — no custom encoder needed.
        # Returns bytes; send_bytes() avoids a second encode step inside FastAPI.
        try:
            payload_bytes: bytes = orjson.dumps(message)
        except Exception as e:
            logger.error(f"orjson serialisation failed: {e}")
            return

        # Snapshot the set — it may change during the gather
        connections = set(self.active_connections)

        # ── Phase 1.2: Concurrent sends with per-client timeout ────────
        async def _safe_send(ws: WebSocket) -> WebSocket | None:
            """Send to one client. Returns ws if it should be evicted."""
            try:
                await asyncio.wait_for(
                    ws.send_bytes(payload_bytes),
                    timeout=0.5,  # 500ms max per client
                )
                return None
            except asyncio.TimeoutError:
                logger.warning("WebSocket send timeout — evicting slow client")
                return ws
            except Exception:
                # Connection closed, broken pipe, etc.
                return ws

        started = time.perf_counter()
        try:
            results = await asyncio.gather(
                *(_safe_send(ws) for ws in connections),
                return_exceptions=False,
            )
        finally:
            websocket_broadcast_seconds.observe(time.perf_counter() - started)

        # Evict dead / timed-out connections
        dead = {ws for ws in results if ws is not None}
        if dead:
            self.active_connections -= dead
            self._total_clients_evicted += len(dead)
            logger.info(
                f"Evicted {len(dead)} slow/dead connections. "
                f"Remaining: {self.connection_count}"
            )

        self._total_messages_sent += 1
        websocket_messages_sent_total.inc()

    # ── Public Broadcast Methods ───────────────────────────────────────

    async def broadcast_metric(self, payload: MetricPayload) -> None:
        """Push a raw metric event to all connected clients."""
        await self._broadcast({
            "type": "metric",
            "data": payload.model_dump(mode="json"),
        })

    async def broadcast_prediction(self, pred: PredictionResult) -> None:
        """Push an ML prediction result to all connected clients."""
        await self._broadcast({
            "type": "prediction",
            "data": pred.model_dump(mode="json"),
        })

    async def broadcast_action(self, action: ActionEvent) -> None:
        """Push an autonomous remediation event to all connected clients."""
        await self._broadcast({
            "type": "action",
            "data": action.model_dump(mode="json"),
        })

    async def close_all(self) -> None:
        """Gracefully close all active connections on shutdown.

        Sends a WebSocket close frame to each client before the server exits.
        Errors are swallowed — connections may already be gone by shutdown.
        """
        if not self.active_connections:
            return

        connections = set(self.active_connections)
        self.active_connections.clear()

        async def _safe_close(ws: WebSocket) -> None:
            try:
                await asyncio.wait_for(ws.close(), timeout=1.0)
            except Exception:
                pass

        await asyncio.gather(*(_safe_close(ws) for ws in connections))
        logger.info(f"Gracefully closed {len(connections)} WebSocket connections")

    def get_stats(self) -> Dict:
        """Return broadcast statistics (used by /api/debug/stats)."""
        return {
            "connection_count":        self.connection_count,
            "total_messages_sent":     self._total_messages_sent,
            "total_clients_evicted":   self._total_clients_evicted,
            "broadcast_backend":       "asyncio.gather + orjson",  # v2 marker
        }


# Singleton instance — imported across the entire backend
ws_manager = WebSocketManager()
