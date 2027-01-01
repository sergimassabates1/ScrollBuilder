#!/bin/sh
# Scroll Builder installer (Linux, macOS, WSL2). Instalador de Scroll Builder.
#
#   curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
#   ... | sh -s -- --help
#
# Everything lives inside functions and the last line calls `main`: a download cut halfway
# runs nothing. Safe to run again: it updates and never touches your configuration.
# Whatever is missing (git, uv, Claude Code) is only installed after a yes at the terminal; sudo is
# only used for git. You sign in to Claude yourself, on Anthropic's page: this never sees it.

ISSUES="https://github.com/sergimassabates1/scrollbuilder/issues/new?template=installed.yml"

# ES=1: this computer already had it in Spanish, so lines are bilingual (see detect_language).
ES=1
say() {
  case "$ES$*" in "0ES: "*) return 0 ;; esac
  printf '%s\n' "$*"
}
# both <English> <español>: "English / español", or only the English one.
both() { if [ "$ES" = 1 ]; then printf '%s / %s' "$1" "$2"; else printf '%s' "$1"; fi; }
step() { printf '\n==> %s\n' "$*"; }
# die <what happened> <what to do> <línea en español>
die() {
  printf '\nerror: %s\n  -> %s\n' "$1" "$2" >&2
  [ "$ES" != 1 ] || printf '  ES: %s\n' "$3" >&2
  # Nothing is sent: whoever stops here never reaches the app, so this link is how we hear of it.
  printf '\nStill stuck? Tell us (public issue, no personal data; nothing is sent automatically):\n' >&2
  [ "$ES" != 1 ] || printf 'ES: ¿Sigue fallando? Cuéntalo (es público, sin datos personales; no se envía nada solo):\n' >&2
  printf '  %s\n' "$ISSUES" >&2
  exit 1
}
run() {
  if [ "$DRY" = 1 ]; then
    say "would run: $*"
  else
    "$@" < /dev/null
  fi
}
has() { command -v "$1" > /dev/null 2>&1; }
# Is there a terminal to ask questions? With `curl | sh` stdin is the script itself.
has_tty() { [ "$ASK" = 1 ] && (exec < /dev/tty) 2> /dev/null; }
# ask <question>: yes on Enter. Only call it after has_tty.
ask() {
  printf '%s [Y/n] ' "$1"
  answer=""
  read -r answer < /dev/tty || answer="n"
  case "$answer" in
    "" | [Yy]* | [Ss]*) return 0 ;;
  esac
  return 1
}

usage() {
  say "Scroll Builder installer: a self-hosted web app for Claude Code."
  [ "$ES" != 1 ] || say "Instalador de Scroll Builder (Linux, macOS, WSL2)."
  cat << 'EOF'
The package and the folders are still called `bandeja`; `scrollbuilder` and `bandeja` are the same command.

Usage:
  curl -LsSf https://raw.githubusercontent.com/sergimassabates1/scrollbuilder/main/install.sh | sh
  curl -LsSf <same url> | sh -s -- [options]

Options:
  --try             Try it once: nothing is installed and everything is deleted when you close it
  --dry-run         Show what it would do; change nothing
  --voice           Install on-device dictation (about 400 MB more, plus a 500 MB model on first use)
  --no-voice        Without it. An update keeps what you have unless you pass one of these two
  --setup=CODE      What you prepared on your phone at scrollbuilder.dev/start (never passwords)
  --uninstall       Turn off remote access, remove the service and the program; data stays
  --no-interactive  Ask nothing (for scripts)
  -h, --help        This help

Environment:
  BANDEJA_VERSION   Release tag to install (e.g. v0.4.0). Default: latest tag, else main
  BANDEJA_ORIGEN    Install from a local directory or .whl instead of GitHub
EOF
}

check_system() {
  case "$(uname -s)" in
    Linux)
      SO=linux
      case "$(cat /proc/version 2> /dev/null || true)" in
        *WSL2* | *microsoft-standard*) SO=wsl ;;
        *Microsoft*)
          die "WSL1 is not supported" \
            "In PowerShell: wsl --set-version <your distro> 2" \
            "Hace falta WSL2, no WSL1."
          ;;
      esac
      ;;
    Darwin) SO=mac ;;
    MINGW* | MSYS* | CYGWIN*)
      die "native Windows is not supported" \
        "Install WSL2 (PowerShell: wsl --install), open Ubuntu and run this command there" \
        "En Windows, instálalo dentro de WSL2."
      ;;
    *) die "unsupported system: $(uname -s)" "Use Linux, macOS or WSL2" "Sistema no soportado." ;;
  esac
}

works_git() {
  # On a Mac without developer tools `git` exists but only opens an install dialog.
  has git && git --version > /dev/null 2>&1
}

check_git() {
  works_git && return 0
  root=""
  [ "$(id -u)" = 0 ] || root="sudo "
  install=""
  if [ "$SO" = mac ]; then
    hint="xcode-select --install"
  elif has apt-get; then
    hint="sudo apt-get install git"
    # A broken third-party repository makes `update` fail: still try. Wait if apt is busy.
    install="${root}apt-get -qq update; ${root}apt-get -qq install -y -o DPkg::Lock::Timeout=120 git"
  elif has dnf; then
    hint="sudo dnf install git"
    install="${root}dnf -q install -y git"
  elif has apk; then
    hint="apk add git (as root)"
    install="${root}apk add git"
  else
    hint="install git with your package manager"
  fi
  if [ "$DRY" != 1 ] && has_tty && { [ "$SO" = mac ] || { [ -n "$install" ] && { [ -z "$root" ] || has sudo; }; }; }; then
    say ""
    say "$(both "git is a free, standard tool that Scroll Builder uses to download itself and update. This computer does not have it yet." "Falta git, la herramienta gratuita con la que se descarga y actualiza.")"
    if [ "$SO" = mac ]; then
      say "$(both "If you say yes, a macOS window opens: click Install and wait (it can take several minutes). This continues by itself." "Se abre una ventana de macOS: pulsa Instalar; sigo solo.")"
    else
      say "will run: $install"
      [ -z "$root" ] || say "$(both "Your computer will ask for your password (the one you log in with; nothing shows while you type)." "Te pedirá tu contraseña del equipo; no se ve al escribirla.")"
    fi
    if ask "$(both "Install git now?" "¿Instalar git?")"; then
      if [ "$SO" = mac ]; then
        install_git_mac
      else
        say "$(both "Installing git (a minute or two)..." "Instalando git...")"
        # Only errors are shown: hundreds of package lines scare more than they tell.
        sh -c "{ $install; } > /dev/null" < /dev/null || die "git could not be installed" \
          "Run: $hint   then run this installer again" "No he podido instalar git."
      fi
      works_git && return 0
    fi
  fi
  die "git is missing" "Run: $hint   then run this installer again" "Falta git."
}

