"""
Pulse Control Engine — Async Database Connection Manager (v2 — Pool Tuned)

Manages the SQLAlchemy async engine and session factory for all
PostgreSQL/TimescaleDB operations.

Uses asyncpg as the underlying driver — the fastest async PostgreSQL
driver for Python (~3x faster than psycopg2).

UPGRADE (Phase 1.3 — Project Afterburner):
  Explicit connection pool tuning to handle concurrent burst writes:
    pool_size=10      — 10 persistent connections (was implicit SQLAlchemy default of 5)
    max_overflow=20   — burst up to 30 total connections under load
    pool_timeout=10   — fail fast after 10s wait (was 30s — too slow for real-time)
    pool_recycle=3600 — recycle connections hourly (prevents stale TCP to TimescaleDB)
    pool_pre_ping=True — validates connection before checkout; recovers from DB restart

  Before this change, 3 concurrent writers (batch flush + feature insert + audit log)
  could exhaust the implicit pool_size=5 causing queue stalls on high-throughput paths.

Lifecycle:
  1. FastAPI lifespan startup:  await db.connect()
  2. Runtime:                   async with db.get_session() as session: ...
  3. FastAPI lifespan shutdown: await db.disconnect() / await db.dispose()
"""

from sqlalchemy.ext.asyncio import (
    create_async_engine,
    AsyncSession,
    async_sessionmaker,
    AsyncEngine,
)
from app.config import settings
import logging

logger = logging.getLogger("pulse.storage.database")


class Database:
    """Manages the async SQLAlchemy engine and session factory.

    This is a singleton — one instance serves the entire application.
    The engine manages a connection pool internally.
    """

    def __init__(self):
        self.engine: AsyncEngine = None
        self.session_factory: async_sessionmaker = None

    async def connect(self) -> None:
        """Initialize the async database engine.

        Called once during FastAPI lifespan startup.

        Connection pool settings (Phase 1.3 tuned values):
          pool_size=10      — 10 persistent connections baseline
          max_overflow=20   — burst up to 30 total under concurrent load
          pool_timeout=10   — fail fast if no connection available within 10s
                              (prevents slow cascading failures in the control loop)
          pool_recycle=3600 — recycle connections hourly (prevents stale TCP)
          pool_pre_ping=True — validate connection liveness before checkout
                               (recovers transparently from DB restarts)

        Concurrent writers at peak load:
          Writer A — batch_flush (raw_metrics, every 1 second)
          Writer B — insert_processed_features (per metric with features)
          Writer C — audit_logger (on every IMPENDING_CRASH event)
          REST API — dashboard historical queries (concurrent with above)
        """
        self.engine = create_async_engine(
            settings.database_url,
            pool_size=10,             # 10 persistent baseline connections
            max_overflow=20,          # burst up to 30 total
            pool_timeout=10,          # fail fast — 10s max wait (was 30s)
            pool_recycle=3600,        # recycle hourly (prevents stale TCP)
            pool_pre_ping=True,       # validate liveness before checkout
            echo=False,               # set True for SQL debug logging
        )
        self.session_factory = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,   # keep objects usable after commit
        )
        logger.info(
            "Database connected: pool_size=10, max_overflow=20, "
            "pool_timeout=10s, pool_pre_ping=True (Phase 1.3)"
        )

    async def disconnect(self) -> None:
        """Dispose of all connections in the pool.

        Called during FastAPI lifespan shutdown (Phase 5.5 graceful drain).
        Waits for all active connections to be returned to the pool,
        then closes them all cleanly.
        """
        if self.engine:
            await self.engine.dispose()
            logger.info("Database disconnected — all connections closed")

    async def dispose(self) -> None:
        """Alias for disconnect() — used by graceful shutdown sequence."""
        await self.disconnect()

    def get_session(self) -> AsyncSession:
        """Get a new async session for database operations.

        Usage:
            async with db.get_session() as session:
                await session.execute(query, params)
                await session.commit()

        The session is automatically closed when the context manager exits.
        """
        if self.session_factory is None:
            raise RuntimeError(
                "Database not connected. Call await db.connect() first."
            )
        return self.session_factory()

    async def health_check(self) -> bool:
        """Check if the database is reachable.

        Used by the /api/health endpoint.

        Returns:
            True if a simple SELECT 1 query succeeds, False otherwise.
        """
        try:
            from sqlalchemy import text
            async with self.get_session() as session:
                result = await session.execute(text("SELECT 1"))
                return result.scalar() == 1
        except Exception as e:
            logger.error(f"Database health check failed: {e}")
            return False


# Singleton instance — imported across the entire backend
db = Database()
