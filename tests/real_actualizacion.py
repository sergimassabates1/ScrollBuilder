"""Prueba real de la actualización sola, a mano (no la corre pytest ni el CI).

    uv run python tests/real_actualizacion.py

Con systemd de usuario de verdad: instala con `uv tool` desde un repositorio local con etiquetas
firmadas con una clave de usar y tirar, deja una conversación viva (con el `claude` falso) y mira que
pasa de versión sola, que vuelve sola de una rota y que no instala sin firma. Todo va a una carpeta
temporal; las unidades se llaman `bandeja-prueba-actualizar*` y se quitan al acabar. No toca tu
Scroll Builder ni tu `~/.local`.
"""

from __future__ import annotations

import http.cookiejar
import json
import os
import random
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
UNIDAD = "bandeja-prueba-actualizar"
CLAVE_WEB = "contraseña-de-prueba"

base = Path(tempfile.mkdtemp(prefix="sb-actualizar-"))
home, binarios, origen = base / "home", base / "bin", base / "origen"
unidades = home / ".config" / "systemd" / "user"


def run(*orden: str, check: bool = True, **kw: Any) -> str:
    r = subprocess.run(orden, capture_output=True, text=True, check=False, **kw)
    if check and r.returncode != 0:
        raise SystemExit(f"{orden}: {r.returncode}\n{r.stdout}\n{r.stderr}")
    return r.stdout.strip()


def git(*args: str) -> str:
    quien = ["-c", "user.name=prueba", "-c", "user.email=prueba@example.com"]
    return run("git", *quien, *args, cwd=origen)


def preparar_entorno() -> dict[str, str]:
    for d in (home, binarios, unidades):
        d.mkdir(parents=True)
    uv = Path(shutil.which("uv") or "").resolve()
    (binarios / "uv").symlink_to(uv)
    fijo = {
        "HOME": str(home),
        "PATH": f"{binarios}:{home}/.local/bin:/usr/bin:/bin",
        "UV_CACHE_DIR": run("uv", "cache", "dir"),
        "UV_PYTHON_INSTALL_DIR": run("uv", "python", "dir"),
        "BANDEJA_UNIDAD": f"{UNIDAD}.service",
        "FAKE_CLAUDE_SLEEP": "150",
    }
    claude = binarios / "claude"
    falso = REPO / "tests" / "fixtures" / "fake_claude.py"
    claude.write_text(f'#!/bin/sh\nexec {sys.executable} {falso} "$@"\n')
    claude.chmod(0o755)
    # systemd no lee las unidades de un HOME temporal: se enlazan, con este entorno dentro.
    lineas = "".join(f"Environment={shlex.quote(f'{k}={v}')}\\n" for k, v in fijo.items())
    systemctl = binarios / "systemctl"
    systemctl.write_text(
        f"""#!{sys.executable}
import pathlib, subprocess, sys
args = sys.argv[1:]
if "enable" in args:
    unidades = pathlib.Path({str(unidades)!r})
    for f in unidades.glob("{UNIDAD}*"):
        texto = f.read_text()
        if f.suffix == ".service" and "UV_CACHE_DIR" not in texto:
            f.write_text(texto.replace("[Service]\\n", "[Service]\\n{lineas}"))
        subprocess.run(["/usr/bin/systemctl", "--user", "link", str(f)], capture_output=True)
sys.exit(subprocess.run(["/usr/bin/systemctl", *args]).returncode)
"""
    )
    systemctl.chmod(0o755)
    runtime = {k: os.environ[k] for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "USER")}
    return {**fijo, **runtime}


def publicar(version: str, *, clave: Path | None, romper: bool = False) -> None:
    for fichero, antes in (
        ("pyproject.toml", "version = "),
        ("src/bandeja/__init__.py", "__version__ = "),
    ):
        ruta = origen / fichero
        lineas = [
            f'{antes}"{version}"' if x.startswith(antes) else x
            for x in ruta.read_text().splitlines()
        ]
        ruta.write_text("\n".join(lineas) + "\n")
    cli = origen / "src/bandeja/cli.py"
    sano = cli.read_text().replace('            raise RuntimeError("rota a proposito")\n', "")
    if romper:  # pasa la prueba (no llega aquí) y falla al arrancar de verdad
        marca = "            yield\n            return\n"
        sano = sano.replace(
            marca, marca + '        if True:\n            raise RuntimeError("rota a proposito")\n'
        )
    else:
        sano = sano.replace("        if True:\n        with", "        with")
    cli.write_text(sano)
    git("commit", "-qam", version, "--allow-empty")
    if clave:
        git(
            "-c",
            "gpg.format=ssh",
            "-c",
            f"user.signingkey={clave}",
            "tag",
            "-s",
            "-m",
            version,
            f"v{version}",
        )
    else:
        git("tag", f"v{version}")


