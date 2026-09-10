"""
Pulse Control Engine — WebSocket Manager

Manages real-time connections to dashboard clients.
Pushes metrics, predictions, and actions.
"""

from fastapi import WebSocket
from typing import Set, Dict, Any
import logging
from app.api.schemas import MetricPayload, PredictionResult, ActionEvent
import asyncio

logger = logging.getLogger("pulse.gateway.websocket")


class WebSocketManager:
    """Manages WebSocket connections and broadcasting."""

    def __init__(self):
        self.active_connections: Set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        """Accept connection and add to set."""
        await ws.accept()
        self.active_connections.add(ws)
        logger.info(f"WebSocket connected. Total: {self.connection_count}")

    def disconnect(self, ws: WebSocket) -> None:
        """Remove from set."""
        self.active_connections.discard(ws)
        logger.info(f"WebSocket disconnected. Total: {self.connection_count}")

    @property
    def connection_count(self) -> int:
        """Number of active connections."""
        return len(self.active_connections)

    async def _broadcast(self, message: Dict[str, Any]) -> None:
        """Push JSON message to all clients. Silent cleanup on error."""
        if not self.active_connections:
            return

        dead_connections = set()
        for connection in self.active_connections:
            try:
                await connection.send_json(message)
            except Exception:
                dead_connections.add(connection)
        
        for dead in dead_connections:
            self.active_connections.discard(dead)
        
        if dead_connections:
            logger.info(
                f"Removed {len(dead_connections)} dead connections. "
                f"Total remaining: {self.connection_count}"
            )

    async def broadcast_metric(self, payload: MetricPayload) -> None:
        """Push metric to all clients."""
        await self._broadcast({
            "type": "metric",
            "data": payload.model_dump(mode="json")
        })

    async def broadcast_prediction(self, pred: PredictionResult) -> None:
        """Push prediction to all clients."""
        await self._broadcast({
            "type": "prediction",
            "data": pred.model_dump(mode="json")
        })

    async def broadcast_action(self, action: ActionEvent) -> None:
        """Push action event to all clients."""
        await self._broadcast({
            "type": "action",
            "data": action.model_dump(mode="json")
        })


# Singleton instance
ws_manager = WebSocketManager()
