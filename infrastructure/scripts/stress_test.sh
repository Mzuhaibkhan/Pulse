#!/bin/bash
# ============================================================
# Pulse Stress Test Script
# Generates realistic load patterns against Docker containers
# for ML training data collection.
#
# Usage: ./stress_test.sh [scenario] [duration_minutes] [target_container]
# Scenarios: normal, ramp, spike, memory_leak, crash
#
# Prerequisites:
#   - Docker installed and running
#   - pulse-net Docker network exists (from docker-compose)
# ============================================================

set -euo pipefail

SCENARIO="${1:-normal}"
DURATION_MIN="${2:-30}"
DURATION_SEC=$((DURATION_MIN * 60))
TARGET_CONTAINER="${3:-test-web}"

echo "╔══════════════════════════════════════════════════╗"
echo "║  Pulse Stress Test — Scenario: $SCENARIO"
echo "║  Duration: ${DURATION_MIN} minutes"
echo "║  Target: $TARGET_CONTAINER"
echo "╚══════════════════════════════════════════════════╝"

case "$SCENARIO" in
    normal)
        echo "[INFO] Running normal baseline load..."
        docker run --rm --name stress-normal \
            --network pulse-net \
            progrium/stress \
            --cpu 1 --vm 1 --vm-bytes 64M \
            --timeout "${DURATION_SEC}s"
        ;;

    ramp)
        echo "[INFO] Running gradual ramp-up scenario..."
        # 6 steps of increasing then decreasing CPU workers
        # Simulates the pattern the model must learn as TRANSIENT_SPIKE
        STEP_DURATION=$((DURATION_SEC / 6))
        for WORKERS in 1 2 4 8 4 2; do
            echo "[INFO] Ramp step: $WORKERS CPU workers for ${STEP_DURATION}s"
            docker run --rm --name "stress-ramp-${WORKERS}" \
                --network pulse-net \
                progrium/stress \
                --cpu "$WORKERS" --vm 1 --vm-bytes 128M \
                --timeout "${STEP_DURATION}s" || true
        done
        ;;

    spike)
        echo "[INFO] Running traffic spike scenario..."
        # Alternates between 60s idle and 30s heavy burst
        END_TIME=$(($(date +%s) + DURATION_SEC))
        while [ "$(date +%s)" -lt "$END_TIME" ]; do
            echo "[INFO] Idle period (60s)..."
            sleep 60
            echo "[INFO] SPIKE! Heavy burst (30s)..."
            docker run --rm --name stress-spike \
                --network pulse-net \
                progrium/stress \
                --cpu 4 --vm 2 --vm-bytes 256M \
                --timeout 30s || true
        done
        ;;

    memory_leak)
        echo "[INFO] Running memory leak scenario..."
        # --vm-keep: allocate memory and keep it (never free it)
        # This simulates a classic memory leak that leads to OOM
        docker run --rm --name stress-memleak \
            --network pulse-net \
            --memory 512m \
            progrium/stress \
            --vm 1 --vm-bytes 64M --vm-keep \
            --timeout "${DURATION_SEC}s" || true
        ;;

    crash)
        echo "[INFO] Running crash injection..."
        echo "[INFO] Phase 1: Normal load (5 minutes)..."
        docker run --rm --name stress-pre-crash \
            --network pulse-net \
            progrium/stress \
            --cpu 1 --vm 1 --vm-bytes 64M \
            --timeout 300s || true

        echo "[INFO] Phase 2: Escalating load (3 minutes — DANGER ZONE)..."
        docker run --rm --name stress-escalate \
            --network pulse-net \
            --memory 256m \
            progrium/stress \
            --cpu 8 --vm 4 --vm-bytes 200M \
            --timeout 180s || true

        echo "[INFO] Phase 3: Triggering OOM crash..."
        # Allocate 256MB in a 128MB container → guaranteed OOM
        docker run --rm --name stress-crash \
            --network pulse-net \
            --memory 128m \
            progrium/stress \
            --vm 1 --vm-bytes 256M \
            --timeout 60s || true

        echo "[CRASH] Container killed by OOM at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
        ;;

    *)
        echo "Unknown scenario: $SCENARIO"
        echo "Usage: $0 [normal|ramp|spike|memory_leak|crash] [duration_minutes]"
        exit 1
        ;;
esac

echo "[DONE] Stress test scenario '$SCENARIO' completed."