def libre() -> int:
    """Un puerto fijo por debajo de los efímeros: entre reinicios no se lo lleva otro programa."""
    while True:
        puerto = random.randrange(20000, 30000)
        with socket.socket() as sk:
            try:
                sk.bind(("127.0.0.1", puerto))
            except OSError:
                continue
        return puerto


class Web:
    def __init__(self, puerto: int) -> None:
        self.base = f"http://127.0.0.1:{puerto}"
        self.abrir = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
        )
        self.csrf = ""

    def __call__(self, ruta: str, cuerpo: Any = None) -> Any:
        datos = None if cuerpo is None else json.dumps(cuerpo).encode()
        cabeceras = {"content-type": "application/json", "x-csrf": self.csrf}
        peticion = urllib.request.Request(self.base + ruta, datos, cabeceras)
        try:
            with self.abrir.open(peticion, timeout=30) as r:
                texto = r.read()
        except urllib.error.HTTPError as e:
            print(ruta, e.code, e.read()[:400])
            raise
        return json.loads(texto) if texto[:1] in (b"{", b"[") else None

    def salud(self) -> dict[str, Any]:
        try:
            return dict(self("/api/salud"))
        except (OSError, ValueError):
            return {}


def esperar(que: str, fn: Any, segundos: float = 300) -> Any:
    fin = time.monotonic() + segundos
    while time.monotonic() < fin:
        if visto := fn():
            return visto
        time.sleep(1)
    print(
        run("journalctl", "--user", "-u", f"{UNIDAD}-actualizar.service", "-n", "40", "--no-pager")
    )
    print(run("journalctl", "--user", "-u", f"{UNIDAD}.service", "-n", "30", "--no-pager"))
    raise SystemExit(f"FALLA: no llegó «{que}» en {segundos:.0f} s")


def dicho(texto: str) -> None:
    print(f"{time.strftime('%H:%M:%S')}  {texto}", flush=True)


