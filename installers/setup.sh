#!/bin/sh
# Guided setup behind the desktop installers (macOS app, Windows .exe inside WSL2).
# Does by itself what the website asked people to type: Claude Code, sign in, Scroll Builder.
# The sign in happens in the person's own browser: nothing here reads any credential.
#
#   setup.sh <folder that holds install.sh>
set -eu

share="${1:?usage: setup.sh <folder with install.sh>}"
PATH="$HOME/.local/bin:$PATH"
export PATH

step() { printf '\n==> %s\n' "$1"; }

stop() {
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
  step "Your Mac needs Apple's developer tools. A window from Apple is opening: click Install."
  xcode-select --install > /dev/null 2>&1 || true
  printf 'When Apple says it has finished, press Enter here. '
  read -r _ || true
  xcode-select -p > /dev/null 2>&1 || stop "Apple's tools are not installed yet."
fi

if ! have_claude; then
  step "1 of 3. Installing Claude Code (from claude.ai). It shows no progress: wait."
  curl -fsSL https://claude.ai/install.sh | bash || stop "Claude Code did not install."
  have_claude || stop "Claude Code installed, but I cannot find it."
fi

if ! claude auth status < /dev/null 2> /dev/null | grep -q '"loggedIn": *true'; then
  step "2 of 3. Sign in to Claude in your browser. It needs a paid Claude plan."
  claude auth login || stop "You are not signed in to Claude."
fi

step "3 of 3. Installing Scroll Builder. It will ask you for a username and a password."
# install.sh would stop to ask about `uv`: opening the installer already said yes.
if ! command -v uv > /dev/null 2>&1; then
  curl -LsSf https://astral.sh/uv/install.sh | sh || stop "uv did not install."
fi

# A first install asks nothing about extras: no on-device dictation (900 MB; `--voice` adds it later).
# An update passes nothing, so it keeps what is there.
voice=--no-voice
if command -v bandeja > /dev/null 2>&1; then voice=; fi
sh "$share/install.sh" $voice || stop "Scroll Builder did not install."
