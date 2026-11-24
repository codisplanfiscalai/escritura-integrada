#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
set -a
[[ -f "$APP_DIR/.env" ]] && source "$APP_DIR/.env"
set +a
BIN_PATH="${TEMPLATE_APP_BINARY:-$APP_DIR/bin/template_app_tauri}"
if [[ "$BIN_PATH" != /* ]]; then
  BIN_PATH="$APP_DIR/${BIN_PATH#./}"
fi
export TEMPLATE_APP_ENV_FILE="${TEMPLATE_APP_ENV_FILE:-$APP_DIR/.env}"
export TEMPLATE_APP_WEB_DIST_DIR="${TEMPLATE_APP_WEB_DIST_DIR:-$APP_DIR/dist}"
export TEMPLATE_APP_DATA_DIR="${TEMPLATE_APP_DATA_DIR:-$APP_DIR/data}"
"$BIN_PATH" --mode=cli --data-dir "$TEMPLATE_APP_DATA_DIR" "$@"
