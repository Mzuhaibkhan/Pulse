"""
Pulse — Unit Tests: Feature Engine (Phase 5.3)

Tests the NumpyRingBuffer and FeatureEngine in isolation — no DB, no Redis,
no Docker. All tests run with plain pytest in <1 second.

Run:
    pytest tests/unit/test_feature_engine.py -v

Coverage areas:
  - Warm-up gate (MIN_SAMPLES threshold)
  - Rolling mean accuracy (cpu_1m_avg, cpu_5m_avg)
  - Memory delta detection (mem_30s_delta)
  - Pipeline isolation (no state bleed between containers)
  - Ring buffer overflow (oldest sample evicted, size stays at max)
  - Feature vector fields and types
  - NumpyRingBuffer: get_column wrap-around, rolling_std, last/oldest
"""

import pytest
import numpy as np
import sys
import os

# ---------------------------------------------------------------------------
# Path bootstrap — allows running from project root without installing the pkg
# ---------------------------------------------------------------------------
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))

from app.ingestion.feature_engine import NumpyRingBuffer, FeatureEngine
from app.api.schemas import MetricPayload, ContainerMetrics


# ── Helpers ──────────────────────────────────────────────────────────────────

def make_payload(
    pipeline_id:   str = "test-pipeline",
    container_id:  str = "c1",
    container_name: str = "web-1",
    cpu: float = 20.0,
    mem: float = 512.0,
    mem_limit: float = 2048.0,
    net_rx: float = 1_000_000,
    timestamp: str = "2026-10-03T00:00:00Z",
) -> MetricPayload:
    """Build a minimal MetricPayload for testing."""
    return MetricPayload(
        pipeline_id=pipeline_id,
        container_id=container_id,
        container_name=container_name,
        timestamp=timestamp,
        agent_version="1.1.0",
        host_hostname="test-host",
        collection_duration_ms=1,
        metrics=ContainerMetrics(
            cpu_usage_pct=cpu,
            memory_usage_mb=mem,
            memory_limit_mb=mem_limit,
            memory_usage_pct=round(mem / mem_limit * 100, 2),
            disk_read_bytes=0,
            disk_write_bytes=0,
            network_rx_bytes=int(net_rx),
            network_tx_bytes=0,
            tcp_connections=0,
            packet_drops=0,
            pids_current=5,
        ),
    )


def ingest_n(engine: FeatureEngine, n: int, **kwargs) -> list:
    """Ingest `n` identical metrics and return all non-None feature vectors."""
    results = []
    for _ in range(n):
        fv = engine.ingest(make_payload(**kwargs))
        if fv is not None:
            results.append(fv)
    return results


# ══════════════════════════════════════════════════════════════════════════════
# NumpyRingBuffer tests
# ══════════════════════════════════════════════════════════════════════════════

