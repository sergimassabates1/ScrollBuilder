#!/usr/bin/env bash
# CI en tu equipo: corre lo mismo que .github/workflows/ci.yml, sobre un clon limpio del commit
# que quieras comprobar, y deja el resultado como estado del commit en GitHub (sin gastar Actions).
#
#   ./ci-local.sh                 comprueba HEAD (lo que está commiteado; lo sin commitear no cuenta)
#   ./ci-local.sh --ref mi-rama   comprueba otra rama, etiqueta o commit
#   ./ci-local.sh --publicar      además: estado `ci-local` en el commit y comentario en su PR
#   ./ci-local.sh --sin-navegador se salta las pruebas de navegador; no publica verde
#
# Las pruebas de navegador necesitan `node` y el paquete `playwright` de Node: se busca en
# PLAYWRIGHT_NODE y, si no, en ~/.local/share/playwright-node. Sin él no empieza; saltarse una falla.
#
# Pasos (los mismos que el workflow, en orden): uv sync sin modo editable, ruff, ruff format, mypy, pytest,
# test_sin_credenciales, «sin datos de nadie en el repo», instalación como paquete y
# `bandeja init` sin servicio con config y datos en carpetas vacías, e `install.sh`. Fuera de alcance, porque no se puede en un equipo
# solo: macOS real (launchd), WSL, Windows y el arranque con systemd de usuario de verdad.
#
# Si el paquete es una subcarpeta de un repo mayor, todos los pasos corren dentro de esa carpeta.
#
# Solo corre una a la vez en el equipo: las demás esperan su turno.
#
# Salida: 0 si todo pasa, 1 si algo falla, 2 si el uso es incorrecto o falta algo para correr. El registro entero queda en
# $CI_LOCAL_LOG_DIR (por defecto ~/.local/state/bandeja-ci/<commit>.log), fuera del repo.
set -uo pipefail

AQUI="$(dirname "${BASH_SOURCE[0]}")"
RAIZ="$(git -C "$AQUI" rev-parse --show-toplevel)" || exit 2
# Dónde está el paquete dentro del repo: vacío si el repo es solo la bandeja.
SUBCARPETA="$(git -C "$AQUI" rev-parse --show-prefix)" || exit 2
REF="HEAD"
PUBLICAR=0
NAVEGADOR=1
while [ $# -gt 0 ]; do
  case "$1" in
    --ref) REF="${2:?--ref necesita un valor}"; shift 2 ;;
    --publicar) PUBLICAR=1; shift ;;
    --sin-navegador) NAVEGADOR=0; shift ;;
    -h | --help) sed -n '2,23p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "uso: ci-local.sh [--ref <rama|commit>] [--publicar] [--sin-navegador]" >&2; exit 2 ;;
  esac
done

command -v uv > /dev/null || { echo "falta uv (https://docs.astral.sh/uv/)" >&2; exit 2; }
# Se comprueba antes de empezar: sin Playwright se saltaban cientos de pruebas y salía verde.
if [ "$NAVEGADOR" -eq 1 ]; then
  PW="${PLAYWRIGHT_NODE:-${XDG_DATA_HOME:-$HOME/.local/share}/playwright-node/node_modules/playwright}"
  if ! command -v node > /dev/null || [ ! -d "$PW" ]; then
    {
      echo "faltan las pruebas de navegador: hace falta node y el paquete playwright (no está en $PW)."
      echo "Instálalo una vez:"
      echo "  npm install --prefix ~/.local/share/playwright-node playwright@1.63.0"
      echo "  ~/.local/share/playwright-node/node_modules/.bin/playwright install chromium"
      echo "o di dónde está con PLAYWRIGHT_NODE, o sáltalas con --sin-navegador (no publica verde)."
    } >&2
    exit 2
  fi
  export PLAYWRIGHT_NODE="$(cd "$PW" && pwd)" SB_EXIGIR_NAVEGADOR=1
else
  unset PLAYWRIGHT_NODE SB_EXIGIR_NAVEGADOR
fi
SHA="$(git -C "$RAIZ" rev-parse --verify "$REF^{commit}")" || { echo "ref desconocida: $REF" >&2; exit 2; }
CORTO="${SHA:0:9}"
if [ "$REF" = "HEAD" ] && [ -n "$(git -C "$RAIZ" status --porcelain --untracked-files=no)" ]; then
  echo "aviso: hay cambios sin commitear; se comprueba el commit $CORTO, no tu carpeta."
fi

