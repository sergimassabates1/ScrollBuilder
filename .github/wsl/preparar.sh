#!/bin/bash
# Deja Scroll Builder instalado con systemd dentro de una distro WSL2 recién creada (solo CI).
#   preparar.sh root <repo>   usuario, systemd y lo que falte
#   preparar.sh app  <repo>   instala la app como la persona y la arranca (claude de mentira)
set -euxo pipefail

repo="$2"

if [ "$1" = root ]; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq git curl dbus-x11 >/dev/null
  id ci >/dev/null 2>&1 || useradd -m -s /bin/bash ci
  printf '[boot]\nsystemd=true\n[user]\ndefault=ci\n' >/etc/wsl.conf
  printf '#!/bin/sh\n[ "$1" = "auth" ] && echo "{\\"loggedIn\\": true}" || echo "2.0.0 (falso)"\n' \
    >/usr/local/bin/claude
  chmod +x /usr/local/bin/claude
  cp -r "$repo" /opt/repo
  chown -R ci:ci /opt/repo
  exit 0
fi

cd /opt/repo
export PATH="$HOME/.local/bin:$PATH"
systemctl --user show-environment >/dev/null
curl -LsSf https://astral.sh/uv/install.sh | sh
uv tool install --python 3.13 .
printf '%s\n' 'contraseña-de-prueba-1' |
  bandeja init --no-interactivo --usuario ci --password-stdin --no-abrir
loginctl show-user ci -p Linger
