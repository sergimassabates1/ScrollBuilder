"""La bandeja de la demo: una instalación nueva, con datos de ejemplo, en una carpeta temporal.

Es el servidor de verdad (`bandeja serve`). Se cambian cuatro cosas: el `claude` es
`claude_falso.py`, Tailscale es de mentira (la dirección es `bandeja.example`), el QR que se ve
lleva una dirección de ejemplo y no hay systemd. Uso:

    uv run python docs/demo/servidor.py <carpeta-vacía> <puerto>
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

AQUI = Path(__file__).resolve().parent
USUARIO, CLAVE = "demo", "demo-bandeja-ejemplo"
QR_EJEMPLO = "https://bandeja.example/movil#ejemplo"
# (proyecto, título, lo que se pidió, minutos desde el último mensaje, sin leer)
HISTORIA = [
    ("tienda", "Portada", "Prepara la portada nueva de la tienda", 4, False),
    ("blog", "Artículo", "Escribe el artículo de enero", 26, False),
    ("tienda", "Pruebas", "Haz pasar las pruebas del carrito", 12, True),
    ("", "Boletín", "Dame ideas para el boletín", 48, True),
    ("blog", "Enlaces rotos", "Revisa los enlaces rotos", 60 * 25, False),
    ("app", "Iconos nuevos", "Cambia los iconos de la app", 60 * 27, False),
    ("tienda", "Fotos ligeras", "Comprime las fotos de producto", 60 * 49, False),
]


def preparar(base: Path, puerto: int) -> Path:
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
    bin_ = base / "bin"
    bin_.mkdir(exist_ok=True)
    claude = bin_ / "claude"
    if not claude.exists():
        claude.symlink_to(AQUI / "claude_falso.py")
    os.environ["PATH"] = f"{bin_}{os.pathsep}{os.environ['PATH']}"

    from bandeja.instalar import cookie_propia, crear_config

    # La config es la de `bandeja init` (en español). La cookie propia no pisa la sesión de la
    # bandeja de verdad que haya en 127.0.0.1.
    ruta = base / "config" / "bandeja" / "config.toml"
    ruta.unlink(missing_ok=True)
    crear_config(ruta, puerto, "es", cookie_propia())
    # Se graban cinco trabajos a la vez; de serie son tres y el resto espera en cola.
    toml = "max_runs_simultaneos = 8\n" + ruta.read_text(encoding="utf-8")
    for pid, nombre in (("tienda", "Tienda"), ("blog", "Blog"), ("app", "App")):
        repo = base / "home" / "proyectos" / pid
        repo.mkdir(parents=True, exist_ok=True)
        toml += f'\n[proyectos.{pid}]\nrepo = "{repo}"\nname = "{nombre}"\n'
    ruta.write_text(toml, encoding="utf-8")
    return ruta


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="milliseconds").replace("+00:00", "Z")


async def sembrar(cfg: Any) -> None:
    """Las conversaciones que ya había, hechas con el runner de verdad y fechadas hacia atrás."""
    from bandeja.extensiones import registro_de
    from bandeja.runner import Runner
    from bandeja.store import Store

    store = Store(cfg.store_path)
    runner = Runner(store, cfg, registro=registro_de(cfg, ()))
    ahora = datetime.now(UTC)
    os.environ["DEMO_RITMO"] = "0"
    for scope, titulo, pide, minutos, sin_leer in HISTORIA:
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
                cambios["seenAt"] = None if sin_leer else _iso(ahora)
                if d.get("preguntaPendiente"):
                    cambios["preguntaPendiente"] = {**d["preguntaPendiente"], "at": at}
            store.update(coll, did, cambios, doc["version"])
    del os.environ["DEMO_RITMO"]


def datos_de_ejemplo(cfg: Any) -> None:
    """Las integraciones dadas de alta (claves inventadas) y el gasto de imágenes del mes."""
    from bandeja import integraciones
    from bandeja.imagen import registro
    from bandeja.telemetria import Telemetria

    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    Telemetria(cfg.data_dir).rechazar()
    ruta = integraciones.ruta_de(cfg)
    ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    conf = {
        "opencode-go": {"clave": "ejemplo-no-es-una-clave-0001"},
        "openrouter": {"clave": "ejemplo-no-es-una-clave-0002", "topeEur": 30, "activo": True},
        "fal": {"clave": "ejemplo-no-es-una-clave-0003", "topeEur": 20, "activo": False},
    }
    ruta.write_text(json.dumps({"version": 1, "proveedores": conf}), encoding="utf-8")
    ahora = datetime.now(UTC)
    for proveedor, usd, veces in (("openrouter", 0.19, 41), ("fal", 0.16, 14)):
        for _ in range(veces):
            linea = {"proveedor": proveedor, "costeUsd": usd, "ok": True}
            registro.anotar(cfg.data_dir / "imagenes", linea, ahora)


def main() -> None:
    base, puerto = Path(sys.argv[1]).resolve(), int(sys.argv[2])
    ruta = preparar(base, puerto)

    from bandeja import acceso, cli, movil, suscripciones
    from bandeja.auth import crear_usuario
    from bandeja.config import cargar_config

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
    # El uso de OpenCode Go, también de ejemplo: la clave es inventada y el real daría un error.
    suscripciones.leer_opencode = lambda _clave: {
        "ventanas": [{"id": "weekly", "nombre": "Semana", "utilization": 0.18, "resetsAt": None}],
        "error": None,
    }
    qr = movil.qr_svg
    movil.qr_svg = lambda _url: qr(QR_EJEMPLO)

    cfg = cargar_config(ruta)
    crear_usuario(cfg.auth_path, USUARIO, CLAVE)
    datos_de_ejemplo(cfg)
    asyncio.run(sembrar(cfg))
    # El acceso desde fuera, ya activado y comprobado (lo que se hace en Ajustes → Acceso).
    real = acceso.Acceso

    class AccesoActivo(real):  # type: ignore[misc, valid-type]
        def __init__(self, *a: Any, **k: Any) -> None:
            super().__init__(*a, **k)
            self.tailscale()
            self.esperar()

    acceso.Acceso = AccesoActivo  # type: ignore[misc]
    sys.exit(cli.servir(cfg, config_ruta=ruta))


if __name__ == "__main__":
    main()
