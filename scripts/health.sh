#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
export PATH="/opt/homebrew/bin:${HOME}/.local/bin:${PATH}"

load_env() {
  local env_file="$1"
  [[ -f "${env_file}" ]] || return 0
  while IFS= read -r line || [[ -n "${line}" ]]; do
    line="${line%$'\r'}"
    [[ -z "${line}" || "${line}" =~ ^[[:space:]]*# ]] && continue
    if [[ "${line}" =~ ^[[:space:]]*([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]]; then
      local key="${BASH_REMATCH[1]}"
      local val="${BASH_REMATCH[2]}"
      if [[ "${val}" =~ ^\"(.*)\"$ ]]; then
        val="${BASH_REMATCH[1]}"
      elif [[ "${val}" =~ ^\'(.*)\'$ ]]; then
        val="${BASH_REMATCH[1]}"
      fi
      export "${key}=${val}"
    fi
  done < "${env_file}"
}

load_env "${PROJECT_ROOT}/.env"

BACKEND_HOST="${BACKEND_HOST:-127.0.0.1}"
BACKEND_PORT="${BACKEND_PORT:-8000}"
API_PREFIX="${API_V1_PREFIX:-/api/v1}"
BASE_URL="http://${BACKEND_HOST}:${BACKEND_PORT}${API_PREFIX}"
PYTHON_BIN="${PROJECT_ROOT}/backend/.venv/bin/python"

failures=0
pass() { printf "  [PASS] %s\n" "$1"; }
fail() { printf "  [FAIL] %s\n" "$1" >&2; failures=$((failures + 1)); }

echo "==> Whisper Studio Health Check"

# 1. Docker Daemon + Postgres (5433) + Redis (6379)
if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  fail "Docker daemon is not running"
else
  if docker compose -f "${PROJECT_ROOT}/docker-compose.yml" exec -T postgres \
    pg_isready -U "${POSTGRES_USER:-whisper_studio}" -d "${POSTGRES_DB:-whisper_studio}" >/dev/null 2>&1; then
    pass "PostgreSQL (Docker port ${POSTGRES_PORT:-5433}) is accepting connections"
  else
    fail "PostgreSQL (Docker port ${POSTGRES_PORT:-5433}) is unreachable"
  fi

  if docker compose -f "${PROJECT_ROOT}/docker-compose.yml" exec -T redis \
    redis-cli ping 2>/dev/null | grep -q "PONG"; then
    pass "Redis (Docker port ${REDIS_PORT:-6379}) responded PONG"
  else
    fail "Redis (Docker port ${REDIS_PORT:-6379}) did not respond PONG"
  fi
fi

# 2. FastAPI /health/ready
READY_JSON=""
READY_CODE="000"
TMP_READY="$(mktemp)"
READY_CODE="$(curl -sS -o "${TMP_READY}" -w "%{http_code}" "${BASE_URL}/health/ready" || echo "000")"
READY_JSON="$(cat "${TMP_READY}")"
rm -f "${TMP_READY}"

if [[ "${READY_CODE}" == "200" ]]; then
  pass "FastAPI ${API_PREFIX}/health/ready returned HTTP 200"
else
  fail "FastAPI ${API_PREFIX}/health/ready returned HTTP ${READY_CODE}"
fi

# 3. Worker Heartbeat & MLX Model Status via /health/ready + /health/system
if [[ -x "${PYTHON_BIN}" && -n "${READY_JSON}" ]]; then
  SYSTEM_JSON="$(curl -fsS "${BASE_URL}/health/system" 2>/dev/null || echo "{}")"
  export READY_JSON SYSTEM_JSON
  if "${PYTHON_BIN}" - <<'PY'
import json
import os
import sys

ready = json.loads(os.environ.get("READY_JSON") or "{}")
system = json.loads(os.environ.get("SYSTEM_JSON") or "{}")

checks = ready.get("checks", {})
workers_ready = checks.get("workers", {})
online_count = workers_ready.get("online", 0)
details = workers_ready.get("details", [])

if ready.get("status") != "ready":
    print(f"Readiness status is {ready.get('status')!r}", file=sys.stderr)
    sys.exit(1)

if online_count < 1:
    print("No online worker heartbeat reported in /health/ready", file=sys.stderr)
    sys.exit(1)

worker_sys = (system.get("workers") or [{}])[0]
loaded_model = worker_sys.get("loaded_model_id") or (details[0].get("loaded_model_id") if details else None)
device = worker_sys.get("device") or "unknown"
rss_mb = worker_sys.get("rss_mb")
print(
    f"Worker online_count={online_count} name={worker_sys.get('worker_name', details[0].get('worker_name', 'unknown'))} "
    f"device={device} loaded_model={loaded_model or 'lazy-on-first-job'} rss_mb={rss_mb}"
)
PY
  then
    pass "Worker heartbeat is fresh and healthy"
  else
    fail "Worker heartbeat check failed (ensure Celery MLX worker is running)"
  fi
else
  fail "Cannot evaluate worker heartbeat (missing backend/.venv or empty /health/ready response)"
fi

# 4. MLX runtime & local model cache inspection
if [[ -x "${PYTHON_BIN}" ]]; then
  if "${PYTHON_BIN}" - <<'PY'
from pathlib import Path
from backend.app.core.config import get_settings
import mlx.core as mx
import mlx_whisper  # noqa: F401

settings = get_settings()
cache_dir = Path(settings.mlx_model_cache_dir)
cached_repos = [p.name for p in cache_dir.glob("models--*") if p.is_dir()] if cache_dir.exists() else []
metal_avail = bool(mx.metal.is_available()) if hasattr(mx, "metal") else False
print(
    f"MLX default_model={settings.mlx_default_model} metal_available={metal_avail} "
    f"cached_models={len(cached_repos)}"
)
PY
  then
    pass "MLX Whisper runtime and model registry check succeeded"
  else
    fail "MLX Whisper runtime import/check failed"
  fi
else
  fail "Python venv not found at ${PYTHON_BIN}"
fi

# 5. Vite Frontend check (informational if stopped, pass if serving)
if curl -fsS "http://127.0.0.1:5173" >/dev/null 2>&1; then
  pass "Vite frontend is reachable at http://localhost:5173"
else
  fail "Vite frontend is not reachable at http://localhost:5173"
fi

if [[ "${failures}" -gt 0 ]]; then
  echo "==> Health check FAILED (${failures} check(s) failed)." >&2
  exit 1
fi

echo "==> All health checks PASSED."
