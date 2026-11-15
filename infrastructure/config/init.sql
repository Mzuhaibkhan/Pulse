-- ============================================================
-- Pulse Database Schema — PostgreSQL + TimescaleDB (v2)
-- Runs automatically on first container start via
-- /docker-entrypoint-initdb.d/01-init.sql
--
-- Phase 2 upgrades (Project Afterburner):
--   2.2 — Native columnar compression on raw_metrics +
--          processed_features (10–20x disk reduction)
--   2.4 — Continuous aggregate metrics_1m for downsampled
--          dashboard historical queries (20x fewer rows)
--
-- Security hardening Phase 3 (Postgres):
--   - The backend connects as the least-privilege role pulse_app
--     (created at the bottom of this file), NOT as the superuser.
--     Its password is read from the Docker secret
--     /run/secrets/postgres_app_password via a psql backtick \set.
--   - pipeline_registry: plaintext Docker API port 2375 is rejected,
--     socket_path has no default, and the unused plaintext
--     `credentials` column is gone.
--   - The dev-local seed row lives in init_dev.sql, which only the
--     dev override (docker-compose.override.yml) mounts.
--
-- This file runs ONCE, on an empty data volume. Schema changes here
-- only take effect after `docker compose down -v` (drops all data).
-- ============================================================

-- ────────────────────────────────────────────────────────────
-- Phase 3 — Fail fast if the pulse_app password is not provisioned.
-- Checked BEFORE any object is created, so a bad secret aborts init
-- before a half-built schema exists. psql backticks strip one trailing
-- newline, matching the other secret readers.
-- ────────────────────────────────────────────────────────────
\set app_password `cat /run/secrets/postgres_app_password 2>/dev/null`
SELECT (:'app_password' IN ('', '__SET_ME__')) AS app_password_invalid \gset
\if :app_password_invalid
    \echo 'FATAL: /run/secrets/postgres_app_password is missing, unreadable, empty or still __SET_ME__.'
    \echo 'Fix infrastructure/secrets/postgres_app_password.txt, then re-initialise: docker compose down -v'
    DO $$ BEGIN RAISE EXCEPTION 'pulse_app password secret is not provisioned'; END $$;
\endif

-- Enable TimescaleDB extension
CREATE EXTENSION IF NOT EXISTS timescaledb;

-- ────────────────────────────────────────────────────────────
-- TABLE 1: raw_metrics
-- Stores every 3-second metric payload from all agents.
-- Highest-volume table — one row per container per 3 seconds.
-- At 10 containers: ~288,000 rows/day, ~8.6M rows/month.
-- At 100 containers: ~2.88M rows/day — compression is critical.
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
-- Phase 2.2 — Native Columnar Compression on raw_metrics
--
-- TimescaleDB compresses chunks older than 1 hour using a
-- columnar format, achieving 10–20x compression on time-series
-- data (DOUBLE PRECISION columns compress especially well).
--
-- compress_segmentby:
--   Groups rows by (pipeline_id, container_id) within each chunk.
--   Rows for the same container are co-located in the compressed
--   block → excellent filter performance on per-container queries.
--
-- compress_orderby:
--   Within each segment, rows are ordered time DESC.
--   Matches the ORDER BY in dashboard range queries → sorted scan
--   is fully satisfied by the compressed block (no sort step).
--
-- Impact at 100 containers (30-day retention):
--   Before: ~10 GB uncompressed
--   After:  ~500 MB–1 GB compressed (10–20x ratio)
-- ────────────────────────────────────────────────────────────
ALTER TABLE raw_metrics SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'pipeline_id, container_id',
    timescaledb.compress_orderby   = 'time DESC'
);

-- Automatically compress chunks older than 1 hour.
-- Background job runs periodically inside TimescaleDB.
SELECT add_compression_policy(
    'raw_metrics',
    compress_after => INTERVAL '1 hour',
    if_not_exists  => TRUE
);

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
-- Phase 2.2 — Native Columnar Compression on processed_features
--
-- Same compression strategy as raw_metrics.
-- processed_features volume is identical (one row per metric
-- that passes the warm-up window), so compression is equally
-- important for long-term storage.
-- ────────────────────────────────────────────────────────────
ALTER TABLE processed_features SET (
    timescaledb.compress,
    timescaledb.compress_segmentby = 'pipeline_id, container_id',
    timescaledb.compress_orderby   = 'time DESC'
);

