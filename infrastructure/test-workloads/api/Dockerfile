# ═══════════════════════════════════════════════════════════════════════
# Pulse test-api — stress-testable Flask workload (Phase 5 hardening)
#
# Multi-stage so the runtime image carries only the installed packages, not
# the pip/build toolchain. Runs as an unprivileged uid 10001 with a health
# probe, matching the cap_drop/read_only/tmpfs controls in docker-compose.yml.
#
# Phase 7: requirements.txt is a hash-locked file generated from
# requirements.in; --require-hashes makes pip reject any package (including
# transitive ones) whose artifact hash is not in the lock.
# ═══════════════════════════════════════════════════════════════════════

FROM python:3.11.10-slim-bookworm AS builder
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir --require-hashes --prefix=/install -r requirements.txt

FROM python:3.11.10-slim-bookworm
# Unprivileged, shell-less runtime user (matches compose cap_drop/read_only).
RUN groupadd -r app && useradd -r -g app -u 10001 app
WORKDIR /app
COPY --from=builder /install /usr/local
COPY app.py .
USER app
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/health', timeout=2)"
# Gunicorn (not the Flask dev server) for production-like, predictable resource
# usage: one worker keeps the memory-leak simulation deterministic.
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--threads", "2", "app:app"]
