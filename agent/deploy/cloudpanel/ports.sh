#!/usr/bin/env bash
set -euo pipefail
APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
set -a
[[ -f "$APP_DIR/.env" ]] && source "$APP_DIR/.env"
set +a

RESPECT_CLOUDPANEL_PORT="${TEMPLATE_APP_RESPECT_CLOUDPANEL_PORT:-true}"
WEB_PORT="${TEMPLATE_APP_WEB_PORT:-61002}"
if [[ "$RESPECT_CLOUDPANEL_PORT" =~ ^(1|true|TRUE|yes|YES|sim|SIM|on|ON)$ ]] && [[ -n "${PORT:-}" ]]; then
  WEB_PORT="$PORT"
fi

cat <<PORTS
Portas configuradas:

API Headless:
  Host: ${TEMPLATE_APP_API_HOST:-127.0.0.1}
  Porta: ${TEMPLATE_APP_API_PORT:-61001}
  URL: http://${TEMPLATE_APP_API_HOST:-127.0.0.1}:${TEMPLATE_APP_API_PORT:-61001}

Web / Browser / WebPort:
  Host: ${TEMPLATE_APP_WEB_HOST:-127.0.0.1}
  Porta: $WEB_PORT
  URL: http://${TEMPLATE_APP_WEB_HOST:-127.0.0.1}:$WEB_PORT

Webhook:
  Habilitado: ${TEMPLATE_APP_WEBHOOK_ENABLED:-false}
  Host: ${TEMPLATE_APP_WEBHOOK_HOST:-127.0.0.1}
  Porta: ${TEMPLATE_APP_WEBHOOK_PORT:-61003}
  URL: http://${TEMPLATE_APP_WEBHOOK_HOST:-127.0.0.1}:${TEMPLATE_APP_WEBHOOK_PORT:-61003}${TEMPLATE_APP_WEBHOOK_BASE_PATH:-/webhooks}

WebSocket:
  Habilitado: ${TEMPLATE_APP_WEBSOCKET_ENABLED:-false}
  Host: ${TEMPLATE_APP_WEBSOCKET_HOST:-127.0.0.1}
  Porta: ${TEMPLATE_APP_WEBSOCKET_PORT:-61004}
  URL: ws://${TEMPLATE_APP_WEBSOCKET_HOST:-127.0.0.1}:${TEMPLATE_APP_WEBSOCKET_PORT:-61004}${TEMPLATE_APP_WEBSOCKET_PATH:-/ws}

Publicar todas as portas: ${TEMPLATE_APP_PUBLISH_ALL_PORTS:-false}
Iniciar todas as portas: ${TEMPLATE_APP_START_ALL_PORTS:-false}
Respeitar PORT do CloudPanel: ${TEMPLATE_APP_RESPECT_CLOUDPANEL_PORT:-true}
PORTS
