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
COPY config/ ./config/
COPY main.py ./

# Non-root user for security
RUN adduser --disabled-password --gecos "" appuser && chown -R appuser /app
USER appuser

# Cloud Run expects the PORT env var; default 8080
ENV PORT=8080

EXPOSE 8080

CMD uvicorn src.api.app:app --host 0.0.0.0 --port ${PORT}
