# Pulse — Docker Secret Payloads

This directory holds **local-only** secret material consumed by
[`infrastructure/docker-compose.yml`](../docker-compose.yml) through Docker's
`secrets:` mechanism.

## Files you must create locally

| File                     | Phase | Consumed by                              |
| ------------------------ | ----- | ---------------------------------------- |
| `postgres_password.txt`  | 1     | `timescaledb` (`POSTGRES_PASSWORD_FILE`) |
| `redis_password.txt`     | 2     | `redis` (auth wiring — not yet attached) |

Create them next to this README, for example:

```bash
# Single line, NO trailing newline
printf '%s' 'your-strong-postgres-password' > infrastructure/secrets/postgres_password.txt
printf '%s' 'your-strong-redis-password'    > infrastructure/secrets/redis_password.txt
```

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
- Permissions: on Linux/macOS consider `chmod 600` on the payload files.

## Phase 1 scope

Only `postgres_password` is declared in the compose `secrets:` block and
attached to the `timescaledb` service. `redis_password.txt` is documented here
so it can be created ahead of time, but it is intentionally **not** referenced
by `docker-compose.yml` yet — declaring an unused file-based secret whose path
may not exist would make `docker compose` fail. Redis secret wiring lands in
Phase 2.
