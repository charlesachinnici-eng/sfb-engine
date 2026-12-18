FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8000 \
    SFB_DB_PATH=/var/lib/sfb/sfb_matches.db

WORKDIR /app

# Install Python dependencies first for layer caching
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application source
COPY engine/ ./engine/
COPY server/ ./server/
COPY web/ ./web/
COPY data/ ./data/

# Create non-root user and writable persistence directories
RUN useradd --create-home --shell /bin/bash sfb \
    && mkdir -p /var/lib/sfb /app/data/ships /app/data/scenarios \
    && chown -R sfb:sfb /app /var/lib/sfb

USER sfb

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8000\")}/health', timeout=3)"

CMD ["sh", "-c", "exec uvicorn server.main:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers --forwarded-allow-ips='*'"]