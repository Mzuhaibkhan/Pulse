# Pulse — Docker Secret Payloads

This directory holds **local-only** secret material consumed by
[`infrastructure/docker-compose.yml`](../docker-compose.yml) through Docker's
`secrets:` mechanism.

For the end-to-end setup (`.env` plus these files, and dev vs prod compose
usage) start with [`infrastructure/README.md`](../README.md#secrets-setup).

## Files you must create locally

| File                        | Phase | Consumed by                                                        |
| --------------------------- | ----- | ------------------------------------------------------------------ |
| `postgres_password.txt`     | 1     | `timescaledb` (`POSTGRES_PASSWORD_FILE`)                           |
| `redis_password.txt`        | 2     | `redis` (`--requirepass`), `pulse-agent` / `pulse-backend` (`REDIS_PASSWORD_FILE`), `redis-commander` (dev override) |
| `postgres_app_password.txt` | 3     | `timescaledb` (`config/init.sql` creates the `pulse_app` role with it) |

Create them next to this README, for example:

```bash
# Single line, NO trailing newline
printf '%s' 'your-strong-postgres-password' > infrastructure/secrets/postgres_password.txt
printf '%s' "$(openssl rand -hex 32)"        > infrastructure/secrets/redis_password.txt
printf '%s' "$(openssl rand -hex 32)"        > infrastructure/secrets/postgres_app_password.txt
```

All three files are **required** — `docker compose` aborts if any is missing,
the Redis container refuses to start if `redis_password.txt` is empty or still
contains `__SET_ME__`, and TimescaleDB initialisation aborts under the same
conditions for `postgres_app_password.txt`.

## Rules

- **Single line, no trailing newline.** Docker mounts the file verbatim at
  `/run/secrets/<name>`; a stray `\n` becomes part of the password and breaks
  authentication. Use `printf '%s'`, never `echo`.
- The value in `postgres_password.txt` **must match** `POSTGRES_PASSWORD` in
  [`infrastructure/.env`](../.env.example), and `postgres_app_password.txt`
  **must match** `POSTGRES_APP_PASSWORD` — the backend builds its
  `DATABASE_URL` (as the `pulse_app` role) from the latter, so the two must
  agree.
- `postgres_app_password.txt` is consumed **once**, when the TimescaleDB data
  volume is first initialised. Rotating it afterwards means either
  `ALTER ROLE pulse_app PASSWORD '...'` as the superuser or re-initialising
  the volume with `docker compose down -v` (destroys all data).
- These `*.txt` files are **gitignored** (see the root `.gitignore` entry
  `infrastructure/secrets/*.txt`). Only `.gitkeep` and this `README.md` are
  tracked. Committing a real password file is a secret leak.
- Permissions: compose file-based secrets are plain bind mounts, so the file's
  host permissions apply inside the container. `pulse-agent` and
  `redis-commander` run as **non-root** users, so `redis_password.txt` must be
  readable by them — `chmod 644` on a single-user dev box, or `chown` it to the
  container UID. `chmod 600` is fine for `postgres_password.txt` (read by the
  root-run TimescaleDB entrypoint). `postgres_app_password.txt` is read by
  `psql` running as the `postgres` user during init, so it also needs
  `chmod 644` (or `chown` to the image's postgres UID).

## Redis password: single source of truth

Unlike Postgres, the Redis password is **not** duplicated in
`infrastructure/.env`. Redis, the agent and the backend all read
`/run/secrets/redis_password`, so there is nothing to keep in sync. Host-side
tools that talk to Redis directly need it exported:

```bash
export PULSE_REDIS_PASSWORD="$(cat infrastructure/secrets/redis_password.txt)"  # integration tests
export REDISCLI_AUTH="$PULSE_REDIS_PASSWORD"                                  # redis-cli
```

The integration tests fall back to reading this file automatically.
