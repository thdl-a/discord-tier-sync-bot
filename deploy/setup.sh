#!/usr/bin/env bash
# One-time setup on a fresh Debian/Ubuntu VM. Run from the repo folder: ./deploy/setup.sh
set -euo pipefail

DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$DIR"

sudo apt-get update -y
sudo apt-get install -y python3 python3-venv git

python3 -m venv .venv
.venv/bin/pip install --upgrade pip
.venv/bin/pip install -r requirements.txt

if [ ! -f .env ]; then
  echo "No .env found. Copy your .env into $DIR, then re-run this script." >&2
  exit 1
fi
chmod 600 .env

sed -e "s|__USER__|$USER|g" -e "s|__DIR__|$DIR|g" deploy/elc-bot.service \
  | sudo tee /etc/systemd/system/elc-bot.service > /dev/null
sudo systemctl daemon-reload
sudo systemctl enable --now elc-bot

echo "Done. Check it with: sudo systemctl status elc-bot   (logs: journalctl -u elc-bot -f)"
