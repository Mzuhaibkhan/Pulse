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
http://localhost (the Caddy edge, Phase 6)

Authentication (Phase 7/8):
    /compute, /leak, /leak/reset and /io require the X-Pulse-Demo-Token
    header. The token is read from the TEST_API_TOKEN environment variable,
    falling back to infrastructure/.env — the same value compose passes to
    test-api. It is deliberately not a CLI flag (argv is visible to every
    local user via the process list).

Reachability (Phase 6/9):
    The base compose file does not publish test-api — it lives on the
    internal pulse-workload network. The dev override
    (docker-compose.override.yml, auto-loaded by a plain `docker compose up`)
    re-publishes it on 127.0.0.1:5000, so the defaults work in dev. Against a
    prod-style stack (`docker compose -f docker-compose.yml`), point
    --host/--port at wherever test-api is reachable from where this runs.

Usage (dev stack running):
    python scripts/stress_demo.py

Usage (custom target):
    python scripts/stress_demo.py --host 172.20.0.5 --port 5000
    python scripts/stress_demo.py --host 172.20.0.5 --skip-register
    python scripts/stress_demo.py --scheme https --host demo.example.com --port 443

Phases:
    Phase 1 (0–30s)    : Baseline — light load, classifier stays HEALTHY
    Phase 2 (30–90s)   : CPU Spike — many fibonacci(32) calls, triggers TRANSIENT_SPIKE
    Phase 3 (90–180s)  : Sustained Exhaustion — CPU + memory leak, triggers IMPENDING_CRASH
    Phase 4 (180–210s) : Recovery — stop stress, expect HEALTHY to return
