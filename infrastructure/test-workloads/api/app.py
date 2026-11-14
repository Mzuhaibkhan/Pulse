"""
Pulse Test Workload — Stress-Testable Flask API

Endpoints:
  GET  /health           → Health check (always returns 200)            [open]
  GET  /status           → Returns current resource usage info          [open]
  GET  /compute?n=30     → CPU-intensive fibonacci computation          [token]
  POST /leak?mb=10       → Allocate memory that is never freed          [token]
  POST /leak/reset       → Free all leaked memory                       [token]
  GET  /io?size_kb=1024  → Write and read a temporary file (disk I/O)   [token]

Phase 7 hardening: the stress endpoints require the shared demo token in the
`X-Pulse-Demo-Token` header (TEST_API_TOKEN), are rate limited, and are capped
so a single caller cannot pin unbounded CPU, memory or disk. The app is served
by gunicorn only (see Dockerfile) — there is no Flask dev-server entrypoint.
"""
import hmac
import os
import tempfile
import threading
import time
from functools import wraps

from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

_PLACEHOLDER = "__SET_ME__"

# ── Configuration ────────────────────────────────────────────────────────────

def _env_secret(name: str) -> str:
    """Read a secret env var, treating the template placeholder as unset."""
    value = os.environ.get(name, "").strip()
    return "" if value == _PLACEHOLDER else value


# Fail closed: refuse to boot without a real token rather than silently
# serving the stress endpoints unauthenticated.
_DEMO_TOKEN = _env_secret("TEST_API_TOKEN")
if not _DEMO_TOKEN:
    raise RuntimeError(
        "TEST_API_TOKEN is empty or still __SET_ME__ — set it in infrastructure/.env"
    )

# Safety caps
MAX_FIB_N = 32                 # fibonacci(32) ≈ 0.5–1 s; 45 took minutes
MAX_LEAK_MB_PER_CALL = 100
MAX_TOTAL_LEAK_MB = 512        # Global ceiling across all /leak calls
MAX_IO_KB = 10240              # 10 MB per /io request

app = Flask(__name__)
app.config["SECRET_KEY"] = _env_secret("FLASK_SECRET_KEY") or "dev-only-not-for-prod"

# In-process storage is sufficient: gunicorn runs a single worker.
limiter = Limiter(get_remote_address, app=app, storage_uri="memory://")

# Global list to hold "leaked" memory blocks. Gunicorn runs 2 threads, so
# every read and mutation goes through _leak_lock.
_leaked_memory = []
_leak_lock = threading.Lock()


def _leaked_mb_locked() -> float:
    """Total leaked memory in MB. Caller must hold _leak_lock."""
    return sum(len(b) for b in _leaked_memory) / (1024 * 1024)


def require_demo_token(view):
    """Reject requests that do not carry the shared demo token."""
    @wraps(view)
    def wrapper(*args, **kwargs):
        supplied = request.headers.get("X-Pulse-Demo-Token", "")
        if not hmac.compare_digest(supplied.encode(), _DEMO_TOKEN.encode()):
            return jsonify({"error": "missing or invalid X-Pulse-Demo-Token"}), 401
        return view(*args, **kwargs)
    return wrapper


# ── Routes ───────────────────────────────────────────────────────────────────

@app.route("/health")
def health():
    """Health check endpoint."""
    return jsonify({"status": "healthy", "service": "test-api"}), 200


@app.route("/compute")
@limiter.limit("600 per minute")
@require_demo_token
def compute():
    """
    CPU-intensive endpoint.
    Query param: n (int) — fibonacci number to compute. Default: 30.
    Capped at MAX_FIB_N (32), which takes ~0.5–1 s on typical hardware.
    """
    n = request.args.get("n", 30, type=int)
    n = max(0, min(n, MAX_FIB_N))

    start = time.time()
    result = _fibonacci(n)
    elapsed = time.time() - start

    return jsonify({
        "function": "fibonacci",
        "input": n,
        "result": result,
        "elapsed_seconds": round(elapsed, 3)
    }), 200


@app.route("/leak", methods=["POST"])
@limiter.limit("60 per minute")
@require_demo_token
def leak():
    """
    Memory leak simulator.
    Query param: mb (int) — megabytes to allocate. Default: 10.
    Allocates a bytearray that is held in a global list (never freed), up to
    MAX_LEAK_MB_PER_CALL per call and MAX_TOTAL_LEAK_MB in total.
    """
    mb = request.args.get("mb", 10, type=int)
    mb = max(1, min(mb, MAX_LEAK_MB_PER_CALL))

    with _leak_lock:
        total_mb = _leaked_mb_locked()
        if total_mb + mb > MAX_TOTAL_LEAK_MB:
            return jsonify({
                "error": "leak ceiling reached",
                "total_leaked_mb": round(total_mb, 1),
                "ceiling_mb": MAX_TOTAL_LEAK_MB
            }), 409

        # Allocate `mb` megabytes of memory and hold it forever
        block = bytearray(mb * 1024 * 1024)
        # Fill with non-zero data to ensure actual allocation (not just virtual)
        for i in range(0, len(block), 4096):
            block[i] = 0xFF
        _leaked_memory.append(block)

        total_leaked_mb = _leaked_mb_locked()
        leak_count = len(_leaked_memory)

    return jsonify({
        "action": "leaked",
        "allocated_mb": mb,
        "total_leaked_mb": round(total_leaked_mb, 1),
        "leak_count": leak_count
    }), 200


@app.route("/leak/reset", methods=["POST"])
@limiter.limit("60 per minute")
@require_demo_token
def leak_reset():
    """Free all leaked memory."""
    with _leak_lock:
        count = len(_leaked_memory)
        total_mb = _leaked_mb_locked()
        _leaked_memory.clear()

    return jsonify({
        "action": "reset",
        "freed_blocks": count,
        "freed_mb": round(total_mb, 1)
    }), 200


@app.route("/io")
@limiter.limit("300 per minute")
@require_demo_token
def io_test():
    """
    Disk I/O generator.
    Query param: size_kb (int) — size of temp file to write/read. Default: 1024 (1 MB).
    """
    size_kb = request.args.get("size_kb", 1024, type=int)
    size_kb = max(1, min(size_kb, MAX_IO_KB))

    data = os.urandom(size_kb * 1024)

    start = time.time()
    # Write
    with tempfile.NamedTemporaryFile(delete=False) as f:
        f.write(data)
        temp_path = f.name
    # Read
    with open(temp_path, "rb") as f:
        _ = f.read()
    # Cleanup
    os.unlink(temp_path)
    elapsed = time.time() - start

    return jsonify({
        "action": "disk_io",
        "size_kb": size_kb,
        "elapsed_seconds": round(elapsed, 4)
    }), 200


@app.route("/status")
def status():
    """Returns current state of the test workload."""
    with _leak_lock:
        total_leaked_mb = _leaked_mb_locked()
        block_count = len(_leaked_memory)

    return jsonify({
        "service": "test-api",
        "pid": os.getpid(),
        "leaked_memory_mb": round(total_leaked_mb, 1),
        "leak_block_count": block_count
    }), 200


def _fibonacci(n):
    """Deliberately inefficient recursive fibonacci for CPU stress testing."""
    if n <= 1:
        return n
    return _fibonacci(n - 1) + _fibonacci(n - 2)
