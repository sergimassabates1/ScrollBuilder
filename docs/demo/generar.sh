#!/usr/bin/env bash
# Regenera docs/img/{hero.png,demo*.mp4,demo*.gif} grabando la bandeja real con datos de ejemplo.
# Necesita ffmpeg, node, el paquete `playwright` de Node (PLAYWRIGHT_NODE) con Chromium y red (fuentes).
#   PLAYWRIGHT_NODE=…/node_modules/playwright docs/demo/generar.sh
# Guion: claude_falso.py (respuestas), servidor.py (datos), grabar.js (acciones), escenario.html (rótulos).
set -euo pipefail
: "${PLAYWRIGHT_NODE:?pon la carpeta del paquete playwright de Node}"
cd "$(dirname "$0")/../.."
trabajo="${DEMO_TRABAJO:-$(mktemp -d)}"
mkdir -p "$trabajo"
env -u VIRTUAL_ENV uv sync --quiet
env -u BANDEJA_CONFIG BANDEJA_PYTHON="$PWD/.venv/bin/python" node docs/demo/grabar.js "$trabajo"
node docs/demo/montar.js "$trabajo" docs/img
echo "Fotogramas y registro: $trabajo"
