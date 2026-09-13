#!/bin/bash
# ============================================================
# Pulse Crash Simulation Script
# Runs controlled crash sequences and records timestamps.
# These timestamps are the GROUND TRUTH for predictive labeling.
#
# Usage: ./simulate_crash.sh [num_crashes] [output_file]
#
# The crash timestamp file format is one ISO-8601 UTC timestamp
# per line, e.g.:
#   2026-08-15T01:15:03Z
#   2026-08-15T02:48:11Z
#
# The label_data.py script reads this file and marks all samples
# within the PREDICTION_WINDOW (3 min) before each crash as
# IMPENDING_CRASH (class 2).
# ============================================================

set -euo pipefail

NUM_CRASHES="${1:-3}"
OUTPUT_FILE="${2:-../ml/data/raw/crash_timestamps.txt}"

echo "╔══════════════════════════════════════════════════╗"
echo "║  Pulse Crash Simulation"
echo "║  Planned crashes: $NUM_CRASHES"
echo "║  Timestamp log: $OUTPUT_FILE"
echo "╚══════════════════════════════════════════════════╝"

# Clear (or create) the output file
> "$OUTPUT_FILE"

for i in $(seq 1 "$NUM_CRASHES"); do
    echo ""
    echo "══════════════════════════════════════════════"
    echo "  CRASH SEQUENCE $i / $NUM_CRASHES"
    echo "══════════════════════════════════════════════"

    # ── Phase 1: Normal operation (5 minutes) ──────────────
    # Produces HEALTHY data before the danger zone
    NORMAL_DURATION=300
    echo "[PHASE 1] Normal operation for ${NORMAL_DURATION}s..."
    docker run --rm --name "crash-sim-normal-$i" \
        --network pulse-net \
        progrium/stress \
        --cpu 1 --vm 1 --vm-bytes 32M \
        --timeout "${NORMAL_DURATION}s" 2>/dev/null || true

    # ── Phase 2: Gradual escalation (3 minutes) ────────────
    # This is the DANGER ZONE — the model learns to detect this
    # pattern as IMPENDING_CRASH (class 2)
    ESCALATE_DURATION=180
    echo "[PHASE 2] Escalating load for ${ESCALATE_DURATION}s (DANGER ZONE)..."
    ESCALATE_START=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    docker run --rm --name "crash-sim-escalate-$i" \
        --network pulse-net \
        --memory 256m \
        progrium/stress \
        --cpu 4 --vm 2 --vm-bytes 200M \
        --timeout "${ESCALATE_DURATION}s" 2>/dev/null || true

    # ── Phase 3: OOM crash ─────────────────────────────────
    # Allocate 128MB in a 64MB container → guaranteed OOM kill
    echo "[PHASE 3] Triggering OOM crash..."
    CRASH_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    docker run --rm --name "crash-sim-oom-$i" \
        --network pulse-net \
        --memory 64m \
        progrium/stress \
        --vm 1 --vm-bytes 128M \
        --timeout 30s 2>/dev/null || true

    # Record the crash timestamp — ground truth for labeling
    echo "$CRASH_TIME" >> "$OUTPUT_FILE"
    echo "[CRASH $i] Recorded at: $CRASH_TIME"

    # ── Recovery period (2 minutes) ────────────────────────
    # Let the system stabilize before the next crash sequence
    if [ "$i" -lt "$NUM_CRASHES" ]; then
        echo "[RECOVERY] Cooling down for 120s..."
        sleep 120
    fi
done

echo ""
echo "╔══════════════════════════════════════════════════╗"
echo "║  All $NUM_CRASHES crash sequences completed"
echo "║  Crash timestamps saved to: $OUTPUT_FILE"
echo "╚══════════════════════════════════════════════════╝"
echo ""
echo "Recorded crash timestamps:"
cat "$OUTPUT_FILE"
