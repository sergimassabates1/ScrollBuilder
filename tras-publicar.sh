#!/usr/bin/env bash
# Lo corre la cola de publicación después de subir a `main`; sin la cola, se corre a mano desde una
# carpeta puesta en el commit publicado. Etiqueta `vX.Y.Z` si esa versión aún no la tiene, aunque
# GitHub no ejecute nada: hace aquí el mismo paso que `.github/workflows/etiquetar.yml` (una sola regla).
set -euo pipefail
cd "$(dirname "$0")"
paso="$(awk '/^        run: \|$/ { dentro = 1; next } dentro' .github/workflows/etiquetar.yml | sed 's/^          //')"
[[ -n "$paso" ]] || { echo "no encuentro el paso de etiquetar.yml"; exit 1; }
repo="$(git remote get-url origin | sed -E 's#^(https://github.com/|git@github.com:)##; s#\.git$##')"
HAY_CLAVE=true GITHUB_REPOSITORY="$repo" exec bash -e -c "$paso"
