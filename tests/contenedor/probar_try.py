"""`scrollbuilder try` y `install.sh --try` en un Ubuntu limpio: responde, se entra y no queda nada.

No es parte de pytest (necesita Docker y red). A mano, desde la carpeta del repo:

    python3 tests/contenedor/probar_try.py

El contenedor clona un repo git hecho con esta carpeta (como el repo público). `claude` es un falso
que contesta `auth status` y, en una conversación, no termina nunca: así se ve que al cerrar la
prueba no queda ningún proceso suyo.
"""

from __future__ import annotations

import os
import pty
import re
import select
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
ENLACE = re.compile(r"http://127\.0\.0\.1:(\d+)/entrar")
CLAUDE = """#!/bin/sh
[ "$1" = auth ] && { echo '{"loggedIn": true}'; exit 0; }
FAKE_CLAUDE_HANG=1 exec python3 /src/fake_claude.py "$@"
"""
# Un navegador que sigue abierto (con la URL en sus argumentos, como los de verdad): la prueba no
# puede llevárselo al cerrarse.
NAVEGADOR = """#!/bin/sh
echo "$1" >> "$HOME/navegador.url"
exec sh -c 'sleep 600; :' navegador "$1"
"""
DOCKERFILE = """FROM ubuntu:24.04
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends git curl ca-certificates \
    python3 procps >/dev/null
RUN useradd -m tester && useradd -m otro
COPY . /src
RUN chown -R tester /src && chmod 755 /src/claude /src/nav
USER tester
WORKDIR /home/tester
RUN mkdir -p .local/bin .config/bandeja && cp /src/claude .local/bin/claude \
    && echo "port = 9999  # una instalacion que ya habia" > .config/bandeja/config.toml
"""
VICTIMA = """import socket, sys, time
s = socket.socket()
s.bind(("127.0.0.1", 45678))
s.connect(("127.0.0.1", int(sys.argv[1])))
time.sleep(5)
"""
IMITA = """import socket, sys
puerto = int(sys.argv[1])
s = socket.socket()
s.settimeout(10)
s.bind(("127.0.0.2", 45678))
s.connect(("127.0.0.1", puerto))
s.sendall(f"GET /entrar HTTP/1.1\\r\\nHost: 127.0.0.1:{puerto}\\r\\n\\r\\n".encode())
print("imita", s.recv(4096).split()[1].decode())
"""
QUEDA = """ls -d /tmp/scrollbuilder-* 2>/dev/null
pgrep -af 'bandeja|fake_claude' | grep -v pgrep
ls -d .local/share/bandeja .local/state/bandeja .config/systemd .config/bandeja/auth.json 2>/dev/null
true"""
fallos: list[str] = []


def ok(que: str, bien: bool, salida: str = "") -> None:
    print(f"  {'OK  ' if bien else 'FALLA'} {que}", flush=True)
    if not bien:
        fallos.append(que)
        print("    | " + "\n    | ".join(salida.strip().splitlines()[-25:]))


def docker(*args: str) -> tuple[int, str]:
    r = subprocess.run(["docker", *args], capture_output=True, text=True, timeout=900, check=False)
    return r.returncode, r.stdout + r.stderr


class Terminal:
    """Una orden en el contenedor con terminal de verdad (`docker exec -it`)."""

    def __init__(self, cont: str, orden: str, env: tuple[str, ...] = ()) -> None:
        self.salida = b""
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            opciones = [x for e in env for x in ("-e", e)]
            os.execvp("docker", ["docker", "exec", "-it", *opciones, cont, "sh", "-c", orden])

    def texto(self) -> str:
        return self.salida.decode(errors="replace")

    def leer(self, patron: re.Pattern[str] | None = None, limite_s: float = 600) -> bool:
        """Hasta que aparece `patron` o, sin él, hasta que la orden termina."""
        fin = time.monotonic() + limite_s
        while time.monotonic() < fin:
            if patron and patron.search(self.texto()):
                return True
            if select.select([self.fd], [], [], 1)[0]:
                try:
                    trozo = os.read(self.fd, 4096)
                except OSError:
                    trozo = b""
                if not trozo:
                    return patron is None
                self.salida += trozo
        return False