# macOS installs git from its own window: wait for it (up to 30 minutes) instead of stopping.
install_git_mac() {
  xcode-select --install > /dev/null 2>&1 || true
  say "$(both "Waiting for macOS to finish installing git..." "Esperando a que macOS termine...")"
  waited=0
  while ! works_git && [ "$waited" -lt 1800 ]; do
    sleep 10
    waited=$((waited + 10))
  done
}

check_uv() {
  has uv && return 0
  manual="curl -LsSf https://astral.sh/uv/install.sh | sh"
  if [ "$DRY" = 1 ]; then
    say "would ask to install uv with: $manual"
    return 0
  fi
  has_tty || die "uv is missing" "Run: $manual   then run this installer again" \
    "Falta uv: instálalo y vuelve a ejecutar esto."
  say ""
  say "$(both "uv is a free tool by Astral that installs Scroll Builder and what it needs. This computer does not have it yet." "Falta uv, la herramienta gratuita que instala Scroll Builder.")"
  ask "Install it now with the official installer (astral.sh)?" ||
    die "uv is required" "Run: $manual" "Sin uv no se puede instalar."
  has curl || die "curl is missing" "Install curl, then run this installer again" "Falta curl."
  curl -LsSf https://astral.sh/uv/install.sh | sh ||
    die "the uv installer failed" "Run it by hand: $manual" "El instalador de uv ha fallado."
  has uv || die "uv was installed but I cannot find it" \
    "Open a new terminal and run this installer again" "Abre otra terminal y repite."
}

CLAUDE_INSTALL="curl -fsSL https://claude.ai/install.sh | bash"

