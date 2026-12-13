#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
export PATH="/opt/homebrew/bin:${HOME}/.local/bin:${PATH}"

if ! command -v npm >/dev/null 2>&1 && [[ -d "${HOME}/.nvm/versions/node" ]]; then
  NVM_NODE_DIR="$(ls -d "${HOME}/.nvm/versions/node"/v* 2>/dev/null | sort -V | tail -n 1 || true)"
  if [[ -n "${NVM_NODE_DIR}" && -d "${NVM_NODE_DIR}/bin" ]]; then
    export PATH="${NVM_NODE_DIR}/bin:${PATH}"
  fi
fi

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

is_pid_running() {
  local pid_file="$1"
  [[ -f "${pid_file}" ]] || return 1
  local pid
  pid="$(tr -d '[:space:]' < "${pid_file}")"
  [[ -n "${pid}" ]] && kill -0 "${pid}" 2>/dev/null
}

cd "${PROJECT_ROOT}"

if [[ ! -f "${PROJECT_ROOT}/.env" ]]; then
  echo "Error: .env not found. Run ./scripts/setup.sh first." >&2
  exit 1
fi
load_env "${PROJECT_ROOT}/.env"

VENV_BIN="${PROJECT_ROOT}/backend/.venv/bin"
PYTHON_BIN="${VENV_BIN}/python"
if [[ ! -x "${PYTHON_BIN}" ]] || ! "${PYTHON_BIN}" -c "import uvicorn, celery, alembic" >/dev/null 2>&1; then
  echo "Error: backend/.venv is missing required packages. Run ./scripts/setup.sh first." >&2
  exit 1
fi

if [[ ! -d "${PROJECT_ROOT}/frontend/node_modules" ]]; then
  echo "Error: frontend/node_modules not found. Run ./scripts/setup.sh first." >&2
  exit 1
fi

if ! command -v docker >/dev/null 2>&1 || ! docker info >/dev/null 2>&1; then
  echo "Error: Docker daemon is not running." >&2
  echo "Please start Docker Desktop (or OrbStack) and re-run ./scripts/start.sh." >&2
  exit 1
fi

LOG_DIR="${PROJECT_ROOT}/storage/logs"
PID_DIR="${LOG_DIR}/pids"
mkdir -p \
  "${PROJECT_ROOT}/storage/originals" \
  "${PROJECT_ROOT}/storage/extracted_audio" \
  "${PROJECT_ROOT}/storage/transcripts" \
  "${PROJECT_ROOT}/storage/exports" \
  "${PROJECT_ROOT}/storage/temporary/hf_cache" \
  "${LOG_DIR}" \
  "${PID_DIR}"

echo "==> Starting Docker Compose infrastructure (PostgreSQL on 5433, Redis on 6379)..."
docker compose -f "${PROJECT_ROOT}/docker-compose.yml" up -d postgres redis

echo "==> Waiting for PostgreSQL and Redis healthchecks..."
for attempt in $(seq 1 30); do
  pg_ok=false
  redis_ok=false
  if docker compose -f "${PROJECT_ROOT}/docker-compose.yml" exec -T postgres \
    pg_isready -U "${POSTGRES_USER:-whisper_studio}" -d "${POSTGRES_DB:-whisper_studio}" >/dev/null 2>&1; then
    pg_ok=true
  fi
  if docker compose -f "${PROJECT_ROOT}/docker-compose.yml" exec -T redis \
    redis-cli ping 2>/dev/null | grep -q "PONG"; then
    redis_ok=true
  fi
  if [[ "${pg_ok}" == "true" && "${redis_ok}" == "true" ]]; then
    echo "  [ok] PostgreSQL (5433) and Redis (6379) are healthy"
    break
  fi
  if [[ "${attempt}" -eq 30 ]]; then
    echo "Error: Timed out waiting for PostgreSQL/Redis healthchecks." >&2
    exit 1
  fi
  sleep 2
done

echo "==> Applying Alembic migrations..."
"${PYTHON_BIN}" -m alembic -c "${PROJECT_ROOT}/backend/alembic.ini" upgrade head

BACKEND_HOST="${BACKEND_HOST:-127.0.0.1}"
BACKEND_PORT="${BACKEND_PORT:-8000}"

# Start Native FastAPI
if is_pid_running "${PID_DIR}/backend.pid"; then
  echo "  [ok] FastAPI already running (PID $(cat "${PID_DIR}/backend.pid"))"
else
  echo "==> Starting native FastAPI server (${BACKEND_HOST}:${BACKEND_PORT})..."
  nohup "${PYTHON_BIN}" -m uvicorn backend.app.main:app \
    --host "${BACKEND_HOST}" \
    --port "${BACKEND_PORT}" \
    >> "${LOG_DIR}/backend.log" 2>&1 &
  echo $! > "${PID_DIR}/backend.pid"
fi

# Start Native Celery MLX Worker (single model / solo pool)
if is_pid_running "${PID_DIR}/worker.pid"; then
  echo "  [ok] Celery MLX worker already running (PID $(cat "${PID_DIR}/worker.pid"))"
else
  echo "==> Starting native Celery MLX worker (--pool=solo --concurrency=1)..."
  nohup "${PYTHON_BIN}" -m celery -A backend.app.workers.celery_app:celery_app worker \
    --pool="${CELERY_WORKER_POOL:-solo}" \
    --concurrency="${CELERY_WORKER_CONCURRENCY:-1}" \
    --loglevel="${LOG_LEVEL:-INFO}" \
    -n "mlx-worker@%h" \
    >> "${LOG_DIR}/worker.log" 2>&1 &
  echo $! > "${PID_DIR}/worker.pid"
fi

# Start Native Vite Frontend
if is_pid_running "${PID_DIR}/frontend.pid"; then
  echo "  [ok] Vite frontend already running (PID $(cat "${PID_DIR}/frontend.pid"))"
else
  echo "==> Starting native Vite frontend (127.0.0.1:5173)..."
  nohup npm --prefix "${PROJECT_ROOT}/frontend" run dev \
    >> "${LOG_DIR}/frontend.log" 2>&1 &
  echo $! > "${PID_DIR}/frontend.pid"
fi

echo "==> Waiting for FastAPI readiness probe..."
READY_URL="http://${BACKEND_HOST}:${BACKEND_PORT}${API_V1_PREFIX:-/api/v1}/health/ready"
for attempt in $(seq 1 30); do
  if curl -fsS "${READY_URL}" >/dev/null 2>&1; then
    echo "  [ok] FastAPI readiness probe passed: ${READY_URL}"
    break
  fi
  if [[ "${attempt}" -eq 30 ]]; then
    echo "Error: FastAPI failed readiness check at ${READY_URL}. Check ${LOG_DIR}/backend.log" >&2
    exit 1
  fi
  sleep 1
done

echo "==> Waiting for Vite frontend on http://127.0.0.1:5173..."
for attempt in $(seq 1 20); do
  if curl -fsS "http://127.0.0.1:5173" >/dev/null 2>&1; then
    echo "  [ok] Vite frontend is serving at http://localhost:5173"
    break
  fi
  if [[ "${attempt}" -eq 20 ]]; then
    echo "Warning: Vite frontend did not respond on :5173 within 20s. Check ${LOG_DIR}/frontend.log" >&2
  fi
  sleep 1
done

echo ""
echo "Whisper Studio is running:"
echo "  Frontend Dashboard : http://localhost:5173"
echo "  FastAPI OpenAPI    : http://${BACKEND_HOST}:${BACKEND_PORT}/docs"
echo "  Health Readiness   : ${READY_URL}"
echo "  Logs Directory     : ${LOG_DIR}"
