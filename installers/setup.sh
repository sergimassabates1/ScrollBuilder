#!/bin/sh
# Guided setup behind the desktop installers (macOS app, Windows .exe inside WSL2).
# Does by itself what the website asked people to type: Claude Code, sign in, Scroll Builder.
# The sign in happens in the person's own browser: nothing here reads any credential.
#
#   setup.sh <folder that holds install.sh>
#
# SCROLLBUILDER_UI=1: a window drives this instead of a person at a console. Nothing waits for Enter,
# and the lines starting with @ tell the window where it is: @step tools|claude|signin|app|account,
# @url <address to open>, @google-failed, @done <address of the app>, @error <why>. What the window writes to standard
# input: any line to start the sign in, then the sign-in code if Claude asks for it, and for the
# account either `google` (and `cancel` to give up) or `password`, the username and the password.
set -eu

share="${1:?usage: setup.sh <folder with install.sh>}"
PATH="$HOME/.local/bin:$PATH"
export PATH

ui() { [ "${SCROLLBUILDER_UI:-}" = 1 ]; }

# step <name for the window> <line for the person>
step() {
  if ui; then printf '@step %s\n' "$1"; fi
  printf '\n==> %s\n' "$2"
}

stop() {
  if ui; then
    printf '@error %s\n' "$1"
    exit 1
  fi
  printf '\n%s\nNothing is broken: open the installer again to continue where you left off.\n' "$1"
  printf 'Press Enter to close this window. '
  read -r _ || true
  exit 1
}

# WSL adds the Windows PATH to Ubuntu's: a `claude` that lives there (/mnt/c/...) does not work inside
# Ubuntu and has another sign in.
have_claude() {
  case "$(command -v claude 2> /dev/null)" in
    "" | */mnt/?/*) return 1 ;;
  esac
}

# macOS has no git until Apple's command line tools are there.
if [ "$(uname -s)" = Darwin ] && ! xcode-select -p > /dev/null 2>&1; then
  step tools "Your Mac needs Apple's developer tools. A window from Apple is opening: click Install."
  xcode-select --install > /dev/null 2>&1 || true
  if ui; then
    # No console to press Enter in: look until Apple has finished (30 minutes at most).
    waited=0
    while ! xcode-select -p > /dev/null 2>&1 && [ "$waited" -lt 1800 ]; do
      sleep 10
      waited=$((waited + 10))
    done
  else
    printf 'When Apple says it has finished, press Enter here. '
    read -r _ || true
  fi
  xcode-select -p > /dev/null 2>&1 || stop "Apple's tools are not installed yet."
fi

if ! have_claude; then
  step claude "1 of 3. Installing Claude Code (from claude.ai). It shows no progress: wait."
  curl -fsSL https://claude.ai/install.sh | bash || stop "Claude Code did not install."
  have_claude || stop "Claude Code installed, but I cannot find it."
fi

if ! claude auth status < /dev/null 2> /dev/null | grep -q '"loggedIn": *true'; then
  step signin "2 of 3. Sign in to Claude in your browser. It needs a paid Claude plan."
  # With a window, the browser only opens when the person presses the button.
  if ui; then read -r _ || exit 0; fi
  claude auth login || stop "You are not signed in to Claude."
fi

step app "3 of 3. Installing Scroll Builder. It will ask you for a username and a password."
# install.sh would stop to ask about `uv`: opening the installer already said yes.
if ! command -v uv > /dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh || stop "uv did not install."
fi

# A first install asks nothing about extras: no on-device dictation (900 MB; `--voice` adds it later).
# An update passes nothing, so it keeps what is there.
voice=--no-voice
if command -v bandeja > /dev/null 2>&1; then voice=; fi
quiet=
if ui; then quiet=--no-interactive; fi # the window creates the account (`bandeja init`) itself
# shellcheck disable=SC2086
sh "$share/install.sh" $voice $quiet || stop "Scroll Builder did not install."

# The window: the account is made here, with what the person chose in it.
ui || exit 0
config="${BANDEJA_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/bandeja/config.toml}"
auth="$(dirname "$config")/auth.json"
# create <username>: the password comes through standard input, never on a command line.
create() {
  bandeja init --no-interactivo --usuario "$1" --password-stdin --no-abrir ||
    stop "Scroll Builder did not install."
}
while [ ! -f "$auth" ]; do
  echo "@step account"
  IFS= read -r way || exit 0
  case "$way" in
    google)
      if bandeja vincular --cancelable; then
        # The account is the way in: a random password nobody knows, changeable from Settings.
        head -c 32 /dev/urandom | base64 | create "$(id -un)"
      else
        echo "@google-failed"
      fi
      ;;
    password)
      IFS= read -r user || exit 0
      IFS= read -r password || exit 0
      printf '%s\n' "$password" | create "$user"
      password=
      ;;
  esac
done

# The window only says it is ready once the app answers: `init` also ends well when nothing can start
# it (an Ubuntu without systemd). The port is in the config: `init` picks another if 8790 is taken.
address() {
  port="$(sed -n 's/^port *= *\([0-9][0-9]*\).*/\1/p' "$config" 2> /dev/null | head -n 1)"
  printf 'http://127.0.0.1:%s' "${port:-8790}"
}
# answers: is it there within 10 seconds?
answers() {
  waited=0
  while ! curl -s --max-time 3 "$(address)/api/salud" 2> /dev/null | grep -q '"bandeja": *true'; do
    [ "$waited" -lt 10 ] || return 1
    sleep 1
    waited=$((waited + 1))
  done
}
if ! answers; then
  # An earlier try may have left the account without a running app: `init` puts it back.
  bandeja init --no-interactivo --no-abrir < /dev/null || true
  answers || stop "Scroll Builder did not start."
fi
echo "@done $(address)"