# Una batería cada vez en el equipo: varias a la vez lo dejan sin memoria y tardan más todas.
# Con tope, para que una colgada no frene a nadie (la cola corta a la hora). Sin `flock`, sin turno.
if command -v flock > /dev/null; then
  TURNO="${XDG_STATE_HOME:-$HOME/.local/state}/bandeja-ci"
  mkdir -p "$TURNO"
  exec 9> "$TURNO/turno"
  if ! flock -n 9; then
    echo "hay otra batería en marcha: espero mi turno"
    flock -w 1500 9 || echo "sigo sin turno: empiezo igual"
  fi
fi

TMP="$(mktemp -d /tmp/bandeja-ci-XXXXXX)"
trap 'rm -rf "$TMP"' EXIT
# Temporales propios: otro pytest del mismo equipo podría borrar los de esta comprobación.
export TMPDIR="$TMP/t"
mkdir "$TMPDIR"
LOGDIR="${CI_LOCAL_LOG_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/bandeja-ci}"
mkdir -p "$LOGDIR"
LOG="$LOGDIR/$SHA.log"
: > "$LOG"

# Clon limpio del commit exacto: sin .venv, sin cachés, sin nada que no esté en git.
CLON="$TMP/repo"
git clone -q --no-checkout "$RAIZ" "$CLON" \
  && git -C "$CLON" fetch -q "$RAIZ" "$SHA" \
  && git -C "$CLON" checkout -q --detach "$SHA" || { echo "no pude clonar $CORTO" >&2; exit 2; }
PAQUETE="$CLON/$SUBCARPETA"
[ -f "$PAQUETE/pyproject.toml" ] || { echo "el commit $CORTO no tiene el paquete en /$SUBCARPETA" >&2; exit 2; }

# Entorno del que corre `claude` y uv de otro proyecto no deben colarse en la prueba.
# Tampoco tu configuración de la bandeja: fuera las variables BANDEJA_*.
unset VIRTUAL_ENV PYTHONPATH
# shellcheck disable=SC2046
unset $(compgen -v | grep '^BANDEJA_')
export UV_TOOL_DIR="$TMP/tools" UV_TOOL_BIN_DIR="$TMP/bin" UV_NO_PROGRESS=1 NO_COLOR=1
mkdir -p "$TMP/bin"

# `claude` de mentira, como en el workflow: aquí no hay sesión de nadie ni se gasta suscripción.
FALSO="$TMP/falso"
mkdir -p "$FALSO"
printf '#!/bin/sh\n[ "$1" = "auth" ] && echo "{\\"loggedIn\\": true}" || echo "2.0.0 (falso)"\n' > "$FALSO/claude"
chmod +x "$FALSO/claude"

# Procesos de pytest según <núcleos> y <GB de memoria libre>. En paralelo: en serie son más de una hora.
# Hasta 20 núcleos, la mitad y como mucho 10. Por encima, tres de cada cuatro (como mucho 24, y uno por
# cada 2 GB libres, sin bajar de 10): los tests esperan mucho más de lo que calculan.
procesos() {
  local nucleos="$1" gb="$2" n mas
  n=$((nucleos / 2)); [ "$n" -gt 10 ] && n=10
  if [ "$nucleos" -gt 20 ]; then
    mas=$((nucleos * 3 / 4)); [ "$mas" -gt 24 ] && mas=24
    [ "$mas" -gt $((gb / 2)) ] && mas=$((gb / 2))
    [ "$mas" -gt "$n" ] && n=$mas
  fi
  [ "$n" -lt 1 ] && n=1
  echo "$n"
}

declare -a NOMBRES RESULTADOS SEGUNDOS
paso() { # paso "<nombre>" <comando…> — corre el comando en el paquete del clon y apunta resultado y tiempo
  local nombre="$1"; shift
  local t0=$SECONDS
  printf '\n=== %s ===\n$ %s\n' "$nombre" "$*" >> "$LOG"
  printf '%-34s ' "$nombre"
  if (cd "$PAQUETE" && "$@") >> "$LOG" 2>&1 9>&-; then RES="pasa"; else RES="FALLA"; fi
  NOMBRES+=("$nombre"); RESULTADOS+=("$RES"); SEGUNDOS+=("$((SECONDS - t0))")
  printf '%s (%ss)\n' "$RES" "$((SECONDS - t0))"
}

