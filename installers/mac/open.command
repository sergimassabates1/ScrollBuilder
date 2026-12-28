#!/bin/sh
# What "Scroll Builder.app" runs inside Terminal: set up the first time, open the app after.
here="$(cd "$(dirname "$0")" && pwd)"
config="${BANDEJA_CONFIG:-${XDG_CONFIG_HOME:-$HOME/.config}/bandeja/config.toml}"
url() {
  port="$(sed -n 's/^port *= *\([0-9][0-9]*\).*/\1/p' "$config" 2> /dev/null | head -n 1)"
  printf 'http://127.0.0.1:%s' "${port:-8790}"
}
if [ -f "$(dirname "$config")/auth.json" ] && curl -s -o /dev/null --max-time 2 "$(url)/api/yo"; then
  open "$(url)"
else
  sh "$here/setup.sh" "$here"
fi
