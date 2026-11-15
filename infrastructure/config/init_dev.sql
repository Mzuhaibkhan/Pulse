-- ============================================================
-- Pulse — Development-only seed data
-- Mounted ONLY by docker-compose.override.yml (the dev override) as
-- /docker-entrypoint-initdb.d/02-init_dev.sql, so it runs after
-- 01-init.sql (schema + pulse_app role) on a fresh data volume.
--
-- Phase 3 (Postgres hardening): moved out of init.sql so that
-- non-dev stacks do not ship a pre-registered pipeline pointing at
-- the local Docker daemon. Elsewhere, register pipelines through
-- POST /api/pipelines.
--
-- Like init.sql, this runs once per volume: if the volume was first
-- created without the dev override (e.g. with `-f docker-compose.yml`),
-- run `docker compose down -v` (or POST the pipeline) to get the
-- dev-local row.
-- ============================================================

-- Local development pipeline. socket_path is explicit because the
-- column no longer has a default. Inside the Docker stack the backend
-- reaches this daemon through the docker-socket-proxy (DOCKER_HOST),
-- not the socket path (Phase 4).
INSERT INTO pipeline_registry
    (pipeline_id, display_name, environment, host, port, socket_path)
VALUES
    ('dev-local', 'Local Development', 'development', 'localhost', 2376, '/var/run/docker.sock')
ON CONFLICT (pipeline_id) DO NOTHING;
