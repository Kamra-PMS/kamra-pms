#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
ENV_FILE="${ENV_FILE:-$ROOT/deploy/.env.dev}"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing $ENV_FILE — copy deploy/.env.dev.example to deploy/.env.dev" >&2
  exit 1
fi

set -a
# shellcheck disable=SC1090
source "$ENV_FILE"
set +a

VPS_HOST="${VPS_HOST:?Set VPS_HOST in $ENV_FILE}"
VPS_USER="${VPS_USER:-root}"
LOCAL_HTTP_PORT="${HTTP_PUBLISH_PORT:-8080}"
LOCAL_DB_PORT="${LOCAL_DB_PORT:-3307}"
SITE_HOST="${KAMRA_SITE_HOST:-${FRAPPE_SITE_NAME_HEADER:-travigo-pms-dev.localhost}}"

ssh_base() {
  if [[ -n "${VPS_PASS:-}" ]] && command -v sshpass >/dev/null; then
    sshpass -p "$VPS_PASS" ssh -o StrictHostKeyChecking=no -o ConnectTimeout=10 "$@"
  else
    ssh -o ConnectTimeout=10 "$@"
  fi
}

FRONT_IP="$(
  ssh_base "${VPS_USER}@${VPS_HOST}" \
    'docker inspect travigo-pms-dev-frontend-1 --format "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"'
)"
DB_IP="$(
  ssh_base "${VPS_USER}@${VPS_HOST}" \
    'docker inspect travigo-pms-dev-db-1 --format "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}"'
)"

if [[ -z "$FRONT_IP" || -z "$DB_IP" ]]; then
  echo "Could not resolve container IPs on ${VPS_HOST}" >&2
  exit 1
fi

if ! grep -q "$SITE_HOST" /etc/hosts 2>/dev/null; then
  echo "Add hosts entry (needs sudo once):"
  echo "  echo \"127.0.0.1 ${SITE_HOST}\" | sudo tee -a /etc/hosts"
fi

echo "Using $ENV_FILE"
echo "Tunnel:"
echo "  http://${SITE_HOST}:${LOCAL_HTTP_PORT}/kamra  → ${FRONT_IP}:8080"
echo "  mysql 127.0.0.1:${LOCAL_DB_PORT}             → ${DB_IP}:3306"
echo "Ctrl+C to stop."

SSH=(ssh -N -o StrictHostKeyChecking=no -o ServerAliveInterval=30
  -L "${LOCAL_HTTP_PORT}:${FRONT_IP}:8080"
  -L "${LOCAL_DB_PORT}:${DB_IP}:3306"
  "${VPS_USER}@${VPS_HOST}")

if [[ -n "${VPS_PASS:-}" ]] && command -v sshpass >/dev/null; then
  exec sshpass -p "$VPS_PASS" "${SSH[@]}"
else
  exec "${SSH[@]}"
fi
