"""
Pulse Control Engine — REST API Routes

Endpoints for health monitoring, pipeline management, historical data queries,
Prometheus metrics export (Phase 3.1), and dead-letter inspection (Phase 4.4).
"""

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect, Response, status
from fastapi.responses import JSONResponse
from typing import Dict, List
from app.config import APP_VERSION
from app.control.registry import pipeline_registry
from app.storage.timescale import timescale_writer
from app.storage.audit import audit_logger
from app.control.cooldown import cooldown_manager
from app.ingestion.feature_engine import feature_engine
from app.api.schemas import PipelineConfig, PipelineCreateRequest
from app.gateway.websocket import ws_manager
from app.observability.metrics import get_metrics_output

router = APIRouter(prefix="/api")
ws_router = APIRouter()


@ws_router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    if not await ws_manager.connect(websocket):
        return
    try:
        while True:
            # We don't expect messages from clients, but we need to keep
            # the connection open and detect disconnects.
            _ = await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)


@router.get("/health")
async def health_check() -> JSONResponse:
    """System health with component status (HTTP 503 when any dependency is down)."""
    from app.ingestion.dead_letter import dead_letter_queue
    from app.ingestion.subscriber import redis_subscriber
    from app.ml.classifier import classifier
    from app.storage.database import db

    db_ok = await db.health_check()
    sub_ok = await redis_subscriber.health_check()
    cd_ok = await cooldown_manager.health_check()
    dlq_ok = await dead_letter_queue.health_check()
    model_loaded = classifier.is_loaded()

    all_ok = db_ok and sub_ok and cd_ok and dlq_ok
    payload = {
        "status": "healthy" if all_ok else "unhealthy",
        "components": {
            "database": "up" if db_ok else "down",
            "redis_subscriber": "up" if sub_ok else "down",
            "redis_cooldown": "up" if cd_ok else "down",
            "dead_letter_queue": "up" if dlq_ok else "down",
            "ml_model": "loaded" if model_loaded else "fallback",
        },
        "version": APP_VERSION,
    }
    return JSONResponse(
        status_code=(
            status.HTTP_200_OK
            if all_ok
            else status.HTTP_503_SERVICE_UNAVAILABLE
        ),
        content=payload,
    )


@router.get("/health/live")
async def liveness_check() -> Dict[str, str]:
    """Liveness probe — always returns HTTP 200 while the process is up."""
    return {"status": "alive", "version": APP_VERSION}


@router.get("/health/ready")
async def readiness_check() -> JSONResponse:
    """Readiness probe — shares the full dependency checks of /api/health."""
    return await health_check()


@router.get("/pipelines", response_model=List[PipelineConfig])
async def list_pipelines():
    """List all registered pipelines."""
    return pipeline_registry.list_all()


@router.post("/pipelines", response_model=PipelineConfig, status_code=201)
async def register_pipeline(request: PipelineCreateRequest):
    """Register a new pipeline."""
    try:
        return await pipeline_registry.register(request)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/pipelines/{pipeline_id}")
async def deactivate_pipeline(pipeline_id: str):
    """Deactivate a pipeline."""
    success = await pipeline_registry.deactivate(pipeline_id)
    if not success:
        raise HTTPException(status_code=404, detail="Pipeline not found")
    return {"message": "Pipeline deactivated"}


@router.get("/metrics/{pipeline_id}/{container_id}")
async def get_recent_metrics(pipeline_id: str, container_id: str, limit: int = 50):
    """Recent raw metrics (3-second resolution)."""
    return await timescale_writer.query_recent_metrics(pipeline_id, container_id, limit)


@router.get("/metrics/1m/{pipeline_id}/{container_id}")
async def get_metrics_1m(
    pipeline_id: str,
    container_id: str,
    hours: int = 24,
):
    """1-minute rollup metrics from the continuous aggregate (Phase 2.4).

    Returns pre-computed avg/max CPU, memory, and network bytes in 1-minute
    buckets — ~20x fewer rows than raw_metrics for dashboard range charts.

    Query param:
      hours (int): How many hours of history to return. Default: 24.
                   Range: 1–168 (1 week max to stay within metrics_1m).
    """
    hours = max(1, min(hours, 168))
    return await timescale_writer.query_metrics_aggregate(
        pipeline_id, container_id, view="metrics_1m", hours=hours
    )


@router.get("/metrics/1h/{pipeline_id}/{container_id}")
async def get_metrics_1h(
    pipeline_id: str,
    container_id: str,
    days: int = 7,
):
    """1-hour rollup metrics from the cascaded continuous aggregate (Phase 2.4).

    Returns pre-computed avg/max CPU, memory, and network bytes in 1-hour
    buckets — ideal for 7-day and 30-day trend views on the dashboard.

    Query param:
      days (int): How many days of history to return. Default: 7.
                  Range: 1–30 (30-day retention limit).
    """
    days = max(1, min(days, 30))
    return await timescale_writer.query_metrics_aggregate(
        pipeline_id, container_id, view="metrics_1h", hours=days * 24
    )


