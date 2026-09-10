# ══════════════════════════════════════════════════════════════════
# Pulse Control Engine — Production Docker Image
# ══════════════════════════════════════════════════════════════════

FROM python:3.11-slim

# Install Docker CLI (needed for remediation commands)
RUN apt-get update && apt-get install -y --no-install-recommends \
    docker.io curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python dependencies first (layer caching)
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ app/
COPY scripts/ scripts/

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
