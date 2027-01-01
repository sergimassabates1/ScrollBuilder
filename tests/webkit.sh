#!/usr/bin/env bash
# Las pantallas principales en el motor de Safari, como un iPhone (SB-930). A mano: no entra en la batería de la cola.
#
#   tests/webkit.sh            la tanda corta
#   tests/webkit.sh <pruebas>  esas, en WebKit (rutas o nodos de pytest)
#
# Hace falta lo de las pruebas de navegador (node y playwright) y, una vez, `playwright install webkit`.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

export PLAYWRIGHT_NODE="${PLAYWRIGHT_NODE:-${XDG_DATA_HOME:-$HOME/.local/share}/playwright-node/node_modules/playwright}"
[ -d "$PLAYWRIGHT_NODE" ] || { echo "no está el paquete playwright en $PLAYWRIGHT_NODE (ver ci-local.sh)" >&2; exit 2; }
export SB_MOTOR=webkit SB_EXIGIR_NAVEGADOR=1

t=tests/test_web
TANDA=(
  "${t}_bienvenida_navegador.py::test_el_recorrido_entero"
  "${t}_feed_recargar_navegador.py"
  "${t}_feed_objetivos_navegador.py"
  "${t}_feed_ampliar_navegador.py"
  "${t}_chat_lista_navegador.py"
  "${t}_chat_grupos_navegador.py"
  "${t}_directo_vias_navegador.py"
  "${t}_directo_foco_navegador.py"
  "${t}_barra_simple_navegador.py"
  "${t}_micro_panel_navegador.py"
  "${t}_micro_bordes_navegador.py"
  "${t}_dictado_largo_navegador.py"
  "${t}_publicar_privada_navegador.py"
)
[ $# -gt 0 ] && TANDA=("$@")
exec uv run --with pytest-xdist==3.8.0 pytest -n "${N:-4}" --dist loadfile -rs "${TANDA[@]}"
