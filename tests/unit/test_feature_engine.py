"""
Pulse — Unit Tests: Feature Engine (v2 time-aware)

Tests the NumpyRingBuffer and FeatureEngine in isolation — no DB, no Redis,
no Docker. Windows are elapsed-time based, so every payload advances a real
timestamp.

Run:
    pytest tests/unit/test_feature_engine.py -v

Coverage areas:
  - Warm-up gate (>= 60s elapsed history)
  - Gap reset (telemetry silence > 10s clears history)
  - Rolling mean/std/max accuracy over time windows
  - Counter-rate derivation and reset handling
  - memory_limit_known feature for unknown limits
  - Pipeline / container isolation
  - Ring buffer overflow and chronological ordering
  - Feature vector fields (v1 aliases + 17 v2 fields)
"""

from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pytest

# sys.path is configured by the root conftest.py — no manual bootstrap needed.

from app.api.schemas import MetricData, MetricPayload
from app.ingestion.feature_engine import GAP_SECONDS, WARMUP_SECONDS, FeatureEngine, NumpyRingBuffer
from app.ml import feature_math
from ml.scripts.feature_engineer import compute_all_features

BASE_TS = datetime(2026, 10, 3, tzinfo=timezone.utc)
INTERVAL = 3  # seconds between test samples


# ── Helpers ──────────────────────────────────────────────────────────────────

def make_payload(
    pipeline_id: str = "test-pipeline",
    container_id: str = "c1",
    container_name: str = "web-1",
    offset: float = 0.0,
    cpu: float = 20.0,
    mem: float = 512.0,
    mem_limit: float = 2048.0,
    net_rx: float = 1_000_000,
    net_tx: float = 500_000,
    disk_read: float = 100_000,
    disk_write: float = 50_000,
    packet_drops: float = 0,
    pids: int = 5,
) -> MetricPayload:
    """Build a MetricPayload whose timestamp is BASE_TS + offset seconds."""
    ts = (BASE_TS + timedelta(seconds=offset)).isoformat().replace("+00:00", "Z")
    return MetricPayload(
        pipeline_id=pipeline_id,
        container_id=container_id,
        container_name=container_name,
        timestamp=ts,
        agent_version="2.0.0",
        host_hostname="test-host",
        collection_duration_ms=1,
        metrics=MetricData(
            cpu_usage_pct=cpu,
            memory_usage_mb=mem,
            memory_limit_mb=mem_limit,
            memory_usage_pct=round(mem / mem_limit * 100, 4) if mem_limit > 0 else 0.0,
            disk_read_bytes=int(disk_read),
            disk_write_bytes=int(disk_write),
            network_rx_bytes=int(net_rx),
            network_tx_bytes=int(net_tx),
            tcp_connections=0,
            packet_drops=int(packet_drops),
            pids_current=pids,
        ),
    )


def _raw_frame(payloads: list[MetricPayload]) -> pd.DataFrame:
    rows = []
    for payload in payloads:
        row = payload.model_dump(exclude={"metrics"})
        row.update(payload.metrics.model_dump())
        rows.append(row)
    frame = pd.DataFrame(rows)
    frame["timestamp"] = pd.to_datetime(frame["timestamp"], utc=True)
    return frame


def ingest_n(engine: FeatureEngine, n: int, interval: float = INTERVAL, **kwargs) -> list:
    """Ingest `n` payloads advancing the timestamp by `interval`s; return FVs."""
    results = []
    for i in range(n):
        fv = engine.ingest(make_payload(offset=i * interval, **kwargs))
        if fv is not None:
            results.append(fv)
    return results


# Samples needed before 60s of history exists at a given cadence.
WARMUP_SAMPLES = int(np.ceil(WARMUP_SECONDS / INTERVAL)) + 1  # 21 at 3s


# ══════════════════════════════════════════════════════════════════════════════
# NumpyRingBuffer tests
# ══════════════════════════════════════════════════════════════════════════════

