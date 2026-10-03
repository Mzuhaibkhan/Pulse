"""
Pulse Control Engine — FastAPI Main Application (v4 — Phase 4)

Lifespan startup order (CRITICAL):
 1. Configure structured logging (Phase 3.2)
 2. Connect to PostgreSQL/TimescaleDB
 3. Start batch insert flush timer
 4. Connect to Redis (for cooldowns)
 5. Connect dead-letter queue (Phase 4.4)
 6. Load Pipeline Registry from database
 7. Load ML model from .pkl file
 8. Connect Redis Streams Subscriber (Phase 4.1)
 9. Register control loop as metric callback
10. Start subscriber listener (background)
11. Start Prometheus gauge refresh task (Phase 3.1)
"""

import asyncio
import logging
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
from app.control.loop import control_loop
from app.api.routes import router, ws_router

from app.observability.logging import configure_logging, get_logger
from app.observability.metrics import update_gauges
from app.ingestion.feature_engine import feature_engine
from app.gateway.websocket import ws_manager
from app.storage.timescale import timescale_writer as _tw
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
    timescale_writer.start_flush_timer()
    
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
    
    # 8. Register control loop as metric callback
    redis_subscriber.on_metric(control_loop.process_metric)
    
    # 9. Start subscriber listener (background)
    subscriber_task = asyncio.create_task(redis_subscriber.listen())
    
    # 9. Start background task to refresh Prometheus Gauges every 15 seconds
    # (Phase 3.1 — Gauges are point-in-time and must be explicitly updated)
    async def _refresh_gauges() -> None:
        while True:
            try:
                update_gauges(
                    buffer_status=feature_engine.get_buffer_status(),
                    ws_connection_count=ws_manager.connection_count,
                    db_pending=_tw.get_stats()["buffer_size"],
                )
            except Exception:
                pass  # Never crash the engine for a metrics update failure
            await asyncio.sleep(15)

    gauge_task = asyncio.create_task(_refresh_gauges())

    logger.info("Pulse Control Engine startup complete. All systems GO.",
                version="2.0", phase="Phase 3 Observability")

    yield
    
    # ── SHUTDOWN ──
    logger.info("Shutting down Pulse Control Engine...")

    # 0. Cancel gauge refresh task
    gauge_task.cancel()
    try:
        await gauge_task
    except asyncio.CancelledError:
        pass

    # 1. Cancel subscriber listener task
    subscriber_task.cancel()
    try:
        await subscriber_task
    except asyncio.CancelledError:
        pass
        
    # 2. Stop batch insert flush timer (final flush)
    await timescale_writer.stop_flush_timer()
    
    # 3. Disconnect Redis subscriber
    await redis_subscriber.disconnect()

    # 4. Disconnect dead-letter queue (Phase 4.4)
    await dead_letter_queue.disconnect()
    
    # 5. Disconnect cooldown manager
    await cooldown_manager.disconnect()
    
    # 6. Disconnect database
    await db.disconnect()
    
    logger.info("Shutdown complete.")


app = FastAPI(
    title="Pulse Control Engine",
    description="Autonomous remediation control plane — Project Afterburner v2",
    version="2.0.0",
    lifespan=lifespan,
)

# CORS middleware for the dashboard UI
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include routers
app.include_router(router)
app.include_router(ws_router)
