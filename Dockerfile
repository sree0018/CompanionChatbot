# syntax=docker/dockerfile:1
# A Dockerfile is the *recipe* for an image. Each instruction creates a cached layer.

# Start from an official image that already contains Python 3.12 on a slim Debian.
FROM python:3.12-slim

# PYTHONUNBUFFERED: print logs immediately (so `docker logs` shows them live)
# PYTHONDONTWRITEBYTECODE: don't litter the image with .pyc files
# NLTK_DATA: where the language data lives. BIND/WORKER_TMP_DIR: read by deploy/gunicorn.conf.py
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    NLTK_DATA=/opt/nltk_data \
    BIND=0.0.0.0:8000 \
    WORKER_TMP_DIR=/dev/shm

WORKDIR /app

# Layer-caching trick: copy ONLY requirements first. Packages change rarely, code changes
# constantly. As long as requirements.txt is unchanged, Docker reuses the cached (slow) pip layer.
COPY requirements.txt .
RUN pip install -r requirements.txt

# Download NLTK data at *build* time so the running container needs no setup.
COPY scripts/setup_nltk.py scripts/setup_nltk.py
RUN mkdir -p "$NLTK_DATA" && python scripts/setup_nltk.py

# Now the app code (see .dockerignore for what is left out, notably .env secrets).
COPY . .

# Don't run as root inside the container: if the app is ever exploited, the attacker is an
# unprivileged user.
RUN useradd --system --uid 10001 --no-create-home app
USER app

# Documentation only: the app listens on 8000 inside the container.
EXPOSE 8000

# Docker runs this every 30 s. "unhealthy" containers show up in `docker ps`.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

CMD ["gunicorn", "-c", "deploy/gunicorn.conf.py", "app:app"]
