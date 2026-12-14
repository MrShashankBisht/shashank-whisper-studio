#!/usr/bin/env bash
set -euo pipefail

# Idempotent, health-gated, rollback-safe deployment script for Whisper Studio.
# Usage: scripts/deploy.sh <dev|staging|prod> [commit_sha]

ENVIRONMENT_RAW="${1:-}"
TARGET_SHA="${2:-}"

if [[ -z "${ENVIRONMENT_RAW}" ]]; then
  echo "Usage: $0 <dev|staging|prod> [commit_sha]" >&2
  exit 2
fi

case "${ENVIRONMENT_RAW}" in
  dev|development)
    ENV_NAME="dev"
    BRANCH="development"
    COMPOSE_PROJECT_NAME="whisper-dev"
    HOST_FRONTEND_PORT="8101"
    HOST_API_PORT="8201"
    VITE_BASE_PATH="/whisper-dev/"
    VITE_API_BASE_URL="/whisper-dev/api/v1"
    ;;
  staging)
    ENV_NAME="staging"
    BRANCH="staging"
    COMPOSE_PROJECT_NAME="whisper-staging"
    HOST_FRONTEND_PORT="8102"
    HOST_API_PORT="8202"
    VITE_BASE_PATH="/whisper-staging/"
    VITE_API_BASE_URL="/whisper-staging/api/v1"
    ;;
  prod|production|main)
    ENV_NAME="prod"
    BRANCH="main"
    COMPOSE_PROJECT_NAME="whisper-prod"
    HOST_FRONTEND_PORT="8103"
    HOST_API_PORT="8203"
    VITE_BASE_PATH="/whisper/"
    VITE_API_BASE_URL="/whisper/api/v1"
    ;;
  *)
    echo "Unknown environment '${ENVIRONMENT_RAW}'. Expected dev|staging|prod." >&2
    exit 2
    ;;
esac

DEPLOY_BASE_DIR="${DEPLOY_BASE_DIR:-${HOME}/deployments/whisper-studio}"
APP_DIR="${DEPLOY_BASE_DIR}/${ENV_NAME}"
COMPOSE_FILE="infrastructure/docker/docker-compose.prod.yml"

if [[ ! -d "${APP_DIR}/.git" ]]; then
  echo "Error: Deployment directory '${APP_DIR}' is not initialized as a Git repo." >&2
  exit 1
fi

cd "${APP_DIR}"

if [[ ! -f ".env" ]]; then
  echo "Error: Missing '${APP_DIR}/.env'. Create it manually (chmod 600) before deploying." >&2
  exit 1
fi
chmod 600 .env

# Load environment variables while preserving script defaults
set -a
# shellcheck disable=SC1091
source .env
set +a

export COMPOSE_PROJECT_NAME="${COMPOSE_PROJECT_NAME}"
export HOST_FRONTEND_PORT="${HOST_FRONTEND_PORT}"
export HOST_API_PORT="${HOST_API_PORT}"
export VITE_BASE_PATH="${VITE_BASE_PATH}"
export VITE_API_BASE_URL="${VITE_API_BASE_URL}"
if [[ -z "${DOCKER_GATEWAY_IP:-}" ]]; then
  DOCKER_GATEWAY_IP="$(docker network inspect bridge --format '{{(index .IPAM.Config 0).Gateway}}' 2>/dev/null || true)"
  DOCKER_GATEWAY_IP="${DOCKER_GATEWAY_IP:-172.17.0.1}"
fi
export DOCKER_GATEWAY_IP
export DOCKER_BUILDKIT=1
export COMPOSE_DOCKER_CLI_BUILD=1

compose() {
  docker compose -p "${COMPOSE_PROJECT_NAME}" -f "${COMPOSE_FILE}" "$@"
}

PREV_SHA="$(git rev-parse HEAD)"
echo "==> [${ENV_NAME}] Starting deployment (previous SHA: ${PREV_SHA})"

# Record previous running image tag if tracked
PREV_STATE_FILE="${APP_DIR}/.last_good_sha"
if [[ -f "${PREV_STATE_FILE}" ]]; then
  ROLLBACK_SHA="$(cat "${PREV_STATE_FILE}")"
else
  ROLLBACK_SHA="${PREV_SHA}"
fi

# Fetch & checkout target commit
git fetch origin "${BRANCH}" --prune
if [[ -n "${TARGET_SHA}" ]]; then
  git checkout --force "${BRANCH}"
  git reset --hard "${TARGET_SHA}"
