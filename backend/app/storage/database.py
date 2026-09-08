"""
Pulse Control Engine — Async Database Connection Manager

Manages the SQLAlchemy async engine and session factory for all
PostgreSQL/TimescaleDB operations.

Uses asyncpg as the underlying driver — the fastest async PostgreSQL
driver for Python (~3x faster than psycopg2).

Lifecycle:
  1. FastAPI lifespan startup:  await db.connect()
  2. Runtime:                   async with db.get_session() as session: ...
  3. FastAPI lifespan shutdown: await db.disconnect()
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

        Connection pool settings:
          pool_size=20      — Up to 20 concurrent connections
          max_overflow=10   — 10 additional connections under burst load
          pool_timeout=30   — Wait up to 30s for a connection from the pool
          pool_recycle=3600 — Recycle connections after 1 hour (prevents stale)
          pool_pre_ping=True — Verify connection is alive before using it

        These settings support:
          - High-throughput batch inserts (raw_metrics every 1 second)
          - Concurrent dashboard REST API queries
          - Audit log writes during remediation
        """
        self.engine = create_async_engine(
            settings.database_url,
            pool_size=20,
            max_overflow=10,
            pool_timeout=30,
            pool_recycle=3600,
            pool_pre_ping=True,  # Prevents "connection closed" errors after idle
            echo=False,          # Set True for SQL debug logging
        )
        self.session_factory = async_sessionmaker(
            self.engine,
            class_=AsyncSession,
            expire_on_commit=False,  # Don't expire objects after commit
        )
        logger.info(
            "Database connected: pool_size=20, max_overflow=10, pool_pre_ping=True"
        )

    async def disconnect(self) -> None:
        """Dispose of all connections in the pool.

        Called during FastAPI lifespan shutdown.
        Waits for all active connections to be returned to the pool,
        then closes them all.
        """
        if self.engine:
            await self.engine.dispose()
            logger.info("Database disconnected — all connections closed")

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
