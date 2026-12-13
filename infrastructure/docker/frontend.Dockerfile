# syntax=docker/dockerfile:1.7

FROM node:22-alpine AS builder
WORKDIR /app

COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci

COPY frontend/ ./

ARG VITE_BASE_PATH=/whisper/
ARG VITE_API_BASE_URL=/whisper/api/v1
ENV VITE_BASE_PATH=${VITE_BASE_PATH}
ENV VITE_API_BASE_URL=${VITE_API_BASE_URL}

RUN npm run build

FROM nginxinc/nginx-unprivileged:1.27-alpine AS runtime

ARG VITE_BASE_PATH=/whisper/

USER root
RUN set -eux; \
    CLEAN_BASE="/$(echo "${VITE_BASE_PATH}" | sed 's:^/*::; s:/*$::')"; \
    if [ "${CLEAN_BASE}" = "/" ]; then \
      BASE_PATH="/"; \
      TARGET_DIR="/usr/share/nginx/html"; \
      ASSETS_LOC="/assets/"; \
      REDIR_BLOCK=""; \
    else \
      BASE_PATH="${CLEAN_BASE}/"; \
      TARGET_DIR="/usr/share/nginx/html${CLEAN_BASE}"; \
      ASSETS_LOC="${BASE_PATH}assets/"; \
      REDIR_BLOCK="location = ${CLEAN_BASE} { return 301 ${BASE_PATH}; }"; \
    fi; \
    rm -rf /usr/share/nginx/html/*; \
    mkdir -p "${TARGET_DIR}"; \
    cat <<EOF > /etc/nginx/conf.d/default.conf
server {
    listen 8080;
    server_name _;
    root /usr/share/nginx/html;
    index index.html;

    gzip on;
    gzip_vary on;
    gzip_min_length 256;
    gzip_types text/plain text/css application/json application/javascript text/xml application/xml text/javascript image/svg+xml;

    location = /healthz {
        access_log off;
        default_type text/plain;
        return 200 "ok\n";
    }

    location ^~ ${ASSETS_LOC} {
        expires 1y;
        add_header Cache-Control "public, immutable";
        try_files \$uri =404;
    }

    ${REDIR_BLOCK}

    location ${BASE_PATH} {
        try_files \$uri \$uri/ ${BASE_PATH}index.html;
    }
}
EOF

COPY --from=builder /app/dist /tmp/dist
RUN set -eux; \
    CLEAN_BASE="/$(echo "${VITE_BASE_PATH}" | sed 's:^/*::; s:/*$::')"; \
    if [ "${CLEAN_BASE}" = "/" ]; then \
      TARGET_DIR="/usr/share/nginx/html"; \
    else \
      TARGET_DIR="/usr/share/nginx/html${CLEAN_BASE}"; \
    fi; \
    cp -a /tmp/dist/. "${TARGET_DIR}/"; \
    rm -rf /tmp/dist; \
    chown -R 101:101 /usr/share/nginx/html /etc/nginx/conf.d/default.conf

USER 101
EXPOSE 8080

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD wget -qO- http://127.0.0.1:8080/healthz || exit 1