def ajeno_no_entra(cont: str, puerto: str) -> None:
    """Otro usuario del equipo: ni ve el código en los argumentos ni lo saca de `/entrar`."""
    guion = f"""
echo entrar=$(curl -s -o /dev/null -w '%{{http_code}}' http://127.0.0.1:{puerto}/entrar)
echo codigos=$(cat /proc/[0-9]*/cmdline 2>/dev/null | tr '\\0' '\\n' | grep -c 'movil[#]')
"""
    _, s = docker("exec", "-u", "otro", cont, "sh", "-c", guion)
    ok("otro usuario no entra ni ve el código", "entrar=403" in s and "codigos=0" in s, s)
    # La víctima deja una conexión abierta; el otro sale de 127.0.0.2 con su mismo puerto.
    docker("exec", "-d", cont, "python3", "-c", VICTIMA, puerto)
    time.sleep(1)
    _, s = docker("exec", "-u", "otro", cont, "python3", "-c", IMITA, puerto)
    ok("imitando su puerto desde 127.0.0.2 tampoco", s.split()[:2] == ["imita", "403"], s)


def usar(cont: str, puerto: str) -> None:
    """Entra con el enlace y lanza una conversación, desde dentro del contenedor."""
    ajeno_no_entra(cont, puerto)
    base = f"http://127.0.0.1:{puerto}"
    guion = f"""
estado() {{ curl -s -o /dev/null -w '%{{http_code}}' "$@"; }}
destino=$(curl -s -o /dev/null -w '%{{redirect_url}}' {base}/entrar)
canje() {{ estado -H 'content-type: application/json' -d "{{\\"codigo\\":\\"${{destino#*#}}\\"}}" "$@" {base}/movil/canje; }}
echo sin=$(estado {base}/api/yo)
echo canje=$(canje -c j)
echo dentro=$(estado -b j {base}/api/yo)
echo otra=$(canje)
csrf=$(curl -s -b j {base}/api/yo | python3 -c 'import json,sys; print(json.load(sys.stdin)["csrf"])')
echo chat=$(estado -b j -H "x-csrf: $csrf" -H 'content-type: application/json' \
  -d '{{"scope":"","texto":"hola"}}' {base}/api/sesiones)
rm j
sleep 3
echo vivos=$(pgrep -f fake_claude | wc -l)
"""
    _, s = docker("exec", cont, "sh", "-c", guion)
    ok(
        "sin el enlace pide sesión (401) y con él se entra (200)",
        "sin=401" in s and "dentro=200" in s,
        s,
    )
    ok("el enlace vale una sola vez", "canje=200" in s and "otra=401" in s, s)
    ok("una conversación lanza claude", "chat=200" in s and "vivos=0" not in s, s)


def limpio(cont: str) -> None:
    time.sleep(1)
    _, s = docker("exec", cont, "sh", "-c", QUEDA)
    ok("al cerrar no queda carpeta, proceso, servicio ni datos", not s.strip(), s)
    _, s = docker("exec", cont, "sh", "-c", "cat .config/bandeja/*")
    ok(
        "la instalación que ya había sigue igual",
        s.strip() == "port = 9999  # una instalacion que ya habia",
        s,
    )


def cambios(cont: str) -> str:
    """Lo que la prueba ha cambiado en el disco del contenedor, sin contar /tmp."""
    _, s = docker("diff", cont)
    return "\n".join(x for x in s.splitlines() if not x[2:].startswith("/tmp"))