class TestNumpyRingBuffer:

    def test_append_and_count(self):
        buf = NumpyRingBuffer(max_size=10)
        assert len(buf) == 0
        buf.append(cpu=10.0, mem=100.0, mem_limit=1000.0,
                   mem_pct=10.0, net_rx=0.0, pids=1.0)
        assert len(buf) == 1

    def test_count_saturates_at_max_size(self):
        buf = NumpyRingBuffer(max_size=5)
        for i in range(20):
            buf.append(cpu=float(i), mem=0, mem_limit=1, mem_pct=0, net_rx=0, pids=0)
        assert len(buf) == 5

    def test_rolling_mean_single_value(self):
        buf = NumpyRingBuffer(max_size=10)
        buf.append(cpu=50.0, mem=0, mem_limit=1, mem_pct=0, net_rx=0, pids=0)
        assert buf.rolling_mean("cpu_usage_pct", window=10) == pytest.approx(50.0)

    def test_rolling_mean_known_sequence(self):
        """Insert values 0..9 — rolling mean of last 5 should be 7.0."""
        buf = NumpyRingBuffer(max_size=20)
        for i in range(10):
            buf.append(cpu=float(i), mem=0, mem_limit=1, mem_pct=0, net_rx=0, pids=0)
        # Last 5 values: 5, 6, 7, 8, 9 → mean = 7.0
        assert buf.rolling_mean("cpu_usage_pct", window=5) == pytest.approx(7.0)

    def test_rolling_std_two_values(self):
        buf = NumpyRingBuffer(max_size=10)
        buf.append(cpu=10.0, mem=0, mem_limit=1, mem_pct=0, net_rx=0, pids=0)
        buf.append(cpu=20.0, mem=0, mem_limit=1, mem_pct=0, net_rx=0, pids=0)
        # sample std of [10, 20] = 7.07...
        assert buf.rolling_std("cpu_usage_pct", window=10) == pytest.approx(
            np.std([10.0, 20.0], ddof=1), rel=1e-4
        )

    def test_rolling_std_one_value_returns_zero(self):
        buf = NumpyRingBuffer(max_size=10)
        buf.append(cpu=99.0, mem=0, mem_limit=1, mem_pct=0, net_rx=0, pids=0)
        assert buf.rolling_std("cpu_usage_pct", window=10) == 0.0

    def test_last_returns_most_recent(self):
        buf = NumpyRingBuffer(max_size=10)
        for v in [1.0, 2.0, 3.0, 42.0]:
            buf.append(cpu=v, mem=0, mem_limit=1, mem_pct=0, net_rx=0, pids=0)
        assert buf.last("cpu_usage_pct") == pytest.approx(42.0)

    def test_oldest_in_window(self):
        buf = NumpyRingBuffer(max_size=10)
        for v in [10.0, 20.0, 30.0]:
            buf.append(cpu=v, mem=0, mem_limit=1, mem_pct=0, net_rx=0, pids=0)
        # Oldest in the last-3 window = 10.0
        assert buf.oldest("cpu_usage_pct", window=3) == pytest.approx(10.0)

    def test_wrap_around_preserves_recent_values(self):
        """After wrapping, get_column should still return the N most recent values."""
        buf = NumpyRingBuffer(max_size=5)
        # Insert 8 values: 1..8 — buffer wraps twice
        for v in range(1, 9):
            buf.append(cpu=float(v), mem=0, mem_limit=1, mem_pct=0, net_rx=0, pids=0)
        # Most recent 5: 4,5,6,7,8
        col = buf.get_column("cpu_usage_pct", window=5)
        assert list(col) == pytest.approx([4.0, 5.0, 6.0, 7.0, 8.0])

    def test_empty_buffer_returns_zero_for_mean(self):
        buf = NumpyRingBuffer(max_size=10)
        assert buf.rolling_mean("cpu_usage_pct", window=5) == 0.0


# ══════════════════════════════════════════════════════════════════════════════
# FeatureEngine tests
# ══════════════════════════════════════════════════════════════════════════════