# In WSL the Windows PATH is added to Ubuntu's: a `claude` under /mnt/c does not work inside Ubuntu
# and has another sign in. It does not count.
have_claude() {
  case "${SO:-}:$(command -v claude 2> /dev/null)" in
    *: | wsl:/mnt/?/*) return 1 ;;
  esac
}

# Already set up for this user: a run is an update, which does not offer Claude Code.
installed() {
  [ -f "$(dirname "$(config_file)")/auth.json" ] || [ -f "$(unit_file)" ]
}

claude_session() {
  claude auth status < /dev/null 2> /dev/null | grep -q '"loggedIn": *true'
}

# The sign-in command to type. Just installed, `claude` may not be in this terminal's PATH yet:
# then give the full path.
claude_login() {
  found="$(command -v claude || true)"
  # Bare `claude` only if the person's own terminal would run this same one.
  [ "$found" != "$(PATH="$ORIGINAL_PATH"; command -v claude || true)" ] || found=""
  printf '%s auth login' "${found:-claude}"
}

# With a terminal only: offers what is missing to use Claude Code, then waits for you to sign in.
# Claude Code stays yours: Anthropic's own installer, unmodified, and your own account.
offer_claude() {
  has_tty || return 0
  if ! have_claude; then
    has curl && has bash || return 0
    say ""
    say "$(both "Scroll Builder works with Claude Code, Anthropic's program, and your own Claude account (a paid plan, or a Console account for API use). It is not on this computer yet." "Falta Claude Code, el programa de Anthropic con el que trabaja Scroll Builder, con tu propia cuenta (plan de pago, o cuenta de Console para API).")"
    say "$(both "Claude Code is Anthropic's software and its terms apply to you: https://code.claude.com/docs/en/legal-and-compliance" "Claude Code es software de Anthropic y se rige por sus condiciones: https://code.claude.com/docs/en/legal-and-compliance")"
    say "will run Anthropic's official installer: $CLAUDE_INSTALL"
    ask "$(both "Install Claude Code now?" "¿Instalar Claude Code?")" || return 0
    say "$(both "Downloading Claude Code: a few minutes, and it may show nothing meanwhile." "Descargando: tarda unos minutos y puede no enseñar nada.")"
    sh -c "$CLAUDE_INSTALL" < /dev/null || true
    if ! have_claude; then
      say "warning: Claude Code could not be installed; see the message above."
      say "ES: No he podido instalar Claude Code."
      return 0
    fi
  fi
  claude_session && return 0
  say ""
  say "$(both "Claude Code is installed. No need to run anything else it suggests: this continues here." "Claude Code está instalado; sigo yo desde aquí.")"
  say "$(both "Claude Code now needs you to sign in. This is Anthropic's sign-in for Claude Code, not a Scroll Builder account: your browser opens on Anthropic's page (or copy the address shown below). Scroll Builder never sees your password or your token." "Ahora Claude Code necesita que inicies sesión. Es el inicio de sesión de Anthropic para Claude Code, no una cuenta de Scroll Builder: se abre su página (o copia la dirección de abajo). Scroll Builder no ve tu contraseña ni tu token.")"
  say "$(both "When you finish there, come back to this window: it continues by itself." "Al terminar, vuelve aquí: sigo solo.")"
  say "$(both "If this window asks for a code, only paste one if Anthropic's page gives you one; otherwise type nothing." "Si pide un código, pégalo solo si la página de Anthropic te da uno.")"
  console="$(claude_login) --console"
  say "$(both "Paying per use with the API instead of a plan? Say n, then run: $console" "¿Usas la API (pago por uso) en vez de un plan? Di n y ejecuta: $console")"
  ask "$(both "Open Claude Code's sign-in now?" "¿Abrir ahora el inicio de sesión de Claude Code?")" || return 0
  # Ctrl+C here leaves the sign-in for later, not the whole setup.
  trap : INT
  claude auth login < /dev/tty || true
  trap - INT
}

check_claude() {
  CLAUDE=ok
  LOGIN="$(claude_login)"
  if ! have_claude; then
    CLAUDE=missing
    say "note: Claude Code is not installed: https://code.claude.com/docs/en/setup"
    say "ES: Falta Claude Code; instalo Scroll Builder y lo conectas después."
  elif ! claude_session; then
    CLAUDE=nologin
    say "note: Claude Code has no session. Run: $LOGIN"
    say "ES: Claude Code no tiene la sesión iniciada."
  fi
}

# Sets REF: BANDEJA_VERSION, else the latest release tag, else main (and says why).
pick_ref() {
  REF="${BANDEJA_VERSION:-}"
  [ -z "$REF" ] || return 0
  REF=main
  if ! tags="$(GIT_TERMINAL_PROMPT=0 git ls-remote --tags --refs "$REPO" 'v*' 2> /dev/null)"; then
    say "warning: could not read the release tags from $REPO: using main (unreleased code)."
    say "  To pin a release, run again with BANDEJA_VERSION=vX.Y.Z"
    say "ES: No he podido leer las etiquetas: instalo main, que no es una versión publicada."
    return 0
  fi
  tag="$(printf '%s\n' "$tags" |
    sed -n 's#.*refs/tags/v\([0-9][0-9]*\.[0-9][0-9]*\.[0-9][0-9]*\)$#\1#p' |
    sort -t. -k1,1n -k2,2n -k3,3n | tail -n 1)"
  if [ -n "$tag" ]; then
    REF="v$tag"
  else
    say "note: there are no release tags yet: using main."
  fi
}

# --- What is ours ------------------------------------------------------------------------
# Only what this installer or Scroll Builder itself put there is ever replaced or removed.

tool_dir() {
  if has uv; then uv tool dir; else printf '%s' "${UV_TOOL_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/uv/tools}"; fi
}
bin_dir() {
  if has uv; then uv tool dir --bin; else printf '%s' "${UV_TOOL_BIN_DIR:-${XDG_BIN_HOME:-$HOME/.local/bin}}"; fi
}
receipt_requirements() { sed -n '/^requirements/,/^entrypoints/p' "$1" | sed '/^entrypoints/d'; }
# The git URL Bandeja was installed from (with its ?rev=), if it came from git.
receipt_git() { receipt_requirements "$1" | sed -n 's/.*name = "bandeja"[^}]*git = "\([^"]*\)".*/\1/p' | head -n 1; }

normal_url() {
  u="${1%%\?*}"
  u="${u%%#*}"
  u="${u%/}"
  printf '%s' "${u%.git}"
}

# The service files written by `bandeja init` run `python -m bandeja … serve`.
our_service() {
  grep -Eq '^ExecStart=.*(-m bandeja |bin/bandeja"? )|<string>bandeja</string>|bin/bandeja</string>' "$1"
}

# The command our self-updater points `bandeja` and `scrollbuilder` to.
updater_launcher() { printf '%s' "${XDG_DATA_HOME:-$HOME/.local/share}/bandeja/versiones/bin/bandeja"; }

# True if `scrollbuilder` exists and this program did not put it there.
foreign_alias() {
  a="$(bin_dir)/scrollbuilder"
  [ -e "$a" ] || [ -L "$a" ] || return 1
  case "$(readlink "$a" 2> /dev/null || true)" in
    "$(tool_dir)/bandeja/"* | "$(updater_launcher)") return 1 ;;
  esac
}

# check_ownership install|uninstall: stops, changing nothing, if a `bandeja` is someone else's.
check_ownership() {
  tools="$(tool_dir)"
  exe="$(bin_dir)/bandeja"
  RECEIPT="$tools/bandeja/uv-receipt.toml"
  if [ -f "$RECEIPT" ]; then
    origin="$(normal_url "$(receipt_git "$RECEIPT")")"
    ours_origin=no
    case "$origin" in
      "$(normal_url "$REPO")" | *github.com/sergimassabates1/bandeja | *github.com/sergimassabates1/scrollbuilder) ours_origin=yes ;;
    esac
    summary="$(cat "$tools"/bandeja/lib/python*/site-packages/bandeja-*.dist-info/METADATA 2> /dev/null |
      sed -n 's/^Summary: //p' | head -n 1)"
    case "$summary" in
      "Bandeja "*"Claude Code"* | "Scroll Builder"*"Claude Code"*) ;;
      *)
        [ -z "$summary" ] && [ "$ours_origin" = yes ] ||
          die "uv already has a tool called bandeja that is not this program ($tools/bandeja). Nothing was changed" \
            "Check it with: uv tool list. If you do not need it: uv tool uninstall bandeja, then run this again" \
            "Ya tienes otra herramienta de uv llamada bandeja; no la toco."
        ;;
    esac
    if [ "$1" = install ] && [ -n "$origin" ] && [ "$ours_origin" = no ]; then
      die "your bandeja was installed from another repository ($origin). Nothing was changed" \
        "Update it with: uv tool upgrade bandeja. To switch to this one: uv tool uninstall bandeja (your data stays), then run this again" \
        "Tu instalación viene de otro repositorio; no la sustituyo."
    fi
  fi
  if [ -e "$exe" ] || [ -L "$exe" ]; then
    case "$(readlink "$exe" 2> /dev/null || true)" in
      "$tools/bandeja/"* | "$(updater_launcher)") ;;
      *)
        die "there is another program at $exe (not installed by this). Nothing was changed" \
          "Move or rename it (or remove it with whatever installed it), then run this again" \
          "Ya hay otro programa llamado bandeja; no lo toco."
        ;;
    esac
  fi
  # `uv tool install --force` would overwrite someone else's `scrollbuilder`.
  if [ "$1" = install ] && foreign_alias; then
    die "there is another program at $(bin_dir)/scrollbuilder (not installed by this). Nothing was changed" \
      "Move or rename it (or remove it with whatever installed it), then run this again" \
      "Ya hay otro programa llamado scrollbuilder; no lo toco."
  fi
  service="$(unit_file)"
  [ "$SO" != mac ] || service="$(plist_file)"
  if [ -f "$service" ] && ! our_service "$service"; then
    die "there is a service at $service that does not run this program. Nothing was changed" \
      "Rename or remove that file, then run this again" \
      "Ya hay un servicio llamado bandeja que no es este; no lo toco."
  fi
}