def main() -> int:
    carpeta = Path(tempfile.mkdtemp(prefix="bandeja-try-"))
    contexto, repo = carpeta / "ctx", carpeta / "ctx" / "repo"
    try:
        ficheros = subprocess.run(
            ["git", "ls-files", "-co", "--exclude-standard"],
            cwd=RAIZ,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split("\n")
        for f in filter(None, ficheros):
            (repo / f).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(RAIZ / f, repo / f)
        git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
        for orden in (["init", "-q", "-b", "main"], ["add", "-A"], ["commit", "-qm", "x"]):
            subprocess.run([*git, *orden], check=True)
        shutil.copy2(RAIZ / "tests/fixtures/fake_claude.py", contexto / "fake_claude.py")
        (contexto / "claude").write_text(CLAUDE, encoding="utf-8")
        (contexto / "nav").write_text(NAVEGADOR, encoding="utf-8")
        (contexto / "Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
        uv = shutil.which("uv")
        assert uv
        rc, s = docker("build", "-q", "-t", "bandeja-try", str(contexto))
        if rc:
            raise SystemExit(s)

        def contenedor(nombre: str) -> str:
            docker("rm", "-f", nombre)
            docker("run", "-d", "--init", "--name", nombre, "bandeja-try", "sleep", "1800")
            return nombre

        print("== uvx … scrollbuilder try, con navegador", flush=True)
        c = contenedor("bandeja-try-uvx")
        docker("cp", uv, f"{c}:/usr/local/bin/uv")
        t = Terminal(
            c,
            "uv tool run --from git+file:///src/repo scrollbuilder try",
            ("DISPLAY=:0", "BROWSER=/src/nav %s &"),
        )
        ok("arranca y da un enlace", t.leer(ENLACE), t.texto())
        _, url = docker("exec", c, "sh", "-c", "sleep 2; cat navegador.url")
        abierto = ENLACE.search(url)
        ok("abre el navegador con el enlace", abierto is not None, url)
        if abierto:
            usar(c, abierto[1])
        os.write(t.fd, b"\x03")  # Ctrl+C
        ok("Ctrl+C la cierra", t.leer(limite_s=60), t.texto())
        ok("al salir dice cómo instalarla", "To install it" in t.texto(), t.texto())
        _, s = docker("exec", c, "pgrep", "-af", "sleep 600")
        ok("el navegador sigue abierto", "sleep 600" in s, s)
        docker("exec", c, "pkill", "-f", "sleep 600")
        limpio(c)

        senales = (
            ("cerrar la terminal (SIGHUP)", "HUP"),
            ("kill (SIGTERM)", "TERM"),
            ("kill -9 al proceso de fuera", "KILL"),
        )
        for nombre, senal in senales:
            print(f"== curl … | sh -s -- --try, sin uv: {nombre}", flush=True)
            c = contenedor(f"bandeja-try-sh-{senal.lower()}")
            t = Terminal(
                c,
                "curl -LsSf file:///src/repo/install.sh |"
                " BANDEJA_REPO=file:///src/repo sh -s -- --try",
            )
            ok("sin uv: lo dice y da un enlace", t.leer(ENLACE), t.texto())
            ok("avisa de que la copia de uv se borra", "temporary copy" in t.texto(), t.texto())
            enlace = ENLACE.search(t.texto())
            if enlace:
                usar(c, enlace[1])
            # A todo el grupo de la terminal, como al cerrarla; TERM, solo al proceso de fuera.
            if senal == "HUP":
                docker(
                    "exec",
                    c,
                    "sh",
                    "-c",
                    'kill -HUP -$(ps -o pgid= $(pgrep -of "sh -s") | tr -d " ")',
                )
            elif senal == "TERM":
                docker("exec", c, "sh", "-c", 'kill -TERM $(pgrep -of "scrollbuilder try")')
            else:
                docker("exec", c, "sh", "-c", 'kill -KILL $(pgrep -of "bin/scrollbuilder try")')
            ok("la señal la cierra", t.leer(limite_s=60), t.texto())
            limpio(c)
            ajeno = cambios(c)
            ok("no queda ni uv, ni su Python, ni su caché", "/uv" not in ajeno, ajeno)
    finally:
        docker(
            "rm",
            "-f",
            "bandeja-try-uvx",
            "bandeja-try-sh-hup",
            "bandeja-try-sh-term",
            "bandeja-try-sh-kill",
        )
        docker("rmi", "-f", "bandeja-try")
        shutil.rmtree(carpeta, ignore_errors=True)
    print(f"\n{len(fallos)} fallos")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
