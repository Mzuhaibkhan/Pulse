# Pulse — Infrastructure

Docker Compose orchestration for the full Pulse stack. Two compose files live
here, and **which one(s) Compose loads decides whether you are running dev or
prod**:

| File                          | Role                                                                 |
| ----------------------------- | -------------------------------------------------------------------- |
| `docker-compose.yml`          | **Base stack** — the hardened configuration production runs as-is.   |
| `docker-compose.override.yml` | **Dev override** — loopback debug ports, verbose logs, Redis Commander, seed data. |

## Dev vs prod

Compose automatically merges `docker-compose.override.yml` on top of
`docker-compose.yml` whenever you run it from this directory **without** `-f`
(and without `COMPOSE_FILE` set). Naming a file explicitly turns that
auto-load off.

```bash
cd infrastructure

# Development — base + dev override (auto-loaded)
docker compose up -d

# Production — base file only, the dev override is NOT applied
docker compose -f docker-compose.yml up -d
```

> **Always pass `-f docker-compose.yml` outside a developer machine.** A bare
> `docker compose up` on a server silently picks up the dev override and
> publishes Redis, TimescaleDB, the backend and test-api on the host's
> loopback, starts Redis Commander and seeds the `dev-local` pipeline.

To check what a command will actually run, render the merged config:

```bash
docker compose config                         # dev (base + override)
docker compose -f docker-compose.yml config   # prod (base only)
```

### What the dev override changes

| Service           | Dev-only change                                                         |
| ----------------- | ----------------------------------------------------------------------- |
| `redis`           | Published on `127.0.0.1:6379` (AUTH still required)                     |
| `timescaledb`     | Published on `127.0.0.1:5432`; mounts `config/init_dev.sql` (seeds the `dev-local` pipeline) |
| `pulse-backend`   | Published on `127.0.0.1:8000` (for `npm run dev` and the E2E test defaults) |
| `test-api`        | Published on `127.0.0.1:5000` (for `scripts/stress_demo.py`)            |
| `pulse-agent`     | `LOG_LEVEL=debug`, `LOG_FORMAT=text`, relaxed memory/CPU limits         |
| `redis-commander` | **Added** — Redis debug UI on `127.0.0.1:8081`, HTTP basic auth          |

Everything else — caps, read-only rootfs, socket proxies, network tiers — is
inherited unchanged from the base file. In both modes Caddy's `:80` is the
entrypoint: the dashboard is `http://localhost/` and the API is
`http://localhost/api`.

### Why the dev override adds "devhost" networks

