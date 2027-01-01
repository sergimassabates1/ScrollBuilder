"""La bandeja de la demo: una instalación nueva, con datos de ejemplo, en una carpeta temporal.

Es el servidor de verdad (`bandeja serve`). Se cambian tres cosas: el `claude` es
`claude_falso.py`, Tailscale es de mentira (la dirección es `bandeja.example`) y no hay systemd.
Uso:

    uv run python docs/demo/servidor.py <carpeta-vacía> <puerto> [en|es]
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

AQUI = Path(__file__).resolve().parent
USUARIO, CLAVE = "demo", "demo-bandeja-ejemplo"
PROYECTOS = {
    "en": (("shop", "Shop"), ("blog", "Blog"), ("app", "App")),
    "es": (("tienda", "Tienda"), ("blog", "Blog"), ("app", "App")),
}
# (nº en PROYECTOS, minutos desde el último mensaje, (título, lo que se pidió) por idioma)
HISTORIA = [
    (
        0,
        4,
        {
            "en": ("Home page", "Build the new home page for the shop"),
            "es": ("Portada", "Prepara la portada nueva de la tienda"),
        },
    ),
    (
        2,
        11,
        {
            "en": ("App icon", "Draw a new app icon"),
            "es": ("Icono", "Dibuja un icono nuevo para la app"),
        },
    ),
    (
        1,
        26,
        {
            "en": ("January post", "Write the January post"),
            "es": ("Artículo", "Escribe el artículo de enero"),
        },
    ),
    (
        0,
        55,
        {
            "en": ("Tests", "Make the cart tests pass"),
            "es": ("Pruebas", "Haz pasar las pruebas del carrito"),
        },
    ),
    (
        None,
        60 * 25,
        {
            "en": ("Newsletter", "Give me ideas for the newsletter"),
            "es": ("Boletín", "Dame ideas para el boletín"),
        },
    ),
    (
        0,
        60 * 49,
        {
            "en": ("Lighter photos", "Compress the product photos"),
            "es": ("Fotos ligeras", "Comprime las fotos de producto"),
        },
    ),
]


def preparar(base: Path, puerto: int, idioma: str) -> Path:
    """Carpetas, proyectos y configuración como los de `bandeja init`. Devuelve el TOML."""
    for var, sub in (
        ("HOME", "home"),
        ("XDG_CONFIG_HOME", "config"),
        ("XDG_DATA_HOME", "data"),
        ("XDG_STATE_HOME", "state"),
    ):
        (base / sub).mkdir(parents=True, exist_ok=True)
        os.environ[var] = str(base / sub)
    for var in [v for v in os.environ if v.startswith(("BANDEJA_", "ANTHROPIC_"))]:
        del os.environ[var]
    os.environ["DEMO_IDIOMA"] = idioma
    bin_ = base / "bin"
    bin_.mkdir(exist_ok=True)
    claude = bin_ / "claude"
    if not claude.exists():
        claude.symlink_to(AQUI / "claude_falso.py")
    os.environ["PATH"] = f"{bin_}{os.pathsep}{os.environ['PATH']}"

    from bandeja.instalar import cookie_propia, crear_config

    # La config es la de `bandeja init`. La cookie propia no pisa la sesión de la
    # bandeja de verdad que haya en 127.0.0.1.
    ruta = base / "config" / "bandeja" / "config.toml"
    ruta.unlink(missing_ok=True)
    crear_config(ruta, puerto, idioma, cookie_propia())
    # Lo contestado sigue «en marcha» mientras se pide algo más: sin cola de por medio.
    toml = "max_runs_simultaneos = 8\n" + ruta.read_text(encoding="utf-8")
    for pid, nombre in PROYECTOS[idioma]:
        repo = base / "home" / "proyectos" / pid
        repo.mkdir(parents=True, exist_ok=True)
        toml += f'\n[proyectos.{pid}]\nrepo = "{repo}"\nname = "{nombre}"\n'
    ruta.write_text(toml, encoding="utf-8")
    return ruta


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


async def sembrar(cfg: Any, idioma: str) -> None:
    """Las conversaciones que ya había, hechas con el runner de verdad y fechadas hacia atrás."""
    from bandeja.extensiones import registro_de
    from bandeja.runner import Runner
    from bandeja.store import Store

    store = Store(cfg.store_path)
    runner = Runner(store, cfg, registro=registro_de(cfg, ()))
    ahora = datetime.now(UTC)
    os.environ["DEMO_RITMO"] = "0"
    for proyecto, minutos, textos in HISTORIA:
        scope = "" if proyecto is None else PROYECTOS[idioma][proyecto][0]
        titulo, pide = textos[idioma]
        sid = runner.new_session(scope, titulo, None, scope or USUARIO)
        rid = await runner.start(sid, pide)
        await runner.wait(rid)
        at = _iso(ahora - timedelta(minutes=minutos))
        for coll, did in (("runs", rid), ("sessions", sid)):
            doc = store.get(coll, did)
            assert doc is not None
            d = doc["data"]
            cambios: dict[str, Any] = {"createdAt": at}
            if coll == "runs":
                antes = _iso(ahora - timedelta(minutes=minutos, seconds=48))
                cambios = {"createdAt": antes, "startedAt": antes, "endedAt": at, "seconds": 48}
            else:
                cambios |= {"title": titulo, "lastMessageAt": at, "usuarioAt": at}
                cambios["lastRun"] = {**d["lastRun"], "endedAt": at}
                if d.get("preguntaPendiente"):
                    cambios["preguntaPendiente"] = {**d["preguntaPendiente"], "at": at}
            store.update(coll, did, cambios, doc["version"])
    del os.environ["DEMO_RITMO"]


def main() -> None:
    base, puerto = Path(sys.argv[1]).resolve(), int(sys.argv[2])
    idioma = sys.argv[3] if len(sys.argv) > 3 else "en"
    ruta = preparar(base, puerto, idioma)

    from bandeja import acceso, barra, cli
    from bandeja.auth import crear_usuario
    from bandeja.config import cargar_config
    from bandeja.store import Store
    from bandeja.telemetria import Telemetria

    class TailscaleDeEjemplo(acceso.SistemaReal):
        def tailscale(self) -> dict[str, Any]:
            return {"instalado": True, "conectado": True, "dns": "bandeja.example"}

        def tailscale_servir(self, puerto: int) -> None: ...
        def tailscale_quitar(self) -> None: ...
        def cloudflared_instalado(self) -> bool:
            return False

        def servicio_activo(self) -> bool:
            return False

        def responde(self, host: str) -> dict[str, Any]:
            return {"responde": True, "login": True, "detalle": "ok"}

    acceso.SistemaReal = TailscaleDeEjemplo  # type: ignore[misc]
    cli.systemd_disponible = lambda: False

    cfg = cargar_config(ruta)
    crear_usuario(cfg.auth_path, USUARIO, CLAVE)
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    Telemetria(cfg.data_dir).rechazar()
    # La barra de una instalación nueva, antes de que la historia la haga parecer ya usada.
    barra.elegir(Store(cfg.store_path), True)
    asyncio.run(sembrar(cfg, idioma))
    sys.exit(cli.servir(cfg, config_ruta=ruta))


if __name__ == "__main__":
    main()
