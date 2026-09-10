"""
Pulse Control Engine — FastAPI Main Application

Lifespan startup order (CRITICAL):
1. Connect to PostgreSQL/TimescaleDB
2. Start batch insert flush timer
3. Connect to Redis (for cooldowns)
4. Load Pipeline Registry from database
5. Load ML model from .pkl file
6. Connect Redis Subscriber
7. Register control loop as metric callback
8. Start subscriber listener (background)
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
from app.control.loop import control_loop
from app.api.routes import router, ws_router

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("pulse.main")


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
    
    # 4. Load Pipeline Registry from database
    await pipeline_registry.load_from_db()
    
    # 5. Load ML model from .pkl file
    classifier.load_model()
    
    # 6. Connect Redis Subscriber
    await redis_subscriber.connect()
    
    # 7. Register control loop as metric callback
    redis_subscriber.on_metric(control_loop.process_metric)
    
    # 8. Start subscriber listener (background)
    subscriber_task = asyncio.create_task(redis_subscriber.listen())
    
    logger.info("Pulse Control Engine startup complete. All systems GO.")
    
    yield
    
    # ── SHUTDOWN ──
    logger.info("Shutting down Pulse Control Engine...")
    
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
    
    # 4. Disconnect cooldown manager
    await cooldown_manager.disconnect()
    
    # 5. Disconnect database
    await db.disconnect()
    
    logger.info("Shutdown complete.")


app = FastAPI(
    title="Pulse Control Engine",
    description="Autonomous remediation control plane",
    version="1.0.0",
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
