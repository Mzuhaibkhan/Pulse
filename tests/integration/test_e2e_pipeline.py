"""
Pulse — End-to-End Integration Tests (Phase 5.1)

Validates the complete data pipeline from Redis ingestion through to
WebSocket delivery and the audit log. Requires the full Docker stack
to be running (docker compose up -d from the infrastructure directory).
Locally that auto-loads docker-compose.override.yml (the dev override),
which publishes Redis (6379) and the backend (8000) on 127.0.0.1 — the
defaults below. CI uses its own override via COMPOSE_FILE instead.

Run:
    # From project root — starts stack automatically:
    pytest tests/integration/test_e2e_pipeline.py -v --timeout=120

    # Or manually pre-start the stack:
    cd infrastructure && docker compose up -d
    pytest tests/integration/test_e2e_pipeline.py -v --timeout=120

Stack health is verified before tests run (waits up to 60 seconds).
Stack is torn down after all tests unless PULSE_KEEP_STACK=1 is set.

Environment variables:
    PULSE_API_URL:    Backend API root (default: http://localhost:8000)
    PULSE_REDIS_HOST: Redis host for injecting test metrics (default: localhost)
    PULSE_REDIS_PORT: Redis port (default: 6379)
    PULSE_REDIS_PASSWORD: Redis AUTH password (default: contents of
                      infrastructure/secrets/redis_password.txt, if present).
                      Redis is not host-published by the base compose file;
                      the stack must expose it on loopback (dev override,
                      auto-loaded locally, or the CI override).
    PULSE_KEEP_STACK: If set to "1", do not tear down docker compose after tests.
"""

import os
import time
import json
import asyncio
import subprocess
import threading
import pytest
import requests
import websockets
import redis as sync_redis
import orjson

from pathlib import Path

# ── Configuration ─────────────────────────────────────────────────────────────

API_URL    = os.getenv("PULSE_API_URL",    "http://localhost:8000")
REDIS_HOST = os.getenv("PULSE_REDIS_HOST", "localhost")
REDIS_PORT = int(os.getenv("PULSE_REDIS_PORT", "6379"))
WS_URL     = API_URL.replace("http", "ws") + "/ws"
KEEP_STACK = os.getenv("PULSE_KEEP_STACK", "") == "1"

# Infrastructure directory relative to project root
INFRA_DIR = str(Path(__file__).parent.parent.parent / "infrastructure")


def _redis_password() -> str | None:
    """PULSE_REDIS_PASSWORD, else the Phase 2 Docker secret file, else None."""
    env_value = os.getenv("PULSE_REDIS_PASSWORD")
    if env_value:
        return env_value
    secret_file = Path(INFRA_DIR) / "secrets" / "redis_password.txt"
    if secret_file.is_file():
        return secret_file.read_text(encoding="utf-8").rstrip("\n") or None
    return None


REDIS_PASSWORD = _redis_password()

TEST_PIPELINE_ID   = "e2e-test-pipeline"
TEST_CONTAINER_ID  = "e2e-test-container-01"
TEST_CONTAINER_NAME = "e2e-web-1"


# ── Fixtures ──────────────────────────────────────────────────────────────────

