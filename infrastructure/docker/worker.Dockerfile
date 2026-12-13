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
    pip install -r requirements.txt && \
    pip install nvidia-cublas-cu12 "nvidia-cudnn-cu12>=9,<10"

FROM python:3.12-slim AS runtime
WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH="/opt/venv/bin:${PATH}" \
    PYTHONPATH="/app" \
    LD_LIBRARY_PATH="/opt/venv/lib/python3.12/site-packages/nvidia/cublas/lib:/opt/venv/lib/python3.12/site-packages/nvidia/cudnn/lib:/usr/local/nvidia/lib:/usr/local/nvidia/lib64" \
    NVIDIA_VISIBLE_DEVICES="all" \
    NVIDIA_DRIVER_CAPABILITIES="compute,utility" \
    HF_HOME="/app/storage/temporary/hf_cache" \
    FFMPEG_PATH="ffmpeg" \
    FFPROBE_PATH="ffprobe" \
    WHISPER_ENGINE="faster-whisper" \
    FASTER_WHISPER_DEVICE="auto" \
    FASTER_WHISPER_COMPUTE_TYPE="auto"

RUN apt-get update && apt-get install -y --no-install-recommends \
      ffmpeg \
      libsndfile1 \
      libgomp1 \
      tini \
      ca-certificates \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd -r -g 10001 appuser && \
    useradd -r -u 10001 -g appuser -m -d /home/appuser appuser

COPY --from=builder /opt/venv /opt/venv
COPY pyproject.toml ./pyproject.toml
COPY backend ./backend

RUN mkdir -p /app/storage/originals \
             /app/storage/extracted_audio \
             /app/storage/transcripts \
             /app/storage/exports \
             /app/storage/temporary/hf_cache \
             /app/storage/logs && \
    chown -R appuser:appuser /app

USER appuser

HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
  CMD celery -A backend.app.workers.celery_app:celery_app inspect ping --timeout 5 || exit 1

ENTRYPOINT ["/usr/bin/tini", "--"]
CMD ["celery", "-A", "backend.app.workers.celery_app:celery_app", "worker", "--pool=solo", "--concurrency=1", "--loglevel=INFO", "-n", "whisper-worker@%h"]
