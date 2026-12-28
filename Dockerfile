# syntax=docker/dockerfile:1
# A Dockerfile is the *recipe* for an image. Each instruction creates a cached layer.

# Start from an official image that already contains Python 3.12 on a slim Debian.
FROM python:3.12-slim

# PYTHONUNBUFFERED: print logs immediately (so `docker logs` shows them live)
# PYTHONDONTWRITEBYTECODE: don't litter the image with .pyc files
# NLTK_DATA: where the language data for the offline classifier lives
# FORWARDED_ALLOW_IPS: trust the X-Forwarded-* headers set by the hosting platform's reverse proxy. Only safe when
# the container is reachable through that proxy alone (never publish its port directly to the internet).
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    NLTK_DATA=/opt/nltk_data \
    FORWARDED_ALLOW_IPS=*

WORKDIR /app

# Layer-caching trick: copy ONLY requirements first. Packages change rarely, code changes
# constantly. As long as requirements.txt is unchanged, Docker reuses the cached (slow) pip layer.
COPY requirements.txt .
RUN pip install -r requirements.txt

# Download NLTK data at *build* time so the running container needs no setup.
COPY scripts/setup_nltk.py scripts/setup_nltk.py
RUN mkdir -p "$NLTK_DATA" && python scripts/setup_nltk.py

# Download the emotion model (125 MB) at build time: pinned to an exact revision and checked against a SHA-256,
# so the running container needs no setup and the build can't silently pick up different files.
# This is its own layer, so it is only repeated when the script changes.
COPY scripts/download_emotion_model.py scripts/download_emotion_model.py
RUN python scripts/download_emotion_model.py

# Now the app code (see .dockerignore for what is left out, notably .env secrets).
COPY . .

# Don't run as root inside the container: if the app is ever exploited, the attacker is an
# unprivileged user.
RUN useradd --system --uid 10001 --no-create-home app
USER app

# Documentation only: the app listens on 8000 inside the container.
EXPOSE 8000

# Docker runs this every 30 s. "unhealthy" containers show up in `docker ps`.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)"

# One process on purpose: the app is async (many chats wait on Gemini at once), and the in-memory
# rate limiter counts correctly only with a single process.
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000"]
