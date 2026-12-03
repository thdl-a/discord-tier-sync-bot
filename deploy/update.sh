#!/usr/bin/env bash
# Pull the latest code and restart the bot. Run from the repo folder: ./deploy/update.sh
set -euo pipefail

cd "$(dirname "$0")/.."
git pull --ff-only
.venv/bin/pip install -r requirements.txt
sudo systemctl restart elc-bot
sudo systemctl --no-pager status elc-bot | head -5
