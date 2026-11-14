#!/bin/bash
# ============================================================
# Pulse — shared helpers for stress_test.sh and simulate_crash.sh
# Sourced, not executed. Callers must `set -euo pipefail` first.
#
# Phase 8 (Script Hygiene):
#   - progrium/stress (unmaintained) replaced by stress-ng, pinned by digest
#   - every stress container runs read-only, with no capabilities,
#     no-new-privileges, as nobody (65534) and with a PID limit
#   - containers join only the internal pulse-workload network
#   - no blanket `|| true`: exit codes are checked and logged, and only an
#     expected OOM kill (exit 137 / State.OOMKilled) is tolerated
# ============================================================

# stress-ng, pinned by digest (tag kept for readability). linux/amd64 only —
# on arm64 hosts Docker runs it under emulation. Deliberately NOT overridable
# from the environment so the pin cannot be bypassed.
readonly STRESS_IMAGE="alexeiled/stress-ng:latest-ubuntu@sha256:6c2f6a6997aeb0dc7f7299e556f67cbb7ca1b40398ef32bbeea50b90fc020ae3"

# Phase 6 replaced the flat pulse-net with pulse-edge / pulse-data /
# pulse-workload. Load generators belong on the internal workload tier only:
# pulse-edge carries the backend and dashboard, pulse-data carries Redis and
# TimescaleDB, and a stress container has no business on either. The agent
# monitors every running container via the Docker API whatever its network,
# so this choice does not change the telemetry.
# Compose prefixes network names with the project name, which defaults to the
# compose file's directory ("infrastructure"); override PULSE_NETWORK if you
# use `docker compose -p <name>`. `none` (no network at all) is also accepted.
PULSE_NETWORK="${PULSE_NETWORK:-infrastructure_pulse-workload}"
if [[ "$PULSE_NETWORK" != "none" && ! "$PULSE_NETWORK" =~ ^([A-Za-z0-9][A-Za-z0-9_.-]*_)?pulse-workload$ ]]; then
    echo "[ERROR] PULSE_NETWORK must be the pulse-workload network or 'none' (got: $PULSE_NETWORK)" >&2
    exit 2
fi

readonly STRESS_HARDENING=(
    --read-only
    --tmpfs /tmp:rw,noexec,nosuid,size=16m
    --workdir /tmp
    --cap-drop=ALL
    --security-opt=no-new-privileges
    --user 65534:65534
    --pids-limit 64
)

# Remove the in-flight stress container if the script exits early (error,
# Ctrl-C). Only containers this script created are ever removed.
_STRESS_CURRENT=""
_stress_cleanup() {
    if [ -n "$_STRESS_CURRENT" ]; then
        docker rm -f "$_STRESS_CURRENT" >/dev/null 2>&1 || echo "[WARN] could not remove container $_STRESS_CURRENT" >&2
        _STRESS_CURRENT=""
    fi
}
trap _stress_cleanup EXIT
trap 'exit 130' INT TERM

# run_stress <mode> <name> <memory-limit|-> <stress-ng args...>
#   mode  ok   — must exit 0
#         oom  — expected to exceed its memory limit; an OOM kill is success
#         any  — a clean exit or an OOM kill are both fine
# Any other outcome logs the exit code and aborts the script.
run_stress() {
    local mode="$1" name="$2" mem="$3"
    shift 3

    local -a mem_opts=()
    if [ "$mem" != "-" ]; then
        # memory-swap == memory: no swap headroom, so the limit is a hard OOM line
        mem_opts=(--memory "$mem" --memory-swap "$mem")
    fi

    # create + start (instead of `run --rm`) so State.OOMKilled can still be
    # inspected after the container exits.
    local cid
    cid=$(docker create --name "$name" --network "$PULSE_NETWORK" \
        "${STRESS_HARDENING[@]}" ${mem_opts[@]+"${mem_opts[@]}"} \
        "$STRESS_IMAGE" "$@")
    _STRESS_CURRENT="$cid"

    local rc=0
    docker start --attach "$cid" || rc=$?

    local oom
    oom=$(docker inspect --format '{{.State.OOMKilled}}' "$cid")
    docker rm "$cid" >/dev/null
    _STRESS_CURRENT=""

    if [ "$rc" -eq 137 ] || [ "$oom" = "true" ]; then
        if [ "$mode" = "ok" ]; then
            echo "[ERROR] $name was OOM-killed (exit $rc) but was not expected to be" >&2
            exit 1
        fi
        echo "[INFO] $name hit its $mem memory limit (OOM kill, exit $rc) — expected"
        return 0
    fi

    if [ "$rc" -ne 0 ]; then
        echo "[ERROR] $name exited with code $rc" >&2
        exit "$rc"
    fi

    if [ "$mode" = "oom" ]; then
        echo "[WARN] $name finished without hitting its $mem memory limit" >&2
    fi
    return 0
}