# `uv tool upgrade` stays on the tag it was installed from: say it, with the way forward.
warn_pinned() {
  pinned="$(receipt_git "$RECEIPT" | sed -n 's/.*[?&]rev=\(v[0-9][^&#]*\).*/\1/p; s/.*[?&]tag=\(v[0-9][^&#]*\).*/\1/p')"
  [ -n "$pinned" ] || return 0
  pick_ref
  [ "$pinned" != "$REF" ] || return 0
  say "warning: you are still on $pinned; to move to $REF, with your own packages:"
  say "  uv tool install --force 'git+$REPO@$REF' --with <your packages>"
  say "ES: Sigues en $pinned; con la orden de arriba pasas a $REF."
}

has_voice() { case ",$extras," in *,voz,* | *,reunion,*) return 0 ;; esac; return 1; }

# New installs only: on-device dictation? Enter means yes; without a terminal it is not installed.
ask_voice() {
  q="$(both "Optional, you can add it later. Install on-device dictation? About 400 MB more, plus a 500 MB model the first time you dictate." "¿Dictado en este equipo?")"
  if ! has_tty; then
    [ "$DRY" != 1 ] || say "would not ask about on-device dictation (no terminal): not installed; --voice adds it"
    return 1
  fi
  if [ "$DRY" = 1 ]; then
    say "would ask (Enter = yes): $q"
    return 0
  fi
  printf '%s [Y/n] ' "$q"
  answer=""
  read -r answer < /dev/tty || answer="n"
  case "$answer" in
    "" | [Yy]* | [Ss]*) return 0 ;;
  esac
  return 1
}

# The requirement uv installs: the source in $source plus $extras.
spec() {
  e=""
  [ -z "$extras" ] || e="[$extras]"
  if [ -n "${BANDEJA_ORIGEN:-}" ]; then
    printf '%s' "$source$e"
  elif [ -n "$e" ]; then
    printf '%s' "bandeja$e @ $source"
  else
    printf '%s' "$source"
  fi
}

# Undo self-updating once the new program is in place (or before removing it): links and service go back to the uv tool.
# What you chose is kept, and the app turns it on again when it starts.
release_updater() {
  launcher="$(updater_launcher)"
  [ -x "$launcher" ] || return 0
  run "$launcher" actualizar soltar > /dev/null 2>&1 || remove_updater_timer
}

# macOS: the LaunchAgent that looks for versions.
remove_updater_agent() {
  label="gui/$(id -u)/com.bandeja.actualizar"
  if launchctl print "$label" > /dev/null 2>&1; then run launchctl bootout "$label" || true; fi
  agent="$HOME/Library/LaunchAgents/com.bandeja.actualizar.plist"
  [ ! -f "$agent" ] || run rm -f "$agent"
}

# The launcher runs whatever is installed now: an older version has no `actualizar`. Without the
# timer it stops looking for versions, and a newer one sets it up again.
remove_updater_timer() {
  if [ "$SO" = mac ]; then
    [ ! -f "$HOME/Library/LaunchAgents/com.bandeja.actualizar.plist" ] || remove_updater_agent
    return 0
  fi
  units="$HOME/.config/systemd/user"
  [ -f "$units/bandeja-actualizar.timer" ] || return 0
  say "note: self-updating is off with this version."
  run systemctl --user disable --now bandeja-actualizar.timer ||
    say "warning: could not stop bandeja-actualizar.timer; stop it by hand."
  run rm -f "$units/bandeja-actualizar.timer" "$units/bandeja-actualizar.service"
}

install_tool() { run uv tool install --python 3.13 --force --reinstall-package bandeja "$(spec)"; }

