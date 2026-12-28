#!/bin/bash
# CI only: a fresh Ubuntu as a person leaves it after its first run (their user, systemd), plus a
# fake `claude` that is already signed in.
set -euxo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq git curl > /dev/null
id ci > /dev/null 2>&1 || useradd -m -s /bin/bash ci
printf '[boot]\nsystemd=true\n[user]\ndefault=ci\n' > /etc/wsl.conf
printf '#!/bin/sh\n[ "$1" = "auth" ] && echo "{\\"loggedIn\\": true}" || echo "2.0.0 (fake)"\n' \
  > /usr/local/bin/claude
chmod +x /usr/local/bin/claude
# In a pull request the installer puts that same commit, not the last release; with a tag, what
# people will get: the last release.
if [ -n "${1:-}" ]; then echo "export BANDEJA_VERSION=$1" > /etc/profile.d/scrollbuilder-ci.sh; fi
