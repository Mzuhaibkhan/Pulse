#!/bin/bash
# ============================================================
# Pulse Stress Test Script
# Generates realistic load patterns against Docker containers
# for ML training data collection.
#
# Usage: ./stress_test.sh [scenario] [duration_minutes]
# Scenarios: normal, ramp, spike, memory_leak, crash
#
# Prerequisites:
#   - Docker installed and running
#   - The Pulse stack is up (docker compose), so the pulse-workload network
#     exists. Stress containers join that internal tier only (see
#     stress_lib.sh); set PULSE_NETWORK if your compose project name is not
#     "infrastructure".
# ============================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=stress_lib.sh
source "$SCRIPT_DIR/stress_lib.sh"

usage() {
    echo "Usage: $0 [normal|ramp|spike|memory_leak|crash] [duration_minutes (1-1440)]" >&2
}

# Phase 8: the old third argument (TARGET_CONTAINER) was only ever echoed —
# stress-ng loads its own container, never a target — so it has been removed.
if [ "$#" -gt 2 ]; then
    usage
    exit 1
fi

SCENARIO="${1:-normal}"
DURATION_MIN="${2:-30}"
if [[ ! "$DURATION_MIN" =~ ^[1-9][0-9]{0,3}$ ]] || [ "$DURATION_MIN" -gt 1440 ]; then
    echo "[ERROR] duration_minutes must be an integer from 1 to 1440 (got: $DURATION_MIN)" >&2
    usage
    exit 1
fi
DURATION_SEC=$((DURATION_MIN * 60))

echo "╔══════════════════════════════════════════════════╗"
echo "║  Pulse Stress Test — Scenario: $SCENARIO"
echo "║  Duration: ${DURATION_MIN} minutes"
echo "║  Network:  $PULSE_NETWORK"
echo "╚══════════════════════════════════════════════════╝"

case "$SCENARIO" in
    normal)
        echo "[INFO] Running normal baseline load..."
        run_stress ok stress-normal - \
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
            run_stress ok "stress-ramp-${WORKERS}" - \
                --cpu "$WORKERS" --vm 1 --vm-bytes 128M \
                --timeout "${STEP_DURATION}s"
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
            run_stress ok stress-spike - \
                --cpu 4 --vm 2 --vm-bytes 256M \
                --timeout 30s
        done
        ;;

    memory_leak)
        echo "[INFO] Running memory leak scenario..."
        # --vm-keep: allocate memory and keep it (never free it)
        # This simulates a classic memory leak that leads to OOM
        run_stress any stress-memleak 512m \
            --vm 1 --vm-bytes 64M --vm-keep \
            --timeout "${DURATION_SEC}s"
        ;;

    crash)
        echo "[INFO] Running crash injection..."
        echo "[INFO] Phase 1: Normal load (5 minutes)..."
        run_stress ok stress-pre-crash - \
            --cpu 1 --vm 1 --vm-bytes 64M \
            --timeout 300s

        echo "[INFO] Phase 2: Escalating load (3 minutes — DANGER ZONE)..."
        # 4 × 200M in a 256m container may or may not tip into OOM
        run_stress any stress-escalate 256m \
            --cpu 8 --vm 4 --vm-bytes 200M \
            --timeout 180s

        echo "[INFO] Phase 3: Triggering OOM crash..."
        # Allocate 256MB in a 128MB container → guaranteed OOM
        run_stress oom stress-crash 128m \
            --vm 1 --vm-bytes 256M \
            --timeout 60s

        echo "[CRASH] Container killed by OOM at $(date -u +%Y-%m-%dT%H:%M:%SZ)"
        ;;

    *)
        echo "Unknown scenario: $SCENARIO" >&2
        usage
        exit 1
        ;;
esac

echo "[DONE] Stress test scenario '$SCENARIO' completed."
