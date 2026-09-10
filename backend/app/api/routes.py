"""
Pulse Control Engine — REST API Routes

Endpoints for health monitoring, pipeline management, and historical data queries.
"""

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from typing import List, Dict, Any
from app.control.registry import pipeline_registry
from app.storage.timescale import timescale_writer
from app.storage.audit import audit_logger
from app.control.cooldown import cooldown_manager
from app.ingestion.feature_engine import feature_engine
from app.api.schemas import PipelineConfig, PipelineCreateRequest
from app.gateway.websocket import ws_manager
from app.config import settings

router = APIRouter(prefix="/api")
ws_router = APIRouter()


@ws_router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await ws_manager.connect(websocket)
    try:
        while True:
            # We don't expect messages from clients, but we need to keep
            # the connection open and detect disconnects.
            data = await websocket.receive_text()
    except WebSocketDisconnect:
        ws_manager.disconnect(websocket)


@router.get("/health")
async def health_check() -> Dict[str, Any]:
    """System health with component status."""
    from app.ingestion.subscriber import redis_subscriber
    from app.storage.database import db

    db_ok = await db.health_check()
    sub_ok = await redis_subscriber.health_check()
    cd_ok = await cooldown_manager.health_check()

    all_ok = db_ok and sub_ok and cd_ok
    
    return {
        "status": "healthy" if all_ok else "unhealthy",
        "components": {
            "database": "up" if db_ok else "down",
            "redis_subscriber": "up" if sub_ok else "down",
            "redis_cooldown": "up" if cd_ok else "down",
        },
        "version": "1.0.0"
    }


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
    """Recent raw metrics."""
    return await timescale_writer.query_recent_metrics(pipeline_id, container_id, limit)


@router.get("/predictions")
async def get_recent_predictions(pipeline_id: str = None, limit: int = 50):
    """Recent predictions."""
    return await timescale_writer.query_recent_predictions(pipeline_id, limit)


@router.get("/actions")
async def get_recent_actions(pipeline_id: str = None, limit: int = 50, offset: int = 0):
    """Recent actions (paginated, filterable)."""
    return await audit_logger.get_recent_actions(pipeline_id, limit, offset)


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
    from app.control.loop import control_loop
    from app.control.executor import action_executor
    
    return {
        "timescale_writer": timescale_writer.get_stats(),
        "audit_logger": audit_logger.get_stats(),
        "redis_subscriber": redis_subscriber.get_stats(),
        "feature_engine": feature_engine.get_stats(),
        "control_loop": control_loop.get_stats(),
        "action_executor": action_executor.get_stats(),
        "cooldown_manager": {
            "active_count": await cooldown_manager.get_active_count()
        },
        "websocket": {
            "connection_count": ws_manager.connection_count
        }
    }
