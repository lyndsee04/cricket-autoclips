#!/usr/bin/env bash
set -euo pipefail
date -u +%Y-%m-%dT%H:%M:%SZ > .keepalive
git config user.name "autoclips-bot"
git config user.email "actions@users.noreply.github.com"
git add .keepalive
git commit -m "keepalive $(date -u +%Y-%m-%d)" || exit 0
git push
