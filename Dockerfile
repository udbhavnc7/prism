# Multi-stage production Dockerfile for PRISM (frontend build + FastAPI backend)
FROM node:22-alpine AS web-build
WORKDIR /app/web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web/ ./
COPY LICENSE /app/LICENSE
RUN npm run build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PRISM_STORAGE_DIR=/app/var \
    PRISM_MAX_UPLOAD_MB=100 \
    PRISM_QUERY_MEMORY_LIMIT=1GB \
    PRISM_QUERY_THREADS=2 \
    PRISM_MAX_CONCURRENT_JOBS=4

WORKDIR /app

COPY requirements-runtime.txt ./
RUN pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements-runtime.txt

COPY pyproject.toml README.md LICENSE THIRD_PARTY.md ./
COPY prism/ ./prism/
COPY data/ ./data/
COPY --from=web-build /app/web/dist ./web/dist

RUN pip install --no-deps --no-cache-dir -e . && pip check && \
    useradd --create-home --shell /usr/sbin/nologin prism && \
    install -d -o prism -g prism /app/var

USER prism
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=3)" || exit 1

CMD ["uvicorn", "prism.api:app", "--host", "0.0.0.0", "--port", "8000"]
