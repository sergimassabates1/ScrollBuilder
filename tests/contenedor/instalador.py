"""Prueba `install.sh` en distribuciones limpias, con Docker y una terminal simulada (pty).

No es parte de pytest (necesita Docker y red). A mano, desde la carpeta del repo:

    uv build --wheel && python3 tests/contenedor/instalador.py [ubuntu debian fedora alpine]

`claude` es un falso que solo contesta `auth status`; uv lo instala el propio instalador con el
instalador oficial. Los contenedores e imágenes son `bandeja-inst-*` y se borran al acabar.
"""

from __future__ import annotations

import os
import pty
import select
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
APT = (
    "apt-get update -qq && apt-get install -y -qq --no-install-recommends curl ca-certificates {} "
    ">/dev/null"
)
DISTROS = {
    "ubuntu": ("ubuntu:24.04", APT, "useradd -m tester"),
    "debian": ("debian:12", APT, "useradd -m tester"),
    "fedora": (
        "fedora:42",
        "dnf install -y -q curl ca-certificates tar gzip {} >/dev/null",
        "useradd -m tester",
    ),
    "alpine": ("alpine:3.21", "apk add -q curl ca-certificates {}", "adduser -D tester"),
}
USUARIO_CLAVE = "una-clave-de-prueba-123"
INSTALAR = "curl -LsSf file:///src/install.sh | BANDEJA_ORIGEN=/src/{whl} sh"
FALSO = (
    'mkdir -p ~/.local/bin && printf \'#!/bin/sh\\n[ "$1" = auth ] && '
    "echo '\"'\"'{{\"loggedIn\": {}}}'\"'\"'\\n' > ~/.local/bin/claude && chmod +x ~/.local/bin/claude"
)

fallos: list[str] = []


def ok(distro: str, que: str, bien: bool, salida: str = "") -> None:
    print(f"  {'✔' if bien else '✘'} {que}", flush=True)
    if not bien:
        fallos.append(f"{distro}: {que}")
        print("    | " + "\n    | ".join(salida.strip().splitlines()[-25:]))


def docker(*args: str, entrada: str | None = None) -> tuple[int, str]:
    r = subprocess.run(
        ["docker", *args], input=entrada, capture_output=True, text=True, timeout=900, check=False
    )
    return r.returncode, r.stdout + r.stderr


def sh(cont: str, orden: str) -> tuple[int, str]:
    """Sin terminal: `docker exec` sin `-t`, y sin sesión de control."""
    return docker("exec", cont, "sh", "-c", orden)


def tty(cont: str, orden: str, respuestas: list[tuple[str, str]]) -> tuple[int, str]:
    """Con terminal: contesta cada pregunta cuando aparece, en orden."""
    pid, fd = pty.fork()
    if pid == 0:
        os.execvp("docker", ["docker", "exec", "-it", cont, "sh", "-c", orden])
    salida, visto, pendientes = b"", 0, list(respuestas)
    limite = time.monotonic() + 900
    while time.monotonic() < limite:
        if select.select([fd], [], [], 1)[0]:
            try:
                trozo = os.read(fd, 4096)
            except OSError:
                break
            if not trozo:
                break
            salida += trozo
        if pendientes:
            donde = salida.find(pendientes[0][0].encode(), visto)
            if donde >= 0:
                visto = donde + len(pendientes[0][0].encode())
                os.write(fd, (pendientes.pop(0)[1] + "\r").encode())
    estado = os.waitpid(pid, 0)[1]
    texto = salida.decode(errors="replace")
    if pendientes:
        texto += f"\n[no aparecieron: {[p for p, _ in pendientes]}]"
    return os.waitstatus_to_exitcode(estado) or (1 if pendientes else 0), texto


def imagen(distro: str, carpeta: Path, con_git: bool) -> str:
    base, instalar, usuario = DISTROS[distro]
    nombre = f"bandeja-inst-{distro}{'' if con_git else '-sin-git'}"
    dockerfile = (
        f"FROM {base}\nRUN {instalar.format('git' if con_git else '')}\nRUN {usuario}\n"
        "COPY . /src\nUSER tester\nWORKDIR /home/tester\n"
    )
    (carpeta / "Dockerfile").write_text(dockerfile, encoding="utf-8")
    rc, salida = docker("build", "-q", "-t", nombre, str(carpeta))
    if rc:
        raise SystemExit(f"no se pudo construir {nombre}:\n{salida}")
    return nombre


