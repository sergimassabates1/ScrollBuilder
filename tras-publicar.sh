#!/usr/bin/env bash
# Lo corre la cola de publicación después de subir a `main`; sin la cola, se corre a mano desde una
# carpeta puesta en el commit publicado. Etiqueta `vX.Y.Z` si esa versión aún no la tiene, aunque
# GitHub no ejecute nada: hace aquí el mismo paso que `.github/workflows/etiquetar.yml` (una sola regla).
# Si este equipo tiene la clave de firmar versiones, la etiqueta sale firmada. La clave no entra en el
# repo; su parte pública está en `src/bandeja/firmantes`.
set -euo pipefail
cd "$(dirname "$0")"
paso="$(awk '/^        run: \|$/ { dentro = 1; next } dentro' .github/workflows/etiquetar.yml | sed 's/^          //')"
[[ -n "$paso" ]] || { echo "no encuentro el paso de etiquetar.yml"; exit 1; }
clave="${XDG_CONFIG_HOME:-$HOME/.config}/scrollbuilder/firma-versiones"
if [[ -z "${FIRMA:-}" && -r "$clave" ]]; then
  FIRMA="$(cat "$clave")"
  export FIRMA
fi
repo="$(git remote get-url origin | sed -E 's#^(https://github.com/|git@github.com:)##; s#\.git$##')"
estado=0
HAY_CLAVE=true GITHUB_REPOSITORY="$repo" bash -e -c "$paso" || estado=$?
version="$(sed -n 's/^version = "\([0-9]*\.[0-9]*\.[0-9]*\)"$/\1/p' pyproject.toml | head -n 1)"
# Sin etiqueta no hay Release que hacer: vale lo que haya dicho el paso.
[[ -n "$(git ls-remote --tags origin "refs/tags/v$version")" ]] || exit "$estado"
# La Release con sus instaladores sale desde aquí: no depende de que GitHub ejecute `installers.yml`.
hay="$(GH_REPO="$repo" gh release view "v$version" --json isDraft,assets \
  -q 'select(.isDraft | not) | .assets[].name' 2>/dev/null || true)"
for f in ScrollBuilder-Setup.exe Scroll-Builder-mac.dmg Scroll-Builder-mac.zip; do
  grep -qxF "$f" <<< "$hay" || { GH_REPO="$repo" sh installers/release.sh "v$version"; break; }
done
