#!/usr/bin/env bash
# Monta un repo de prueba, encola 4 cambios (uno roto), mata la cola en plena prueba y en plena
# instalación, y luego mete un quinto que pasa las pruebas pero no arranca.
set -uo pipefail
A="$(cd "$(dirname "$0")" && pwd)"; M="$A/mundo"; PY=/usr/bin/python3
quitar() { systemctl --user stop ensayo679-cola.timer ensayo679-cola.service ensayo679-app.service 2>/dev/null; systemctl --user reset-failed 'ensayo679-*' 2>/dev/null; true; }
trap quitar EXIT; quitar
if [ -d "$M" ]; then mv "$M" "$M.$(date +%s)"; fi
mkdir -p "$M/versiones" "$M/w"; W="$M/w"
g() { git -C "$W" -c user.name=autor -c user.email=autor@example.invalid -c core.hooksPath=/dev/null "$@"; }
git init -q --bare -b main "$M/origen.git"; git init -q --bare "$M/entrada.git"; git init -q -b main "$W"; g remote add origin "$M/origen.git"
cat > "$W/app.py" <<'P'
import http.server, pathlib
import tienda, arranque
V = (pathlib.Path(__file__).parent / "VERSION").read_text()
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.end_headers()
        self.wfile.write((V if self.path == "/version" else tienda.portada()).encode())
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", 18679), H).serve_forever()
P
echo '# lo que hace falta al arrancar' > "$W/arranque.py"
printf 'import titulo, carrito, buscador, pie\ndef portada(): return " | ".join([titulo.TEXTO, str(carrito.total([10, 5])), buscador.TEXTO, pie.TEXTO])\n' > "$W/tienda.py"
echo 'TEXTO = "Tienda"' > "$W/titulo.py"; echo 'def total(x): return sum(x)' > "$W/carrito.py"
echo 'TEXTO = "sin buscador"' > "$W/buscador.py"; echo 'TEXTO = "sin pie"' > "$W/pie.py"
cat > "$W/test_tienda.py" <<'P'
import time, unittest, carrito, tienda
class T(unittest.TestCase):
    def test_portada(self): time.sleep(2); self.assertIn("|", tienda.portada())
    def test_total_del_carrito(self): self.assertEqual(carrito.total([10, 5]), 15)
P
g add -A; g commit -qm base; g push -q origin main
B=$(g rev-parse HEAD); mkdir "$M/versiones/$B"; g archive "$B" | tar x -C "$M/versiones/$B"; printf %s "$B" > "$M/versiones/$B/VERSION"; ln -s "$M/versiones/$B" "$M/actual"
cambio() { # fichero, contenido, título, [tarea]: un commit local, sin rama subida ni PR
  g checkout -q --detach main; printf '%s\n' "$2" > "$W/$1"; g commit -qam "$3"
  $PY "$A/cola.py" pedir "$W" autor "$3" ${4:+--tarea "$4"}; }
revisar() { $PY "$A/cola.py" revisar "$1" "$2"; }
systemd-run --user --quiet --unit ensayo679-app -p Restart=no $PY -B "$M/actual/app.py"
q() { $PY - "$M/cola.db" "$1" <<'P'
import sqlite3, sys
try: print(sqlite3.connect(sys.argv[1], timeout=20).execute(sys.argv[2]).fetchone()[0])
except Exception: print("")
P
}
espera() { for _ in $(seq 400); do [ "$(q "$1")" = "$2" ] && return 0; sleep 0.05; done; echo "NO LLEGÓ: $1"; return 1; }
matar() { systemctl --user kill -s KILL ensayo679-cola.service && echo "$(date +%T) >>> proceso matado (kill -9) $1"; q "INSERT INTO eventos VALUES(strftime('%s','now'),0,'>>> kill -9 $1') RETURNING 'apuntado'"; }
revisar "$(cambio titulo.py 'TEXTO = "Tienda de Ana"' "Título nuevo" EJ-1)" revisor
revisar "$(cambio carrito.py 'def total(x): return sum(x) * 0.9' "Descuento" EJ-2)" revisor
revisar "$(cambio buscador.py 'TEXTO = "buscador"' "Buscador" EJ-3)" revisor
revisar "$(cambio pie.py 'TEXTO = "contacto"' "Pie de página")" revisor
QUINTO=$(cambio arranque.py 'raise SystemExit("falta un ajuste")' "Ajuste nuevo"); revisar "$QUINTO" autor
echo "--- 4 revisados y uno que se aprobó a sí mismo; arranca el servicio"
systemd-run --user --quiet --unit ensayo679-cola --on-active=1 --timer-property=OnUnitInactiveSec=1 --timer-property=AccuracySec=100ms $PY -B "$A/cola.py" pasada
espera "SELECT count(*)>0 FROM eventos WHERE que LIKE 'prueba %'" 1; sleep 0.7; matar "en plena prueba"
espera "SELECT fase FROM tandas WHERE id=1" comprobar; matar "recién instalado, sin comprobar"
espera "SELECT count(*) FROM tandas WHERE fase='hecha'" 2; sleep 2
$PY "$A/cola.py" estado; echo "la app dice: $(curl -s http://127.0.0.1:18679/)"
echo "--- 5º cambio, ya revisado por otro: pasa las pruebas y no arranca"
revisar "$QUINTO" revisor
espera "SELECT count(*) FROM tandas WHERE fase='hecha'" 3
$PY "$A/cola.py" estado; echo "la app dice: $(curl -s http://127.0.0.1:18679/)"
echo "main: $(git -C "$M/origen.git" log --oneline main | cut -d' ' -f2- | paste -sd, )"; echo "ramas en el origen: $(git -C "$M/origen.git" branch --format="%(refname:short)" | paste -sd, ) · commits de unión: $(git -C "$M/origen.git" rev-list --merges --count main)"; echo "instalado = main: $([ "$(curl -s http://127.0.0.1:18679/version)" = "$(git -C "$M/origen.git" rev-parse main)" ] && echo sí || echo no)"
$PY - "$M/cola.db" <<'P'
import sqlite3, sys
c = sqlite3.connect(sys.argv[1]); t0 = None
for at, pid, que in c.execute("SELECT * FROM eventos ORDER BY rowid"):
    t0 = t0 or at; print(f"{at-t0:6.1f}s  {pid or '':>8}  {que}")
print("pasadas distintas:", c.execute("SELECT count(DISTINCT pid) FROM eventos WHERE pid>0").fetchone()[0])
P