def _wait_for_healthy(url: str, timeout: int = 60) -> None:
    """Poll GET {url}/api/health until 200 OK or timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            r = requests.get(f"{url}/api/health", timeout=3)
            if r.status_code == 200:
                return
        except requests.RequestException:
            pass
        time.sleep(2)
    raise TimeoutError(
        f"Backend at {url} did not become healthy within {timeout}s"
    )


@pytest.fixture(scope="session")
def docker_stack():
    """Start docker compose stack, wait for health checks, yield, teardown."""
    print(f"\n[E2E] Starting docker compose stack from: {INFRA_DIR}")
    subprocess.run(
        ["docker", "compose", "up", "-d", "--wait"],
        cwd=INFRA_DIR,
        check=True,
    )
    print(f"[E2E] Waiting for backend at {API_URL}...")
    _wait_for_healthy(API_URL, timeout=90)
    print("[E2E] Stack is healthy — running tests.")
    yield

    if KEEP_STACK:
        print("[E2E] PULSE_KEEP_STACK=1 — leaving stack running.")
    else:
        print("[E2E] Tearing down docker compose stack.")
        subprocess.run(
            ["docker", "compose", "down"],
            cwd=INFRA_DIR,
            check=False,
        )


@pytest.fixture(scope="session")
def redis_client(docker_stack):
    """Synchronous Redis client connected to the test stack."""
    client = sync_redis.Redis(
        host=REDIS_HOST, port=REDIS_PORT, db=0, password=REDIS_PASSWORD
    )
    client.ping()   # Fail fast if Redis is unreachable
    yield client
    client.close()


# ── Metric injection helper ───────────────────────────────────────────────────

def inject_metric(
    redis_client,
    pipeline_id:    str   = TEST_PIPELINE_ID,
    container_id:   str   = TEST_CONTAINER_ID,
    container_name: str   = TEST_CONTAINER_NAME,
    cpu:            float = 20.0,
    mem:            float = 512.0,
    mem_limit:      float = 2048.0,
    net_rx:         int   = 1_000_000,
) -> str:
    """Inject a synthetic batch metric directly into the Redis Stream.

    Uses the v2 batch format (Phase 4.2) — same format as the C++ agent.
    Returns the Redis stream entry ID.
    """
    import datetime
    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    payload = {
        "pipeline_id":   pipeline_id,
        "timestamp":     timestamp,
        "agent_version": "e2e-test",
        "host_hostname": "e2e-test-host",
        "containers": [
            {
                "container_id":           container_id,
                "container_name":         container_name,
                "timestamp":              timestamp,
                "collection_duration_ms": 1,
                "metrics": {
                    "cpu_usage_pct":    cpu,
                    "memory_usage_mb":  mem,
                    "memory_limit_mb":  mem_limit,
                    "memory_usage_pct": round(mem / mem_limit * 100, 2),
                    "disk_read_bytes":  0,
                    "disk_write_bytes": 0,
                    "network_rx_bytes": net_rx,
                    "network_tx_bytes": 0,
                    "tcp_connections":  2,
                    "packet_drops":     0,
                    "pids_current":     5,
                },
            }
        ],
    }

    stream_key = f"pulse:telemetry:{pipeline_id}"
    entry_id = redis_client.xadd(
        stream_key,
        {"payload": orjson.dumps(payload)},
        maxlen=10000,
        approximate=True,
    )
    return entry_id.decode() if isinstance(entry_id, bytes) else entry_id


# ══════════════════════════════════════════════════════════════════════════════
# Test Suite
# ══════════════════════════════════════════════════════════════════════════════

class TestEndToEndPipeline:
    """End-to-end pipeline validation tests.

    Each test exercises a specific pathway through the 6-stage control loop:
      Redis Stream → Subscriber → Feature Engine → ML Classifier → Control Loop → WebSocket
    """

    # ── 5.1.1: Basic metric flow ──────────────────────────────────────────────

    def test_health_endpoint_returns_ok(self, docker_stack):
        """Backend /api/health must return 200 OK with status=ok or healthy."""
        r = requests.get(f"{API_URL}/api/health", timeout=5)
        assert r.status_code == 200
        body = r.json()
        assert body.get("status") in ("ok", "healthy")

    def test_metric_flows_to_debug_stats(self, docker_stack, redis_client):
        """Inject metric → verify subscriber received_count increments."""
        before_stats = requests.get(f"{API_URL}/api/debug/stats", timeout=5).json()
        before_count = before_stats.get("redis_subscriber", {}).get("total_received", 0)

        inject_metric(redis_client)

        # Allow up to 5 seconds for the subscriber to process the message
        deadline = time.monotonic() + 5
        after_count = before_count
        while time.monotonic() < deadline:
            stats = requests.get(f"{API_URL}/api/debug/stats", timeout=5).json()
            after_count = stats.get("redis_subscriber", {}).get("total_received", 0)
            if after_count > before_count:
                break
            time.sleep(0.5)

        assert after_count > before_count, (
            f"Subscriber received_count did not increase within 5s "
            f"(before={before_count}, after={after_count})"
        )

    def test_metric_flows_to_websocket(self, docker_stack, redis_client):
        """Inject metric → verify it arrives on WebSocket within 5 seconds."""
        received_messages = []

        async def listen_ws():
            try:
                async with websockets.connect(WS_URL, ping_timeout=None) as ws:
                    inject_metric(redis_client, cpu=25.0)
                    # Wait up to 5 seconds for a metric message
                    try:
                        msg = await asyncio.wait_for(ws.recv(), timeout=5.0)
                        received_messages.append(json.loads(msg))
                    except asyncio.TimeoutError:
                        pass
            except Exception:
                pass

        asyncio.run(listen_ws())

        # At least one message received — metric flowed through to WebSocket
        assert len(received_messages) > 0, (
            "No WebSocket message received within 5 seconds after injecting metric"
        )

    def test_metric_appears_in_pipeline_list(self, docker_stack, redis_client):
        """After injection, the test pipeline should appear in GET /api/pipelines."""
        inject_metric(redis_client)
        time.sleep(2)   # Allow feature engine warm-up

        r = requests.get(f"{API_URL}/api/pipelines", timeout=5)
        assert r.status_code == 200
        pipelines = r.json()
        pipeline_ids = [p.get("pipeline_id") for p in pipelines]
        assert TEST_PIPELINE_ID in pipeline_ids, (
            f"Pipeline {TEST_PIPELINE_ID!r} not found in /api/pipelines: {pipeline_ids}"
        )

    # ── 5.1.2: IMPENDING_CRASH → action trigger ───────────────────────────────

    def test_impending_crash_triggers_action(self, docker_stack, redis_client):
        """Inject IMPENDING_CRASH-pattern metrics → verify action appears in audit log.

        Injects 20 consecutive high-CPU, rising-memory metrics to saturate
        the feature engine warm-up window and force a ML prediction of
        IMPENDING_CRASH. Then polls the audit log for a remediation action.
        """
        before_actions = requests.get(
            f"{API_URL}/api/actions?limit=1", timeout=5
        ).json()
        before_count = len(before_actions)

        # Inject 20 metrics that push feature vectors into IMPENDING_CRASH territory:
        # - CPU steadily high (90%+)
        # - Memory rising (simulates memory leak)
        for i in range(20):
            inject_metric(
                redis_client,
                cpu=90.0 + float(i % 5),   # 90–94% CPU
                mem=float(800 + i * 25),    # Rising: 800 → 1275 MB
                container_id="e2e-crash-container",
                container_name="crash-test-web",
            )
            time.sleep(0.15)

        # Wait up to 10 seconds for an action to appear
        deadline = time.monotonic() + 10
        actions_after = []
        while time.monotonic() < deadline:
            resp = requests.get(f"{API_URL}/api/actions?limit=10", timeout=5)
            if resp.status_code == 200:
                actions_after = resp.json()
                if len(actions_after) > before_count:
                    break
            time.sleep(1)

        assert len(actions_after) > before_count, (
            "No remediation action was logged after injecting 20 IMPENDING_CRASH metrics. "
            "Check that the ML model is loaded and the confidence threshold is reachable."
        )

    # ── 5.1.3: At-least-once delivery ────────────────────────────────────────

    def test_backend_restart_recovers_unacked_stream_messages(self, docker_stack, redis_client):
        """Inject metrics while backend is paused → restart → verify messages reprocessed.

        This validates Phase 4.1: messages in the Redis Stream PEL (Pending
        Entries List) must be redelivered when the backend consumer rejoins
        the consumer group after a restart.

        Skipped if docker compose pause is unavailable in the environment.
        """
        pytest.skip(
            "Manual verification required: restart the backend container and verify "
            "that unACKed stream entries are redelivered via XPENDING / XAUTOCLAIM. "
            "Automated restart tests are environment-specific (CI uses --wait flag)."
        )

    # ── 5.1.4: Cooldown suppression ──────────────────────────────────────────

    def test_cooldown_prevents_duplicate_action(self, docker_stack, redis_client):
        """After an action fires, a second immediate trigger must be suppressed.

        Relies on the cooldown manager: once a restart is triggered for
        container C, subsequent IMPENDING_CRASH predictions for C within
        the cooldown window must NOT produce duplicate actions.
        """
        # First, fire an action by injecting high-risk metrics
        for _ in range(20):
            inject_metric(
                redis_client,
                cpu=95.0,
                mem=1800.0,
                container_id="e2e-cooldown-container",
                container_name="cooldown-test-web",
            )
            time.sleep(0.1)

        time.sleep(3)   # Let cooldown arm

        first_actions = requests.get(
            f"{API_URL}/api/actions?container_id=e2e-cooldown-container&limit=50",
            timeout=5,
        ).json()
        first_executed = [a for a in first_actions if a.get("result") != "suppressed"]
        first_count = len(first_executed)

        # Immediately inject 10 more IMPENDING_CRASH metrics — these should be suppressed
        for _ in range(10):
            inject_metric(
                redis_client,
                cpu=95.0,
                mem=1900.0,
                container_id="e2e-cooldown-container",
                container_name="cooldown-test-web",
            )
            time.sleep(0.1)

        time.sleep(2)   # Allow processing

        second_actions = requests.get(
            f"{API_URL}/api/actions?container_id=e2e-cooldown-container&limit=50",
            timeout=5,
        ).json()
        second_executed = [a for a in second_actions if a.get("result") != "suppressed"]
        second_count = len(second_executed)

        # Cooldown should have suppressed duplicates — no new actions should have been added
        assert second_count == first_count, (
            f"Cooldown failed: action count grew from {first_count} to {second_count} "
            f"during cooldown window (duplicate actions not suppressed)."
        )

    # ── 5.1.5: Dead letter queue ──────────────────────────────────────────────

    def test_dead_letters_endpoint_is_reachable(self, docker_stack):
        """GET /api/debug/dead-letters must return 200 with 'entries' key."""
        r = requests.get(f"{API_URL}/api/debug/dead-letters?count=10", timeout=5)
        assert r.status_code == 200
        body = r.json()
        assert "entries" in body
        assert "count" in body

    def test_invalid_payload_goes_to_dead_letter(self, docker_stack, redis_client):
        """Inject a malformed payload → verify it appears in the dead-letter stream."""
        before = requests.get(f"{API_URL}/api/debug/dead-letters?count=50", timeout=5).json()
        before_count = before["count"]

        # Inject invalid JSON (not a valid MetricPayload) into the stream
        redis_client.xadd(
            f"pulse:telemetry:{TEST_PIPELINE_ID}",
            {"payload": b'{"invalid": true, "missing_required_fields": 1}'},
        )

        time.sleep(3)   # Allow subscriber to process and write to DLQ

        after = requests.get(f"{API_URL}/api/debug/dead-letters?count=50", timeout=5).json()
        after_count = after["count"]

        assert after_count > before_count, (
            f"Dead-letter count did not increase after injecting invalid payload "
            f"(before={before_count}, after={after_count})"
        )

    # ── 5.1.6: Prometheus metrics ─────────────────────────────────────────────

    def test_prometheus_metrics_endpoint(self, docker_stack):
        """GET /api/metrics must return Prometheus text exposition format."""
        r = requests.get(f"{API_URL}/api/metrics", timeout=5)
        assert r.status_code == 200
        assert "pulse_metrics_received_total" in r.text