else
  git checkout --force "${BRANCH}"
  git reset --hard "origin/${BRANCH}"
fi

NEW_SHA="$(git rev-parse --short HEAD)"
export IMAGE_TAG="${NEW_SHA}"
echo "==> [${ENV_NAME}] Deploying branch '${BRANCH}' at SHA ${NEW_SHA}"

rollback() {
  echo "!! [${ENV_NAME}] Deployment failed; rolling back to ${ROLLBACK_SHA}..." >&2
  compose logs --tail=80 backend worker frontend || true
  git reset --hard "${ROLLBACK_SHA}"
  export IMAGE_TAG="$(git rev-parse --short HEAD)"
  compose build
  compose up -d --remove-orphans
  echo "!! [${ENV_NAME}] Rollback complete to ${IMAGE_TAG}." >&2
}

# Build images with BuildKit cache
compose build

# Ensure Postgres & Redis are healthy before running migrations
compose up -d postgres redis
echo "==> [${ENV_NAME}] Waiting for PostgreSQL and Redis healthchecks..."
for i in $(seq 1 30); do
  PG_OK="$(docker inspect -f '{{.State.Health.Status}}' "$(compose ps -q postgres)" 2>/dev/null || echo "starting")"
  RD_OK="$(docker inspect -f '{{.State.Health.Status}}' "$(compose ps -q redis)" 2>/dev/null || echo "starting")"
  if [[ "${PG_OK}" == "healthy" && "${RD_OK}" == "healthy" ]]; then
    break
  fi
  if [[ "${i}" -eq 30 ]]; then
    echo "Error: Postgres/Redis failed to become healthy." >&2
    rollback
    exit 1
  fi
  sleep 2
done

# Pre-cutover DB safety backup (best-effort if schema already exists)
mkdir -p "${APP_DIR}/backups"
BACKUP_FILE="${APP_DIR}/backups/pre_deploy_${ENV_NAME}_${NEW_SHA}_$(date -u +%Y%m%dT%H%M%SZ).sql.gz"
if compose exec -T postgres pg_dump -U "${POSTGRES_USER:-whisper_studio}" "${POSTGRES_DB:-whisper_studio}" 2>/dev/null | gzip > "${BACKUP_FILE}"; then
  chmod 600 "${BACKUP_FILE}"
  # Keep only latest 10 pre-deploy backups per environment
  ls -1t "${APP_DIR}/backups"/pre_deploy_*.sql.gz 2>/dev/null | tail -n +11 | xargs -r rm -f
else
  rm -f "${BACKUP_FILE}"
fi

# Run Alembic migrations before traffic cutover
echo "==> [${ENV_NAME}] Running Alembic migrations..."
if ! compose run --rm --no-deps backend alembic -c backend/alembic.ini upgrade head; then
  echo "Error: Alembic migration failed." >&2
  rollback
  exit 1
fi

# Recreate application services
echo "==> [${ENV_NAME}] Recreating backend, worker, and frontend services..."
if ! compose up -d --remove-orphans; then
  echo "Error: docker compose up failed." >&2
  rollback
  exit 1
fi

# Health gate: verify API liveness, readiness, and frontend HTTP 200
API_HEALTH_URL="http://127.0.0.1:${HOST_API_PORT}/api/v1/health"
API_READY_URL="http://127.0.0.1:${HOST_API_PORT}/api/v1/health/ready"
FRONTEND_URL_LOCAL="http://127.0.0.1:${HOST_FRONTEND_PORT}${VITE_BASE_PATH}"

echo "==> [${ENV_NAME}] Waiting for health gate..."
HEALTH_OK=0
for i in $(seq 1 45); do
  if curl -fsS --max-time 3 "${API_HEALTH_URL}" >/dev/null 2>&1 \
    && curl -fsS --max-time 5 "${API_READY_URL}" >/dev/null 2>&1 \
    && curl -fsS --max-time 3 "${FRONTEND_URL_LOCAL}" >/dev/null 2>&1; then
    HEALTH_OK=1
    break
  fi
  sleep 2
done

if [[ "${HEALTH_OK}" -ne 1 ]]; then
  echo "Error: Health gate timed out for ${ENV_NAME}." >&2
  compose ps
  rollback
  exit 1
fi

git rev-parse HEAD > "${PREV_STATE_FILE}"

# Clean up dangling images older than 7 days
docker image prune -f --filter "until=168h" >/dev/null 2>&1 || true

echo "==> [${ENV_NAME}] Deployment succeeded at SHA ${NEW_SHA}"
compose ps