SELECT add_compression_policy(
    'processed_features',
    compress_after => INTERVAL '1 hour',
    if_not_exists  => TRUE
);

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
-- Phase 3 hardening:
--   port         Defaults to 2376 (Docker's TLS port). 2375 — the
--                unauthenticated plaintext Docker API — is rejected.
--   socket_path  No default: every pipeline must state it explicitly.
--   credentials  Dropped. It was a never-written plaintext JSONB
--                "reserved" column; if remote credentials are ever
--                needed, they belong in a secret store, not this table.
-- ────────────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS pipeline_registry (
    pipeline_id           TEXT        PRIMARY KEY,
    display_name          TEXT        NOT NULL,
    environment           TEXT        NOT NULL DEFAULT 'production',
    host                  TEXT        NOT NULL,
    port                  INTEGER     DEFAULT 2376
        CONSTRAINT pipeline_registry_no_plaintext_docker_api
        CHECK (port IS NULL OR port <> 2375),
    socket_path           TEXT,
    docker_context        TEXT,
    is_active             BOOLEAN     DEFAULT TRUE,
    cooldown_ttl_override INTEGER,                     -- (v2) Per-pipeline cooldown TTL override
    created_at            TIMESTAMPTZ DEFAULT NOW(),
    updated_at            TIMESTAMPTZ DEFAULT NOW()
);

-- The dev-local seed row moved to init_dev.sql (Phase 3), mounted only
-- by docker-compose.override.yml. Other stacks register pipelines through
-- POST /api/pipelines.

-- ────────────────────────────────────────────────────────────
-- DATA RETENTION POLICIES
-- Automatically drop chunks older than 30 days.
-- Runs as a background job inside TimescaleDB.
-- NOTE: Compression must be applied BEFORE retention drops chunks.
--       TimescaleDB processes: raw → compressed (1h) → dropped (30d).
-- ────────────────────────────────────────────────────────────
SELECT add_retention_policy('raw_metrics',        INTERVAL '30 days', if_not_exists => TRUE);
SELECT add_retention_policy('processed_features', INTERVAL '30 days', if_not_exists => TRUE);

-- ────────────────────────────────────────────────────────────
-- Phase 2.4 — Continuous Aggregate: metrics_1m
--
-- Pre-computes 1-minute bucket rollups of raw_metrics.
-- Dashboard historical views query this view instead of the
-- full raw_metrics table, reducing data fetched by ~20x.
--
-- Example: 24-hour history for 1 container
--   raw_metrics:  28,800 rows  (1 per 3 seconds × 9,600 samples)
--   metrics_1m:    1,440 rows  (1 per minute × 60 × 24)
--
-- Columns:
--   avg_cpu / max_cpu    — Average and peak CPU % per minute
--   avg_memory / max_mem — Average and peak memory MB per minute
--   sum_net_rx/tx        — Total network bytes per minute
--   sample_count         — How many 3-second samples contributed
--                          (useful to detect data gaps: < 20 = gap)
--
-- Refresh policy: 1-minute lag to allow all inserts to settle.
-- start_offset = 1 hour covers the last hour on each refresh.
-- ────────────────────────────────────────────────────────────
CREATE MATERIALIZED VIEW IF NOT EXISTS metrics_1m
WITH (timescaledb.continuous) AS
SELECT
    time_bucket('1 minute', time)  AS bucket,
    pipeline_id,
    container_id,
    AVG(cpu_usage_pct)             AS avg_cpu,
    MAX(cpu_usage_pct)             AS max_cpu,
    AVG(memory_usage_mb)           AS avg_memory,
    MAX(memory_usage_mb)           AS max_memory,
    SUM(network_rx_bytes)          AS sum_net_rx,
    SUM(network_tx_bytes)          AS sum_net_tx,
    COUNT(*)                       AS sample_count
FROM raw_metrics
GROUP BY bucket, pipeline_id, container_id
WITH NO DATA;

-- Refresh the aggregate every minute, covering the last hour.
-- end_offset = 1 minute ensures we never include partially-complete buckets.
SELECT add_continuous_aggregate_policy(
    'metrics_1m',
    start_offset      => INTERVAL '1 hour',
    end_offset        => INTERVAL '1 minute',
    schedule_interval => INTERVAL '1 minute',
    if_not_exists     => TRUE
);

-- ────────────────────────────────────────────────────────────
-- Phase 2.4 — Continuous Aggregate: metrics_1h
--
-- Hourly rollup for long-range dashboard views (7-day, 30-day).
-- Cascaded from metrics_1m (faster than re-reading raw_metrics).
--
-- Example: 7-day history for 1 container
--   metrics_1m:  10,080 rows  (1 per minute × 60 × 24 × 7)
--   metrics_1h:    168 rows   (1 per hour   × 24 × 7)
-- ────────────────────────────────────────────────────────────
CREATE MATERIALIZED VIEW IF NOT EXISTS metrics_1h
WITH (timescaledb.continuous) AS
SELECT
    time_bucket('1 hour', bucket)  AS bucket,
    pipeline_id,
    container_id,
    AVG(avg_cpu)                   AS avg_cpu,
    MAX(max_cpu)                   AS max_cpu,
    AVG(avg_memory)                AS avg_memory,
    MAX(max_memory)                AS max_memory,
    SUM(sum_net_rx)                AS sum_net_rx,
    SUM(sum_net_tx)                AS sum_net_tx,
    SUM(sample_count)              AS sample_count
FROM metrics_1m
GROUP BY time_bucket('1 hour', bucket), pipeline_id, container_id
WITH NO DATA;

SELECT add_continuous_aggregate_policy(
    'metrics_1h',
    start_offset      => INTERVAL '25 hours',
    end_offset        => INTERVAL '1 hour',
    schedule_interval => INTERVAL '1 hour',
    if_not_exists     => TRUE
);

-- ────────────────────────────────────────────────────────────
-- Phase 3 — Least-privilege application role: pulse_app
--
-- The backend connects as pulse_app instead of the POSTGRES_USER
-- superuser. It can read and append telemetry, append to the audit
-- trail and maintain the pipeline registry — nothing else: no DDL,
-- no DELETE/TRUNCATE, no UPDATE outside pipeline_registry, no
-- retention/compression policy changes.
--
--   raw_metrics, processed_features   SELECT, INSERT   (timescale.py)
--   action_log                        SELECT, INSERT   (audit.py, RETURNING id)
--   pipeline_registry                 SELECT, INSERT, UPDATE
--                                     (registry.py upsert + soft delete)
--   metrics_1m, metrics_1h            SELECT           (dashboard rollups)
--   *_id_seq                          USAGE            (BIGSERIAL nextval)
--
-- TimescaleDB propagates hypertable / continuous-aggregate grants to
-- their chunks and materialisation tables.
--
-- TLS: the plan's `ALTER ROLE pulse_app SET sslmode = 'require'` is
-- not used — sslmode is a libpq client option, not a server setting,
-- and that statement would abort init. Server-side TLS enforcement is
-- a `hostssl` rule in pg_hba.conf, added with Postgres TLS (Phase 6).
-- ────────────────────────────────────────────────────────────
CREATE ROLE pulse_app LOGIN PASSWORD :'app_password'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
\unset app_password

-- Only pulse_app (and superusers) may connect; no TEMP tables for PUBLIC.
REVOKE ALL ON DATABASE :"DBNAME" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"DBNAME" TO pulse_app;

-- PG15+ already withholds CREATE on public; stated explicitly anyway.
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO pulse_app;

GRANT SELECT, INSERT         ON raw_metrics, processed_features, action_log TO pulse_app;
GRANT SELECT, INSERT, UPDATE ON pipeline_registry                         TO pulse_app;
GRANT SELECT                 ON metrics_1m, metrics_1h                     TO pulse_app;
GRANT USAGE ON SEQUENCE raw_metrics_id_seq, processed_features_id_seq, action_log_id_seq
    TO pulse_app;
