# ═══════════════════════════════════════════════════════════════════
# Pulse Telemetry Agent — Multi-Stage Docker Build
# ═══════════════════════════════════════════════════════════════════
#
# Stage 1: deps     — Install build tools and cache them
# Stage 2: builder  — Compile the agent binary
# Stage 3: runtime  — Minimal Debian image with only the binary
#
# Build:  docker build -t pulse-agent .
# Run:    docker run --rm \
#           -e PIPELINE_ID=dev-local \
#           -e DOCKER_HOST=tcp://docker-socket-proxy-agent:2375 \
#           pulse-agent
#         (The compose stack routes the agent through a read-only
#          docker-socket-proxy; a plain `-v /var/run/docker.sock:...:ro`
#          mount with DOCKER_SOCKET still works for ad-hoc local runs.)
#
# Final image size: ~50 MB  (vs ~800 MB for the full gcc image)
# ═══════════════════════════════════════════════════════════════════

# ── Stage 1: Dependency Cache ──
# This layer only rebuilds when CMakeLists.txt changes (dependency list).
# Source changes don't bust this cache layer — keeps rebuilds fast.
FROM gcc:13-bookworm AS deps

RUN apt-get update && apt-get install -y --no-install-recommends \
    cmake \
    pkg-config \
    libcurl4-openssl-dev \
    libhiredis-dev \
    git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
COPY CMakeLists.txt .

# Pre-fetch nlohmann/json to populate the FetchContent cache.
# cmake configure will fail (no source files) — that is expected and intentional.
RUN cmake -B build -DCMAKE_BUILD_TYPE=Release 2>/dev/null || true

# ── Stage 2: Build ──
FROM deps AS builder

COPY include/ include/
COPY src/ src/

RUN cmake -B build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build --parallel "$(nproc)"

# Verify binary was produced
RUN test -f build/pulse-agent \
    && echo "Build successful: $(./build/pulse-agent --version)" \
    || (echo "Build FAILED" && exit 1)

# ── Stage 3: Runtime ──
# Minimal Debian image — only runtime shared libraries copied in.
FROM debian:bookworm-slim AS runtime

RUN apt-get update && apt-get install -y --no-install-recommends \
    libcurl4 \
    libhiredis0.14 \
    && rm -rf /var/lib/apt/lists/*

# Copy compiled binary from builder
COPY --from=builder /build/build/pulse-agent /usr/local/bin/pulse-agent

# Smoke test in runtime image to verify all shared library symbols resolve
RUN pulse-agent --version

# Health file lives in /tmp (already exists in Debian)
# Non-root user for security — runs without shell or home directory
RUN useradd -r -s /bin/false pulse
USER pulse

ENTRYPOINT ["pulse-agent"]
CMD []

# ── Labels (used by the agent's self-exclusion filter) ──
LABEL maintainer="Pulse Team"
LABEL description="Ultra-lightweight C++ telemetry agent for container monitoring"
LABEL com.pulse.role="infrastructure"
LABEL com.pulse.component="telemetry-agent"
