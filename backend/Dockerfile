# ══════════════════════════════════════════════════════════════════
# Pulse Control Engine — Production Docker Image
# ══════════════════════════════════════════════════════════════════

FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

ARG TARGETARCH
ARG DOCKER_CLI_VERSION=29.10.2
ARG DOCKER_CLI_SHA256_AMD64=6813af07af22b513006ef8c5a06ce9de8e19342274fdd300999ebd11ef5501d9
ARG DOCKER_CLI_SHA256_ARM64=99b00c61e432feedd1c723fb95c9d8b639e7d46948d527346764f467611d205f

# Install curl (healthcheck) and static Docker CLI binary (no containerd/runc)
RUN set -eux; \
    apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*; \
    arch="${TARGETARCH:-$(dpkg --print-architecture)}"; \
    case "${arch}" in \
        amd64) docker_arch="x86_64"; docker_sha256="${DOCKER_CLI_SHA256_AMD64}" ;; \
        arm64) docker_arch="aarch64"; docker_sha256="${DOCKER_CLI_SHA256_ARM64}" ;; \
        *) echo "Unsupported architecture: ${arch}" >&2; exit 1 ;; \
    esac; \
    curl -fsSL "https://download.docker.com/linux/static/stable/${docker_arch}/docker-${DOCKER_CLI_VERSION}.tgz" -o /tmp/docker.tgz; \
    echo "${docker_sha256}  /tmp/docker.tgz" | sha256sum -c -; \
    tar -xzf /tmp/docker.tgz --strip-components=1 -C /usr/local/bin docker/docker; \
    chmod 0755 /usr/local/bin/docker; \
    rm -f /tmp/docker.tgz; \
    docker --version

WORKDIR /app

# Install Python dependencies first (layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ app/
COPY scripts/ scripts/

# Generate model if not present so inference engine works out of the box
RUN python -c "from pathlib import Path; p = Path('app/ml/models/devops_rf_model.pkl'); import runpy; runpy.run_module('scripts.create_dummy_model', run_name='__main__') if not p.exists() else None"

# Expose API port
EXPOSE 8000

# Health check
HEALTHCHECK --interval=10s --timeout=5s --retries=5 --start-period=20s \
    CMD curl -f http://localhost:8000/api/health || exit 1

# Run with Uvicorn (single worker — feature engine uses in-memory state)
CMD ["uvicorn", "app.main:app", \
     "--host", "0.0.0.0", \
     "--port", "8000", \
     "--log-level", "info", \
     "--access-log"]
