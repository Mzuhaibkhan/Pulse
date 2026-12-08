"""
Pulse Control Engine — In-Memory + PostgreSQL Pipeline Registry

Maps pipeline_id → execution context for remediation routing.

Architecture:
  - On startup:     load_from_db() reads all active pipelines into memory
  - On register:    write to PostgreSQL THEN update in-memory cache
  - On lookup:      read from in-memory dict — O(1), zero DB latency

This two-tier approach means the hot-path (control loop) never waits
on a database query for pipeline lookups.
"""

from typing import Optional, List, Dict
from sqlalchemy import text
from app.storage.database import db
from app.api.schemas import (
    DEFAULT_DOCKER_TLS_PORT,
    PIPELINE_ID_PATTERN,
    PipelineConfig,
    PipelineCreateRequest,
)
from app.config import settings
import logging

logger = logging.getLogger("pulse.control.registry")


class PipelineRegistry:
    """In-memory pipeline registry backed by PostgreSQL."""

    def __init__(self):
        self._registry: Dict[str, PipelineConfig] = {}

    async def load_from_db(self) -> None:
        """Load all active pipelines from PostgreSQL into memory.

        Called once during FastAPI lifespan startup.
        """
        query = text("""
            SELECT pipeline_id, display_name, environment, host, port,
                   socket_path, docker_context, is_active,
                   cooldown_ttl_override
            FROM pipeline_registry
            WHERE is_active = TRUE
        """)
        try:
            async with db.get_session() as session:
                result = await session.execute(query)
                count = 0
                for row in result:
                    mapping = dict(row._mapping)
                    config = PipelineConfig(**mapping)
                    self._registry[config.pipeline_id] = config
                    count += 1
                logger.info(f"Loaded {count} active pipeline(s) from database")
        except Exception as e:
            logger.error(f"Failed to load pipelines from database: {e}")

    async def register(self, request: PipelineCreateRequest) -> PipelineConfig:
        """Register or update a pipeline (UPSERT to DB, then update memory).

        Args:
            request: Pipeline creation/update request.

        Returns:
            The resulting PipelineConfig.
        """
        query = text("""
            INSERT INTO pipeline_registry
                (pipeline_id, display_name, environment, host, port,
                 socket_path, docker_context, cooldown_ttl_override, updated_at)
            VALUES
                (:pid, :name, :env, :host, :port,
                 :socket, :docker_ctx, :cooldown_ttl, NOW())
            ON CONFLICT (pipeline_id) DO UPDATE SET
                display_name = EXCLUDED.display_name,
                environment = EXCLUDED.environment,
                host = EXCLUDED.host,
                port = EXCLUDED.port,
                socket_path = EXCLUDED.socket_path,
                docker_context = EXCLUDED.docker_context,
                cooldown_ttl_override = EXCLUDED.cooldown_ttl_override,
                is_active = TRUE,
                updated_at = NOW()
        """)
        try:
            async with db.get_session() as session:
                await session.execute(query, {
                    "pid":          request.pipeline_id,
                    "name":         request.display_name,
                    "env":          request.environment,
                    "host":         request.host,
                    "port":         request.port,
                    "socket":       request.socket_path,
                    "docker_ctx":   request.docker_context,
                    "cooldown_ttl": request.cooldown_ttl_override,
                })
                await session.commit()

            config = PipelineConfig(
                pipeline_id=request.pipeline_id,
                display_name=request.display_name,
                environment=request.environment,
                host=request.host,
                port=request.port,
                socket_path=request.socket_path,
                docker_context=request.docker_context,
                is_active=True,
                cooldown_ttl_override=request.cooldown_ttl_override,
            )
            self._registry[config.pipeline_id] = config
            logger.info(f"Pipeline registered: {config.pipeline_id}")
            return config

        except Exception as e:
            logger.error(f"Failed to register pipeline: {e}")
            raise

    def lookup(self, pipeline_id: str) -> Optional[PipelineConfig]:
        """O(1) in-memory lookup — no database query."""
        return self._registry.get(pipeline_id)

    async def ensure_registered(self, pipeline_id: str) -> bool:
        """Auto-register a pipeline the first time it is seen.

        Called by the subscriber when a metric or a telemetry stream arrives for
        a pipeline that is not in the registry. Gated by
        settings.auto_register_pipelines; the id is validated before it reaches
        a SQL bind parameter or a Docker CLI argument.

        Args:
            pipeline_id: The pipeline identifier taken from the payload or
                        stream key.

        Returns:
            True  — the pipeline is (now) registered.
            False — auto-registration is disabled, the id is invalid, or the
                    database write failed. Telemetry for it is still stored.
        """
        if pipeline_id in self._registry:
            return True
        if not settings.auto_register_pipelines:
            return False
        if not PIPELINE_ID_PATTERN.match(pipeline_id):
            logger.warning(
                f"Refusing to auto-register pipeline with invalid id: {pipeline_id!r}"
            )
            return False

        try:
            await self.register(
                PipelineCreateRequest(
                    pipeline_id=pipeline_id,
                    display_name=f"Pipeline {pipeline_id}",
                    environment=(
                        "testing"
                        if ("test" in pipeline_id or "e2e" in pipeline_id)
                        else "production"
                    ),
                    host="localhost",
                    port=DEFAULT_DOCKER_TLS_PORT,
                    socket_path="/var/run/docker.sock",
                )
            )
            logger.info(f"Auto-registered pipeline in registry: {pipeline_id}")
            return True
        except Exception as e:
            logger.warning(f"Failed to auto-register pipeline {pipeline_id}: {e}")
            return False

    def list_all(self) -> List[PipelineConfig]:
        """Return all registered (active) pipelines."""
        return list(self._registry.values())

    async def deactivate(self, pipeline_id: str) -> bool:
        """Soft-delete: set is_active=FALSE in DB, remove from memory.

        Returns True if the pipeline existed, False otherwise.
        """
        if pipeline_id not in self._registry:
            return False

        query = text("""
            UPDATE pipeline_registry
            SET is_active = FALSE, updated_at = NOW()
            WHERE pipeline_id = :pid
        """)
        try:
            async with db.get_session() as session:
                await session.execute(query, {"pid": pipeline_id})
                await session.commit()
            del self._registry[pipeline_id]
            logger.info(f"Pipeline deactivated: {pipeline_id}")
            return True
        except Exception as e:
            logger.error(f"Failed to deactivate pipeline: {e}")
            return False

    def get_cooldown_ttl(self, pipeline_id: str) -> int:
        """Get the effective cooldown TTL for a pipeline.

        Returns the per-pipeline override if set, otherwise the global default.
        """
        config = self._registry.get(pipeline_id)
        if config and config.cooldown_ttl_override is not None:
            return config.cooldown_ttl_override
        return settings.cooldown_ttl_seconds


# Singleton instance
pipeline_registry = PipelineRegistry()