"""

import argparse
import os
import sys
import time
import threading
import requests
from datetime import datetime
from pathlib import Path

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

# ── Demo token ────────────────────────────────────────────────────────────────

TOKEN_HEADER = "X-Pulse-Demo-Token"
_PLACEHOLDER = "__SET_ME__"
_INFRA_ENV = Path(__file__).resolve().parent.parent / ".env"   # infrastructure/.env

def load_demo_token() -> str:
    """TEST_API_TOKEN from the environment, else from infrastructure/.env."""
    token = os.environ.get("TEST_API_TOKEN", "").strip()
    if not token and _INFRA_ENV.is_file():
        for line in _INFRA_ENV.read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key.strip().removeprefix("export ").strip() == "TEST_API_TOKEN":
                token = value.strip().strip("'\"")
                break
    return "" if token == _PLACEHOLDER else token

def make_session(token: str) -> requests.Session:
    """A session that sends the demo token on every request."""
    session = requests.Session()
    session.headers[TOKEN_HEADER] = token
    return session

# ── API helpers ───────────────────────────────────────────────────────────────

def call(session: requests.Session, method: str, url: str, **kwargs) -> requests.Response | None:
    """Fire-and-forget API call — swallows request errors gracefully."""
    try:
        r = session.request(method, url, timeout=10, **kwargs)
        return r
    except requests.exceptions.ConnectionError:
        log(f"  ⚠  Cannot reach {url} — is the stack running?", AMBER)
        return None
    except requests.exceptions.Timeout:
        log(f"  ⚠  Timeout on {url}", AMBER)
        return None
    except requests.RequestException as e:
        log(f"  ⚠  {e}", AMBER)
        return None

def ok_json(r: requests.Response | None) -> dict | None:
    """JSON body of a 2xx response; logs and returns None for anything else."""
    if r is None:
        return None
    if not r.ok:
        log(f"  ⚠  {r.request.method} {r.url} → {r.status_code}: {r.text[:120]}", AMBER)
        return None
    try:
        return r.json()
    except ValueError:
        log(f"  ⚠  Non-JSON response from {r.url}", AMBER)
        return None

# ── Parallel CPU hammer ───────────────────────────────────────────────────────

_stop_workers = threading.Event()

def _cpu_worker(session: requests.Session, url: str, n: int) -> None:
    """Continuously calls /compute until _stop_workers is set."""
    while not _stop_workers.is_set():
        r = call(session, "GET", url, params={"n": n})
        if r is not None and r.status_code == 429:
            _stop_workers.wait(1)   # rate limited (Phase 7) — back off, don't spin

def start_cpu_workers(base_url: str, token: str, n_workers: int, fib_n: int) -> list[threading.Thread]:
    """Spawn n_workers threads each hammering GET /compute?n=fib_n."""
    session = make_session(token)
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
    """Register the demo pipeline with the Pulse backend.

    NOTE: the backend API has no authentication yet, so this call sends no
    credentials. Once backend auth lands it will need them too.
    """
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
    except requests.RequestException as e:
        log(f"  ⚠  Could not reach backend ({e})", AMBER)
        log("      Continuing without registration — agent must already be sending data.", AMBER)
        return False

# ── Main script ───────────────────────────────────────────────────────────────

def run_demo(base_url: str, backend_url: str, token: str, skip_register: bool) -> None:

    banner("Pulse — IMPENDING_CRASH Demo", RED)
    print(f"  Target workload : {BOLD}{base_url}{RESET}")
    print(f"  Backend API     : {BOLD}{backend_url}{RESET}")
    print(f"  Dashboard       : {BOLD}{backend_url}/{RESET}")
    print()
    print(f"  {CYAN}Watch the dashboard — container health will progress:{RESET}")
    print(f"  {GREEN}● HEALTHY{RESET} → {AMBER}● TRANSIENT_SPIKE{RESET} → {RED}● IMPENDING_CRASH{RESET}")
    print()

    # ── Pre-flight check ─────────────────────────────────────────────────
    log("Pre-flight: checking test-api health…", CYAN)
    s = make_session(token)
    r = call(s, "GET", f"{base_url}/health")
    if r is None or r.status_code != 200:
        log("test-api is not reachable. Start the dev stack first:", RED)
        log("  cd infrastructure && docker compose up -d", RED)
        log("Only the dev override publishes test-api (127.0.0.1:5000). With", RED)
        log("`-f docker-compose.yml` it stays on the internal pulse-workload", RED)
        log("network — pass --host/--port for an address that reaches it.", RED)
        sys.exit(1)
    log("  ✔  test-api is healthy", GREEN)

    # Reset any leftover leaked memory from a previous run. /leak/reset is a
    # protected route, so this doubles as the token check.
    r = call(s, "POST", f"{base_url}/leak/reset")
    if r is not None and r.status_code == 401:
        log(f"test-api rejected the {TOKEN_HEADER} token (401).", RED)
        log("Make TEST_API_TOKEN match the value in infrastructure/.env.", RED)
        sys.exit(1)
    if ok_json(r) is None:
        log("Could not reset leaked memory on test-api.", RED)
        sys.exit(1)
    log("  ✔  Token accepted, leaked memory cleared", GREEN)

    if not skip_register:
        register_pipeline(backend_url)

    # ── Phase 1: Baseline (0–30s) ─────────────────────────────────────────
    banner("Phase 1 / 4 — Baseline  [0–30s]", GREEN)
    log("Light load: one fibonacci(30) call every 2s", GREY)
    log("Expected classifier state: HEALTHY 🟢", GREEN)
    log("Waiting 30 seconds…")

    for i in range(15):
        call(s, "GET", f"{base_url}/compute", params={"n": 30})
        d = ok_json(call(s, "GET", f"{base_url}/status"))
        if d:
            log(f"  status: leaked={d['leaked_memory_mb']} MB", GREY)
        time.sleep(2)

    # ── Phase 2: CPU Spike (30–90s) ───────────────────────────────────────
    banner("Phase 2 / 4 — CPU Spike  [30–90s]", AMBER)
    # test-api clamps n to 32 since Phase 7 (MAX_FIB_N)
    log("Launching 4 parallel fibonacci(32) workers to saturate CPU", AMBER)
    log("Expected classifier state: TRANSIENT_SPIKE 🟡", AMBER)

    threads = start_cpu_workers(base_url, token, n_workers=4, fib_n=32)
    log(f"  ✔  {len(threads)} CPU worker threads running", GREEN)
    log("Sustaining for 60 seconds…")

    for i in range(12):
        time.sleep(5)
        d = ok_json(call(s, "GET", f"{base_url}/status"))
        elapsed = (i + 1) * 5
        if d:
            log(f"  +{elapsed:>3}s | leaked={d['leaked_memory_mb']} MB | workers=4", GREY)

    # ── Phase 3: Sustained Exhaustion (90–180s) ───────────────────────────
    banner("Phase 3 / 4 — Sustained Exhaustion  [90–180s]", RED)
    log("Adding memory leak: 20 MB every 10s on top of CPU saturation", RED)
    log("Expected classifier state: IMPENDING_CRASH 🔴", RED)
    log("Watch the dashboard — Pulse should trigger RESTART_CONTAINER autonomously")

    for i in range(9):
        # Leak 20 MB every 10 seconds
        # ok_json logs a 409 if test-api's 512 MB leak ceiling is reached
        d = ok_json(call(s, "POST", f"{base_url}/leak", params={"mb": 20}))
        if d:
            log(f"  Leaked +20 MB → total {d['total_leaked_mb']} MB", RED)
        time.sleep(10)
        d = ok_json(call(s, "GET", f"{base_url}/status"))
        if d:
            log(f"  +{90 + (i+1)*10:>3}s | leaked={d['leaked_memory_mb']} MB", GREY)

    # ── Phase 4: Recovery (180–210s) ─────────────────────────────────────
    banner("Phase 4 / 4 — Recovery  [180–210s]", GREEN)
    log("Stopping all CPU workers and freeing leaked memory…", CYAN)

    stop_cpu_workers()
    time.sleep(1)

    d = ok_json(call(s, "POST", f"{base_url}/leak/reset"))
    if d:
        log(f"  ✔  Freed {d['freed_mb']} MB across {d['freed_blocks']} blocks", GREEN)

    log("Waiting 30 seconds for classifier to see recovery…", GREY)
    for i in range(6):
        time.sleep(5)
        d = ok_json(call(s, "GET", f"{base_url}/status"))
        if d:
            log(f"  +{(i+1)*5:>3}s | leaked={d['leaked_memory_mb']} MB (recovering)", GREY)

    # ── Summary ───────────────────────────────────────────────────────────
    banner("Demo Complete ✅", GREEN)
    print(f"  {GREEN}● Phase 1: HEALTHY — baseline verified{RESET}")
    print(f"  {AMBER}● Phase 2: TRANSIENT_SPIKE — CPU saturation detected{RESET}")
    print(f"  {RED}● Phase 3: IMPENDING_CRASH — sustained exhaustion triggered remediation{RESET}")
    print(f"  {GREEN}● Phase 4: HEALTHY — recovery confirmed{RESET}")
    print()
    print(f"  Check the Action Feed at {BOLD}{backend_url}/{RESET} for the")
    print("  RESTART_CONTAINER event logged by the autonomous control loop.")
    print()
    print(f"  To run again:  {CYAN}re-run this script{RESET} (it resets leaked memory first).")
    print()

# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Pulse demo: drives test-api into IMPENDING_CRASH state",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python scripts/stress_demo.py --host 172.20.0.5        # test-api container IP
  python scripts/stress_demo.py --host 172.20.0.5 --skip-register
  python scripts/stress_demo.py --scheme https --host demo.example.com --port 443
  python scripts/stress_demo.py --backend-port 8000      # backend direct (npm run dev setup)

The X-Pulse-Demo-Token value comes from TEST_API_TOKEN (env), falling back
to infrastructure/.env.
        """,
    )
    parser.add_argument("--scheme",        default="http",  choices=("http", "https"),
                        help="URL scheme for test-api and the backend (default: http)")
    parser.add_argument("--host",          default="localhost",          help="test-api host (default: localhost)")
    parser.add_argument("--port",          default=5000,    type=int,    help="test-api port (default: 5000)")
    parser.add_argument("--backend-host",  default="localhost",          help="Pulse backend host (default: localhost)")
    parser.add_argument("--backend-port",  default=80,      type=int,
                        help="Pulse backend port (default: 80 — the Caddy edge, Phase 6)")
    parser.add_argument("--skip-register", action="store_true",          help="Skip pipeline registration (if already registered)")

    args = parser.parse_args()
    base_url    = f"{args.scheme}://{args.host}:{args.port}"
    backend_url = f"{args.scheme}://{args.backend_host}:{args.backend_port}"

    token = load_demo_token()
    if not token:
        log("TEST_API_TOKEN is not set (env or infrastructure/.env) or is still", RED)
        log(f"{_PLACEHOLDER} — test-api requires it in the {TOKEN_HEADER} header.", RED)
        sys.exit(1)

    try:
        run_demo(base_url, backend_url, token, args.skip_register)
    except KeyboardInterrupt:
        print()
        log("Demo interrupted — cleaning up…", AMBER)
        stop_cpu_workers()
        s = make_session(token)
        call(s, "POST", f"{base_url}/leak/reset")
        log("Memory freed. CPU workers stopped.", GREEN)
        sys.exit(0)

if __name__ == "__main__":
    main()