def prueba() -> None:
    env = preparar_entorno()
    os.environ.update(env)
    clave, otra = base / "clave", base / "otra"
    for k in (clave, otra):
        run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-f", str(k))
    run("git", "clone", "-q", str(REPO), str(origen))
    publica = " ".join((base / "clave.pub").read_text().split()[:2])
    with (origen / "src/bandeja/firmantes").open("a") as f:
        f.write(f'release namespaces="git" {publica}\n')
    git("tag", "-l")
    for vieja in git("tag", "-l").split():
        git("tag", "-d", vieja)
    publicar("1.0.0", clave=clave)

    run("uv", "tool", "install", "-q", "--python", "3.13", f"git+file://{origen}@v1.0.0", env=env)
    orden = str(home / ".local/bin/bandeja")
    puerto = libre()
    config = home / ".config/bandeja/config.toml"
    config.parent.mkdir(parents=True)
    (base / "proyecto").mkdir()
    config.write_text(
        f'port = {puerto}\n[proyectos.demo]\nrepo = "{base}/proyecto"\nname = "Demo"\n'
    )
    run(orden, "usuario", "prueba", "--password-stdin", input=CLAVE_WEB + "\n", env=env)
    servicio = unidades / f"{UNIDAD}.service"
    entorno = "".join(f"Environment={shlex.quote(f'{k}={v}')}\n" for k, v in env.items())
    servicio.write_text(
        f"[Service]\nExecStart={orden} --config {config} serve\nRestart=on-failure\nRestartSec=5\n{entorno}[Install]\nWantedBy=default.target\n"
    )
    run("systemctl", "--user", "daemon-reload")
    run("systemctl", "--user", "enable", "--now", f"{UNIDAD}.service")

    web = Web(puerto)
    esperar("arranca 1.0.0", lambda: web.salud().get("version") == "1.0.0", 60)
    web("/login", {"usuario": "prueba", "password": CLAVE_WEB})
    web.csrf = web("/api/yo")["csrf"]
    run(
        orden,
        "tablero",
        "set",
        "--coll",
        "tasks",
        "--id",
        "P-1",
        "--data",
        '{"title": "una tarea", "status": "frontier"}',
        env=env,
    )
    chat = web("/api/sesiones", {"texto": "una conversación larga", "scope": "demo"})
    sid, rid = chat["session"]["id"], chat["run"]["id"]

    def run_actual() -> dict[str, Any]:
        return next(r["data"] for r in web(f"/api/sesiones/{sid}/runs") if r["id"] == rid)

    def recuentos() -> tuple[int, int]:
        n = run(orden, "tablero", "query", "--coll", "tasks", env=env)
        return len(json.loads(n)), len(web("/api/sesiones"))

    esperar("la conversación corre", lambda: run_actual().get("status") == "running", 60)
    antes = recuentos()
    dicho(f"1.0.0 en marcha, una conversación viva y {antes[0]} tarea / {antes[1]} chat")

    publicar("1.0.1", clave=clave)
    estado = web("/api/actualizaciones")
    assert estado["pregunta"], estado
    web("/api/actualizaciones/decidir", {"activar": True})
    dicho("«Sí» desde la web (sin terminal); el temporizador hace el resto")
    esperar("pasa a 1.0.1", lambda: web.salud().get("version") == "1.0.1")
    web("/api/yo")
    assert run_actual()["status"] == "running", run_actual()
    assert recuentos() == antes, (recuentos(), antes)
    dicho(f"1.0.1 sirviendo; la conversación sigue viva; recuentos iguales {antes}")
    esperar("la conversación acaba", lambda: run_actual().get("status") == "done", 240)
    dicho("la conversación que empezó en 1.0.0 acabó bien (status done)")

    def pasada() -> dict[str, Any]:
        run("systemctl", "--user", "start", f"{UNIDAD}-actualizar.service", check=False)
        esperar(
            "fin de la pasada",
            lambda: (
                run("systemctl", "--user", "is-active", f"{UNIDAD}-actualizar.service", check=False)
                in ("inactive", "failed")
            ),
        )
        esperar("la app responde", lambda: web.salud(), 90)
        return dict(web("/api/actualizaciones")["ultimo"] or {})

    publicar("1.0.2", clave=clave, romper=True)
    ultimo = pasada()
    assert ultimo["resultado"] == "vuelta" and web.salud()["version"] == "1.0.1", (
        ultimo,
        web.salud(),
    )
    assert recuentos() == antes
    dicho(f"1.0.2 rota a propósito: volvió sola a 1.0.1 y lo dice ({ultimo['resultado']})")
    marca = ultimo["at"]
    assert pasada()["at"] == marca
    dicho("la siguiente pasada no repite 1.0.2")

    publicar("1.0.3", clave=None)
    ultimo = pasada()
    assert ultimo["resultado"] == "aplazada" and web.salud()["version"] == "1.0.1", ultimo
    dicho(f"1.0.3 sin firma: no instala ({ultimo['detalle']})")
    publicar("1.0.4", clave=otra)
    ultimo = pasada()
    assert ultimo["resultado"] == "aplazada" and web.salud()["version"] == "1.0.1", ultimo
    dicho(f"1.0.4 firmada por otra clave: no instala ({ultimo['detalle']})")

    web("/api/actualizaciones/decidir", {"activar": False})
    texto = servicio.read_text()
    assert f"ExecStart={orden} " not in texto and "versiones/bin/bandeja" in texto, texto
    assert not (unidades / f"{UNIDAD}-actualizar.timer").exists()
    run("/usr/bin/systemctl", "--user", "restart", f"{UNIDAD}.service")
    esperar("que vuelva tras reiniciar", lambda: web.salud().get("version") == "1.0.1")
    dicho("«No»: sin temporizador y, al reiniciar, sigue en 1.0.1 (no vuelve a la de partida)")
    print("PASA")


def limpiar() -> None:
    for nombre in (
        f"{UNIDAD}-actualizar.timer",
        f"{UNIDAD}-actualizar.service",
        f"{UNIDAD}.service",
    ):
        subprocess.run(["/usr/bin/systemctl", "--user", "stop", nombre], capture_output=True)
        subprocess.run(["/usr/bin/systemctl", "--user", "disable", nombre], capture_output=True)
    subprocess.run(["/usr/bin/systemctl", "--user", "daemon-reload"], capture_output=True)
    subprocess.run(
        ["/usr/bin/systemctl", "--user", "reset-failed", f"{UNIDAD}*"], capture_output=True
    )
    if "--conservar" not in sys.argv:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    try:
        prueba()
    finally:
        limpiar()