Redis, TimescaleDB, test-api and Redis Commander sit only on `internal: true`
networks (`pulse-data`, `pulse-workload`). Docker **does not publish ports**
for a container attached only to internal networks — the mapping is dropped
silently ([moby/moby#36174](https://github.com/moby/moby/issues/36174)). The
override therefore attaches those services to a dev-only, non-internal network
that exists purely to carry the loopback mapping:

- `pulse-devhost-data` — redis, timescaledb, redis-commander (which already
  share `pulse-data`)
- `pulse-devhost-workload` — test-api alone

Keeping one per tier means the override does not let the workload tier reach
the data tier. The trade-off, in dev only, is that those services gain
outbound network access. The backend is already on the non-internal
`pulse-edge` tier, so it needs no extra network.

### CI

CI never uses the dev override. The `integration` job sets
`COMPOSE_FILE=docker-compose.yml:docker-compose.ci.yml`, which disables the
auto-load; the generated `docker-compose.ci.yml` publishes only Redis and the
backend on loopback for the E2E tests.

The **Compose Security Lint** job (`.github/workflows/ci.yml`) runs before
it and fails the build if:

- `docker-compose.yml` contains a dev-only setting — `FLASK_ENV=development`,
  `FLASK_DEBUG`, `LOG_LEVEL=debug`, an image tagged `:latest` or not tagged at
  all, `privileged: true` or `network_mode: host`;
- `docker-compose.yml` publishes any port other than Caddy's `"80:80"`;
- `docker-compose.override.yml` has a `version:` key, publishes a port that is
  not bound to `127.0.0.1`, or uses the long `published:` / `host_ip:` syntax
  (which the lint cannot verify);
- the retired `docker-compose.dev.yml` reappears.

Comments are stripped before matching, so a note such as `# was :latest-pg16`
does not trip it. Keep dev-only settings in the override, never in the base
file.

## Secrets setup

Nothing secret is committed. Every value comes from two gitignored sources in
this directory, and the stack refuses to start until both are in place.

### 1. `infrastructure/.env`

Compose auto-loads `.env` from this directory for `${VAR}` interpolation.

```bash
cp .env.example .env
```

Replace every `__SET_ME__`:

| Variable                   | Used by                                   | Notes                                    |
| -------------------------- | ----------------------------------------- | ---------------------------------------- |
| `POSTGRES_PASSWORD`        | host-side tooling                         | Must match `secrets/postgres_password.txt` |
| `POSTGRES_APP_PASSWORD`    | `pulse-backend` `DATABASE_URL`            | Must match `secrets/postgres_app_password.txt` |
| `TEST_API_TOKEN`           | `test-api`, `scripts/stress_demo.py`      | Required — compose aborts without it     |
| `FLASK_SECRET_KEY`         | `test-api`                                | Optional                                 |
| `REDIS_COMMANDER_USER`     | `redis-commander` (dev override)          | Required for a plain `docker compose up` |
| `REDIS_COMMANDER_PASSWORD` | `redis-commander` (dev override)          | Required for a plain `docker compose up` |

`POSTGRES_USER` / `POSTGRES_DB` default to `pulse` / `pulse_db`. The Redis
password is deliberately **not** in `.env` — see below.

### 2. `infrastructure/secrets/*.txt`

File-based Docker secrets, mounted at `/run/secrets/<name>`. Each file is a
**single line with no trailing newline**, so write them with `printf '%s'`,
never `echo`:

```bash
# From the repository root
printf '%s' 'your-strong-postgres-password' > infrastructure/secrets/postgres_password.txt
printf '%s' "$(openssl rand -hex 32)"        > infrastructure/secrets/redis_password.txt
printf '%s' "$(openssl rand -hex 32)"        > infrastructure/secrets/postgres_app_password.txt

# redis_password / postgres_app_password are read by non-root processes
chmod 644 infrastructure/secrets/redis_password.txt infrastructure/secrets/postgres_app_password.txt
chmod 600 infrastructure/secrets/postgres_password.txt
```

Then copy the two Postgres values into `.env` (`POSTGRES_PASSWORD`,
`POSTGRES_APP_PASSWORD`) so they match. Generate a token for test-api the same
way:

```bash
echo "TEST_API_TOKEN=$(openssl rand -hex 32)"   # paste into .env
```

[`secrets/README.md`](secrets/README.md) has the per-file details: which
service reads each secret, the permission rules, and how to rotate the
`pulse_app` password after the volume is initialised.

### Host-side tools

Redis, the agent and the backend read the Redis password only from the secret
file. Tools on the host that talk to the dev-published Redis need it exported:

```bash
export PULSE_REDIS_PASSWORD="$(cat infrastructure/secrets/redis_password.txt)"  # integration tests
export REDISCLI_AUTH="$PULSE_REDIS_PASSWORD"                                  # redis-cli
```

## Init scripts and seed data

TimescaleDB runs `/docker-entrypoint-initdb.d/*` **once**, on an empty data
volume, in lexical order:

1. `01-init.sql` (`config/init.sql`, base) — schema, hypertables and the
   least-privilege `pulse_app` role.
2. `02-init_dev.sql` (`config/init_dev.sql`, dev override only) — seeds the
   `dev-local` pipeline.

A volume first created with `-f docker-compose.yml` therefore has no
`dev-local` row. Register pipelines through `POST /api/pipelines`, or recreate
the volume with `docker compose down -v` (destroys all data).
