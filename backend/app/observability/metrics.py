"""
Pulse Control Engine — Prometheus Metrics Exporter (Phase 3.1)

Exports internal performance counters as Prometheus-compatible metrics.
Scraped by any Prometheus-compatible system (Grafana, Datadog, etc.)
via the GET /metrics endpoint.

Metric naming follows Prometheus conventions:
  - snake_case
  - _total suffix for counters
  - _seconds suffix for duration histograms
  - _bytes suffix for byte-size gauges
  - pulse_ prefix for all metrics

COUNTERS (monotonically increasing):
  pulse_metrics_received_total{pipeline_id}       — Metrics ingested per pipeline
  pulse_predictions_total{state}                  — Predictions by ML health state
  pulse_actions_total{action_type, result}        — Remediation actions by type+result
  pulse_websocket_messages_sent_total             — Total WS messages broadcast
  pulse_db_batch_inserts_total                    — Total batch flush cycles
  pulse_db_batch_rows_total                       — Total rows inserted into TimescaleDB

GAUGES (current point-in-time values):
  pulse_feature_buffer_size{pipeline_id, container_id}  — Ring buffer fill level per container
  pulse_websocket_connections                           — Active WS dashboard connections
  pulse_db_buffer_pending                               — Rows waiting in the flush buffer
  pulse_circuit_breaker_state{component}                — DB write circuit state (0/1/2)

HISTOGRAMS (latency distribution with buckets):
  pulse_metric_processing_seconds    — End-to-end time from Redis receive → WS broadcast
  pulse_feature_computation_seconds  — Feature engine compute time per call
  pulse_ml_inference_seconds         — ML predict_proba() wall-clock time
  pulse_db_batch_flush_seconds       — Batch INSERT execution time
  pulse_websocket_broadcast_seconds  — asyncio.gather() fan-out broadcast time
"""

from prometheus_client import (
    Counter,
    Gauge,
    Histogram,
    CollectorRegistry,
    generate_latest,
    CONTENT_TYPE_LATEST,
)

# ── Shared registry ────────────────────────────────────────────────────────────
# Using a dedicated registry (not the default) prevents interference with
# any other prometheus_client usage in the process.
PULSE_REGISTRY = CollectorRegistry()

# ── Counters ───────────────────────────────────────────────────────────────────

metrics_received_total = Counter(
    "pulse_metrics_received_total",
    "Total number of raw metric payloads received from Redis per pipeline.",
    labelnames=["pipeline_id"],
    registry=PULSE_REGISTRY,
)

predictions_total = Counter(
    "pulse_predictions_total",
    "Total ML predictions by health state label.",
    labelnames=["state"],
    registry=PULSE_REGISTRY,
)

actions_total = Counter(
    "pulse_actions_total",
    "Total autonomous remediation actions by type and result.",
    labelnames=["action_type", "result"],
    registry=PULSE_REGISTRY,
)

websocket_messages_sent_total = Counter(
    "pulse_websocket_messages_sent_total",
    "Total WebSocket messages broadcast to all dashboard clients.",
    registry=PULSE_REGISTRY,
)

db_batch_inserts_total = Counter(
    "pulse_db_batch_inserts_total",
    "Total number of batch INSERT flush cycles completed.",
    registry=PULSE_REGISTRY,
)

db_batch_rows_total = Counter(
    "pulse_db_batch_rows_total",
    "Total rows inserted into TimescaleDB across all batch flushes.",
    registry=PULSE_REGISTRY,
)

# ── Gauges ─────────────────────────────────────────────────────────────────────

feature_buffer_size = Gauge(
    "pulse_feature_buffer_size",
    "Current NumpyRingBuffer fill level per (pipeline_id, container_id).",
    labelnames=["pipeline_id", "container_id"],
    registry=PULSE_REGISTRY,
)

websocket_connections = Gauge(
    "pulse_websocket_connections",
    "Number of currently active WebSocket dashboard connections.",
    registry=PULSE_REGISTRY,
)

