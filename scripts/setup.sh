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

SKIP_MIGRATIONS=false
for arg in "$@"; do
  case "${arg}" in
    --skip-migrations)
      SKIP_MIGRATIONS=true
      ;;
    -h|--help)
      echo "Usage: ./scripts/setup.sh [--skip-migrations]"
      echo "  Creates Python 3.12 venv via uv, installs backend & frontend deps, and runs Alembic migrations."
      exit 0
      ;;
    *)
      echo "Unknown option: ${arg}" >&2
      exit 1
      ;;
  esac
done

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

echo "==> Whisper Studio Setup (${PROJECT_ROOT})"

# 1. Verify required host toolchain
PYTHON312_BIN="/opt/homebrew/bin/python3.12"
if [[ ! -x "${PYTHON312_BIN}" ]]; then
  PYTHON312_BIN="$(command -v python3.12 || true)"
fi
if [[ -z "${PYTHON312_BIN}" || ! -x "${PYTHON312_BIN}" ]]; then
  echo "Error: Python 3.12 is required at /opt/homebrew/bin/python3.12 (never modify system Python)." >&2
  exit 1
fi

for cmd in uv ffmpeg ffprobe node npm docker; do
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "Error: Required tool '${cmd}' not found in PATH." >&2
    exit 1
  fi
done

echo "  [ok] Python: $(${PYTHON312_BIN} --version)"
echo "  [ok] uv: $(uv --version)"
echo "  [ok] FFmpeg: $(ffmpeg -version | head -n 1)"
echo "  [ok] Node/npm: $(node --version) / npm $(npm --version)"

# 2. Environment file & runtime directories
cd "${PROJECT_ROOT}"
if [[ ! -f "${PROJECT_ROOT}/.env" ]]; then
  cp "${PROJECT_ROOT}/.env.example" "${PROJECT_ROOT}/.env"
  echo "  [ok] Created .env from .env.example (review secrets before production use)"
else
  echo "  [ok] Existing .env preserved"
fi
load_env "${PROJECT_ROOT}/.env"

mkdir -p \
  "${PROJECT_ROOT}/storage/originals" \
  "${PROJECT_ROOT}/storage/extracted_audio" \
  "${PROJECT_ROOT}/storage/transcripts" \
  "${PROJECT_ROOT}/storage/exports" \
  "${PROJECT_ROOT}/storage/temporary/hf_cache" \
  "${PROJECT_ROOT}/storage/logs/pids" \
  "${PROJECT_ROOT}/storage/backups"
echo "  [ok] Verified storage directories"

# 3. Python 3.12 virtualenv via uv & backend dependencies
EXPECTED_VENV_PYTHON="${PROJECT_ROOT}/backend/.venv/bin/python"
if [[ -f "${PROJECT_ROOT}/backend/.venv/bin/uvicorn" ]] && ! head -n 1 "${PROJECT_ROOT}/backend/.venv/bin/uvicorn" | grep -qF "${EXPECTED_VENV_PYTHON}"; then
  echo "==> Detected relocated project directory; recreating backend/.venv..."
  rm -rf "${PROJECT_ROOT}/backend/.venv"
fi

if [[ ! -x "${EXPECTED_VENV_PYTHON}" ]]; then
  echo "==> Creating Python 3.12 virtual environment at backend/.venv..."
  uv venv --python "${PYTHON312_BIN}" "${PROJECT_ROOT}/backend/.venv"
else
  echo "  [ok] Existing backend/.venv found ($("${EXPECTED_VENV_PYTHON}" --version))"
fi

echo "==> Installing backend dependencies from backend/requirements.txt..."
uv pip install --python "${EXPECTED_VENV_PYTHON}" -r "${PROJECT_ROOT}/backend/requirements.txt"

# 4. Frontend dependencies
echo "==> Installing frontend dependencies..."
if [[ -f "${PROJECT_ROOT}/frontend/package-lock.json" ]]; then
  npm --prefix "${PROJECT_ROOT}/frontend" ci
else
  npm --prefix "${PROJECT_ROOT}/frontend" install
fi

# 5. Database migrations (requires Docker PostgreSQL on port 5433)
if [[ "${SKIP_MIGRATIONS}" == "true" ]]; then
  echo "  [skip] Skipped Alembic migrations (--skip-migrations)."
  exit 0
fi

if ! docker info >/dev/null 2>&1; then
  echo "Error: Docker daemon is not running; cannot start PostgreSQL (5433) for Alembic migrations." >&2
  echo "Start Docker Desktop / OrbStack and run: ./scripts/setup.sh (or ./scripts/start.sh)." >&2
  exit 1
fi

echo "==> Starting PostgreSQL (5433) and Redis (6379) via Docker Compose..."
docker compose -f "${PROJECT_ROOT}/docker-compose.yml" up -d postgres redis

echo "==> Waiting for PostgreSQL healthcheck on port ${POSTGRES_PORT:-5433}..."
for attempt in $(seq 1 30); do
  if docker compose -f "${PROJECT_ROOT}/docker-compose.yml" exec -T postgres \
    pg_isready -U "${POSTGRES_USER:-whisper_studio}" -d "${POSTGRES_DB:-whisper_studio}" >/dev/null 2>&1; then
    break
  fi
  if [[ "${attempt}" -eq 30 ]]; then
    echo "Error: PostgreSQL did not become ready within 60s." >&2
    exit 1
  fi
  sleep 2
done

echo "==> Running Alembic database migrations..."
"${EXPECTED_VENV_PYTHON}" -m alembic -c "${PROJECT_ROOT}/backend/alembic.ini" upgrade head
echo "==> Setup complete."