class TestFeatureEngine:

    def test_warmup_returns_none_below_min_samples(self):
        """First MIN_SAMPLES-1 ingestions must return None (warm-up gate)."""
        engine = FeatureEngine()
        min_samples = FeatureEngine.MIN_SAMPLES
        for i in range(min_samples - 1):
            result = engine.ingest(make_payload(cpu=50.0))
            assert result is None, f"Expected None on sample {i+1} (warmup)"

    def test_first_feature_vector_after_warmup(self):
        """Sample MIN_SAMPLES should return a non-None FeatureVector."""
        engine = FeatureEngine()
        result = None
        for i in range(FeatureEngine.MIN_SAMPLES):
            result = engine.ingest(make_payload(cpu=50.0))
        assert result is not None

    def test_rolling_cpu_1m_avg_accuracy(self):
        """Known uniform CPU → cpu_1m_avg must match numpy.mean exactly."""
        engine = FeatureEngine()
        cpu_val = 42.5
        # Warm up past MIN_SAMPLES with the same value
        results = ingest_n(engine, FeatureEngine.WINDOW_1M + 5, cpu=cpu_val)
        last_fv = results[-1]
        assert last_fv.cpu_1m_avg == pytest.approx(cpu_val, rel=1e-4)

    def test_cpu_5m_avg_less_noisy_than_1m(self):
        """5-min average should be closer to the baseline during a spike."""
        engine = FeatureEngine()
        # Baseline at 10% for 5m worth of samples
        for _ in range(FeatureEngine.WINDOW_5M):
            engine.ingest(make_payload(cpu=10.0))
        # Now spike to 90%
        fv = engine.ingest(make_payload(cpu=90.0))
        # 5m avg should be much closer to 10 than 1m avg
        assert fv.cpu_5m_avg < fv.cpu_1m_avg

    def test_mem_30s_delta_detects_memory_leak(self):
        """Linearly increasing memory should produce a positive mem_30s_delta."""
        engine = FeatureEngine()
        # Insert 30 samples with memory rising by 10 MB each sample
        for i in range(30):
            engine.ingest(make_payload(mem=float(100 + i * 10)))
        fv = engine.ingest(make_payload(mem=float(100 + 30 * 10)))
        assert fv is not None
        assert fv.mem_30s_delta > 0.0

    def test_mem_30s_delta_is_zero_for_stable_memory(self):
        """Constant memory → mem_30s_delta should be 0."""
        engine = FeatureEngine()
        results = ingest_n(engine, 30, mem=512.0)
        last_fv = results[-1]
        assert last_fv.mem_30s_delta == pytest.approx(0.0, abs=1e-6)

    def test_isolation_between_containers(self):
        """Container A's buffer state must not affect Container B's features."""
        engine = FeatureEngine()
        # Container A: high CPU
        for _ in range(FeatureEngine.MIN_SAMPLES + 5):
            engine.ingest(make_payload(container_id="A", cpu=90.0))
        # Container B: low CPU, inserted fewer samples (should be in warmup)
        for _ in range(FeatureEngine.MIN_SAMPLES - 1):
            result_b = engine.ingest(make_payload(container_id="B", cpu=10.0))
        # B should still be in warmup
        assert result_b is None

        # A should not be contaminated by B
        fv_a = engine.ingest(make_payload(container_id="A", cpu=90.0))
        assert fv_a.cpu_1m_avg > 80.0  # Still reflects A's high CPU

    def test_isolation_between_pipelines(self):
        """Pipeline A's buffers must be completely isolated from Pipeline B."""
        engine = FeatureEngine()
        for _ in range(20):
            engine.ingest(make_payload(pipeline_id="pipe-A", container_id="c1", cpu=80.0))
        for _ in range(20):
            engine.ingest(make_payload(pipeline_id="pipe-B", container_id="c1", cpu=5.0))
        fv_a = engine.ingest(make_payload(pipeline_id="pipe-A", container_id="c1", cpu=80.0))
        fv_b = engine.ingest(make_payload(pipeline_id="pipe-B", container_id="c1", cpu=5.0))
        assert fv_a.cpu_1m_avg > 70.0
        assert fv_b.cpu_1m_avg < 10.0

    def test_buffer_overflow_evicts_oldest(self):
        """Inserting > MAX_BUFFER_SIZE samples must keep buffer at MAX_BUFFER_SIZE."""
        engine = FeatureEngine()
        max_buf = FeatureEngine.MAX_BUFFER_SIZE
        for i in range(max_buf + 30):
            engine.ingest(make_payload(container_id="buf-test", cpu=float(i)))
        # Access internal buffer — must not exceed max size
        key = ("test-pipeline", "buf-test")
        buf = engine._buffers[key]
        assert len(buf) == max_buf

    def test_feature_vector_fields_present(self):
        """FeatureVector must have all required fields with correct types."""
        engine = FeatureEngine()
        results = ingest_n(engine, FeatureEngine.MIN_SAMPLES + 1, cpu=50.0, mem=512.0)
        fv = results[-1]

        assert isinstance(fv.cpu_1m_avg,    float)
        assert isinstance(fv.cpu_5m_avg,    float)
        assert isinstance(fv.mem_30s_delta, float)
        assert isinstance(fv.net_rx_1m_std, float)
        assert isinstance(fv.cpu_mem_ratio, float)
        assert fv.pipeline_id  == "test-pipeline"
        assert fv.container_id == "c1"

    def test_cpu_mem_ratio_calculation(self):
        """cpu_mem_ratio = cpu_usage_pct / memory_usage_pct (safe division)."""
        engine = FeatureEngine()
        cpu = 60.0
        mem = 512.0
        mem_limit = 2048.0
        mem_pct = round(mem / mem_limit * 100, 2)   # 25.0

        results = ingest_n(
            engine, FeatureEngine.MIN_SAMPLES + 2,
            cpu=cpu, mem=mem, mem_limit=mem_limit
        )
        fv = results[-1]
        expected_ratio = cpu / mem_pct
        assert fv.cpu_mem_ratio == pytest.approx(expected_ratio, rel=1e-3)

    def test_net_rx_std_is_zero_for_constant_network(self):
        """Constant net_rx → net_rx_1m_std should be 0 (or near-zero)."""
        engine = FeatureEngine()
        results = ingest_n(engine, 25, net_rx=1_000_000.0)
        fv = results[-1]
        assert fv.net_rx_1m_std == pytest.approx(0.0, abs=1e-3)

    def test_get_stats_increments_total_computed(self):
        """get_stats().total_computed must track successful feature computations."""
        engine = FeatureEngine()
        before = engine.get_stats()["total_computed"]
        results = ingest_n(engine, FeatureEngine.MIN_SAMPLES + 5)
        after = engine.get_stats()["total_computed"]
        assert after > before
        assert after - before == len(results)
