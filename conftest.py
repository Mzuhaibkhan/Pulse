"""
Root conftest.py — Pulse project pytest configuration.

Adds the backend directory to sys.path so that all test files (unit and
integration) can import `app.*` modules without any relative path hacks.

This runs automatically before any test collection. It means:
  - tests/unit/test_feature_engine.py can do:
        from app.ingestion.feature_engine import FeatureEngine
  - tests/integration/test_e2e_pipeline.py can do:
        import orjson  (if backend venv is active)

The per-file sys.path.insert() calls in existing test files are kept as
a fallback but are now redundant — this conftest takes precedence.
"""

import sys
import os

# Insert the backend directory at the front of sys.path so that
# `from app.xxx import yyy` works from any test file.
_BACKEND_DIR = os.path.join(os.path.dirname(__file__), "backend")
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)
