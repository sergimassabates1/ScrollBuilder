"""El `.deb` en un Ubuntu limpio: se instala, el lanzador instala la primera vez y luego abre la app.

No es parte de pytest (necesita Docker, red y dpkg-deb). A mano, desde la carpeta del repo:

    python3 tests/contenedor/probar_deb.py

La terminal, `xdg-open` y `claude` son falsos; el instalador (`install.sh`) y uv son los de verdad,
e instalan desde un repo git hecho con esta carpeta. Se empieza sin sesión de Claude, como una
persona nueva: se contesta que sí a abrir su inicio de sesión.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from probar_try import RAIZ, Terminal, docker, fallos, ok

TERMINAL = '#!/bin/sh\necho "$@" >> /tmp/terminal.log\n'
ABRIR = '#!/bin/sh\necho "$1" >> /tmp/abierto.log\n'
# Sin sesión hasta `auth login`, que pide un código como el de verdad: solo entra si le llega la
# terminal (con `curl | sh` o desde el lanzador, la entrada podría no serlo).
CLAUDE = """#!/bin/sh
echo "$*" >> "$HOME/claude.log"
case "$*" in
  "auth login")
    [ -t 0 ] || exit 1
    printf 'Paste the code here: '
    read -r codigo && [ "$codigo" = codigo-de-prueba ] && touch "$HOME/.sesion"
    ;;
  "auth status") if [ -f "$HOME/.sesion" ]; then echo '{"loggedIn": true}'; fi ;;
esac
"""
DOCKERFILE = """FROM ubuntu:24.04
RUN useradd -m tester
COPY . /src
RUN chown -R tester /src && chmod 755 /src/claude /src/terminal /src/abrir
RUN apt-get update -qq && apt-get install -y -qq --no-install-recommends \
    /src/scrollbuilder.deb desktop-file-utils > /tmp/apt.log
RUN cp /src/terminal /usr/local/bin/x-terminal-emulator && cp /src/abrir /usr/local/bin/xdg-open
USER tester
WORKDIR /home/tester
RUN mkdir -p .local/bin && cp /src/claude .local/bin/claude
# Una release de mentira: el lanzador baja de aquí el instalador y lo comprueba.
ENV SCROLLBUILDER_RELEASES=file:///src/release
"""
LANZADOR = "/usr/lib/scrollbuilder/launch"


# Como el `claude` de npm: un script de node. Sin sesión hasta que se ejecuta `auth login`.
CLAUDE_NODE = "#!/usr/bin/env node\n"
NODE = """#!/bin/sh
shift
case "$*" in
  "auth login") touch "$HOME/.sesion" ;;
  "auth status") if [ -f "$HOME/.sesion" ]; then echo '{"loggedIn": true}'; fi ;;
