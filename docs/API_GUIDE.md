# Whisper Studio — OpenAPI & REST / SSE API Guide

## 1. Interactive OpenAPI Documentation

When FastAPI is running (`./scripts/start.sh`), interactive API schemas are served natively at:

| Interface | URL | Purpose |
| :--- | :--- | :--- |
| **Swagger UI** | `http://127.0.0.1:8000/docs` | Interactive request/response explorer with Bearer JWT & `X-API-Key` authorization |
| **ReDoc** | `http://127.0.0.1:8000/redoc` | Clean multi-column API reference documentation |
| **OpenAPI JSON** | `http://127.0.0.1:8000/api/v1/openapi.json` | Machine-readable OpenAPI 3.1 specification for client SDK generation |

---

## 2. Authentication & Security Headers

All `/api/v1/*` endpoints (except `/api/v1/health`, `/api/v1/health/ready`, `/api/v1/health/system`, `/api/v1/auth/register`, `/api/v1/auth/login`, `/api/v1/auth/refresh`) require either:

1. **JWT Bearer Token:**
   ```http
   Authorization: Bearer <access_token>
   ```
   Obtain via `POST /api/v1/auth/register` or `POST /api/v1/auth/login`, and rotate via `POST /api/v1/auth/refresh`.
2. **Scoped API Key (`ws_live_...`):**
   ```http
   X-API-Key: ws_live_<secret>
   ```
   Create via `POST /api/v1/auth/api-keys` (raw key is returned once at creation time and stored only as an HMAC-SHA256 hash).

**Rate Limiting & Headers:**
- Every response includes `X-Request-ID`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, and `Referrer-Policy: strict-origin-when-cross-origin`.
- Sliding-window per-IP rate limiting (`RATE_LIMIT_REQUESTS_PER_MINUTE=120`) returns `429 Too Many Requests` with `Retry-After: 60`. Health probes are exempt.

---

## 3. Core Workflow Examples (`curl`)

### 3.1 Register / Login

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/auth/register \
  -H "Content-Type: application/json" \
  -d '{
    "email": "operator@example.com",
    "username": "operator",
    "password": "StrongPassword123!",
    "full_name": "Studio Operator"
  }' | jq .
```

Export the returned `access_token`:
```bash
export TOKEN="<paste_access_token>"
```

### 3.2 Upload Media (Streaming SHA-256 Registry)

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/files/upload \
  -H "Authorization: Bearer ${TOKEN}" \
  -F "file=@benchmarks/english_sample.wav" | jq .
```

- Streams chunks directly to disk without buffering the entire file in RAM.
- Computes SHA-256, records `FileIntegrityRecord`, and flags duplicate digests (`is_duplicate`, `duplicate_of_id`) while assigning a unique `media_file.id` UUID.
- Re-verify stored bytes against expected SHA-256 at any time:
  ```bash
  curl -sS -X POST "http://127.0.0.1:8000/api/v1/files/${MEDIA_FILE_ID}/verify" \
    -H "Authorization: Bearer ${TOKEN}" | jq .
  ```

### 3.3 Submit Transcription Job (with Idempotency Key)

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/transcriptions \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -H "Idempotency-Key: job-demo-001" \
  -d "{
    \"media_file_id\": \"${MEDIA_FILE_ID}\",
    \"model_id\": \"mlx-community/whisper-large-v3-turbo\",
    \"language_mode\": \"auto\",
    \"word_timestamps_enabled\": true,
    \"vad_enabled\": true,
    \"condition_on_previous_text\": false
  }" | jq .
```

### 3.4 Stream Live Job Progress via SSE

```bash
curl -N -H "Authorization: Bearer ${TOKEN}" \
  "http://127.0.0.1:8000/api/v1/transcriptions/${JOB_ID}/events"
```

Events emit live transitions (`queued -> processing -> aligning -> completed` or `failed` / `cancelled`) plus heartbeats.

### 3.5 Non-Destructive Segment Edit & Text Overlay

```bash
# Edit a transcript segment (original_text is preserved, TimelineRevision appended)
curl -sS -X PATCH "http://127.0.0.1:8000/api/v1/segments/${SEGMENT_ID}" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"text": "Updated caption text."}' | jq .

# Add a non-destructive text overlay
curl -sS -X POST "http://127.0.0.1:8000/api/v1/segments/overlays" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d "{
    \"result_id\": \"${RESULT_ID}\",
    \"overlay_type\": \"custom\",
    \"text\": \"Chapter 1\",
    \"start_sec\": 0.0,
    \"end_sec\": 2.5,
    \"style_json\": {\"preset\": \"lower_third\"}
  }" | jq .
```

### 3.6 Generate & Download Exports (`json`, `srt`, `vtt`, `txt`, `csv`, `timeline_json`)

```bash
curl -sS -X POST http://127.0.0.1:8000/api/v1/exports \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Content-Type: application/json" \
  -d "{
    \"result_id\": \"${RESULT_ID}\",
    \"format\": \"timeline_json\",
    \"options_json\": {\"include_overlay_modes\": [\"sentence\", \"word\", \"karaoke\"]}
  }" | jq .

curl -sS -H "Authorization: Bearer ${TOKEN}" \
  "http://127.0.0.1:8000/api/v1/exports/${EXPORT_ID}/download" -o export.timeline.json
```

---

## 4. Complete Endpoint Summary (`/api/v1`)

| Prefix | Endpoints |
| :--- | :--- |
| `/health` | `GET /`, `GET /ready`, `GET /system` |
| `/auth` | `POST /register`, `POST /login`, `POST /refresh`, `GET /me`, `POST /api-keys`, `GET /api-keys`, `DELETE /api-keys/{key_id}` |
| `/projects` | `POST /`, `GET /`, `GET /{project_id}`, `PATCH /{project_id}`, `DELETE /{project_id}` |
| `/files` | `POST /upload`, `GET /`, `GET /{file_id}`, `POST /{file_id}/verify`, `POST /{file_id}/extract-audio`, `GET /{file_id}/download`, `DELETE /{file_id}` |
| `/transcriptions` | `POST /`, `GET /`, `GET /{job_id}`, `POST /{job_id}/cancel`, `POST /{job_id}/retry`, `GET /{job_id}/events` |
| `/segments` | `GET /by-result/{result_id}`, `PATCH /{segment_id}`, `POST /overlays`, `GET /overlays/by-result/{result_id}`, `PATCH /overlays/{overlay_id}`, `DELETE /overlays/{overlay_id}`, `GET /revisions/by-result/{result_id}` |
| `/exports` | `POST /`, `GET /by-result/{result_id}`, `GET /{export_id}/download` |