class TestNumpyRingBuffer:

    def _row(self, ts: float, cpu: float = 0.0) -> np.ndarray:
        row = np.zeros(feature_math.N_BUFFER_COLUMNS, dtype=np.float64)
        row[feature_math.IDX_TS] = ts
        row[feature_math.IDX_CPU] = cpu
        return row

    def test_append_and_count(self):
        buf = NumpyRingBuffer(max_size=10)
        assert len(buf) == 0
        buf.append(self._row(1.0, cpu=10.0))
        assert len(buf) == 1

    def test_count_saturates_at_max_size(self):
        buf = NumpyRingBuffer(max_size=5)
        for i in range(20):
            buf.append(self._row(float(i), cpu=float(i)))
        assert len(buf) == 5

    def test_chronological_order_after_wrap(self):
        """After wrapping, chronological() returns oldest→newest correctly."""
        buf = NumpyRingBuffer(max_size=5)
        for i in range(8):  # writes 0..7, keeps last 5: 3,4,5,6,7
            buf.append(self._row(float(i), cpu=float(i)))
        chrono = buf.chronological()
        assert list(chrono[:, feature_math.IDX_CPU]) == pytest.approx([3.0, 4.0, 5.0, 6.0, 7.0])

    def test_first_and_last_ts(self):
        buf = NumpyRingBuffer(max_size=10)
        for i in range(4):
            buf.append(self._row(float(100 + i)))
        assert buf.first_ts() == pytest.approx(100.0)
        assert buf.last_ts() == pytest.approx(103.0)

    def test_reset_clears_history(self):
        buf = NumpyRingBuffer(max_size=10)
        for i in range(5):
            buf.append(self._row(float(i)))
        buf.reset()
        assert len(buf) == 0
        assert buf.last_ts() is None
        assert buf.first_ts() is None


# ══════════════════════════════════════════════════════════════════════════════
# FeatureEngine tests
# ══════════════════════════════════════════════════════════════════════════════

