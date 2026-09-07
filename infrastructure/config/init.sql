-- ============================================================
-- Pulse Database Schema — PostgreSQL + TimescaleDB
-- Runs automatically on first container start via
-- /docker-entrypoint-initdb.d/init.sql
-- ============================================================

-- Enable TimescaleDB extension
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- ────────────────────────────────────────────────────────────
-- TABLE 1: raw_metrics
-- Stores every 3-second metric payload from all agents.
-- Highest-volume table — one row per container per 3 seconds.
-- At 10 containers: ~288,000 rows/day, ~8.6M rows/month.
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS raw_metrics (
    id                     BIGSERIAL,
    time                   TIMESTAMPTZ         NOT NULL,
    pipeline_id            TEXT                NOT NULL,
    container_id           TEXT                NOT NULL,
    container_name         TEXT                NOT NULL,
    cpu_usage_pct          DOUBLE PRECISION,
    memory_usage_mb        DOUBLE PRECISION,
    memory_limit_mb        DOUBLE PRECISION,
    memory_usage_pct       DOUBLE PRECISION,           -- (v2) Pre-computed percentage
    disk_read_bytes        BIGINT,
    disk_write_bytes       BIGINT,
    network_rx_bytes       BIGINT,
    network_tx_bytes       BIGINT,
    tcp_connections        INTEGER,
    packet_drops           INTEGER,
    pids_current           INTEGER     DEFAULT 0,      -- (v2) Process count
    agent_version          TEXT        DEFAULT 'unknown', -- (v2) Agent version tag
    host_hostname          TEXT        DEFAULT 'unknown', -- (v2) Agent host machine
    collection_duration_ms INTEGER     DEFAULT 0        -- (v2) Collection duration in ms
);

-- Convert to TimescaleDB hypertable (time-partitioned)
-- chunk_time_interval = 1 day for high-volume 3-second data
SELECT create_hypertable(
    'raw_metrics', 'time',
    chunk_time_interval => INTERVAL '1 day',
    if_not_exists => TRUE
);

-- Composite index for fast lookups by pipeline + container + time
CREATE INDEX IF NOT EXISTS idx_raw_metrics_pipeline_container
    ON raw_metrics (pipeline_id, container_id, time DESC);

-- Index for time-range scans (dashboard historical queries)
CREATE INDEX IF NOT EXISTS idx_raw_metrics_time
    ON raw_metrics (time DESC);

-- ────────────────────────────────────────────────────────────
-- TABLE 2: processed_features
-- Stores engineered features after Pandas rolling-window computation.
-- Same volume as raw_metrics minus warm-up period.
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS processed_features (
    id             BIGSERIAL,
    time           TIMESTAMPTZ     NOT NULL,
    pipeline_id    TEXT            NOT NULL,
    container_id   TEXT            NOT NULL,
    container_name TEXT            NOT NULL,
    cpu_1m_avg     DOUBLE PRECISION,
    cpu_5m_avg     DOUBLE PRECISION,
    mem_30s_delta  DOUBLE PRECISION,
    net_rx_1m_std  DOUBLE PRECISION,
    cpu_mem_ratio  DOUBLE PRECISION,
    prediction     INTEGER,                            -- 0=healthy, 1=transient, 2=at-risk
    confidence     DOUBLE PRECISION,
    raw_cpu        DOUBLE PRECISION,
    raw_memory_mb  DOUBLE PRECISION,
    raw_memory_pct DOUBLE PRECISION DEFAULT 0,         -- (v2)
    raw_pids       INTEGER          DEFAULT 0          -- (v2)
);

SELECT create_hypertable(
    'processed_features', 'time',
    chunk_time_interval => INTERVAL '1 day',
    if_not_exists => TRUE
);

CREATE INDEX IF NOT EXISTS idx_processed_features_pipeline
    ON processed_features (pipeline_id, container_id, time DESC);

-- ────────────────────────────────────────────────────────────
-- TABLE 3: action_log  (Audit Trail)
-- Every autonomous remediation action is permanently recorded.
-- Lower volume — only written when predictions trigger actions.
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS action_log (
    id               BIGSERIAL       PRIMARY KEY,
    time             TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    pipeline_id      TEXT            NOT NULL,
    container_id     TEXT            NOT NULL,
    container_name   TEXT            NOT NULL,
    action_type      TEXT            NOT NULL,         -- 'restart' | 'scale_up' | 'scale_down'
    confidence       DOUBLE PRECISION NOT NULL,
    prediction_state INTEGER         NOT NULL,         -- always 2 (IMPENDING_CRASH)
    features_snapshot JSONB,                           -- full feature vector at decision time
    result           TEXT,                             -- 'success' | 'failed' | 'suppressed'
    error_message    TEXT,                             -- error details if result = 'failed'
    cooldown_set     BOOLEAN         DEFAULT TRUE,
    cooldown_ttl_sec INTEGER         DEFAULT 300
);

CREATE INDEX IF NOT EXISTS idx_action_log_pipeline_time
    ON action_log (pipeline_id, time DESC);

CREATE INDEX IF NOT EXISTS idx_action_log_result
    ON action_log (result, time DESC);

-- ────────────────────────────────────────────────────────────
-- TABLE 4: pipeline_registry
-- Maps pipeline_id → execution context for remediation routing.
-- Very low volume — only changed by admin API calls.
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pipeline_registry (
    pipeline_id           TEXT        PRIMARY KEY,
    display_name          TEXT        NOT NULL,
    environment           TEXT        NOT NULL DEFAULT 'production',
    host                  TEXT        NOT NULL,
    port                  INTEGER     DEFAULT 2375,
    socket_path           TEXT        DEFAULT '/var/run/docker.sock',
    docker_context        TEXT,
    credentials           JSONB,                       -- reserved for encrypted credential storage
    is_active             BOOLEAN     DEFAULT TRUE,
    cooldown_ttl_override INTEGER,                     -- (v2) Per-pipeline cooldown TTL override
    created_at            TIMESTAMPTZ DEFAULT NOW(),
    updated_at            TIMESTAMPTZ DEFAULT NOW()
);

-- ────────────────────────────────────────────────────────────
-- Default development pipeline
-- ────────────────────────────────────────────────────────────
INSERT INTO pipeline_registry (pipeline_id, display_name, environment, host, socket_path)
VALUES ('dev-local', 'Local Development', 'development', 'localhost', '/var/run/docker.sock')
ON CONFLICT (pipeline_id) DO NOTHING;

-- ────────────────────────────────────────────────────────────
-- DATA RETENTION POLICIES
-- Automatically drop chunks older than 30 days.
-- Runs as a background job inside TimescaleDB.
-- ────────────────────────────────────────────────────────────
SELECT add_retention_policy('raw_metrics',        INTERVAL '30 days', if_not_exists => TRUE);
SELECT add_retention_policy('processed_features', INTERVAL '30 days', if_not_exists => TRUE);
