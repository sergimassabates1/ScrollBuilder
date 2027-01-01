#!/usr/bin/env bash
# Regenera docs/img/demo{,.es}.{mp4,gif} grabando la bandeja real con datos de ejemplo, una vez en
# inglés y otra en español. Necesita ffmpeg, node, el paquete `playwright` de Node
# (PLAYWRIGHT_NODE) con Chromium y red (fuentes).
#   PLAYWRIGHT_NODE=…/node_modules/playwright docs/demo/generar.sh
# Guion: claude_falso.py (respuestas), servidor.py (datos), grabar.js (acciones), escenario.html (rótulos).
set -euo pipefail
: "${PLAYWRIGHT_NODE:?pon la carpeta del paquete playwright de Node}"
cd "$(dirname "$0")/../.."
trabajo="${DEMO_TRABAJO:-$(mktemp -d)}"
env -u VIRTUAL_ENV uv sync --quiet
for idioma in ${DEMO_IDIOMAS:-en es}; do
  mkdir -p "$trabajo/$idioma"
  env -u BANDEJA_CONFIG BANDEJA_PYTHON="$PWD/.venv/bin/python" node docs/demo/grabar.js "$trabajo/$idioma" "$idioma"
  node docs/demo/montar.js "$trabajo/$idioma" docs/img "$idioma"
done
echo "Fotogramas y registro: $trabajo"
