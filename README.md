# Companion

A supportive chat companion. A small neural network recognises what the user is talking about
(345 topics such as anxiety, loneliness or sleep), and Google Gemini turns that into a warm,
context-aware reply. If Gemini is unavailable, the built-in canned responses are used instead.
Messages that suggest the user may be in danger skip the AI and show helplines.

Companion is **not** a therapist or a crisis service.

## Run locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/setup_nltk.py            # one-time language data download
cp .env.example .env                    # then edit .env
python app.py                           # http://127.0.0.1:5000
```

Quickest start without MongoDB: set `USE_MEMORY_DB=1` and any `SECRET_KEY` in `.env`
(data is lost on restart). Without `GEMINI_API_KEY` you get the canned replies only.

Run the tests: `pytest`

## Layout

```
app.py                 entry point (gunicorn "app:app")
companion/             the application
  nlp.py               intent classifier (numpy; no TensorFlow needed)
  llm.py               Gemini wrapper (google-genai SDK) with graceful fallback
  safety.py            crisis detection + helpline message
  storage.py           MongoDB: users (hashed passwords) and chat history
  routes.py            pages + JSON API, CSRF protection, rate limits
data/                  model weights, vocabulary, intents (chatbot_model.h5 = original Keras model, kept for reference)
templates/, static/    frontend
Dockerfile             recipe for the app image
docker-compose.yml     app container + Caddy (automatic HTTPS) container
deploy/                gunicorn config, Caddyfile, update scripts (+ systemd/nginx files for the manual route)
scripts/               export_model.py (Keras -> numpy), setup_nltk.py
tests/                 pytest suite
.github/workflows/     CI: tests, then builds the Docker image and checks /health
DEPLOYMENT.md          step-by-step guide: AWS EC2 + Docker, with the concepts explained
docs/MANUAL_DEPLOYMENT.md   the same deployment without Docker (Nginx + systemd), for comparison
```

## Deploying

See [DEPLOYMENT.md](DEPLOYMENT.md). Quick Docker check on your own machine:

```bash
docker build -t companion .
```
