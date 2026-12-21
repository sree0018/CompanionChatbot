"""Gunicorn settings. Gunicorn is the production web server that runs the Flask app.

Flask's built-in server (app.run) is for development only: it handles one request at a time
and isn't hardened. Gunicorn runs several worker processes so requests are served in parallel,
and restarts any worker that crashes.
"""
import os

# Without Docker: only reachable from this machine; Nginx is the public front door.
# In Docker the Dockerfile sets BIND=0.0.0.0:8000 so the proxy *container* can reach it
# (the port is still not published to the internet; see docker-compose.yml).
bind = os.environ.get("BIND", "127.0.0.1:8000")
worker_tmp_dir = os.environ.get("WORKER_TMP_DIR")  # Docker sets /dev/shm (RAM-backed; avoids slow-disk heartbeats)
workers = 1               # one process: a warmed-up worker measured ~340 MB (NLTK data), so more workers eat RAM fast.
                          # Also keeps the in-memory rate limiter accurate (every request is counted in one place).
threads = 4               # 4 requests at once. The app mostly waits on Gemini (network), which threads handle well.
                          # Need more capacity later? Raise workers to 2 on a bigger instance.
timeout = 60              # kill a request that hangs > 60 s (Gemini calls time out at 20 s)
accesslog = "-"           # logs go to stdout -> systemd -> `journalctl -u companion`
errorlog = "-"
