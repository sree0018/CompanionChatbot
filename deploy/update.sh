#!/usr/bin/env bash
# Deploy new code on the server:  sudo bash /opt/companion/deploy/update.sh
set -euo pipefail
cd /opt/companion
sudo -u companion git pull --ff-only
sudo -u companion .venv/bin/pip install -q -r requirements.txt
systemctl restart companion
sleep 2
curl -fsS http://127.0.0.1:8000/health && echo " <- app is healthy"
