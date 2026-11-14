#!/bin/bash
# ============================================================
# Pulse Crash Simulation Script
# Runs controlled crash sequences and records timestamps.
# These timestamps are the GROUND TRUTH for predictive labeling.
#
# Usage: ./simulate_crash.sh [num_crashes] [output_file]
#   num_crashes  integer 1-99 (default 3)
#   output_file  a *.txt file directly inside ml/data/raw/
#                (default ml/data/raw/crash_timestamps.txt)
#
# The crash timestamp file format is one ISO-8601 UTC timestamp
# per line, e.g.:
#   2026-08-15T01:15:03Z
#   2026-08-15T02:48:11Z
#
# The label_data.py script reads this file and marks all samples
# within the PREDICTION_WINDOW (3 min) before each crash as
# IMPENDING_CRASH (class 2).
#
# Stress containers join only the internal pulse-workload network
# (see stress_lib.sh); set PULSE_NETWORK if your compose project
# name is not "infrastructure".
# ============================================================

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
# shellcheck source=stress_lib.sh
source "$SCRIPT_DIR/stress_lib.sh"

# ── Input validation (Phase 8) ─────────────────────────────
NUM_CRASHES="${1:-3}"
if [[ ! "$NUM_CRASHES" =~ ^[1-9][0-9]?$ ]]; then
    echo "[ERROR] num_crashes must be an integer from 1 to 99 (got: $NUM_CRASHES)" >&2
    exit 1
fi

# The output file is truncated below, so it is confined to ml/data/raw/.
# realpath -m resolves `..` and symlinks first, so neither can escape it.
ALLOWED_DIR="$(realpath -m -- "$REPO_ROOT/ml/data/raw")"
OUTPUT_FILE="$(realpath -m -- "${2:-$ALLOWED_DIR/crash_timestamps.txt}")"
if [ "$(dirname -- "$OUTPUT_FILE")" != "$ALLOWED_DIR" ] \
    || [[ ! "$(basename -- "$OUTPUT_FILE")" =~ ^[A-Za-z0-9._-]+\.txt$ ]]; then
    echo "[ERROR] output_file must be a *.txt file directly inside $ALLOWED_DIR (got: $OUTPUT_FILE)" >&2
    exit 1
fi
mkdir -p -- "$ALLOWED_DIR"

echo "╔══════════════════════════════════════════════════╗"
echo "║  Pulse Crash Simulation"
echo "║  Planned crashes: $NUM_CRASHES"
echo "║  Timestamp log: $OUTPUT_FILE"
echo "║  Network: $PULSE_NETWORK"
echo "╚══════════════════════════════════════════════════╝"

# Clear (or create) the output file
: > "$OUTPUT_FILE"

for i in $(seq 1 "$NUM_CRASHES"); do
    echo ""
    echo "══════════════════════════════════════════════"
    echo "  CRASH SEQUENCE $i / $NUM_CRASHES"
    echo "══════════════════════════════════════════════"

    # ── Phase 1: Normal operation (5 minutes) ──────────────
    # Produces HEALTHY data before the danger zone
    NORMAL_DURATION=300
    echo "[PHASE 1] Normal operation for ${NORMAL_DURATION}s..."
    run_stress ok "crash-sim-normal-$i" - \
        --cpu 1 --vm 1 --vm-bytes 32M \
        --timeout "${NORMAL_DURATION}s"

    # ── Phase 2: Gradual escalation (3 minutes) ────────────
    # This is the DANGER ZONE — the model learns to detect this
    # pattern as IMPENDING_CRASH (class 2)
    ESCALATE_DURATION=180
    echo "[PHASE 2] Escalating load for ${ESCALATE_DURATION}s (DANGER ZONE)..."
    # 2 × 200M in a 256m container may or may not tip into OOM
    run_stress any "crash-sim-escalate-$i" 256m \
        --cpu 4 --vm 2 --vm-bytes 200M \
        --timeout "${ESCALATE_DURATION}s"

    # ── Phase 3: OOM crash ─────────────────────────────────
    # Allocate 128MB in a 64MB container → guaranteed OOM kill
    echo "[PHASE 3] Triggering OOM crash..."
    CRASH_TIME=$(date -u +%Y-%m-%dT%H:%M:%SZ)
    run_stress oom "crash-sim-oom-$i" 64m \
        --vm 1 --vm-bytes 128M \
        --timeout 30s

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
