# Build the chat widget (widget/ -> static/widget/) in a Node stage; only its
# two output files are copied into the final image, which has no Node (PER-48).
# Keep the Node version in step with widget/package.json "engines" and CI.
FROM node:26-slim AS widget
WORKDIR /build/widget
COPY widget/package.json widget/package-lock.json ./
RUN npm ci
COPY widget/ ./
RUN npm run build

FROM python:3.12-slim

WORKDIR /app

# Install system deps needed by psycopg binary
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Copy dependency manifests first for layer caching
COPY pyproject.toml README.md ./

# Install Python dependencies (no dev extras)
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir .

# Copy application code
COPY src/ ./src/
COPY static/ ./static/
COPY --from=widget /build/static/widget/ ./static/widget/
COPY config/ ./config/
COPY main.py ./

# Non-root user for security
RUN adduser --disabled-password --gecos "" appuser && chown -R appuser /app
USER appuser

# The git commit this image is built from, reported by GET /health (PER-44).
# cloudbuild.yaml passes it from the _BUILD_COMMIT substitution; a plain
# `docker build` without --build-arg reports "unknown". Set late so a new
# commit doesn't invalidate the dependency layers above.
ARG BUILD_COMMIT=unknown
ENV BUILD_COMMIT=${BUILD_COMMIT}

# Cloud Run expects the PORT env var; default 8080
ENV PORT=8080

EXPOSE 8080

# --proxy-headers: honour X-Forwarded-* from a proxy on the forwarded-allow-ips
# list (default 127.0.0.1). /ws builds its own origin from X-Forwarded-Proto
# directly, so the origin check works behind Cloud Run either way.
CMD uvicorn src.api.app:app --host 0.0.0.0 --port ${PORT} --proxy-headers
