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
    FORWARDED_ALLOW_IPS=127.0.0.1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16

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
USER app

WORKDIR /app/backend
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/api/health', timeout=4)"

# FORWARDED_ALLOW_IPS: the proxies whose X-Forwarded-For is believed (private networks by
# default). Never '*': visitors could then fake their address in the audit log and the limits.
# One process per container by default: PDF work runs one at a time per process, and
# picture work needs memory. Scale with more containers, or raise WEB_CONCURRENCY.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --workers ${WEB_CONCURRENCY} --proxy-headers"]
