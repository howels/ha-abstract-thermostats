#!/usr/bin/env bash
# Copy schedule-card.js into Home Assistant config/www for /local/ testing.
# No Core restart. After copy: bump the Lovelace resource ?v= and hard-refresh.
#
# Environment:
#   HA_HOST        SSH target (required), e.g. root@ha.example
#   HA_CONFIG_DIR  Configuration directory on host (default: /config)

set -euo pipefail

HA_HOST="${HA_HOST:?set HA_HOST to the Home Assistant SSH target}"
HA_CONFIG_DIR="${HA_CONFIG_DIR:-/config}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="${ROOT}/custom_components/abstract_thermostats/www/schedule-card.js"
DEST="${HA_CONFIG_DIR}/www/abstract-thermostats-schedule-card.js"

if [[ ! -f "$SRC" ]]; then
  echo "missing card: $SRC" >&2
  exit 1
fi

ssh -o BatchMode=yes "$HA_HOST" "mkdir -p '${HA_CONFIG_DIR}/www'"
scp -o BatchMode=yes "$SRC" "${HA_HOST}:${DEST}"
ssh -o BatchMode=yes "$HA_HOST" "ls -la '${DEST}' && sha256sum '${DEST}'"
echo
echo "Lovelace resource (JavaScript module):"
echo "  /local/abstract-thermostats-schedule-card.js?v=$(date +%s)"
echo "Hard-refresh the browser after saving the resource."
