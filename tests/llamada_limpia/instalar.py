"""Prepara y sirve una instalación limpia de Scroll Builder para probar la llamada de voz.

Construye el paquete, lo instala en un entorno nuevo, corre `scrollbuilder init` con una carpeta de
usuario propia y enciende la llamada. No toca tu instalación: no hereda ninguna variable suya y
`claude` es uno de mentira (sin suscripción).

    uv run python tests/llamada_limpia/instalar.py <carpeta> [--puerto 8795] [--nube-falsa]

Sin `--nube-falsa`, abre la dirección que sale y pon tus claves en Integraciones: se quedan dentro
de esa carpeta. Usuario `ana`, contraseña `una-contraseña-larga`."""

import argparse
import os
import shutil
import subprocess
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
CLAVE = "una-contraseña-larga"
SEMBRAR = """
from bandeja.config import cargar_config
from bandeja.store import Store
cfg = cargar_config()
store = Store(cfg.store_db or cfg.data_dir / "tablero.db")
at = "2026-01-01T09:00:00Z"
for sid, titulo in (("sa", "Portada"), ("sb", "Carteles")):
    if store.get("sessions", sid):
        continue
    store.set("sessions", sid, {"scope": "demo", "title": titulo, "createdAt": at}, None)
    p = {"question": "¿Qué color?", "header": "Color", "multiSelect": False,
         "options": [{"label": "Verde"}, {"label": "Azul"}]}
    paso = {"id": f"tool-{sid}", "pregunta": [p]}
    store.set("runs", f"run-{sid}", {"session": sid, "status": "done", "steps": [paso]}, None)
    pend = {"run": f"run-{sid}", "tool": f"tool-{sid}", "at": at}
    v = store.get("sessions", sid)["version"]
    store.update("sessions", sid, {"preguntaPendiente": pend}, v)
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("carpeta", type=Path)
    ap.add_argument("--puerto", type=int, default=8795)
    ap.add_argument("--nube-falsa", action="store_true")
    a = ap.parse_args()
    base: Path = a.carpeta.expanduser().resolve()
    casa, binarios, venv, demo = base / "home", base / "bin", base / "venv", base / "demo"
    for d in (casa, binarios, demo):
        d.mkdir(parents=True, exist_ok=True)
    base.chmod(0o700)
    # Solo lo imprescindible del entorno: ni BANDEJA_*, ni claves, ni la carpeta de usuario.
    env = {
        "HOME": str(casa),
        "PATH": f"{binarios}:{venv / 'bin'}:/usr/local/bin:/usr/bin:/bin",
        "LANG": os.environ.get("LANG", "C.UTF-8"),
    }

    def correr(*orden: str | Path, entrada: str | None = None, **kw: object) -> None:
        subprocess.run([str(o) for o in orden], check=True, text=True, input=entrada, **kw)  # type: ignore[call-overload]

    if not (venv / "bin" / "scrollbuilder").exists():
        uv = shutil.which("uv")
        assert uv, "hace falta uv"
        correr(uv, "build", "--wheel", "-q", "-o", base / "dist", RAIZ)
        (rueda,) = (base / "dist").glob("*.whl")
        correr(uv, "venv", "-q", "--python", "3.13", venv)
        correr(uv, "pip", "install", "-q", "--python", venv / "bin" / "python", rueda)
        (binarios / "uv").symlink_to(uv)
        shutil.copy(RAIZ / "tests/fixtures/fake_claude.py", base / "claude_falso.py")
        falso = binarios / "claude"
        falso.write_text(
            '#!/bin/sh\n[ "$1" = "auth" ] && { echo \'{"loggedIn": true}\'; exit 0; }\n'
            '[ "$1" = "--version" ] && { echo "2.0.0 (falso)"; exit 0; }\n'
            f'exec "{venv / "bin" / "python"}" "{base / "claude_falso.py"}" "$@"\n'
        )
        falso.chmod(0o755)
        orden = ("init", "--no-interactivo", "--usuario", "ana", "--password-stdin")
        correr(
            venv / "bin" / "scrollbuilder",
            *orden,
            "--no-servicio",
            "--no-abrir",
            entrada=CLAVE + "\n",
            env=env,
            cwd=demo,
        )
        # Lo que pide el README: añadir la extensión de la llamada a `extensiones`.
        ruta = casa / ".config/bandeja/config.toml"
        texto = ruta.read_text()
        assert "extensiones = [" in texto, "init ya no escribe `extensiones`"
        texto = texto.replace(
            "extensiones = [", 'extensiones = ["bandeja.llamada_ext:extension", ', 1
        )
        texto = texto.replace('idioma = "en"', 'idioma = "es"', 1)  # el guion habla en español
        ruta.write_text(texto + f'\n[proyectos.demo]\nrepo = "{demo}"\nname = "Demo"\n')
        correr(venv / "bin" / "python", "-c", SEMBRAR, env=env, cwd=demo)
    nube = None
    if a.nube_falsa:
        env["BANDEJA_QWEN_WS"] = f"ws://127.0.0.1:{a.puerto + 1}"
        guion = Path(__file__).with_name("nube_qwen.py")
        orden_nube = [venv / "bin" / "python", guion, str(a.puerto + 1), base / "nube.jsonl"]
        nube = subprocess.Popen(orden_nube, env=env)
    print(f"http://127.0.0.1:{a.puerto}  ·  ana / {CLAVE}", flush=True)
    try:
        servir = [venv / "bin" / "scrollbuilder", "serve", "--port", str(a.puerto)]
        return subprocess.run(servir, env=env, cwd=demo, check=False).returncode
    except KeyboardInterrupt:
        return 0
    finally:
        if nube:
            nube.terminate()


if __name__ == "__main__":
    raise SystemExit(main())