def probar(distro: str, carpeta: Path, whl: str) -> None:
    print(f"== {distro}", flush=True)
    instalar = INSTALAR.format(whl=whl)
    imagenes = [imagen(distro, carpeta, True), imagen(distro, carpeta, False)]
    conts = [f"{i}-c" for i in imagenes]
    for i, c in zip(imagenes, conts, strict=True):
        docker("rm", "-f", c)
        docker("run", "-d", "--init", "--name", c, i, "sleep", "1800")
    c, sin_git = conts
    nada = "test ! -e ~/.local/share/uv/tools/bandeja && test ! -e ~/.config/bandeja"
    try:
        rc, s = sh(sin_git, instalar)
        ok(distro, "sin git: para y dice qué instalar", rc != 0 and "git is missing" in s, s)
        ok(distro, "sin git: no instala nada", sh(sin_git, nada)[0] == 0)

        rc, s = sh(c, instalar)
        ok(distro, "sin uv y sin terminal: para con la orden", rc != 0 and "uv is missing" in s, s)

        tam = (RAIZ / "install.sh").stat().st_size
        cortes = [200, tam // 3, tam // 2, tam - 40, tam - 12, tam - 6]
        for n in cortes:
            sh(c, f"head -c {n} /src/install.sh | BANDEJA_ORIGEN=/src/{whl} sh")
        rc, s = sh(c, nada + " && test ! -e ~/.local/bin/uv")
        ok(distro, f"descarga cortada ({len(cortes)} puntos): no ejecuta nada", rc == 0, s)

        rc, s = sh(c, instalar.replace(" sh", " sh -s -- --dry-run"))
        ok(distro, "--dry-run no cambia nada", rc == 0 and sh(c, nada)[0] == 0, s)

        t0 = time.monotonic()
        rc, s = tty(c, instalar, [("Install it now", "y")])
        bien = rc == 0 and "Claude Code is not installed" in s and "bandeja init" in s
        ok(distro, "sin uv ni claude: instala uv (oficial) y Bandeja, deja init pendiente", bien, s)
        print(f"    primera instalación: {time.monotonic() - t0:.0f} s")

        sh(c, FALSO.format("false"))
        rc, s = sh(c, instalar)
        ok(distro, "claude sin sesión: dice `claude auth login`", "claude auth login" in s, s)

        sh(c, FALSO.format("true"))
        rc, s = sh(c, instalar)
        ok(distro, "sin terminal: instala y dice `init`", rc == 0 and " init" in s, s)
        ok(
            distro,
            "sin terminal: no crea usuario",
            sh(c, "test ! -e ~/.config/bandeja/auth.json")[0] == 0,
        )

        rc, s = tty(
            c,
            instalar,
            [
                ("Usuario de la web", "prueba"),
                ("Contraseña: ", "corta"),
                ("Contraseña: ", USUARIO_CLAVE),
                ("Repítela: ", "otra-distinta-123456"),
                ("Contraseña: ", USUARIO_CLAVE),
                ("Repítela: ", USUARIO_CLAVE),
            ],
        )
        bien = rc == 0 and "Es corta" in s and "No coinciden" in s and "Start it with" in s
        ok(distro, "con terminal: pregunta, reintenta y acaba en 0 sin systemd", bien, s)
        ok(distro, "la contraseña no sale en pantalla", USUARIO_CLAVE not in s)

        login = (
            "~/.local/bin/bandeja serve >/tmp/serve.log 2>&1 & p=$!; "
            "for i in $(seq 1 60); do curl -s -o /dev/null http://127.0.0.1:8790/api/yo && break; "
            "sleep 0.5; done; curl -s -o /dev/null -w '%{http_code} ' http://127.0.0.1:8790/api/yo; "
            "curl -s -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' "
            f'-d \'{{"usuario":"prueba","password":"{USUARIO_CLAVE}"}}\' '
            "http://127.0.0.1:8790/login; kill $p; cat /tmp/serve.log"
        )
        rc, s = sh(c, login)
        ok(distro, "web: 401 sin login, 200 con el usuario creado", "401 200" in s, s)

        suma = "cat ~/.config/bandeja/config.toml ~/.config/bandeja/auth.json | sha256sum"
        sh(c, "echo '# mío' >> ~/.config/bandeja/config.toml")
        antes = sh(c, suma)[1]
        rc, s = tty(c, instalar, [])
        ok(distro, "segunda vez: actualiza sin preguntar", rc == 0 and "Usuario de" not in s, s)
        ok(distro, "segunda vez: config y usuario intactos", sh(c, suma)[1] == antes)

        rc, s = sh(c, "curl -LsSf file:///src/install.sh | sh -s -- --uninstall")
        ok(
            distro,
            "--uninstall: quita el programa",
            rc == 0 and sh(c, "test ! -e ~/.local/bin/bandeja")[0] == 0,
            s,
        )
        ok(distro, "--uninstall: conserva los datos", sh(c, suma)[1] == antes)
        rc, s = sh(c, "curl -LsSf file:///src/install.sh | sh -s -- --uninstall")
        ok(distro, "--uninstall repetido no falla", rc == 0, s)

        # Instalación desde una etiqueta de git: la última por número, no por orden alfabético.
        repo = (
            "export PATH=$HOME/.local/bin:$PATH; cp -r /src/arbol /tmp/repo && cd /tmp/repo && "
            "git init -q && git add -A && git -c user.name=x -c user.email=x@example.com "
            "commit -qm x && git tag v0.9.0 && git tag v0.10.0 && cd ~ && "
            "curl -LsSf file:///src/install.sh | BANDEJA_REPO=file:///tmp/repo sh"
        )
        rc, s = sh(c, repo)
        ok(distro, "desde git: instala la última etiqueta", rc == 0 and "version: v0.10.0" in s, s)
    finally:
        for x in conts:
            docker("rm", "-f", x)
        for i in imagenes:
            docker("rmi", "-f", i)


def main() -> int:
    ruedas = sorted((RAIZ / "dist").glob("bandeja-*.whl"))
    if not ruedas:
        raise SystemExit("falta el .whl: `uv build --wheel`")
    with tempfile.TemporaryDirectory(prefix="bandeja-inst-") as d:
        carpeta = Path(d)
        carpeta.chmod(0o755)
        shutil.copy(RAIZ / "install.sh", carpeta)
        shutil.copy(ruedas[-1], carpeta)
        arbol = carpeta / "arbol"
        arbol.mkdir()
        for nombre in ("pyproject.toml", "README.md", "LICENSE"):
            shutil.copy(RAIZ / nombre, arbol)
        shutil.copytree(RAIZ / "src", arbol / "src", ignore=shutil.ignore_patterns("__pycache__"))
        for distro in sys.argv[1:] or list(DISTROS):
            probar(distro, carpeta, ruedas[-1].name)
    print("RESULTADO:", "FALLA " + str(fallos) if fallos else "PASA")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