# Mismo comando que el job `paquete` del workflow (ci.yml se excluye a sí mismo; este script también;
# y el fichero del responsable de la telemetría, que lleva a propósito quién responde de los datos).
sin_datos() {
  local brutos nombres correos
  brutos="$(grep -rniIE --exclude-dir=.git --exclude-dir=.venv --exclude-dir=__pycache__ \
    --exclude-dir=.ruff_cache --exclude-dir=.mypy_cache --exclude-dir=.pytest_cache \
    --exclude=ci.yml --exclude=ci-local.sh --exclude=telemetria_responsable.json \
    'sergi|massabates|startup[- ]builder' .)" || [ $? -eq 1 ] || return 1
  # Solo se admiten la línea de copyright de LICENSE y la URL pública de este repositorio.
  nombres="$(printf '%s\n' "$brutos" \
    | grep -vE '^\./LICENSE:[0-9]+:Copyright \(c\) [0-9]{4} ' \
    | sed -E 's#(github|raw\.githubusercontent)\.com/sergimassabates1/(bandeja|scrollbuilder)(\.git)?([^A-Za-z0-9_-]|$)#\4#g' \
    | grep -iE 'sergi|massabates|startup[- ]builder')" || [ $? -eq 1 ] || return 1
  brutos="$(grep -rnoIE --exclude-dir=.git --exclude-dir=.venv --exclude-dir=__pycache__ \
    --exclude-dir=.ruff_cache --exclude-dir=.mypy_cache --exclude-dir=.pytest_cache \
    --exclude=ci.yml --exclude=ci-local.sh --exclude=telemetria_responsable.json \
    '[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}' .)" || [ $? -eq 1 ] || return 1
  # Correos: solo los noreply, los de ejemplo (dominios reservados) y `git@github.com`.
  correos="$(printf '%s' "$brutos" \
    | grep -viE ':(no-?reply@[a-z0-9.-]+|[a-z0-9._%+-]+@users\.noreply\.github\.com|git@github\.com|[a-z0-9._%+-]+@([a-z0-9-]+\.)*(example\.(com|org|net)|ejemplo\.(com|es)|example|invalid|test))$')" \
    || [ $? -eq 1 ] || return 1
  if [ -n "$nombres$correos" ]; then
    printf '%s\n' "$nombres" "$correos"
    return 1
  fi
}

# Job `linux` sin systemd: config, usuario, servidor, login y doctor, con carpetas vacías y en un
# puerto libre (nunca toca tu configuración ni tu bandeja, que suele estar en el 8790).
init_sin_servicio() {
  export XDG_CONFIG_HOME="$TMP/casa/config" XDG_DATA_HOME="$TMP/casa/datos" \
    XDG_STATE_HOME="$TMP/casa/estado" PATH="$FALSO:$TMP/bin:$PATH"
  local puerto
  puerto="$(python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
  mkdir -p "$XDG_CONFIG_HOME/bandeja"
  printf 'port = %s\n' "$puerto" > "$XDG_CONFIG_HOME/bandeja/config.toml"
  printf '%s\n' 'contraseña-de-prueba-1' \
    | bandeja init --no-interactivo --usuario ci --password-stdin --no-servicio --no-abrir \
    || return 1
  bandeja serve > "$TMP/serve.log" 2>&1 &
  local pid=$! rc=1
  for _ in $(seq 1 30); do
    curl -fsS -o /dev/null "http://127.0.0.1:$puerto/" 2> /dev/null && break
    sleep 1
  done
  bandeja doctor && rc=0
  kill "$pid" 2> /dev/null
  return "$rc"
}

# Job `instalador`: `install.sh` por la entrada estándar, con HOME y herramientas de uv propios.
instalador() {
  local casa="$TMP/casa-inst"
  UV_CACHE_DIR="$(uv cache dir)" UV_PYTHON_INSTALL_DIR="$(uv python dir)"
  export UV_CACHE_DIR UV_PYTHON_INSTALL_DIR HOME="$casa" XDG_CONFIG_HOME="$casa/config" \
    UV_TOOL_DIR="$casa/tools" UV_TOOL_BIN_DIR="$casa/bin" PATH="$FALSO:$PATH" BANDEJA_ORIGEN="$PAQUETE"
  mkdir -p "$casa"
  if command -v shellcheck > /dev/null; then shellcheck install.sh || return 1; fi
  sh -s -- --no-interactive < install.sh \
    && sh -s -- --no-interactive < install.sh \
    && "$casa/bin/bandeja" --version \
    && sh -s -- --uninstall < install.sh \
    && [ ! -e "$casa/bin/bandeja" ]
}