@router.get("/predictions")
async def get_recent_predictions(pipeline_id: str | None = None, limit: int = 50):
    """Recent predictions."""
    return await timescale_writer.query_recent_predictions(pipeline_id, limit)


@router.get("/actions")
async def get_recent_actions(
    pipeline_id: str | None = None,
    container_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    """Recent actions (paginated, filterable)."""
    return await audit_logger.get_recent_actions(
        pipeline_id, container_id, limit, offset
    )


@router.get("/cooldown/{pipeline_id}/{container_id}")
async def check_cooldown(pipeline_id: str, container_id: str):
    """Check cooldown status."""
    is_cooling = await cooldown_manager.is_cooling_down(pipeline_id, container_id)
    ttl = await cooldown_manager.get_remaining_ttl(pipeline_id, container_id) if is_cooling else -1
    return {"active": is_cooling, "ttl": ttl}


@router.delete("/cooldown/{pipeline_id}/{container_id}")
async def clear_cooldown(pipeline_id: str, container_id: str):
    """Clear cooldown (admin)."""
    success = await cooldown_manager.clear_cooldown(pipeline_id, container_id)
    if not success:
        raise HTTPException(status_code=404, detail="Cooldown not active")
    return {"message": "Cooldown cleared"}


@router.get("/debug/feature-buffers")
async def get_feature_buffers():
    """Feature engine buffer levels."""
    return feature_engine.get_buffer_status()


@router.get("/debug/stats")
async def get_internal_stats():
    """Internal statistics for all components."""
    from app.ingestion.subscriber import redis_subscriber
    from app.ingestion.dead_letter import dead_letter_queue
    from app.control.loop import control_loop
    from app.control.executor import action_executor
    from app.ml.classifier import classifier

    return {
        "timescale_writer":  timescale_writer.get_stats(),
        "audit_logger":      audit_logger.get_stats(),
        "redis_subscriber":  redis_subscriber.get_stats(),  # Phase 4.1: streams transport
        "feature_engine":    feature_engine.get_stats(),
        "classifier":        classifier.get_stats(),        # Phase 2.3
        "control_loop":      control_loop.get_stats(),
        "action_executor":   action_executor.get_stats(),
        "cooldown_manager":  {
            "active_count": await cooldown_manager.get_active_count()
        },
        "websocket":         ws_manager.get_stats(),        # Phase 1.2
        "dead_letter_queue": {
            **dead_letter_queue.get_stats(),
            "current_length": await dead_letter_queue.get_length(),
        },
    }


# ── Dead Letter Queue Inspection (Phase 4.4) ──────────────────────────────────

@router.get("/debug/dead-letters")
async def get_dead_letters(count: int = 50):
    """Inspect recent dead-letter entries — metrics that failed all processing stages.

    Returns the most recent `count` entries from the pulse:dead-letter stream.
    Each entry includes the raw payload, the error message, the pipeline stage
    that failed, and the timestamp of the failure.

    Query params:
      count (int): Number of entries to return (default: 50, max: 500).

    Use this endpoint to:
      - Diagnose invalid payloads from a badly configured agent.
      - Identify systematic parsing failures after a schema change.
      - Replay failed messages after fixing an upstream bug.
    """
    count = max(1, min(count, 500))
    from app.ingestion.dead_letter import dead_letter_queue
    entries = await dead_letter_queue.read_recent(count=count)
    return {
        "count":   len(entries),
        "entries": entries,
    }


# ── Prometheus Metrics Export (Phase 3.1) ─────────────────────────────────────

@router.get("/metrics", include_in_schema=False)
async def prometheus_metrics():
    """Prometheus text exposition format metrics endpoint.

    Scraped by any Prometheus-compatible monitoring system:
      - Grafana Cloud (via Prometheus remote-write)
      - Datadog (via OpenMetrics integration)
      - Self-hosted Prometheus + Grafana

    Exposes:
      - Counters: metrics received, predictions, actions, WS messages, DB rows
      - Gauges:   ring buffer fill levels, WS connections, DB buffer depth
      - Histograms: processing latency, feature engine time, ML inference, DB flush, WS broadcast

    Note: include_in_schema=False hides this from the OpenAPI docs (it's not
    a JSON REST endpoint — it returns Prometheus text format).
    """
    body, content_type = get_metrics_output()
    return Response(content=body, media_type=content_type)
