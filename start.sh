#!/usr/bin/env sh
# Start the Think Diag web tool (macOS / Linux).
cd "$(dirname "$0")" || exit 1
if ! command -v node >/dev/null 2>&1; then
  echo "Node.js is not installed. Get Node 22 LTS or newer from https://nodejs.org and run this again."
  exit 1
fi
exec node scripts/start.mjs "$@"