echo "ci-local: commit $CORTO ($REF), clon limpio en $PAQUETE"
# Como en el workflow: la app instalada, no en modo editable, también en cada `uv run`.
export UV_NO_EDITABLE=1
paso "uv sync (app instalada)" bash -c 'uv python install 3.13 && uv sync --reinstall-package bandeja \
  && uv run python -c "import bandeja; assert \"site-packages\" in bandeja.__file__, bandeja.__file__"'
paso "ruff check" uv run ruff check .
paso "ruff format --check" uv run ruff format --check .
paso "mypy" uv run mypy
MEMORIA_GB="$(awk '/^MemAvailable:/ {print int($2 / 1048576)}' /proc/meminfo 2> /dev/null)"
N="$(procesos "$(getconf _NPROCESSORS_ONLN)" "${MEMORIA_GB:-0}")"
# `loadgroup`: los tests que comparten un montaje de módulo van juntos (`tests/agrupar.py`).
paso "pytest (todo)" uv run --with pytest-xdist==3.8.0 pytest -n "$N" --dist loadgroup
paso "test_sin_credenciales" uv run pytest tests/test_sin_credenciales.py
paso "sin datos de nadie en el repo" sin_datos
paso "paquete: uv tool install + --help" bash -c 'uv tool install . && bandeja --help'
paso "init sin servicio + doctor" init_sin_servicio
paso "install.sh: instalar y quitar" instalador

FALLOS=0
for r in "${RESULTADOS[@]}"; do [ "$r" = "pasa" ] || FALLOS=$((FALLOS + 1)); done
TOTAL=${#RESULTADOS[@]}
PASAN=$((TOTAL - FALLOS))
TESTS="$(grep -Eo '[0-9]+ passed' "$LOG" | head -1)"
FECHA="$(date -u +%Y-%m-%dT%H:%MZ)"

if [ "$FALLOS" -eq 0 ]; then
  VEREDICTO="success"; TITULO="EN VERDE"
  # Sin navegador no es la batería entera: nada debe tomarlo por comprobado.
  if [ "$NAVEGADOR" -eq 0 ]; then VEREDICTO="pending"; TITULO="EN VERDE SIN PRUEBAS DE NAVEGADOR"; fi
else
  VEREDICTO="failure"; TITULO="EN ROJO"
fi
echo
echo "ci-local $TITULO: $PASAN/$TOTAL pasos${TESTS:+ · $TESTS} · commit $CORTO · $FECHA"
echo "registro: $LOG"

if [ "$PUBLICAR" -eq 1 ]; then
  command -v gh > /dev/null || { echo "falta gh para --publicar" >&2; exit 2; }
  REPO="$(git -C "$RAIZ" remote get-url origin | sed -E 's#^(https://github.com/|git@github.com:)##; s#\.git$##')"
  DESC="ci-local: $PASAN/$TOTAL pasos${TESTS:+, $TESTS}, $FECHA"
  [ "$NAVEGADOR" -eq 1 ] || DESC="sin pruebas de navegador · $DESC"
  if gh api "repos/$REPO/statuses/$SHA" -f state="$VEREDICTO" -f context="ci-local" \
    -f description="${DESC:0:140}" > /dev/null; then
    echo "estado ci-local=$VEREDICTO publicado en $REPO@$CORTO"
  else
    echo "no pude publicar el estado: ¿está el commit subido (git push)?" >&2
    exit 2
  fi
  PR="$(gh pr list --repo "$REPO" --state open --json number,headRefOid \
    --jq ".[] | select(.headRefOid==\"$SHA\") | .number" | head -1)"
  if [ -n "$PR" ]; then
    {
      echo "**ci-local $TITULO** · commit \`$CORTO\` · $FECHA (UTC)"
      echo
      echo "| Paso | Resultado | Segundos |"
      echo "|---|---|---|"
      for i in "${!NOMBRES[@]}"; do echo "| ${NOMBRES[$i]} | ${RESULTADOS[$i]} | ${SEGUNDOS[$i]} |"; done
      echo
      echo "${TESTS:+Tests: $TESTS. }Repetible con \`./${SUBCARPETA}ci-local.sh --ref $CORTO\`."
    } > "$TMP/comentario.md"
    gh pr comment "$PR" --repo "$REPO" --body-file "$TMP/comentario.md" > /dev/null \
      && echo "comentario puesto en el PR #$PR"
  fi
fi

[ "$FALLOS" -eq 0 ]