esac
"""


def pasos_finales(cont: str, uv: str, donde: str) -> None:
    """Con uv ya puesto y Claude sin sesión: las órdenes que enseña, tal cual en otra terminal."""
    print(f"== Claude Code en {donde}", flush=True)
    docker("rm", "-f", cont)
    docker("run", "-d", "--init", "--name", cont, "bandeja-deb", "sleep", "1800")
    docker("cp", uv, f"{cont}:/usr/local/bin/uv")

    def sh(orden: str) -> tuple[int, str]:
        return docker("exec", cont, "sh", "-c", orden)

    sh(
        f"rm .local/bin/claude; mkdir -p {donde} && cp /src/claude-node {donde}/claude && "
        f"cp /src/node {donde}/node && chmod 755 {donde}/*"
    )
    if ".nvm" in donde:  # solo lo pone .bashrc, y ejecutarlo deja rastro
        sh(f"echo 'touch ~/perfil; PATH=\"$HOME/{donde}:$PATH\"' > .bashrc")
    else:  # node, del sistema
        docker("exec", "-u", "root", cont, "sh", "-c", f"mv {donde}/node /usr/local/bin/node")
    t = Terminal(cont, f"BANDEJA_REPO=file:///src/repo {LANZADOR} --setup")
    # Dice que no al inicio de sesión: quedan los pasos a mano.
    for pregunta in ("on-device dictation", "Open Claude Code's sign-in now"):
        if t.leer(re.compile(pregunta), 300):
            time.sleep(0.5)
            os.write(t.fd, b"n\r")
    t.leer(re.compile("Press Enter to close"), 300)
    texto = t.texto()
    ok("encuentra Claude Code", "not installed" not in texto and "not found" not in texto, texto)
    _, s = sh("ls perfil")
    ok("sin ejecutar el perfil", "No such file" in s, s)
    pasos = re.findall(r"^  \d\. (.+?)\r?$", texto, re.M)
    ok("enseña dos pasos: entrar y configurar", len(pasos) == 2, texto)
    if len(pasos) != 2:
        return
    rc, s = docker("exec", "-t", cont, "bash", "-ic", pasos[0])
    ok(f"en una terminal nueva: {pasos[0]}", rc == 0, s)
    t = Terminal(cont, f"bash -ic '{pasos[1]}'")
    ok(f"en una terminal nueva: {pasos[1]}", t.leer(re.compile("Web username"), 60), t.texto())


def main() -> int:
    carpeta = Path(tempfile.mkdtemp(prefix="bandeja-deb-"))
    contexto, repo = carpeta / "ctx", carpeta / "ctx" / "repo"
    cont = "bandeja-deb"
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
        deb = subprocess.run(
            [str(RAIZ / "deb/build.sh"), str(carpeta / "dist")],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
        shutil.copy2(deb, contexto / "scrollbuilder.deb")
        for nombre, texto in (
            ("terminal", TERMINAL),
            ("abrir", ABRIR),
            ("claude", CLAUDE),
            ("claude-node", CLAUDE_NODE),
            ("node", NODE),
        ):
            (contexto / nombre).write_text(texto, encoding="utf-8")
        (contexto / "release").mkdir()
        shutil.copy2(RAIZ / "install.sh", contexto / "release")
        suma = hashlib.sha256((RAIZ / "install.sh").read_bytes()).hexdigest()
        (contexto / "release" / "SHA256SUMS").write_text(f"{suma}  install.sh\n", encoding="ascii")
        (contexto / "Dockerfile").write_text(DOCKERFILE, encoding="utf-8")
        rc, s = docker("build", "-q", "-t", cont, str(contexto))
        ok("el .deb se instala con apt y trae sus dependencias", rc == 0, s)
        if rc:
            return 1
        docker("rm", "-f", cont)
        docker("run", "-d", "--init", "--name", cont, cont, "sleep", "1800")

        def sh(orden: str) -> tuple[int, str]:
            return docker("exec", cont, "sh", "-c", orden)

        rc, s = sh(
            "desktop-file-validate /usr/share/applications/scrollbuilder.desktop && "
            "ls /usr/share/icons/hicolor/*/apps/scrollbuilder.*"
        )
        ok("entrada de menú válida y con icono", rc == 0 and "scalable" in s, s)

        sh(LANZADOR)
        _, s = sh("cat /tmp/terminal.log")
        ok("desde el menú, sin instalar: abre una terminal", f"-e {LANZADOR} --setup" in s, s)

        t = Terminal(cont, f"BANDEJA_REPO=file:///src/repo {LANZADOR} --setup")
        for pregunta, respuesta in (
            ("Install it now", "y"),
            ("on-device dictation", "n"),
            ("Open Claude Code's sign-in now", "y"),
            ("Paste the code here", "codigo-de-prueba"),
            ("Web username", ""),
            ("Password: ", "una-clave-de-prueba-123"),
            ("Repeat it: ", "una-clave-de-prueba-123"),
        ):
            if not t.leer(re.compile(re.escape(pregunta)), 300):
                ok(f"pregunta «{pregunta}»", False, t.texto())
                return 1
            time.sleep(0.5)
            os.write(t.fd, (respuesta + "\r").encode())
        ok("usa el instalador de la última versión", "in this package" not in t.texto(), t.texto())
        _, s = sh("cat claude.log; ls .sesion")
        ok(
            "al decir que sí llama a `claude auth login` y queda con sesión",
            ".sesion" in s and "auth login" in s.splitlines() and "No such file" not in s,
            s,
        )
        ok(
            "instala para el usuario y arranca la web",
            t.leer(re.compile("while this window")),
            t.texto(),
        )
        ok("y termina la configuración", "To finish the setup" not in t.texto(), t.texto())
        time.sleep(8)
        _, s = sh(
            "cat /tmp/abierto.log; curl -s -o /dev/null -w %{http_code} http://127.0.0.1:8790/api/yo"
        )
        ok("abre la app, que responde y pide login", "http://127.0.0.1:8790" in s and "401" in s, s)

        sh("rm /tmp/abierto.log /tmp/terminal.log")
        sh(LANZADOR)
        _, s = sh("cat /tmp/abierto.log; cat /tmp/terminal.log 2>/dev/null")
        ok("ya instalada y en marcha: solo abre la app", s.strip() == "http://127.0.0.1:8790", s)

        docker("restart", "-t", "2", cont)
        sh("rm -f /tmp/abierto.log /tmp/terminal.log")
        sh(LANZADOR)
        _, s = sh("cat /tmp/terminal.log")
        ok("instalada y parada, sin systemd: la arranca en una terminal", "--serve" in s, s)

        uv = shutil.which("uv")
        assert uv
        pasos_finales(cont, uv, ".nvm/versions/node/v22.1.0/bin")
        pasos_finales(cont, uv, ".local/bin")
    finally:
        docker("rm", "-f", cont)
        docker("rmi", "-f", cont)
        shutil.rmtree(carpeta, ignore_errors=True)
    print(f"\n{len(fallos)} fallos")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
