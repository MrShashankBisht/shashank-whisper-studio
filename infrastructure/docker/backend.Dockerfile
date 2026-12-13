# syntax=docker/dockerfile:1.7

FROM python:3.12-slim AS builder
WORKDIR /build

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

RUN apt-get update && apt-get install -y --no-install-recommends \
      build-essential \
      libpq-dev \
    && rm -rf /var/lib/apt/lists/*

RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}"

COPY backend/requirements.txt ./requirements.txt
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install --upgrade pip setuptools wheel && \
    pip install -r requirements.txt

FROM python:3.12-slim AS runtime
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}" \
    PYTHONPATH="/app" \
    FFMPEG_PATH="ffmpeg" \
    FFPROBE_PATH="ffprobe"

RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg \
      libsndfile1 \
      libgomp1 \
      curl \
      tini \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -r -g 10001 appuser && \
    useradd -r -u 10001 -g appuser -m -d /home/appuser appuser

COPY --from=builder /opt/venv /opt/venv
COPY pyproject.toml ./pyproject.toml
COPY backend ./backend
COPY examples ./examples

RUN mkdir -p /app/storage/originals \
             /app/storage/extracted_audio \
             /app/storage/transcripts \
             /app/storage/exports \
             /app/storage/temporary/hf_cache \
             /app/storage/logs && \
    chown -R appuser:appuser /app

USER appuser
EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=20s --retries=3 \
  CMD curl -fsS http://127.0.0.1:8000/api/v1/health || exit 1

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips=*"]
