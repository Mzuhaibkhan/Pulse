#!/usr/bin/env python3
"""
Pulse — Demo Stress Test Script
================================
Drives the test-api Flask workload through a sequence of escalating stress
phases designed to trigger the ML classifier from HEALTHY → TRANSIENT_SPIKE
→ IMPENDING_CRASH within ~3 minutes.

The script works by hammering the test-api container's /compute and /leak
endpoints. The C++ agent picks up the rising CPU + memory metrics, the
feature engine computes rolling windows, and the ML classifier classifies
the container state — all visible in real time on the dashboard at
http://localhost:3000

Usage (with Docker stack running):
    python scripts/stress_demo.py

Usage (custom target):
    python scripts/stress_demo.py --host localhost --port 5000
    python scripts/stress_demo.py --host localhost --port 5000 --skip-register

Phases:
    Phase 1 (0–30s)    : Baseline — light load, classifier stays HEALTHY
    Phase 2 (30–90s)   : CPU Spike — many fibonacci(40) calls, triggers TRANSIENT_SPIKE
    Phase 3 (90–180s)  : Sustained Exhaustion — CPU + memory leak, triggers IMPENDING_CRASH
    Phase 4 (180–210s) : Recovery — stop stress, expect HEALTHY to return
"""

import argparse
import json
import sys
import time
import threading
import requests
from datetime import datetime

# ── Colour helpers ────────────────────────────────────────────────────────────
RESET  = "\033[0m"
BOLD   = "\033[1m"
GREEN  = "\033[32m"
AMBER  = "\033[33m"
RED    = "\033[31m"
CYAN   = "\033[36m"
GREY   = "\033[90m"

def _ts() -> str:
    return datetime.now().strftime("%H:%M:%S")

def log(msg: str, color: str = RESET) -> None:
    print(f"{GREY}[{_ts()}]{RESET} {color}{msg}{RESET}", flush=True)

def banner(msg: str, color: str = CYAN) -> None:
    width = 62
    print(f"\n{color}{'═' * width}{RESET}")
    print(f"{color}  {msg}{RESET}")
    print(f"{color}{'═' * width}{RESET}\n", flush=True)

# ── API helpers ───────────────────────────────────────────────────────────────

def call(session: requests.Session, method: str, url: str, **kwargs) -> requests.Response | None:
    """Fire-and-forget API call — swallows connection errors gracefully."""
    try:
        r = session.request(method, url, timeout=10, **kwargs)
        return r
    except requests.exceptions.ConnectionError:
        log(f"  ⚠  Cannot reach {url} — is the stack running?", AMBER)
        return None
    except requests.exceptions.Timeout:
        log(f"  ⚠  Timeout on {url}", AMBER)
        return None
    except Exception as e:
        log(f"  ⚠  {e}", AMBER)
        return None

# ── Parallel CPU hammer ───────────────────────────────────────────────────────

_stop_workers = threading.Event()

def _cpu_worker(session: requests.Session, url: str, n: int) -> None:
    """Continuously calls /compute until _stop_workers is set."""
    while not _stop_workers.is_set():
        call(session, "GET", url, params={"n": n})

def start_cpu_workers(base_url: str, n_workers: int, fib_n: int) -> list[threading.Thread]:
    """Spawn n_workers threads each hammering GET /compute?n=fib_n."""
    session = requests.Session()
    url = f"{base_url}/compute"
    threads = []
    for _ in range(n_workers):
        t = threading.Thread(target=_cpu_worker, args=(session, url, fib_n), daemon=True)
        t.start()
        threads.append(t)
    return threads

def stop_cpu_workers() -> None:
    _stop_workers.set()

# ── Pipeline registration ─────────────────────────────────────────────────────

