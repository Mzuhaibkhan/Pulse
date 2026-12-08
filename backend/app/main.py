"""
Pulse Control Engine — FastAPI Main Application (v5 — Phase 5)

Lifespan startup order (CRITICAL):
 1. Configure structured logging (Phase 3.2)
 2. Connect to PostgreSQL/TimescaleDB
 3. Start batch insert flush timer
 4. Connect to Redis (for cooldowns)
 5. Connect dead-letter queue (Phase 4.4)
 6. Load Pipeline Registry from database
 7. Load ML model from .pkl file
 8. Connect Redis Streams Subscriber (Phase 4.1)
 9. Start metric dispatcher workers (control/dispatch.py)
10. Register dispatcher as metric callback (listener only enqueues)
11. Start subscriber listener (background)
12. Start Prometheus gauge refresh task (Phase 3.1)

Lifespan shutdown order (Phase 5.5 — Graceful Drain):
  A. Cancel Prometheus gauge task
  B. Cancel subscriber listener task (stop ingesting new metrics)
  C. Stop metric dispatcher (drain in-flight processing)
  D. Close all active WebSocket connections (send close frame to clients)
  E. Drain and stop DB batch flush timer (final flush to TimescaleDB)
  F. Disconnect Redis subscriber
  G. Disconnect dead-letter queue
  H. Disconnect cooldown manager
  I. Disconnect PostgreSQL connection pool
"""

import asyncio
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.storage.database import db
from app.storage.timescale import timescale_writer
from app.control.cooldown import cooldown_manager
from app.control.registry import pipeline_registry
from app.ml.classifier import classifier
from app.ingestion.subscriber import redis_subscriber
from app.ingestion.dead_letter import dead_letter_queue
from app.control.dispatch import MetricDispatcher
from app.api.routes import router, ws_router

from app.observability.logging import configure_logging, get_logger
from app.observability.metrics import update_gauges
from app.ingestion.feature_engine import feature_engine
from app.gateway.websocket import ws_manager
from app.storage.circuit_breaker import db_circuit_breaker
from app.config import settings

# ── Structured logging setup (Phase 3.2) ─────────────────────────────────────
# Must be called BEFORE any module uses get_logger().
configure_logging(
    log_level=getattr(settings, 'log_level', 'INFO'),
    json_logs=True,  # Set to False for pretty console output during local dev
)
logger = get_logger("pulse.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # ── STARTUP ──
    logger.info("Starting Pulse Control Engine...")
    
    # 1. Connect to PostgreSQL/TimescaleDB
    await db.connect()
    
    # 2. Start batch insert flush timer
    await timescale_writer.start_flush_timer()
    
    # 3. Connect to Redis (for cooldowns)
    await cooldown_manager.connect()
    
    # 4. Connect dead-letter queue (Phase 4.4 — dedicated Redis connection)
    await dead_letter_queue.connect()
    
    # 5. Load Pipeline Registry from database
    await pipeline_registry.load_from_db()
    
    # 6. Load ML model from .pkl file
    classifier.load_model()
    
    # 7. Connect Redis Streams Subscriber (Phase 4.1 — replaces Pub/Sub)
    await redis_subscriber.connect()
    
    # 8. Start metric dispatcher workers. The listener only enqueues; the
    #    control loop runs on sharded workers so a slow stage (inference, DB
    #    write, WS fan-out) cannot stall the XREADGROUP loop.
    dispatcher = MetricDispatcher()
    dispatcher.start()
    
    # 9. Register dispatcher as metric callback. submit() blocks while its
    #    shard is full (backpressure); the stream buffers the rest in Redis.
    redis_subscriber.on_metric(dispatcher.submit)
    
    # 10. Start subscriber listener (background)
    subscriber_task = asyncio.create_task(redis_subscriber.listen())
    
    # 11. Start background task to refresh Prometheus Gauges every 15 seconds
    # (Phase 3.1 — Gauges are point-in-time and must be explicitly updated)
    async def _refresh_gauges() -> None:
        while True:
            try:
                update_gauges(
                    buffer_status=feature_engine.get_buffer_status(),
                    ws_connection_count=ws_manager.connection_count,
                    db_pending=timescale_writer.get_stats()["buffer_size"],
                    circuit_state_code=int(db_circuit_breaker.state),
                )
            except Exception as e:
                # Never crash the engine for a metrics update failure
                logger.debug(f"Gauge refresh failed: {e}")
            await asyncio.sleep(15)

    gauge_task = asyncio.create_task(_refresh_gauges())

    logger.info("Pulse Control Engine startup complete. All systems GO.",
                version="2.1", phase="Phase 5 Testing+Safety")

    yield
    
    # ── SHUTDOWN (Phase 5.5 — Graceful Drain) ──
    logger.info("Shutting down Pulse Control Engine...")

    # A. Cancel gauge refresh task
    gauge_task.cancel()
    try:
        await gauge_task
    except asyncio.CancelledError:
        pass

    # B. Cancel subscriber listener task (stop ingesting new metrics first)
    subscriber_task.cancel()
    try:
        await subscriber_task
    except asyncio.CancelledError:
        pass

    # C. Stop metric dispatcher (no payload is mid-processing afterwards, so
    #    every buffered row is on the DB writer when the final flush runs)
    await dispatcher.stop()
        
    # D. Close all active WebSocket connections (Phase 5.5)
    # Send close frames to all dashboard clients before the server exits.
    await ws_manager.close_all()
        
    # E. Drain and stop DB batch flush timer (final flush — must be after WS close
    #    so that no new metrics can arrive and be missed during the drain)
    await timescale_writer.stop_flush_timer()
        
    # F. Disconnect Redis subscriber
    await redis_subscriber.disconnect()
        
    # G. Disconnect dead-letter queue (Phase 4.4)
    await dead_letter_queue.disconnect()
        
    # H. Disconnect cooldown manager
    await cooldown_manager.disconnect()
        
    # I. Disconnect database
    await db.disconnect()
    
    logger.info("Shutdown complete.")


app = FastAPI(
    title="Pulse Control Engine",
    description="Autonomous remediation control plane — Project Afterburner v2",
    version="2.1.0",
    lifespan=lifespan,
)

# CORS middleware for the dashboard UI
# No credentials: the API uses no cookies, and "*" origins with credentials
# is a combination browsers reject anyway.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(router)
app.include_router(ws_router)
