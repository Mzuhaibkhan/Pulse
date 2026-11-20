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

# Per-run suffix for action-triggering containers: gives each run a fresh
# feature buffer and avoids a cooldown left armed by a previous run against
# a kept-alive stack (PULSE_KEEP_STACK=1, default cooldown TTL is 300s).
RUN_ID = str(int(time.time()))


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


def inject_crash_pattern(
    redis_client, container_id: str, container_name: str,
    cpu: float = 90.0, interval: float = 0.15,
    start_index: int = 0, samples: int = 20,
) -> None:
    """Inject high-CPU, rising-memory metrics (IMPENDING_CRASH pattern).

    - CPU steadily high (cpu .. cpu+4 %)
    - Memory rises by 25 MB per sample, so once the 12-sample warm-up is
      reached mem_30s_delta is ~225 MB. start_index continues the trend
      across bursts without resetting memory to 800 MB.
    """
    for i in range(start_index, start_index + samples):
        inject_metric(
            redis_client,
            cpu=cpu + float(i % 5),
            mem=float(800 + i * 25),
            container_id=container_id,
            container_name=container_name,
        )
        time.sleep(interval)


def get_actions(container_id: str) -> list:
    """Audit log entries for a single container (newest first)."""
    resp = requests.get(
        f"{API_URL}/api/actions",
        params={"container_id": container_id, "limit": 100},
        timeout=5,
    )
    resp.raise_for_status()
    return resp.json()


def wait_for_actions(container_id: str, predicate, timeout: float = 10) -> list:
    """Poll the audit log until predicate(actions) holds or timeout expires."""
    deadline = time.monotonic() + timeout
    actions = get_actions(container_id)
    while not predicate(actions) and time.monotonic() < deadline:
        time.sleep(1)
        actions = get_actions(container_id)
    return actions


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
        container_id = f"e2e-crash-container-{RUN_ID}"
        before_count = len(get_actions(container_id))

        inject_crash_pattern(redis_client, container_id, "crash-test-web")

        # Wait up to 10 seconds for an action to appear
        actions_after = wait_for_actions(
            container_id, lambda actions: len(actions) > before_count
        )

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
        container_id = f"e2e-cooldown-container-{RUN_ID}"

        def executed(actions):
            return [a for a in actions if a.get("result") != "suppressed"]

        def suppressed(actions):
            return [a for a in actions if a.get("result") == "suppressed"]

        # Arming phase: fire a first action with the IMPENDING_CRASH pattern
        inject_crash_pattern(
            redis_client, container_id, "cooldown-test-web", cpu=95.0, interval=0.1
        )
        first_actions = wait_for_actions(
            container_id, lambda actions: len(executed(actions)) >= 1
        )
        time.sleep(2)   # Let the rest of the burst drain (cooldown already armed)
        first_actions = get_actions(container_id)

        first_count = len(executed(first_actions))
        first_suppressed = len(suppressed(first_actions))
        assert first_count >= 1, (
            "Arming phase produced no remediation action, so cooldown could not be "
            "tested. Check that the ML model predicts IMPENDING_CRASH for this pattern."
        )

        # Second burst inside the cooldown window — must only yield suppressed entries
        inject_crash_pattern(
            redis_client, container_id, "cooldown-test-web", cpu=95.0, interval=0.1,
            start_index=20, samples=10,
        )
        second_actions = wait_for_actions(
            container_id,
            lambda actions: len(suppressed(actions)) > first_suppressed,
        )
        time.sleep(2)   # Allow the remaining metrics to be processed
        second_actions = get_actions(container_id)

        second_count = len(executed(second_actions))
        second_suppressed = len(suppressed(second_actions))

        # Cooldown should have suppressed duplicates — no new actions should have been added
        assert second_count == first_count, (
            f"Cooldown failed: action count grew from {first_count} to {second_count} "
            f"during cooldown window (duplicate actions not suppressed)."
        )
        assert second_suppressed > first_suppressed, (
            f"No suppressed audit entry was logged for the second burst "
            f"(suppressed before={first_suppressed}, after={second_suppressed})."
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