db_buffer_pending = Gauge(
    "pulse_db_buffer_pending",
    "Number of raw_metric rows currently buffered, awaiting the next batch flush.",
    registry=PULSE_REGISTRY,
)

circuit_breaker_state = Gauge(
    "pulse_circuit_breaker_state",
    "Database write circuit breaker state: 0=CLOSED, 1=OPEN, 2=HALF_OPEN.",
    labelnames=["component"],
    registry=PULSE_REGISTRY,
)

# ── Histograms ─────────────────────────────────────────────────────────────────
# Buckets chosen to cover expected ranges with good resolution.
# Default prometheus_client buckets: .005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10

_LATENCY_BUCKETS_MS = (
    0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0
)

metric_processing_seconds = Histogram(
    "pulse_metric_processing_seconds",
    "End-to-end processing time per metric: Redis receive → WS broadcast (seconds).",
    buckets=_LATENCY_BUCKETS_MS,
    registry=PULSE_REGISTRY,
)

feature_computation_seconds = Histogram(
    "pulse_feature_computation_seconds",
    "Feature engine NumpyRingBuffer compute time per metric (seconds).",
    buckets=_LATENCY_BUCKETS_MS,
    registry=PULSE_REGISTRY,
)

ml_inference_seconds = Histogram(
    "pulse_ml_inference_seconds",
    "ML classifier predict_proba() wall-clock time per inference (seconds).",
    buckets=_LATENCY_BUCKETS_MS,
    registry=PULSE_REGISTRY,
)

db_batch_flush_seconds = Histogram(
    "pulse_db_batch_flush_seconds",
    "TimescaleDB executemany() batch INSERT latency per flush cycle (seconds).",
    buckets=(0.001, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5),
    registry=PULSE_REGISTRY,
)

websocket_broadcast_seconds = Histogram(
    "pulse_websocket_broadcast_seconds",
    "asyncio.gather() WebSocket fan-out latency per broadcast (seconds).",
    buckets=_LATENCY_BUCKETS_MS,
    registry=PULSE_REGISTRY,
)


# ── Export helpers ─────────────────────────────────────────────────────────────

def get_metrics_output() -> tuple[bytes, str]:
    """Generate Prometheus text exposition format.

    Returns:
        (body_bytes, content_type_header)

    Usage in FastAPI route:
        body, ctype = get_metrics_output()
        return Response(content=body, media_type=ctype)
    """
    return generate_latest(PULSE_REGISTRY), CONTENT_TYPE_LATEST


def update_gauges(
    buffer_status: dict[str, int],
    ws_connection_count: int,
    db_pending: int,
    *,
    circuit_state_code: int,
    circuit_component: str = "timescale",
) -> None:
    """Refresh point-in-time Gauge values.

    Called periodically (e.g. every 15 seconds) from the control loop
    or via a background task. Gauges do not auto-update like counters.

    Args:
        buffer_status:       Dict of "pipeline_id:container_id" → fill level
                             (from FeatureEngine.get_buffer_status()).
        ws_connection_count: Number of active WebSocket connections.
        db_pending:          Number of rows in the write buffer.
        circuit_state_code:  DB write circuit breaker state (0, 1 or 2).
        circuit_component:   Circuit breaker label value.
    """
    active_labels: set[tuple[str, str]] = set()
    for key, fill_level in buffer_status.items():
        parts = key.split(":", 1)
        if len(parts) == 2:
            pipeline_id, container_id = parts
            active_labels.add((pipeline_id, container_id))
            feature_buffer_size.labels(
                pipeline_id=pipeline_id,
                container_id=container_id,
            ).set(fill_level)

    # Remove labelsets for containers no longer present in buffer_status so
    # stopped/restarted containers do not leak stale series forever.
    existing_labels = set(getattr(feature_buffer_size, "_metrics", {}).keys())
    for label_pair in existing_labels - active_labels:
        try:
            feature_buffer_size.remove(*label_pair)
        except KeyError:
            pass

    websocket_connections.set(ws_connection_count)
    db_buffer_pending.set(db_pending)
    circuit_breaker_state.labels(component=circuit_component).set(circuit_state_code)
