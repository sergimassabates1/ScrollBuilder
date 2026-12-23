#!/bin/bash
# Prueba en un Linux limpio: sin git, sin python, sin claude, sin el repo.
export PATH="$HOME/.local/bin:$PATH"
fallos=0
ok()  { echo "  ✔ $1"; }
mal() { echo "  ✘ $1"; fallos=$((fallos+1)); }
echo "== 0. Entorno limpio"
command -v git >/dev/null && mal "hay git" || ok "no hay git"
command -v python3 >/dev/null && mal "hay python3" || ok "no hay python del sistema"
command -v claude >/dev/null && mal "hay claude" || ok "no hay claude (aún)"
echo "== 1. uv tool install del .whl"
t0=$(date +%s.%N)
uv tool install ./bandeja-*.whl 2>&1 | tail -4
rc=${PIPESTATUS[0]}
t1=$(date +%s.%N)
[ "$rc" = 0 ] && ok "instalado en $(echo "$t1 - $t0" | bc 2>/dev/null || awk "BEGIN{print $t1-$t0}") s (incluye bajar Python 3.13 y dependencias)" || mal "uv tool install falló ($rc)"
command -v bandeja >/dev/null && ok "bandeja en el PATH" || mal "bandeja no está en el PATH"
echo "== 2. doctor sin claude: debe FALLAR (un verde aquí sería falso)"
bandeja doctor; rc=$?
[ "$rc" != 0 ] && ok "doctor sale con $rc" || mal "doctor dio verde sin claude"
echo "== 3. init sin interacción (sin servicio, sin navegador)"
mkdir -p "$HOME/.local/stub"
printf '#!/bin/sh\n[ "$1 $2" = "auth status" ] && echo "{\\"loggedIn\\": false}"\n' > "$HOME/.local/stub/claude"
chmod +x "$HOME/.local/stub/claude"
export PATH="$HOME/.local/stub:$PATH"
printf '%s\n' 'una-clave-de-prueba-123' | bandeja init --no-interactivo --usuario prueba --password-stdin --no-servicio --no-abrir; rc=$?
[ "$rc" != 0 ] && ok "init con claude sin sesión falla (rc $rc), sin falso verde" || mal "init dio verde sin sesión de claude"
printf '#!/bin/sh\n[ "$1 $2" = "auth status" ] && echo "{\\"loggedIn\\": true}"\n' > "$HOME/.local/stub/claude"
printf '%s\n' 'una-clave-de-prueba-123' | bandeja init --no-interactivo --usuario prueba --password-stdin --no-servicio --no-abrir 2>&1 | tail -12; rc=${PIPESTATUS[1]}
echo "  (init con sesión simulada: rc $rc)"
echo "== 4. serve y 401 sin login"
bandeja serve >/tmp/serve.log 2>&1 &
pid=$!
for i in $(seq 1 40); do curl -s -o /dev/null http://127.0.0.1:8790/api/yo && break; sleep 0.5; done
c=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8790/api/yo)
[ "$c" = 401 ] && ok "GET /api/yo sin login -> 401" || mal "GET /api/yo sin login -> $c"
c=$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:8790/api/tareas)
echo "  (GET /api/tareas sin login -> $c)"
c=$(curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d '{"usuario":"prueba","password":"mala-mala-mala"}' http://127.0.0.1:8790/login)
[ "$c" = 401 ] && ok "login con clave mala -> 401" || mal "login con clave mala -> $c"
c=$(curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' -d '{"usuario":"prueba","password":"una-clave-de-prueba-123"}' http://127.0.0.1:8790/login)
[ "$c" = 200 ] && ok "login con la clave buena -> 200" || mal "login con la clave buena -> $c"
echo "== 5. doctor con la web viva"
bandeja doctor; rc=$?
[ "$rc" = 0 ] && ok "doctor en verde (rc 0)" || mal "doctor rc $rc"
kill $pid 2>/dev/null; wait $pid 2>/dev/null
echo "== RESULTADO: $([ $fallos = 0 ] && echo PASA || echo "FALLA ($fallos)")"
exit $fallos
