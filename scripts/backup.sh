#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
export PATH="/opt/homebrew/bin:${HOME}/.local/bin:${PATH}"

INCLUDE_MEDIA=false
OUTPUT_ROOT="${PROJECT_ROOT}/storage/backups"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --include-media)
      INCLUDE_MEDIA=true
      shift
      ;;
    --output-dir)
      OUTPUT_ROOT="$2"
      shift 2
      ;;
    -h|--help)
      echo "Usage: ./scripts/backup.sh [--include-media] [--output-dir PATH]"
      echo "  Dumps PostgreSQL (port 5433) and archives storage metadata (transcripts, exports, SHA-256 inventory)."
      echo "  Pass --include-media to also archive storage/originals and storage/extracted_audio."
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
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

load_env "${PROJECT_ROOT}/.env"

TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_DIR="${OUTPUT_ROOT}/whisper_studio_${TIMESTAMP}"
mkdir -p "${BACKUP_DIR}"

PG_USER="${POSTGRES_USER:-whisper_studio}"
PG_DB="${POSTGRES_DB:-whisper_studio}"
PG_HOST="${POSTGRES_HOST:-127.0.0.1}"
PG_PORT="${POSTGRES_PORT:-5433}"

echo "==> Creating Whisper Studio backup in ${BACKUP_DIR}"

# 1. PostgreSQL Dump (custom format + compressed plain SQL)
if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1 && \
  docker compose -f "${PROJECT_ROOT}/docker-compose.yml" ps --status running postgres 2>/dev/null | grep -q "postgres"; then
  echo "==> Dumping PostgreSQL via Docker container (whisper_studio_postgres)..."
  docker compose -f "${PROJECT_ROOT}/docker-compose.yml" exec -T postgres \
    pg_dump -U "${PG_USER}" -d "${PG_DB}" -Fc --no-owner --no-privileges \
    > "${BACKUP_DIR}/postgres_${PG_DB}.dump"
  docker compose -f "${PROJECT_ROOT}/docker-compose.yml" exec -T postgres \
    pg_dump -U "${PG_USER}" -d "${PG_DB}" --clean --if-exists --no-owner --no-privileges \
    | gzip -c > "${BACKUP_DIR}/postgres_${PG_DB}.sql.gz"
elif command -v pg_dump >/dev/null 2>&1; then
  echo "==> Dumping PostgreSQL via local pg_dump (${PG_HOST}:${PG_PORT})..."
  PGPASSWORD="${POSTGRES_PASSWORD:-}" pg_dump \
    -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" -d "${PG_DB}" \
    -Fc --no-owner --no-privileges > "${BACKUP_DIR}/postgres_${PG_DB}.dump"
  PGPASSWORD="${POSTGRES_PASSWORD:-}" pg_dump \
    -h "${PG_HOST}" -p "${PG_PORT}" -U "${PG_USER}" -d "${PG_DB}" \
    --clean --if-exists --no-owner --no-privileges \
    | gzip -c > "${BACKUP_DIR}/postgres_${PG_DB}.sql.gz"
else
  echo "Error: Neither running Docker postgres container nor pg_dump is available." >&2
  exit 1
fi

if [[ ! -s "${BACKUP_DIR}/postgres_${PG_DB}.dump" ]]; then
  echo "Error: PostgreSQL dump file is empty." >&2
  exit 1
fi

# 2. Storage metadata & non-destructive artifacts archive
echo "==> Archiving storage metadata (transcripts, exports, config metadata)..."
TAR_PATHS=()
for rel in "storage/transcripts" "storage/exports" ".env.example" "backend/alembic.ini"; do
  if [[ -e "${PROJECT_ROOT}/${rel}" ]]; then
    TAR_PATHS+=("${rel}")
  fi
done

if [[ "${INCLUDE_MEDIA}" == "true" ]]; then
  for rel in "storage/originals" "storage/extracted_audio"; do
    if [[ -e "${PROJECT_ROOT}/${rel}" ]]; then
      TAR_PATHS+=("${rel}")
    fi
  done
fi

tar -czf "${BACKUP_DIR}/storage_metadata.tar.gz" -C "${PROJECT_ROOT}" "${TAR_PATHS[@]}"

# 3. SHA-256 inventory of immutable original & extracted media files
echo "==> Recording SHA-256 inventory of media storage..."
(
  cd "${PROJECT_ROOT}"
  find storage/originals storage/extracted_audio storage/transcripts storage/exports \
    -type f ! -name ".gitkeep" 2>/dev/null | sort | while IFS= read -r filepath; do
      shasum -a 256 "${filepath}"
    done
) > "${BACKUP_DIR}/storage_files.sha256"

# 4. Backup integrity manifest
(
  cd "${BACKUP_DIR}"
  shasum -a 256 "postgres_${PG_DB}.dump" "postgres_${PG_DB}.sql.gz" "storage_metadata.tar.gz" "storage_files.sha256" \
    > "${BACKUP_DIR}/BACKUP_CHECKSUMS.sha256"
)

cat > "${BACKUP_DIR}/backup_info.json" <<EOF
{
  "created_at_utc": "${TIMESTAMP}",
  "postgres_db": "${PG_DB}",
  "postgres_port": ${PG_PORT},
  "include_media": ${INCLUDE_MEDIA},
  "files": [
    "postgres_${PG_DB}.dump",
    "postgres_${PG_DB}.sql.gz",
    "storage_metadata.tar.gz",
    "storage_files.sha256",
    "BACKUP_CHECKSUMS.sha256"
  ]
}
EOF

echo "==> Backup complete:"
ls -lh "${BACKUP_DIR}"
