# Whisper Studio — Backup & Restore Runbook

## 1. Creating a Backup (`scripts/backup.sh`)

Whisper Studio stores all relational state (users, projects, file registry, jobs, segments, words, overlays, revisions, exports) in **PostgreSQL 16** (Docker port `5433`) and immutable files/artifacts in `./storage/`.

### Standard Metadata + Database Backup
Dumps PostgreSQL (`db.dump` custom binary format + `db.sql.gz`), archives `storage/transcripts/` and `storage/exports/`, and records SHA-256 checksums of all media files in `storage/originals/` and `storage/extracted_audio/`:

```bash
./scripts/backup.sh
```

### Full Backup (Including Original & Extracted Media Files)
Include `storage/originals/` and `storage/extracted_audio/` inside `storage_metadata.tar.gz`:

```bash
./scripts/backup.sh --include-media
```

### Custom Destination Directory
```bash
./scripts/backup.sh --include-media --output-dir /Volumes/ExternalBackup/whisper_studio
```

### Backup Output Contents
Each run writes to `storage/backups/whisper_studio_<UTC_TIMESTAMP>/`:
- `postgres_whisper_studio.dump` — `pg_dump -Fc` binary archive for `pg_restore`
- `postgres_whisper_studio.sql.gz` — gzipped plain SQL dump (`--clean --if-exists`)
- `storage_metadata.tar.gz` — archived transcripts, exports, config template (plus `originals/` and `extracted_audio/` if `--include-media`)
- `storage_files.sha256` — SHA-256 checksums of every file under `storage/` at backup time
- `BACKUP_CHECKSUMS.sha256` — SHA-256 verification sums for the backup artifacts themselves
- `backup_info.json` — UTC timestamp, DB name, port, and options metadata

---

## 2. Verifying a Backup Before Restore

```bash
cd storage/backups/whisper_studio_<UTC_TIMESTAMP>
shasum -a 256 -c BACKUP_CHECKSUMS.sha256
```

All entries must report `OK`.

---

## 3. Full Disaster Recovery Restore Procedure

### Step 1: Stop Running Services
```bash
./scripts/stop.sh
```

### Step 2: Start PostgreSQL Container Only
```bash
docker compose up -d postgres
```
Wait until PostgreSQL is healthy:
```bash
docker compose exec -T postgres pg_isready -U whisper_studio -d whisper_studio
```

### Step 3: Restore PostgreSQL Database
Using the custom-format dump (`postgres_whisper_studio.dump`):
```bash
BACKUP_DIR="storage/backups/whisper_studio_<UTC_TIMESTAMP>"

docker compose exec -T postgres psql -U whisper_studio -d postgres \
  -c "DROP DATABASE IF EXISTS whisper_studio;"
docker compose exec -T postgres psql -U whisper_studio -d postgres \
  -c "CREATE DATABASE whisper_studio OWNER whisper_studio;"

cat "${BACKUP_DIR}/postgres_whisper_studio.dump" | \
  docker compose exec -T postgres pg_restore -U whisper_studio -d whisper_studio --no-owner --no-privileges
```

*(Alternative using plain SQL dump)*:
```bash
gunzip -c "${BACKUP_DIR}/postgres_whisper_studio.sql.gz" | \
  docker compose exec -T postgres psql -U whisper_studio -d whisper_studio
```

### Step 4: Restore Storage Artifacts
```bash
tar -xzf "${BACKUP_DIR}/storage_metadata.tar.gz" -C .
```
If your backup did not use `--include-media`, restore `storage/originals/` from your separate media volume/NAS and verify all restored media checksums:
```bash
shasum -a 256 -c "${BACKUP_DIR}/storage_files.sha256"
```

### Step 5: Apply Any Pending Migrations & Restart Stack
```bash
backend/.venv/bin/alembic -c backend/alembic.ini upgrade head
./scripts/start.sh
./scripts/health.sh
```

### Step 6: Verify File Integrity Through the API
After starting Whisper Studio, you can verify any restored `MediaFile` against its persisted PostgreSQL SHA-256 record:
```bash
curl -sS -X POST "http://127.0.0.1:8000/api/v1/files/${MEDIA_FILE_ID}/verify" \
  -H "Authorization: Bearer ${TOKEN}" | jq .
```
Expected `verification_status`: `"verified"`.
