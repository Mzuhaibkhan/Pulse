"""
Pulse Control Engine — Docker Command Executor (with Input Sanitization)

Executes remediation commands against Docker containers.

SECURITY:
  - Uses subprocess.run() with shell=False and list-based arguments
    to prevent command injection.
  - Validates container IDs against Docker's hex format.
  - Validates pipeline IDs against an allow-list of safe characters.
  - 30-second timeout on all commands to prevent hangs.
  - Local pipelines reach Docker through settings.docker_host (the
    restart-only socket proxy in the Docker stack, Phase 4) rather than a
    host socket mount.

Supported actions:
  - RESTART:    docker restart <container_id>
  - SCALE_UP:   NOT supported — raises ValueError (future scope)
  - SCALE_DOWN: NOT supported — raises ValueError (future scope)
    An unsupported action must never be mapped onto a different command:
    a scale-down silently running `docker stop` would leave the container
    down with no record of why.
"""

import asyncio
import re
import logging
from typing import Tuple
from app.api.schemas import ActionType, PipelineConfig, PIPELINE_ID_PATTERN
from app.config import settings

logger = logging.getLogger("pulse.control.executor")

# Validation patterns
CONTAINER_ID_PATTERN = re.compile(r"^[a-f0-9]{12,64}$")
LOCAL_HOSTS          = ("localhost", "127.0.0.1")


class ActionExecutor:
    """Executes Docker remediation commands with input sanitization."""

    def __init__(self):
        self._total_executed: int = 0
        self._total_failed: int = 0

    def _validate_container_id(self, container_id: str) -> bool:
        """Validate that container_id is a valid Docker container ID.

        Docker container IDs are 64-character hex strings.
        Short IDs are 12 characters. Both are accepted.
        """
        return bool(CONTAINER_ID_PATTERN.match(container_id))

    def _validate_pipeline_id(self, pipeline_id: str) -> bool:
        """Validate pipeline_id against the shared registry pattern.

        Allows: alphanumeric, dash, underscore, dot.
        """
        return bool(PIPELINE_ID_PATTERN.match(pipeline_id))

    def _build_command(
        self,
        action_type: ActionType,
        container_id: str,
        config: PipelineConfig,
    ) -> list:
        """Build Docker CLI command as a list (NOT a string).

        Using list-based args with shell=False prevents shell injection.

        Docker endpoint selection:
          - Local pipeline (host localhost/127.0.0.1):
              settings.docker_host if set (socket proxy), else the pipeline's
              socket_path, else no -H flag (CLI default / DOCKER_HOST).
          - Remote pipeline: tcp://<host>:<port>.

        Args:
            action_type:  The remediation action to execute (RESTART only).
            container_id: The target container's Docker ID.
            config:       Pipeline config with Docker host/socket info.

        Returns:
            List of command arguments for subprocess.run().

        Raises:
            ValueError: For any action other than RESTART.
        """
        # Determine Docker host flag
        if config.host in LOCAL_HOSTS:
            if settings.docker_host:
                host_flag = ["-H", settings.docker_host]
            elif config.socket_path:
                host_flag = ["-H", f"unix://{config.socket_path}"]
            else:
                host_flag = []
        else:
            host_flag = ["-H", f"tcp://{config.host}:{config.port}"]

        if action_type == ActionType.RESTART:
            return ["docker"] + host_flag + ["restart", container_id]
        else:
            # SCALE_UP / SCALE_DOWN are not implemented. Refuse rather than
            # run a look-alike command the caller did not ask for.
            raise ValueError(f"Unsupported action type: {action_type}")

    async def execute(
        self,
        action_type: ActionType,
        container_id: str,
        config: PipelineConfig,
    ) -> Tuple[bool, str]:
        """Execute a remediation action against a Docker container.

        Steps:
          1. Validate container_id format (hex, 12-64 chars)
          2. Validate pipeline_id format (alphanumeric + safe chars)
          3. Build command as list (shell=False)
          4. Run via asyncio.create_subprocess_exec with 30s timeout
          5. Return (success: bool, message: str)

        Args:
            action_type:  The action to perform. Only RESTART is supported;
                          SCALE_UP / SCALE_DOWN fail validation.
            container_id: The Docker container ID to act upon.
            config:       Pipeline config with Docker host routing info.

        Returns:
            Tuple of (success, message).
            success=True  → command returned exit code 0
            success=False → validation failed, command failed, or timeout
        """
        # ── Input Validation ──
        if not self._validate_container_id(container_id):
            msg = f"Invalid container ID format: {container_id[:20]}..."
            logger.error(msg)
            self._total_failed += 1
            return (False, msg)

        if not self._validate_pipeline_id(config.pipeline_id):
            msg = f"Invalid pipeline ID format: {config.pipeline_id[:20]}..."
            logger.error(msg)
            self._total_failed += 1
            return (False, msg)

        # ── Build Command ──
        try:
            cmd = self._build_command(action_type, container_id, config)
        except ValueError as e:
            self._total_failed += 1
            return (False, str(e))

        logger.info(
            f"Executing: {' '.join(cmd)} "
            f"(pipeline={config.pipeline_id})"
        )

        # ── Execute with Timeout ──
        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=30.0,  # 30-second hard timeout
            )

            if process.returncode == 0:
                self._total_executed += 1
                msg = (
                    f"{action_type.value} succeeded on {container_id[:12]} "
                    f"(pipeline={config.pipeline_id})"
                )
                logger.info(msg)
                return (True, msg)
            else:
                self._total_failed += 1
                error_output = stderr.decode().strip() or stdout.decode().strip()
                msg = (
                    f"{action_type.value} failed on {container_id[:12]}: "
                    f"exit={process.returncode}, "
                    f"error={error_output[:200]}"
                )
                logger.error(msg)
                return (False, msg)

        except asyncio.TimeoutError:
            self._total_failed += 1
            msg = (
                f"{action_type.value} timed out (30s) on "
                f"{container_id[:12]} (pipeline={config.pipeline_id})"
            )
            logger.error(msg)
            # Kill the hanging process and reap it, otherwise it lingers
            # as a zombie until the backend exits.
            try:
                process.kill()
                await process.wait()
            except Exception:
                pass
            return (False, msg)

        except FileNotFoundError:
            self._total_failed += 1
            msg = "Docker CLI not found. Is Docker installed in the container?"
            logger.error(msg)
            return (False, msg)

        except Exception as e:
            self._total_failed += 1
            msg = f"Unexpected executor error: {e}"
            logger.error(msg)
            return (False, msg)

    def get_stats(self) -> dict:
        """Return executor statistics for health monitoring."""
        return {
            "total_executed": self._total_executed,
            "total_failed":   self._total_failed,
        }


# Singleton instance
action_executor = ActionExecutor()
