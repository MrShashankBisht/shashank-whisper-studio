#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
export PATH="/opt/homebrew/bin:${HOME}/.local/bin:${PATH}"

PID_DIR="${PROJECT_ROOT}/storage/logs/pids"

stop_pid_file() {
  local name="$1"
  local pid_file="${PID_DIR}/${name}.pid"
  local timeout_sec="${2:-15}"

  if [[ ! -f "${pid_file}" ]]; then
    return 0
  fi

  local pid
  pid="$(tr -d '[:space:]' < "${pid_file}")"
  rm -f "${pid_file}"

  if [[ -z "${pid}" ]] || ! kill -0 "${pid}" 2>/dev/null; then
    echo "  [ok] ${name} was not running (cleaned stale PID file)"
    return 0
  fi

  echo "==> Stopping ${name} (PID ${pid})..."
  # Gracefully terminate children first (e.g. npm -> vite), then parent
  pkill -TERM -P "${pid}" 2>/dev/null || true
  kill -TERM "${pid}" 2>/dev/null || true

  local waited=0
  while kill -0 "${pid}" 2>/dev/null && [[ "${waited}" -lt "${timeout_sec}" ]]; do
    sleep 1
    waited=$((waited + 1))
  done

  if kill -0 "${pid}" 2>/dev/null; then
    echo "  [warn] ${name} (PID ${pid}) did not exit within ${timeout_sec}s; sending SIGKILL..."
    pkill -KILL -P "${pid}" 2>/dev/null || true
    kill -KILL "${pid}" 2>/dev/null || true
  else
    echo "  [ok] ${name} stopped gracefully"
  fi
}

echo "==> Stopping Whisper Studio native processes..."
stop_pid_file "frontend" 10
stop_pid_file "worker" 20
stop_pid_file "backend" 15

# Clean up any orphaned project-scoped native processes if PID files were absent
pkill -TERM -f "${PROJECT_ROOT}/backend/.venv/bin/uvicorn backend.app.main:app" 2>/dev/null || true
pkill -TERM -f "${PROJECT_ROOT}/backend/.venv/bin/celery -A backend.app.workers.celery_app:celery_app" 2>/dev/null || true

if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
  echo "==> Stopping Docker Compose services (postgres, redis)..."
  docker compose -f "${PROJECT_ROOT}/docker-compose.yml" stop
  echo "  [ok] Docker Compose services stopped (persistent volumes preserved)"
else
  echo "  [skip] Docker daemon is not running; skipping docker compose stop"
fi

echo "==> Stop sequence complete."
