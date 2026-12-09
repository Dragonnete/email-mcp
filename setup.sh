#!/usr/bin/env bash

set -euo pipefail
cd "$(dirname "$0")"
export PYTHONIOENCODING=utf-8

echo "== 1/3 Node.js and uv =="

if ! command -v node >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    brew install node
  else
    echo "ERROR: Node.js not found. Install the LTS version from https://nodejs.org and run this script again."
    exit 1
  fi
fi

if ! command -v uv >/dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi

if ! command -v uv >/dev/null 2>&1; then
  echo "ERROR: uv was installed but cannot be found. Open a new Terminal window and run this script again."
  exit 1
fi

echo "Node.js $(node --version), $(uv --version)"

echo
echo "== 2/3 wrangler (npm install) =="
npm install

echo
echo "== 3/3 Cloudflare =="
uv run python scripts/setup_helper.py