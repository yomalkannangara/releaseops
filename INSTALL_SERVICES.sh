#!/usr/bin/env bash
set -euo pipefail
if [[ "$(id -u)" == '0' ]]; then echo 'Run as ubuntu, not root.' >&2; exit 1; fi
cd "$(dirname "$0")/.."
APP_DIR="$(pwd)"
USER_NAME="$(id -un)"
NGROK_BIN="$(command -v ngrok || true)"
if [[ ! -x "$APP_DIR/.venv/bin/python" ]]; then echo 'Run linux/INSTALL_ORACLE_UBUNTU.sh first.' >&2; exit 1; fi
if [[ ! -f "$APP_DIR/.env" ]]; then echo '.env is missing.' >&2; exit 1; fi
if [[ -z "$NGROK_BIN" ]]; then echo 'Install ngrok before running this script.' >&2; exit 1; fi
if [[ "$APP_DIR" == *' '* ]]; then echo 'Use a directory path without spaces.' >&2; exit 1; fi
# These unit files deliberately do not contain secrets.
sudo tee /etc/systemd/system/dod-mcp.service >/dev/null <<EOF
[Unit]
Description=Delivery or Die ChatGPT MCP
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$USER_NAME
WorkingDirectory=$APP_DIR
Environment=PYTHONPATH=$APP_DIR/src
ExecStart=$APP_DIR/.venv/bin/python -m dod.mcp_server
Restart=always
RestartSec=8
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF
sudo tee /etc/systemd/system/dod-discord.service >/dev/null <<EOF
[Unit]
Description=Delivery or Die Discord Bot
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=$USER_NAME
WorkingDirectory=$APP_DIR
Environment=PYTHONPATH=$APP_DIR/src
ExecStart=$APP_DIR/.venv/bin/python -m dod.discord_bot
Restart=always
RestartSec=8
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF
sudo tee /etc/systemd/system/dod-ngrok.service >/dev/null <<EOF
[Unit]
Description=Delivery or Die ngrok tunnel
After=network-online.target dod-mcp.service
Wants=network-online.target
Requires=dod-mcp.service

[Service]
Type=simple
User=$USER_NAME
WorkingDirectory=$APP_DIR
Environment=HOME=$HOME
ExecStart=$NGROK_BIN http 8000 --url https://curmudgeonly-frothier-tami.ngrok-free.dev
Restart=always
RestartSec=10
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable dod-mcp dod-discord dod-ngrok
printf '\nServices installed. To start: sudo systemctl start dod-mcp dod-discord dod-ngrok\n'
printf 'To inspect: sudo systemctl status dod-mcp dod-discord dod-ngrok --no-pager\n'