install_program() {
  extras=""
  new=1
  if [ -f "$RECEIPT" ]; then
    new=0
    reqs="$(receipt_requirements "$RECEIPT")"
    # Your own copy (editable or a folder) or extra packages (--with): reinstalling would drop them.
    if printf '%s' "$reqs" | grep -q 'editable = ' ||
      { [ -z "${BANDEJA_ORIGEN:-}" ] && printf '%s' "$reqs" | grep -q 'directory = '; } ||
      [ "$(printf '%s' "$reqs" | grep -o 'name = ' | wc -l)" -gt 1 ]; then
      step "Already installed with your own options: upgrading it as it is"
      run uv tool upgrade --reinstall-package bandeja bandeja ||
        die "the upgrade failed" "See the message above" "No se ha podido actualizar."
      warn_pinned
      if [ -n "$VOICE" ]; then
        say "warning: --voice and --no-voice do not change an install with your own options."
        say "  Reinstall it yourself, with or without bandeja[voz], keeping your own packages."
        say "ES: Con tus opciones propias, el dictado local se pone o se quita reinstalando tú con o sin bandeja[voz]."
      fi
      return 0
    fi
    extras="$(printf '%s' "$reqs" | sed -n 's/.*extras = \[\([^]]*\)\].*/\1/p' | tr -d '" ')"
    step "$(both "Updating Scroll Builder" "Actualizando")"
    # An update keeps what you chose: only the two options change it. `reunion` (meetings) shares the
    # dictation libraries but not the live text one, so `voz` is still added on top of it.
    case "$VOICE" in
      yes) case ",$extras," in *,voz,*) ;; *) extras="${extras:+$extras,}voz" ;; esac ;;
      no)
        extras="$(printf '%s' "$extras" | tr ',' '\n' | grep -vx voz | tr '\n' ',' | sed 's/,$//')"
        if has_voice; then
          say "note: on-device dictation stays: the meetings extra (reunion) uses the same libraries."
          say "  To remove both: run this with --uninstall (your data stays), then again with --no-voice."
          say "ES: El dictado local se queda porque lo usan las reuniones; para quitar ambos, desinstala y repite con --no-voice."
        fi
        ;;
      *) has_voice || say "note: on-device dictation is not installed; run this again with --voice to add it." ;;
    esac
  else
    if [ "$VOICE" = yes ] || { [ -z "$VOICE" ] && ask_voice; }; then extras=voz; fi
    step "$(both "Installing Scroll Builder (about a minute the first time)" "Instalando")"
  fi

  if [ -n "${BANDEJA_ORIGEN:-}" ]; then
    [ -e "$BANDEJA_ORIGEN" ] || die "BANDEJA_ORIGEN does not exist: $BANDEJA_ORIGEN" \
      "Point it to a source directory or a .whl file" "Esa ruta no existe."
    source="$BANDEJA_ORIGEN"
  else
    pick_ref
    say "version: $REF"
    source="git+$REPO@$REF"
  fi
  if install_tool; then return 0; fi
  # A new install must not fail just because the voice libraries do not fit this computer.
  if [ "$new" = 1 ] && has_voice; then
    say "warning: installing with on-device dictation failed: trying without it."
    say "ES: No he podido instalar el dictado local; instalo sin él. Para reintentarlo, añade --voice."
    extras=""
    if install_tool; then return 0; fi
  fi
  die "the installation failed" \
    "Check the message above and your network, then run this again" "La instalación ha fallado."
}

config_file() { printf '%s' "${BANDEJA_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/bandeja/config.toml}"; }
unit_file() { printf '%s' "$HOME/.config/systemd/user/bandeja.service"; }
wsl_unit_file() { printf '%s' "$HOME/.config/systemd/user/bandeja-wsl.service"; }
plist_file() { printf '%s' "$HOME/Library/LaunchAgents/com.bandeja.serve.plist"; }

# The port written at the top level of a config file, or nothing if it cannot be read.
read_port() {
  sed -n '/^[[:space:]]*\[/q; s/^[[:space:]]*port[[:space:]]*=[[:space:]]*\([0-9][0-9]*\)[[:space:]]*\(#.*\)\{0,1\}$/\1/p' \
    "$1" 2> /dev/null | head -n 1
}

port() {
  p="$(read_port "$(config_file)")"
  printf '%s' "${p:-8790}"
}

# `bootout` does not wait for the process to end, so `bootstrap` may need a few tries.
reload_service() {
  run launchctl bootout "$1" || true
  tries=0
  until run launchctl bootstrap "gui/$(id -u)" "$(plist_file)"; do
    tries=$((tries + 1))
    [ "$tries" -lt 30 ] || return 1
    sleep 1
  done
}

# An update with the service already in place: restart it and leave every file as it is.
restart_service() {
  if [ "$SO" = mac ]; then
    [ -f "$(plist_file)" ] || return 1
    label="gui/$(id -u)/com.bandeja.serve"
    # launchd keeps what it loaded: after self-updating, `kickstart` would start that command.
    if [ -x "$(updater_launcher)" ]; then
      reload_service "$label"
    else
      run launchctl kickstart -k "$label"
    fi
  else
    [ -f "$(unit_file)" ] || return 1
    run systemctl --user restart bandeja.service
  fi
}

next_steps() {
  if [ "$ES" != 1 ]; then
    say ""
    say "Scroll Builder is ready: http://127.0.0.1:$(port)"
    say "  1. Open it and sign in."
    say "  2. Ask something in Chat, then add a project folder (\"Add project…\")."
    say "  3. Connect your phone: Settings → Access → \"Connect a phone\"."
    return 0
  fi
  say ""
  say "Scroll Builder is ready: http://127.0.0.1:$(port)"
  say "ES: Lista. Entra con el usuario y la contraseña que acabas de poner."
  say "  1. Open it and sign in."
  say "  2. Ask something in Chat, then add a project folder (\"Add project…\")."
  say "  3. Connect your phone: Settings → Acceso → \"Conectar un móvil\"."
}

pending() {
  say ""
  say "Scroll Builder is installed. To finish the setup:"
  say "ES: Instalada. Falta configurarla:"
  n=1
  if [ "$CLAUDE" = missing ]; then
    if has_tty; then
      say "  $n. Install Claude Code, pasting this: $CLAUDE_INSTALL"
    else
      say "  $n. Install Claude Code: https://code.claude.com/docs/en/setup"
    fi
    n=$((n + 1))
  fi
  if [ "$CLAUDE" != ok ]; then
    say "  $n. $LOGIN"
    ! has_tty || say "     $(both "(API instead of a plan: add --console)" "(con la API en vez de un plan: añade --console)")"
    n=$((n + 1))
  fi
  say "  $n. $1 init${SETUP:+ --desde-movil $SETUP}"
}

