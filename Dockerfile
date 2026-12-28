# Backend (FastAPI) image.
# Build from the project folder:   docker build -t translator-api .
# Run:  docker run -p 8000:8000 --env-file backend/.env translator-api
# Secrets (.env) are never copied into the image: pass them when the container starts.

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DATA_DIR=/app/data \
    PORT=8000 \
    WEB_CONCURRENCY=1 \
    FORWARDED_ALLOW_IPS="*"

WORKDIR /app

# Libraries first: this layer is reused while only the code changes.
# (PyMuPDF ships the Noto fonts used to write Hindi, Marathi and other scripts.)
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY backend/ ./backend/

# Run as a normal user; saved files (when Blob Storage is not configured) go to /app/data
RUN useradd --create-home --uid 1000 app \
    && mkdir -p /app/data \
    && chown -R app:app /app
# a number, not a name: hosts that require "not root" (Kubernetes, Azure) can check it
USER 1000:1000

WORKDIR /app/backend
EXPOSE 8000

# Healthy = ready to serve: the database answers and Azure is configured (/api/health/ready
# returns 503 otherwise). /api/health/live is the lighter "process is running" check.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen('http://127.0.0.1:' + os.environ.get('PORT', '8000') + '/api/health/ready', timeout=4)"]

# One process per container by default: PDF work runs one at a time per process, and
# picture work needs memory. Scale with more containers, or raise WEB_CONCURRENCY.
# Client addresses are taken from the proxy's X-Forwarded-For header (nginx in front).
# If this port is ever exposed without a proxy, set FORWARDED_ALLOW_IPS to the proxy's
# address so clients cannot fake their IP (uvicorn reads it from the environment).
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port \"$PORT\" --workers \"$WEB_CONCURRENCY\" --proxy-headers"]
