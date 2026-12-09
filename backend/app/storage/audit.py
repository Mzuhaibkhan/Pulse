"""
Pulse Control Engine — PostgreSQL Audit Logger

Records every autonomous remediation action with full context.
This is the permanent, immutable record used for:
  - Compliance audits ("why did the system restart my container?")
  - Debugging false positives ("what features triggered this?")
  - Operational metrics ("how many actions per day?")

Every action — success, failure, or suppression — is recorded.
The execute-then-log trade-off: actions are executed first; audit
writes happen immediately after. A failed audit write returns -1
but does NOT undo the action.
"""

from typing import List, Dict, Optional, Any
from sqlalchemy import text
from app.storage.database import db
from app.api.schemas import ActionEvent
import orjson
import logging

logger = logging.getLogger("pulse.storage.audit")


class AuditLogger:
    """Writes action events to the PostgreSQL action_log table."""

    def __init__(self):
        self._total_logged: int = 0

    async def log_action(self, event: ActionEvent) -> int:
        """Insert an action event into the audit log.

        Args:
            event: The complete ActionEvent record with all context.

        Returns:
            The auto-generated action_log.id on success, -1 on failure.

        Implementation:
            1. Serialize features_snapshot dict → JSONB string via orjson
            2. Build parameterized INSERT with RETURNING id
            3. Execute within async session and commit
            4. Log the action at INFO level for operational visibility
        """
        query = text("""
            INSERT INTO action_log
                (time, pipeline_id, container_id, container_name,
                 action_type, confidence, prediction_state,
                 features_snapshot, result, error_message,
                 cooldown_set, cooldown_ttl_sec)
            VALUES
                (:time, :pipeline_id, :container_id, :container_name,
                 :action_type, :confidence, :prediction_state,
                 :features, :result, :error_msg,
                 :cooldown_set, :cooldown_ttl)
            RETURNING id
        """)
        try:
            async with db.get_session() as session:
                result = await session.execute(query, {
                    "time":             event.timestamp,
                    "pipeline_id":      event.pipeline_id,
                    "container_id":     event.container_id,
                    "container_name":   event.container_name,
                    "action_type":      event.action_type.value,
                    "confidence":       event.confidence,
                    "prediction_state": event.prediction_state.value,
                    # orjson is 3-10x faster than stdlib json; decode to str for JSONB
                    "features":   orjson.dumps(event.features_snapshot).decode(),
                    "result":     event.result.value,
                    "error_msg":  event.error_message,
                    "cooldown_set": event.cooldown_set,
                    "cooldown_ttl": event.cooldown_ttl_sec,
                })
                await session.commit()
                action_id = result.fetchone()[0]

            self._total_logged += 1
            logger.info(
                f"Audit logged: action_id={action_id} "
                f"pipeline={event.pipeline_id} "
                f"container={event.container_name} "
                f"action={event.action_type.value} "
                f"result={event.result.value} "
                f"confidence={event.confidence:.3f}"
            )
            return action_id

        except Exception as e:
            logger.error(
                f"CRITICAL: Failed to write audit log: {e}. "
                f"Action: {event.action_type.value} on "
                f"{event.pipeline_id}/{event.container_name}"
            )
            # Known trade-off: action already executed, audit write failed.
            return -1

    async def get_recent_actions(
        self,
        pipeline_id: str | None = None,
        container_id: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[Dict]:
        """Query recent actions, optionally filtered by pipeline and/or container.

        Used by the REST API and dashboard action feed.
        Returns rows ordered by time DESC (newest first).
        """
        conditions = []
        params: Dict[str, Any] = {"limit": limit, "offset": offset}
        if pipeline_id:
            conditions.append("pipeline_id = :pipeline_id")
            params["pipeline_id"] = pipeline_id
        if container_id:
            conditions.append("container_id = :container_id")
            params["container_id"] = container_id

        where_clause = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        query = text(f"""
            SELECT * FROM action_log
            {where_clause}
            ORDER BY time DESC LIMIT :limit OFFSET :offset
        """)

        try:
            async with db.get_session() as session:
                result = await session.execute(query, params)
                return [dict(row._mapping) for row in result]
        except Exception as e:
            logger.error(f"Failed to query actions: {e}")
            return []

    async def get_action_counts(
        self, pipeline_id: Optional[str] = None, hours: int = 24
    ) -> Dict[str, int]:
        """Get action counts grouped by result for the last N hours.

        Used by the fleet status endpoint.

        Returns:
            {"success": N, "failed": N, "suppressed": N}
        """
        base = """
            SELECT result, COUNT(*) as count
            FROM action_log
            WHERE time > NOW() - make_interval(hours => :hours)
        """
        params: Dict[str, Any] = {"hours": hours}

        if pipeline_id:
            base += " AND pipeline_id = :pipeline_id"
            params["pipeline_id"] = pipeline_id

        base += " GROUP BY result"
        query = text(base)

        try:
            async with db.get_session() as session:
                result = await session.execute(query, params)
                counts: Dict[str, int] = {"success": 0, "failed": 0, "suppressed": 0}
                for row in result:
                    counts[row.result] = row.count
                return counts
        except Exception as e:
            logger.error(f"Failed to get action counts: {e}")
            return {"success": 0, "failed": 0, "suppressed": 0}

    def get_stats(self) -> Dict:
        """Return audit logger statistics for health monitoring."""
        return {"total_logged": self._total_logged}


# Singleton instance
audit_logger = AuditLogger()