setup() {
  if [ "$DRY" = 1 ]; then
    say "would run: bandeja init (or restart the service if it is already set up)"
    return 0
  fi
  bin="$(uv tool dir --bin)/bandeja"
  [ -x "$bin" ] || die "cannot find the bandeja command" \
    "Run: uv tool list   and check the messages above" "No encuentro el programa instalado."
  cmd="bandeja"
  # Older versions do not ship the `scrollbuilder` command.
  if [ -x "${bin%/bandeja}/scrollbuilder" ]; then
    cmd="scrollbuilder"
    bin="${bin%/bandeja}/scrollbuilder"
  fi
  case ":$ORIGINAL_PATH:" in
    *":${bin%/*}:"*) ;;
    *)
      cmd="$bin"
      if ! has_tty; then
        uv="$(command -v uv)"
        case ":$ORIGINAL_PATH:" in *":${uv%/*}:"*) uv=uv ;; esac
        say "note: ${bin%/*} is not in your PATH. Run: $uv tool update-shell (then open a new terminal)"
      fi
      ;;
  esac

  step "$(both "Setting up" "Configurando")"
  if restart_service; then
    say "Updated and restarted. Your configuration and data are untouched."
    say "ES: Actualizada; no he tocado tu configuración."
    if [ "$SO" = wsl ] && [ ! -f "$(wsl_unit_file)" ]; then
      say "note: to keep it running after you close the Ubuntu window, run: $cmd init"
      say "ES: Para que siga encendida al cerrar la ventana de Ubuntu, ejecuta: $cmd init"
    fi
    if [ -n "$SETUP" ]; then
      say "note: it was already set up, so what you prepared on your phone was not applied."
      say "ES: Ya estaba configurada: no aplico lo que preparaste en el móvil."
    fi
    say "http://127.0.0.1:$(port)"
    return 0
  fi
  offer_claude
  check_claude
  if [ "$CLAUDE" != ok ]; then
    pending "$cmd"
    return 0
  fi
  # A pinned older version does not know the phone code.
  if [ -n "$SETUP" ] && ! "$bin" init --help 2> /dev/null < /dev/null | grep -q -- --desde-movil; then
    say "note: this version cannot read what you prepared on your phone."
    SETUP=""
  fi
  if has_tty; then
    # The username and password are asked by `bandeja init` itself, straight from the terminal.
    if [ ! -f "$(dirname "$(config_file)")/auth.json" ]; then
      say "$(both "Now make up a username and a password. They are new, only for opening Scroll Builder (not your Claude or computer password)." "Ahora invéntate un usuario y una contraseña, solo para Scroll Builder.")"
    fi
    "$bin" init ${SETUP:+--desde-movil "$SETUP"} < /dev/tty || die "the setup did not finish" \
      "Fix what is shown above and run: $cmd init${SETUP:+ --desde-movil $SETUP}" "La configuración no ha terminado."
  elif [ -f "$(dirname "$(config_file)")/auth.json" ]; then
    "$bin" init --no-interactivo < /dev/null || die "the setup did not finish" \
      "Fix what is shown above and run: $cmd init" "La configuración no ha terminado."
  else
    say "No terminal here, so I cannot ask for a username and password."
    pending "$cmd"
    return 0
  fi
  # Without systemd `init` already said how to start it by hand.
  if [ "$SO" = mac ] || [ -f "$(unit_file)" ]; then
    next_steps
  else
    say ""
    say "One thing left, because this computer cannot start it by itself. Paste this and leave the window open:"
    say "ES: Sin arranque automático: pega esto y deja la ventana abierta."
    say ""
    say "    $cmd serve"
    say ""
    say "Then open this address in your browser: http://127.0.0.1:$(port)"
    say "ES: Después abre esa dirección en el navegador."
  fi
}

