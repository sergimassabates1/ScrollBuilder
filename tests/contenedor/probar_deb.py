"""El `.deb` en un Ubuntu limpio: se instala, el lanzador instala la primera vez y luego abre la app.

No es parte de pytest (necesita Docker, red y dpkg-deb). A mano, desde la carpeta del repo:

    python3 tests/contenedor/probar_deb.py

La terminal, `xdg-open` y `claude` son falsos; el instalador (`install.sh`) y uv son los de verdad,
e instalan desde un repo git hecho con esta carpeta.
"""

from __future__ import annotations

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
CLAUDE = '#!/bin/sh\n[ "$1" = auth ] && echo \'{"loggedIn": true}\'\n'
DOCKERFILE = """FROM ubuntu:24.04
RUN apt-get update -qq
RUN useradd -m tester
COPY . /src
RUN chown -R tester /src && chmod 755 /src/claude /src/terminal /src/abrir
RUN apt-get install -y -qq --no-install-recommends /src/scrollbuilder.deb desktop-file-utils \
    > /tmp/apt.log
RUN cp /src/terminal /usr/local/bin/x-terminal-emulator && cp /src/abrir /usr/local/bin/xdg-open
USER tester
WORKDIR /home/tester
RUN mkdir -p .local/bin && cp /src/claude .local/bin/claude
"""
LANZADOR = "/usr/lib/scrollbuilder/launch"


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
        for nombre, texto in (("terminal", TERMINAL), ("abrir", ABRIR), ("claude", CLAUDE)):
            (contexto / nombre).write_text(texto, encoding="utf-8")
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
            ("Web username", ""),
            ("Password: ", "una-clave-de-prueba-123"),
            ("Repeat it: ", "una-clave-de-prueba-123"),
        ):
            if not t.leer(re.compile(re.escape(pregunta))):
                ok(f"pregunta «{pregunta}»", False, t.texto())
                return 1
            time.sleep(0.5)
            os.write(t.fd, (respuesta + "\r").encode())
        ok(
            "instala para el usuario y arranca la web",
            t.leer(re.compile("while this window")),
            t.texto(),
        )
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
    finally:
        docker("rm", "-f", cont)
        docker("rmi", "-f", cont)
        shutil.rmtree(carpeta, ignore_errors=True)
    print(f"\n{len(fallos)} fallos")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
