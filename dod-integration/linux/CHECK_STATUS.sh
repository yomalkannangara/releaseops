#!/usr/bin/env bash
set -e
sudo systemctl status dod-mcp dod-discord dod-ngrok --no-pager || true
printf '\nOAuth protected-resource check (public HTTPS):\n'
curl -fsS https://curmudgeonly-frothier-tami.ngrok-free.dev/.well-known/oauth-protected-resource/mcp || true
printf '\n'