class TestFeatureEngine:

    def test_warmup_returns_none_below_60s_history(self):
        """No features until >= 60 seconds of elapsed history exists."""
        engine = FeatureEngine()
        for i in range(WARMUP_SAMPLES - 1):
            result = engine.ingest(make_payload(offset=i * INTERVAL, cpu=50.0))
            assert result is None, f"Expected None at elapsed {i * INTERVAL}s"

    def test_first_feature_vector_at_warmup_boundary(self):
        engine = FeatureEngine()
        result = None
        for i in range(WARMUP_SAMPLES):
            result = engine.ingest(make_payload(offset=i * INTERVAL, cpu=50.0))
        assert result is not None

    def test_gap_reset_returns_none_again(self):
        """A telemetry gap > GAP_SECONDS must clear history and re-warm up."""
        engine = FeatureEngine()
        # Establish warm history at 3s cadence.
        for i in range(WARMUP_SAMPLES + 2):
            engine.ingest(make_payload(offset=i * INTERVAL, cpu=50.0))
        # Jump forward well beyond the gap threshold.
        big_gap = WARMUP_SECONDS + 20 * INTERVAL + GAP_SECONDS + 5
        result = engine.ingest(make_payload(offset=big_gap, cpu=50.0))
        assert result is None  # buffer was reset, so warm-up again

    def test_rolling_cpu_1m_avg_accuracy(self):
        engine = FeatureEngine()
        cpu_val = 42.5
        results = ingest_n(engine, WARMUP_SAMPLES + 5, cpu=cpu_val)
        assert results[-1].cpu_1m_avg == pytest.approx(cpu_val, rel=1e-4)

    def test_cpu_1m_max_and_std(self):
        engine = FeatureEngine()
        # Alternate CPU 40/60 within the 1m window → std > 0, max == 60.
        results = []
        for i in range(WARMUP_SAMPLES + 5):
            cpu = 60.0 if i % 2 == 0 else 40.0
            fv = engine.ingest(make_payload(offset=i * INTERVAL, cpu=cpu))
            if fv is not None:
                results.append(fv)
        assert results[-1].cpu_1m_max == pytest.approx(60.0, abs=1e-3)
        assert results[-1].cpu_1m_std > 0.0

    def test_cpu_5m_avg_less_noisy_than_1m(self):
        engine = FeatureEngine()
        # Long baseline at 10% (well over 5 minutes).
        n_base = int(320 / INTERVAL)
        for i in range(n_base):
            engine.ingest(make_payload(offset=i * INTERVAL, cpu=10.0))
        # Sudden spike to 90%.
        fv = engine.ingest(make_payload(offset=n_base * INTERVAL, cpu=90.0))
        assert fv is not None
        assert fv.cpu_5m_avg < fv.cpu_1m_avg

    def test_mem_30s_delta_detects_memory_leak(self):
        engine = FeatureEngine()
        results = []
        for i in range(WARMUP_SAMPLES + 5):
            fv = engine.ingest(make_payload(offset=i * INTERVAL, mem=float(100 + i * 10)))
            if fv is not None:
                results.append(fv)
        assert results[-1].mem_30s_delta_mb > 0.0
        assert results[-1].mem_30s_delta > 0.0  # v1 alias mirrors the MB delta

    def test_mem_30s_delta_is_zero_for_stable_memory(self):
        engine = FeatureEngine()
        results = ingest_n(engine, WARMUP_SAMPLES + 5, mem=512.0)
        assert results[-1].mem_30s_delta_mb == pytest.approx(0.0, abs=1e-6)

    def test_memory_limit_known_flag(self):
        engine = FeatureEngine()
        known = ingest_n(engine, WARMUP_SAMPLES + 2, mem_limit=2048.0)[-1]
        assert known.memory_limit_known == pytest.approx(1.0)

        engine2 = FeatureEngine()
        unknown = ingest_n(engine2, WARMUP_SAMPLES + 2, mem_limit=0.0)[-1]
        assert unknown.memory_limit_known == pytest.approx(0.0)
        assert unknown.memory_utilization_pct == pytest.approx(0.0)

    def test_counter_rate_steady(self):
        """A counter growing at `rate` B/s yields an avg rate near `rate`."""
        engine = FeatureEngine()
        rate = 1000.0  # bytes per second
        results = []
        for i in range(WARMUP_SAMPLES + 5):
            fv = engine.ingest(
                make_payload(offset=i * INTERVAL, net_rx=1_000_000 + rate * i * INTERVAL)
            )
            if fv is not None:
                results.append(fv)
        assert results[-1].net_rx_rate_1m_avg_bps == pytest.approx(rate, rel=1e-2)

    def test_counter_reset_yields_nonnegative_rate(self):
        """A counter that resets must not produce a negative rate."""
        engine = FeatureEngine()
        results = []
        for i in range(WARMUP_SAMPLES + 5):
            # Force a reset halfway: counter drops back to a small value.
            net_rx = 1_000_000 + 3000 * i if i < (WARMUP_SAMPLES + 5) // 2 else 100
            fv = engine.ingest(make_payload(offset=i * INTERVAL, net_rx=float(net_rx)))
            if fv is not None:
                results.append(fv)
        assert results[-1].net_rx_rate_1m_avg_bps >= 0.0

    def test_isolation_between_containers(self):
        engine = FeatureEngine()
        for i in range(WARMUP_SAMPLES + 5):
            engine.ingest(make_payload(container_id="A", offset=i * INTERVAL, cpu=90.0))
        result_b = None
        for i in range(WARMUP_SAMPLES - 1):
            result_b = engine.ingest(make_payload(container_id="B", offset=i * INTERVAL, cpu=10.0))
        assert result_b is None  # B still in warm-up
        fv_a = engine.ingest(make_payload(container_id="A", offset=(WARMUP_SAMPLES + 5) * INTERVAL, cpu=90.0))
        assert fv_a is not None
        assert fv_a.cpu_1m_avg > 80.0

    def test_isolation_between_pipelines(self):
        engine = FeatureEngine()
        for i in range(WARMUP_SAMPLES + 5):
            engine.ingest(make_payload(pipeline_id="pipe-A", offset=i * INTERVAL, cpu=80.0))
        for i in range(WARMUP_SAMPLES + 5):
            engine.ingest(make_payload(pipeline_id="pipe-B", offset=i * INTERVAL, cpu=5.0))
        fv_a = engine.ingest(make_payload(pipeline_id="pipe-A", offset=(WARMUP_SAMPLES + 5) * INTERVAL, cpu=80.0))
        fv_b = engine.ingest(make_payload(pipeline_id="pipe-B", offset=(WARMUP_SAMPLES + 5) * INTERVAL, cpu=5.0))
        assert fv_a is not None and fv_b is not None
        assert fv_a.cpu_1m_avg > 70.0
        assert fv_b.cpu_1m_avg < 10.0

    def test_buffer_overflow_evicts_oldest(self):
        engine = FeatureEngine()
        max_buf = FeatureEngine.MAX_BUFFER_SIZE
        for i in range(max_buf + 30):
            engine.ingest(make_payload(container_id="buf-test", offset=i * INTERVAL, cpu=float(i)))
        key = ("test-pipeline", "buf-test")
        assert len(engine._buffers[key]) == max_buf

    def test_feature_vector_fields_present(self):
        engine = FeatureEngine()
        fv = ingest_n(engine, WARMUP_SAMPLES + 1, cpu=50.0, mem=512.0)[-1]
        for name in feature_math.FEATURE_NAMES:
            assert isinstance(getattr(fv, name), float), f"v2 field {name} not float"
        # v1 aliases
        for alias in ("cpu_1m_avg", "cpu_5m_avg", "mem_30s_delta", "net_rx_1m_std", "cpu_mem_ratio"):
            assert isinstance(getattr(fv, alias), float), f"alias {alias} not float"
        assert fv.pipeline_id == "test-pipeline"
        assert fv.container_id == "c1"

    def test_cpu_mem_ratio_alias(self):
        engine = FeatureEngine()
        cpu, mem, mem_limit = 60.0, 512.0, 2048.0
        fv = ingest_n(engine, WARMUP_SAMPLES + 2, cpu=cpu, mem=mem, mem_limit=mem_limit)[-1]
        util = mem / mem_limit * 100.0
        assert fv.cpu_mem_ratio == pytest.approx(cpu / util, rel=1e-3)

    def test_offline_features_are_independent_of_future_rows(self):
        payloads = [
            make_payload(offset=i * INTERVAL, cpu=20.0 + i, mem=500.0 + i)
            for i in range(WARMUP_SAMPLES + 12)
        ]
        full = compute_all_features(_raw_frame(payloads))
        prefix = compute_all_features(_raw_frame(payloads[:WARMUP_SAMPLES + 3]))
        columns = list(feature_math.FEATURE_NAMES)
        np.testing.assert_allclose(
            prefix[columns].to_numpy(),
            full.iloc[: len(prefix)][columns].to_numpy(),
            rtol=1e-12,
            atol=1e-12,
        )

    def test_offline_gap_segmentation_discards_prior_history(self):
        payloads = [
            make_payload(offset=i * INTERVAL, cpu=90.0)
            for i in range(WARMUP_SAMPLES + 3)
        ]
        payloads.append(make_payload(offset=(WARMUP_SAMPLES + 3) * INTERVAL + 30, cpu=5.0))
        featured = compute_all_features(_raw_frame(payloads))
        # The first row after a reset starts with no history, never the prior 90% segment.
        assert featured.iloc[-1]["cpu_1m_avg"] == pytest.approx(0.0)

    def test_get_stats_increments_total_computed(self):
        engine = FeatureEngine()
        before = engine.get_stats()["total_computed"]
        results = ingest_n(engine, WARMUP_SAMPLES + 5)
        after = engine.get_stats()["total_computed"]
        assert after - before == len(results)