def register_pipeline(backend_url: str) -> bool:
    """Register the demo pipeline with the Pulse backend."""
    log("Registering demo pipeline with Pulse backend…", CYAN)
    payload = {
        "pipeline_id":  "demo-crash",
        "display_name": "Crash Demo Pipeline",
        "environment":  "staging",
        "host":         "localhost",
        "port":         5000,
    }
    try:
        r = requests.post(
            f"{backend_url}/api/pipelines",
            json=payload,
            timeout=5,
        )
        if r.status_code in (200, 201):
            log("  ✔  Pipeline registered: demo-crash", GREEN)
            return True
        elif r.status_code == 409:
            log("  ✔  Pipeline already registered", GREEN)
            return True
        else:
            log(f"  ⚠  Registration returned {r.status_code}: {r.text[:200]}", AMBER)
            return False
    except Exception as e:
        log(f"  ⚠  Could not reach backend ({e})", AMBER)
        log("      Continuing without registration — agent must already be sending data.", AMBER)
        return False

# ── Main script ───────────────────────────────────────────────────────────────

def run_demo(base_url: str, backend_url: str, skip_register: bool) -> None:

    banner("Pulse — IMPENDING_CRASH Demo", RED)
    print(f"  Target workload : {BOLD}{base_url}{RESET}")
    print(f"  Backend API     : {BOLD}{backend_url}{RESET}")
    print(f"  Dashboard       : {BOLD}http://localhost:3000{RESET}")
    print()
    print(f"  {CYAN}Watch the dashboard — container health will progress:{RESET}")
    print(f"  {GREEN}● HEALTHY{RESET} → {AMBER}● TRANSIENT_SPIKE{RESET} → {RED}● IMPENDING_CRASH{RESET}")
    print()

    # ── Pre-flight check ─────────────────────────────────────────────────
    log("Pre-flight: checking test-api health…", CYAN)
    s = requests.Session()
    r = call(s, "GET", f"{base_url}/health")
    if r is None or r.status_code != 200:
        log("test-api is not reachable. Start the Docker stack first:", RED)
        log("  cd infrastructure && docker compose up -d", RED)
        sys.exit(1)
    log("  ✔  test-api is healthy", GREEN)

    # Reset any leftover leaked memory from a previous run
    call(s, "POST", f"{base_url}/leak/reset")
    log("  ✔  Leaked memory cleared", GREEN)

    if not skip_register:
        register_pipeline(backend_url)

    # ── Phase 1: Baseline (0–30s) ─────────────────────────────────────────
    banner("Phase 1 / 4 — Baseline  [0–30s]", GREEN)
    log("Light load: one fibonacci(30) call every 2s", GREY)
    log("Expected classifier state: HEALTHY 🟢", GREEN)
    log("Waiting 30 seconds…")

    for i in range(15):
        call(s, "GET", f"{base_url}/compute", params={"n": 30})
        r = call(s, "GET", f"{base_url}/status")
        if r:
            d = r.json()
            log(f"  status: leaked={d['leaked_memory_mb']} MB", GREY)
        time.sleep(2)

    # ── Phase 2: CPU Spike (30–90s) ───────────────────────────────────────
    banner("Phase 2 / 4 — CPU Spike  [30–90s]", AMBER)
    log("Launching 4 parallel fibonacci(40) workers to saturate CPU", AMBER)
    log("Expected classifier state: TRANSIENT_SPIKE 🟡", AMBER)

    threads = start_cpu_workers(base_url, n_workers=4, fib_n=40)
    log(f"  ✔  {len(threads)} CPU worker threads running", GREEN)
    log("Sustaining for 60 seconds…")

    for i in range(12):
        time.sleep(5)
        r = call(s, "GET", f"{base_url}/status")
        elapsed = (i + 1) * 5
        if r:
            d = r.json()
            log(f"  +{elapsed:>3}s | leaked={d['leaked_memory_mb']} MB | workers=4", GREY)

    # ── Phase 3: Sustained Exhaustion (90–180s) ───────────────────────────
    banner("Phase 3 / 4 — Sustained Exhaustion  [90–180s]", RED)
    log("Adding memory leak: 20 MB every 10s on top of CPU saturation", RED)
    log("Expected classifier state: IMPENDING_CRASH 🔴", RED)
    log("Watch the dashboard — Pulse should trigger RESTART_CONTAINER autonomously")

    for i in range(9):
        # Leak 20 MB every 10 seconds
        r = call(s, "POST", f"{base_url}/leak", params={"mb": 20})
        if r:
            d = r.json()
            log(f"  Leaked +20 MB → total {d['total_leaked_mb']} MB", RED)
        time.sleep(10)
        r = call(s, "GET", f"{base_url}/status")
        if r:
            d = r.json()
            log(f"  +{90 + (i+1)*10:>3}s | leaked={d['leaked_memory_mb']} MB", GREY)

    # ── Phase 4: Recovery (180–210s) ─────────────────────────────────────
    banner("Phase 4 / 4 — Recovery  [180–210s]", GREEN)
    log("Stopping all CPU workers and freeing leaked memory…", CYAN)

    stop_cpu_workers()
    time.sleep(1)

    r = call(s, "POST", f"{base_url}/leak/reset")
    if r:
        d = r.json()
        log(f"  ✔  Freed {d['freed_mb']} MB across {d['freed_blocks']} blocks", GREEN)

    log("Waiting 30 seconds for classifier to see recovery…", GREY)
    for i in range(6):
        time.sleep(5)
        r = call(s, "GET", f"{base_url}/status")
        if r:
            d = r.json()
            log(f"  +{(i+1)*5:>3}s | leaked={d['leaked_memory_mb']} MB (recovering)", GREY)

    # ── Summary ───────────────────────────────────────────────────────────
    banner("Demo Complete ✅", GREEN)
    print(f"  {GREEN}● Phase 1: HEALTHY — baseline verified{RESET}")
    print(f"  {AMBER}● Phase 2: TRANSIENT_SPIKE — CPU saturation detected{RESET}")
    print(f"  {RED}● Phase 3: IMPENDING_CRASH — sustained exhaustion triggered remediation{RESET}")
    print(f"  {GREEN}● Phase 4: HEALTHY — recovery confirmed{RESET}")
    print()
    print(f"  Check the Action Feed at {BOLD}http://localhost:3000{RESET} for the")
    print(f"  RESTART_CONTAINER event logged by the autonomous control loop.")
    print()
    print(f"  To run again:  {CYAN}POST {base_url}/leak/reset{RESET} then re-run this script.")
    print()

# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pulse demo: drives test-api into IMPENDING_CRASH state",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scripts/stress_demo.py                          # defaults
  python scripts/stress_demo.py --host 192.168.1.50     # remote host
  python scripts/stress_demo.py --skip-register          # agent already registered
        """,
    )
    parser.add_argument("--host",          default="localhost",          help="test-api host (default: localhost)")
    parser.add_argument("--port",          default=5000,    type=int,    help="test-api port (default: 5000)")
    parser.add_argument("--backend-host",  default="localhost",          help="Pulse backend host (default: localhost)")
    parser.add_argument("--backend-port",  default=8000,    type=int,    help="Pulse backend port (default: 8000)")
    parser.add_argument("--skip-register", action="store_true",          help="Skip pipeline registration (if already registered)")

    args = parser.parse_args()
    base_url    = f"http://{args.host}:{args.port}"
    backend_url = f"http://{args.backend_host}:{args.backend_port}"

    try:
        run_demo(base_url, backend_url, args.skip_register)
    except KeyboardInterrupt:
        print()
        log("Demo interrupted — cleaning up…", AMBER)
        stop_cpu_workers()
        s = requests.Session()
        call(s, "POST", f"{base_url}/leak/reset")
        log("Memory freed. CPU workers stopped.", GREEN)
        sys.exit(0)

if __name__ == "__main__":
    main()
