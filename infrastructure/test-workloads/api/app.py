"""
Pulse Test Workload — Stress-Testable Flask API

Endpoints:
  GET  /health           → Health check (always returns 200)
  GET  /compute?n=35     → CPU-intensive fibonacci computation
  POST /leak?mb=10       → Allocate memory that is never freed (simulates leak)
  POST /leak/reset       → Free all leaked memory
  GET  /io?size_kb=1024  → Write and read a temporary file (disk I/O)
  GET  /status           → Returns current resource usage info
"""
import os
import time
import tempfile
from flask import Flask, request, jsonify

app = Flask(__name__)

# Global list to hold "leaked" memory blocks
_leaked_memory = []


@app.route("/health")
def health():
    """Health check endpoint."""
    return jsonify({"status": "healthy", "service": "test-api"}), 200


@app.route("/compute")
def compute():
    """
    CPU-intensive endpoint.
    Query param: n (int) — fibonacci number to compute. Default: 35.
    Fibonacci(35) takes ~2-4 seconds on typical hardware.
    Fibonacci(40) takes ~30-60 seconds.
    """
    n = request.args.get("n", 35, type=int)
    n = min(n, 45)  # Safety cap to prevent minute-long computations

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
def leak():
    """
    Memory leak simulator.
    Query param: mb (int) — megabytes to allocate. Default: 10.
    Allocates a bytearray that is held in a global list (never freed).
    """
    mb = request.args.get("mb", 10, type=int)
    mb = min(mb, 100)  # Safety cap at 100 MB per call

    # Allocate `mb` megabytes of memory and hold it forever
    block = bytearray(mb * 1024 * 1024)
    # Fill with non-zero data to ensure actual allocation (not just virtual)
    for i in range(0, len(block), 4096):
        block[i] = 0xFF
    _leaked_memory.append(block)

    total_leaked_mb = sum(len(b) for b in _leaked_memory) / (1024 * 1024)

    return jsonify({
        "action": "leaked",
        "allocated_mb": mb,
        "total_leaked_mb": round(total_leaked_mb, 1),
        "leak_count": len(_leaked_memory)
    }), 200


@app.route("/leak/reset", methods=["POST"])
def leak_reset():
    """Free all leaked memory."""
    count = len(_leaked_memory)
    total_mb = sum(len(b) for b in _leaked_memory) / (1024 * 1024)
    _leaked_memory.clear()

    return jsonify({
        "action": "reset",
        "freed_blocks": count,
        "freed_mb": round(total_mb, 1)
    }), 200


@app.route("/io")
def io_test():
    """
    Disk I/O generator.
    Query param: size_kb (int) — size of temp file to write/read. Default: 1024 (1 MB).
    """
    size_kb = request.args.get("size_kb", 1024, type=int)
    size_kb = min(size_kb, 10240)  # Cap at 10 MB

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
    total_leaked_mb = sum(len(b) for b in _leaked_memory) / (1024 * 1024) if _leaked_memory else 0

    return jsonify({
        "service": "test-api",
        "pid": os.getpid(),
        "leaked_memory_mb": round(total_leaked_mb, 1),
        "leak_block_count": len(_leaked_memory)
    }), 200


def _fibonacci(n):
    """Deliberately inefficient recursive fibonacci for CPU stress testing."""
    if n <= 1:
        return n
    return _fibonacci(n - 1) + _fibonacci(n - 2)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=False)
