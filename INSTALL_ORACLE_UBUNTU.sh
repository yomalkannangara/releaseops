#!/usr/bin/env bash
set -euo pipefail
# Run as the Ubuntu login user from the DOD_Oracle_Deployment_v1.2 directory.
if [[ "$(id -u)" == '0' ]]; then echo 'Run as ubuntu, not root.' >&2; exit 1; fi
cd "$(dirname "$0")/.."
APP_DIR="$(pwd)"
echo "Installing app in $APP_DIR"
sudo apt-get update
sudo apt-get install -y python3 python3-venv python3-pip curl ca-certificates
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r requirements.txt
mkdir -p data
chmod 700 data
if [[ ! -f .env ]]; then cp .env.example .env; echo 'IMPORTANT: Fill .env with your real private values before starting services.'; fi
chmod 600 .env
mkdir -p "$HOME/.config/ngrok"
chmod 700 "$HOME/.config/ngrok"
if ! command -v ngrok >/dev/null 2>&1; then
  echo 'ngrok not installed. Install from https://ngrok.com/download/linux before starting services.'
fi
echo 'App dependencies installed. Next: edit .env, install ngrok, configure ngrok authtoken, then run INSTALL_SERVICES.sh.'