# The configuration file the service really uses (`init --config` may point elsewhere).
service_config() {
  used=""
  if [ -f "$(unit_file)" ]; then
    used="$(sed -n 's/^ExecStart=.* --config "\{0,1\}\(.*[^"]\)"\{0,1\} serve$/\1/p' "$(unit_file)")"
  fi
  printf '%s' "${used:-$(config_file)}"
}

# The configuration folder the service uses, and where Scroll Builder keeps its remote access state.
access_dir() {
  cfg="$(service_config)"
  auth="$(sed -n 's/^auth_path *= *"\(.*\)".*/\1/p' "$cfg" 2> /dev/null | head -n 1)"
  case "$auth" in
    \~/*) auth="$HOME/${auth#??}" ;;
  esac
  dirname "${auth:-$cfg}"
}

# publications <tailscale serve status> <port>: one line per published address that proxies to that
# port, "<https|http> <its port> <ours|mixed>" (mixed: it also serves something else).
publications() {
  printf '%s\n\n' "$1" | {
    pub="" mine=0 other=0
    while IFS= read -r line; do
      case "$line" in
        "|--"*)
          if printf '%s\n' "$line" | grep -Eq "proxy [a-z+]*:?/*(127\.0\.0\.1|localhost):$2([^0-9]|\$)"; then
            mine=1
          else
            other=1
          fi
          ;;
        http://* | https://* | "")
          if [ -n "$pub" ] && [ "$mine" = 1 ]; then
            if [ "$other" = 0 ]; then printf '%s ours\n' "$pub"; else printf '%s mixed\n' "$pub"; fi
          fi
          pub="" mine=0 other=0
          [ -n "$line" ] || continue
          url="${line%% *}"
          scheme="${url%%:*}"
          rest="${url#*://}"
          rest="${rest%/}"
          case "$rest" in
            *:*) n="${rest##*:}" ;;
            *) if [ "$scheme" = https ]; then n=443; else n=80; fi ;;
          esac
          pub="$scheme $n"
          ;;
      esac
    done
  }
}

# Turns off only what proxies to the port in our configuration; without that port, nothing.
stop_tailscale() {
  stuck="Scroll Builder may still be published with Tailscale and I could not turn it off. Nothing was removed"
  p="$(read_port "$(service_config)")"
  if [ -z "$p" ]; then
    say "note: I cannot read the port in $(service_config), so I did not turn off anything in Tailscale."
    say "  Check it with: tailscale serve status   then turn yours off with: tailscale serve --https=<port> off"
    say "ES: No leo el puerto en la configuración: no apago nada en Tailscale. Míralo y apaga lo tuyo."
    return 0
  fi
  served="$(tailscale serve status 2>&1)" ||
    die "$stuck" "Run: tailscale serve status   then run --uninstall again" "No he podido mirar Tailscale."
  found="$(publications "$served" "$p")"
  if [ -z "$found" ]; then
    # Our port shows up but not as expected: do not guess, and do not leave it published.
    printf '%s\n' "$served" | grep -Eq "(127\.0\.0\.1|localhost):$p([^0-9]|\$)" || return 0
    die "$stuck" "Run: tailscale serve status   turn off what points to port $p, then run --uninstall again" \
      "No entiendo lo que publica Tailscale; apaga tú lo del puerto $p."
  fi
  # Fed by a here-document, not by a pipe: `die` has to stop the whole script.
  while read -r scheme n kind; do
    if [ "$kind" != ours ]; then
      say "note: Tailscale port $n serves port $p and also something else: left as it is."
      say "ES: El puerto $n de Tailscale sirve también otra cosa: no lo toco."
      continue
    fi
    say "$(both "Turning off the Tailscale address on port $n" "Apagando la dirección de Tailscale")"
    run tailscale serve "--$scheme=$n" off ||
      die "$stuck" "Run: sudo tailscale serve --$scheme=$n off   then run --uninstall again" \
        "No he podido apagar Tailscale."
  done << EOF
$found
EOF
}

# Whatever publishes Scroll Builder outside this computer goes first: if it cannot be turned off,
# stop before removing anything.
stop_remote_access() {
  dir="$(access_dir)"
  if [ -f "$dir/acceso.json" ] && grep -q '"modo": *"tailscale"' "$dir/acceso.json"; then
    if has tailscale; then
      stop_tailscale
    else
      say "note: Tailscale access was on, but there is no tailscale command here. Check the Tailscale app."
    fi
  fi

  if [ "$SO" = mac ]; then
    tunnel="$HOME/Library/LaunchAgents/com.bandeja.cloudflared.plist"
  else
    tunnel="$HOME/.config/systemd/user/bandeja-cloudflared.service"
  fi
  [ -f "$tunnel" ] || return 0
  if ! grep -q 'secretos/cloudflare.token' "$tunnel"; then
    say "note: $tunnel was not written by Scroll Builder: left as it is."
    return 0
  fi
  say "$(both "Stopping the Cloudflare tunnel" "Parando el túnel de Cloudflare")"
  stuck="the Cloudflare tunnel is still publishing Scroll Builder and I could not stop it. Nothing else was removed"
  if [ "$SO" = mac ]; then
    label="gui/$(id -u)/com.bandeja.cloudflared"
    if ! run launchctl bootout "$label" && launchctl print "$label" > /dev/null 2>&1; then
      die "$stuck" "Run: launchctl bootout $label   then run --uninstall again" "El túnel sigue en marcha."
    fi
    run rm -f "$tunnel"
  else
    run systemctl --user disable --now bandeja-cloudflared.service ||
      die "$stuck" "Run: systemctl --user disable --now bandeja-cloudflared   then run --uninstall again" \
        "El túnel sigue en marcha."
    run rm -f "$tunnel"
    run systemctl --user daemon-reload || true
  fi
  # The same as turning it off in the app: whoever has the token can start the tunnel.
  run rm -f "$dir/secretos/cloudflare.token"
  say "You can delete the tunnel itself in the Cloudflare dashboard."
}

uninstall() {
  step "$(both "Removing Scroll Builder" "Desinstalando")"
  check_ownership uninstall
  stop_remote_access
  release_updater
  if [ "$SO" = mac ]; then
    remove_updater_agent
    if [ -f "$(plist_file)" ]; then
      run launchctl bootout "gui/$(id -u)/com.bandeja.serve" || true
      run rm -f "$(plist_file)"
    fi
  elif [ -f "$(unit_file)" ]; then
    run systemctl --user disable --now bandeja.service ||
      say "note: could not stop the service; if it is running, stop it by hand."
    run rm -f "$(unit_file)" "$(wsl_unit_file)"
    run systemctl --user daemon-reload || true
  fi
  if has uv && uv tool list 2> /dev/null | grep -q '^bandeja '; then
    # uv removes its commands by path: set aside a `scrollbuilder` that is someone else's.
    alias_exe="$(bin_dir)/scrollbuilder"
    keep=
    if [ "$DRY" != 1 ] && foreign_alias; then
      keep="$alias_exe.keep.$$"
      mv "$alias_exe" "$keep"
    fi
    removed=yes
    run uv tool uninstall bandeja || removed=no
    [ -z "$keep" ] || mv "$keep" "$alias_exe"
    [ "$removed" = yes ] || die "could not uninstall the program" \
      "Run: uv tool uninstall bandeja" "No se ha podido desinstalar."
  else
    say "$(both "The program was not installed with uv." "No estaba instalado.")"
  fi
  say ""
  say "Your configuration and data are kept. Delete them yourself if you want them gone:"
  say "ES: Tu configuración y tus datos siguen aquí:"
  say "  $(dirname "$(config_file)")"
  say "  ${XDG_DATA_HOME:-$HOME/.local/share}/bandeja"
  say "  ${XDG_STATE_HOME:-$HOME/.local/state}/bandeja"
}

# `--try`: run it once from a temporary environment (`scrollbuilder try`). Nothing is installed.
# Without uv, a temporary copy of it (with its Python and cache) goes to a folder that is deleted
# at the end: asking to install uv would not be "try without installing".
try_it() {
  [ "$VOICE" != yes ] ||
    say "$(both "note: --voice does nothing with --try: the trial has no on-device dictation." "--voice no se aplica con --try: la prueba no tiene dictado local.")"
  check_git
  uvx=uvx
  if ! has uv; then
    say "$(both "uv (Astral's Python tool runner) is not here: downloading a temporary copy, deleted when you close the trial. Nothing gets installed." "Falta uv: bajo una copia temporal que se borra al cerrar; no se instala nada.")"
    if [ "$DRY" = 1 ]; then
      say "would download uv into a temporary folder"
    else
      has curl || die "curl is missing" "Install curl, then run this again" "Falta curl."
      TRY_DIR="$(mktemp -d "${TMPDIR:-/tmp}/scrollbuilder-uv-XXXXXX")" ||
        die "cannot create a temporary folder" "Check TMPDIR and the free space" "No puedo crear una carpeta temporal."
      trap 'rm -rf "$TRY_DIR"' EXIT
      # With a handler (not ignored) the shell waits for the trial to close before cleaning up.
      trap : INT
      trap 'exit 1' HUP TERM
      curl -LsSf https://astral.sh/uv/install.sh |
        env UV_UNMANAGED_INSTALL="$TRY_DIR/bin" sh > "$TRY_DIR/uv-install.log" 2>&1 || true
      [ -x "$TRY_DIR/bin/uvx" ] || die "could not download uv" \
        "Check your network and run this again" "No he podido bajar uv."
      export UV_CACHE_DIR="$TRY_DIR/cache" UV_PYTHON_INSTALL_DIR="$TRY_DIR/python"
      export UV_PYTHON_BIN_DIR="$TRY_DIR/bin" UV_TOOL_DIR="$TRY_DIR/tools"
      uvx="$TRY_DIR/bin/uvx"
    fi
  fi
  if [ -n "${BANDEJA_ORIGEN:-}" ]; then
    source="$BANDEJA_ORIGEN"
  else
    pick_ref
    source="git+$REPO@$REF"
  fi
  if [ "$DRY" = 1 ]; then
    say "would run: uvx --from $source scrollbuilder try"
    return 0
  fi
  step "$(both "Starting the trial (about a minute the first time)" "Arrancando la prueba")"
  set -- --python 3.13 --refresh-package bandeja --from "$source" scrollbuilder try
  # With `curl | sh` stdin is this script: give the trial the terminal, if there is one.
  if has_tty; then "$uvx" "$@" < /dev/tty; else "$uvx" "$@" < /dev/null; fi ||
    die "the trial did not finish" "Read the message above" "La prueba no ha terminado bien."
}

# Spanish where it already is (a config without `idioma = "en"`, or a user or board from before there
# was a config) and on a new install on a computer set to Spanish (the same rule as `bandeja init`).
detect_language() {
  ES=1
  [ -n "${HOME:-}" ] || return 0
  if [ -f "$(config_file)" ]; then
    ! grep -Eq '^idioma[[:space:]]*=[[:space:]]*"en"' "$(config_file)" || ES=0
  elif [ ! -f "$(dirname "$(config_file)")/auth.json" ] &&
    [ ! -f "${XDG_DATA_HOME:-$HOME/.local/share}/bandeja/tablero.db" ]; then
    case "${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}" in
      es | es[_.@]*) ;;
      *) ES=0 ;;
    esac
  fi
}

main() {
  set -eu
  detect_language
  VOICE=""
  SETUP=""
  DRY=0
  ASK=1
  REMOVE=0
  TRY=0
  REPO="${BANDEJA_REPO:-https://github.com/sergimassabates1/scrollbuilder}"
  for arg in "$@"; do
    case "$arg" in
      --dry-run) DRY=1 ;;
      --uninstall) REMOVE=1 ;;
      --try) TRY=1 ;;
      --no-interactive) ASK=0 ;;
      --voice) VOICE=yes ;;
      --no-voice) VOICE=no ;;
      --setup=*)
        SETUP="${arg#--setup=}"
        case "$SETUP" in
          "" | *[!A-Za-z0-9_-]*)
            die "the phone code is not valid" "Copy the whole command again, or remove --setup" \
              "El código del móvil no vale: cópialo otra vez entero."
            ;;
        esac
        ;;
      -h | --help)
        usage
        return 0
        ;;
      *) die "unknown option: $arg" "See --help" "Opción desconocida." ;;
    esac
  done
  [ -n "${HOME:-}" ] || die "HOME is not set" "Run it from your own user" "Falta HOME."
  check_system
  # uv and Claude Code usually live in ~/.local/bin, which is not always in the PATH.
  # The menu launcher (.deb) has already added folders: it passes the PATH it started with.
  ORIGINAL_PATH="${SCROLLBUILDER_PATH:-$PATH}"
  PATH="$PATH:${XDG_BIN_HOME:-$HOME/.local/bin}:$HOME/.cargo/bin"
  # With the Windows `claude` in front (WSL), the Linux one has to win.
  case "$SO:$(command -v claude 2> /dev/null)" in
    wsl:/mnt/?/*) PATH="${XDG_BIN_HOME:-$HOME/.local/bin}:$PATH" ;;
  esac
  export PATH
  if [ "$REMOVE" = 1 ]; then
    uninstall
    return 0
  fi
  say "$(both "Scroll Builder is in public beta: things may break." "Está en beta: algo puede fallar.")"
  if [ "$TRY" = 1 ]; then
    try_it
    return 0
  fi
  if ! have_claude && has_tty && ! installed; then
    say ""
    say "$(both "Before you start: Scroll Builder needs Claude Code with your own Claude account: a paid plan (Pro or higher, claude.com/pricing) or an Anthropic Console account (API, paid per use). A ChatGPT account does not work here. Without one, press Ctrl+C now: nothing has been installed." "Antes de empezar: necesitas Claude Code con tu propia cuenta de Claude: un plan de pago (Pro o superior, claude.com/pricing) o una cuenta de Anthropic Console (API, pago por uso). Una cuenta de ChatGPT no sirve aquí. Si no la tienes, pulsa Ctrl+C ahora: no se ha instalado nada.")"
  fi
  step "$(both "Checking your system ($SO)" "Comprobando tu equipo")"
  check_git
  check_uv
  check_ownership install
  if ! have_claude; then
    if [ "$DRY" = 1 ] && has_tty; then
      say "would ask to install Claude Code with: $CLAUDE_INSTALL"
    elif has_tty && ! installed; then
      say "$(both "Claude Code is not here yet: I will offer to install it in a moment." "Falta Claude Code: ahora te ofrezco instalarlo.")"
    else
      say "note: Claude Code not found yet; you will need it (https://code.claude.com/docs/en/setup)"
    fi
  fi
  install_program
  # Only now: if a check or the installation fails, self-updating stays as it was.
  release_updater
  setup
}

{ main "$@"; }
