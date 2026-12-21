#!/usr/bin/env bash
# Deploy new code on the server (run from anywhere):  bash /opt/companion/deploy/docker-update.sh
set -euo pipefail
cd /opt/companion
git pull --ff-only
docker compose up -d --build      # rebuilds only the layers that changed, recreates only changed containers
docker image prune -f             # delete old, unused image layers so the disk doesn't fill up
docker compose ps
