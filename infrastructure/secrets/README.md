# Pulse — Docker Secret Payloads

This directory holds **local-only** secret material consumed by
[`infrastructure/docker-compose.yml`](../docker-compose.yml) through Docker's
`secrets:` mechanism.

## Files you must create locally

| File                     | Phase | Consumed by                                                        |
| ------------------------ | ----- | ------------------------------------------------------------------ |
| `postgres_password.txt`  | 1     | `timescaledb` (`POSTGRES_PASSWORD_FILE`)                           |
| `redis_password.txt`     | 2     | `redis` (`--requirepass`), `pulse-agent` / `pulse-backend` (`REDIS_PASSWORD_FILE`), `redis-commander` (dev) |

Create them next to this README, for example:

```bash
# Single line, NO trailing newline
printf '%s' 'your-strong-postgres-password' > infrastructure/secrets/postgres_password.txt
printf '%s' "$(openssl rand -hex 32)"        > infrastructure/secrets/redis_password.txt
```

Both files are **required** — `docker compose` aborts if either is missing, and
the Redis container refuses to start if `redis_password.txt` is empty or still
contains `__SET_ME__`.

## Rules

- **Single line, no trailing newline.** Docker mounts the file verbatim at
  `/run/secrets/<name>`; a stray `\n` becomes part of the password and breaks
  authentication. Use `printf '%s'`, never `echo`.
- The value in `postgres_password.txt` **must match** `POSTGRES_PASSWORD` in
  [`infrastructure/.env`](../.env.example) — the backend builds its
  `DATABASE_URL` from that variable, so the two must agree.
- These `*.txt` files are **gitignored** (see the root `.gitignore` entry
  `infrastructure/secrets/*.txt`). Only `.gitkeep` and this `README.md` are
  tracked. Committing a real password file is a secret leak.
- Permissions: compose file-based secrets are plain bind mounts, so the file's
  host permissions apply inside the container. `pulse-agent` and
  `redis-commander` run as **non-root** users, so `redis_password.txt` must be
  readable by them — `chmod 644` on a single-user dev box, or `chown` it to the
  container UID. `chmod 600` is fine for `postgres_password.txt` (read by the
  root-run TimescaleDB entrypoint).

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
