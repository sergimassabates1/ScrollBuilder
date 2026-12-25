"""Codex (el CLI oficial de OpenAI) como motor alternativo, con la suscripción de ChatGPT de cada
persona.

Lógica pura y de red mínima: dónde está el binario, si tiene sesión (`codex login status`), sus
modelos (`codex app-server`, `model/list`) y cómo se clasifica un fallo. La sesión la gestiona el
CLI: la bandeja nunca lee ni copia su `auth.json`. El que lanza `codex exec` es `codex_adapter`.

Referencia de modelo: `codex/<modelo>`; `codex/default` es el modelo por defecto del CLI.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from bandeja import i18n, opencode

BIN = "codex"
ENV_BIN = "BANDEJA_CODEX_BIN"
PROVEEDOR = "codex"
POR_DEFECTO = "codex/default"
ESTADO_TTL_S = 30
CATALOGO_TTL_S = 3600
TIMEOUT_S = 15

_REF = re.compile(r"codex/[\w.\-]{1,100}")


def es_codex(ref: Any) -> bool:
    return isinstance(ref, str) and bool(_REF.fullmatch(ref))


def es_externo(ref: Any) -> bool:
    """¿El modelo lo corre otro motor (Codex u OpenCode) y no Claude?"""
    return es_codex(ref) or opencode.es_opencode(ref)


def motor_de(ref: str) -> str:
    return "codex" if es_codex(ref) else "opencode"


def modelo(ref: str) -> str | None:
    """El nombre para `codex exec -m`; None = el que el CLI tenga por defecto."""
    return None if ref == POR_DEFECTO else ref.partition("/")[2]


def binario() -> str | None:
    """La ruta de `codex` (`BANDEJA_CODEX_BIN` o el PATH); None si no está instalado."""
    return shutil.which(os.environ.get(ENV_BIN) or BIN)


def casa() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()


def carpetas_del_programa(ruta: str) -> list[Path]:
    """Lo que la sandbox necesita ver del propio CLI para arrancar (se relanza dentro de ella),
    según cómo se instaló: el instalador oficial (`<casa>/packages`), npm (`node_modules/@openai`)
    o un binario suelto (solo ese fichero)."""
    real = Path(ruta).resolve()
    paquetes = (casa() / "packages").resolve()
    if real.is_relative_to(paquetes):
        return [paquetes]
    partes = real.parts
    for i in range(len(partes) - 2, -1, -1):
        if partes[i : i + 2] == ("node_modules", "@openai"):
            return [Path(*partes[: i + 2])]
    return [real]


def secretos() -> list[Path]:
    """Lo de Codex que ninguna sesión debe leer (la credencial y la config, que puede llevar
    claves de otros proveedores)."""
    return [casa() / n for n in ("auth.json", "config.toml")]


def entorno() -> dict[str, str]:
    """El entorno de `codex`: sin claves de API (con ellas cobraría por uso en vez de ir contra la
    suscripción) y sin la ruta de las claves de la bandeja."""
    fuera = ("OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", opencode.ENV_CLAVES)
    return {k: v for k, v in os.environ.items() if k not in fuera}


def _salida(binario_: str, *args: str) -> tuple[int, str]:
    r = subprocess.run(
        [binario_, *args], capture_output=True, text=True, timeout=TIMEOUT_S, env=entorno(),
        stdin=subprocess.DEVNULL,
    )  # fmt: skip
    return r.returncode, f"{r.stdout}\n{r.stderr}"


_cache_estado: dict[tuple[str, str], tuple[float, dict[str, Any]]] = {}


def estado(*, refrescar: bool = False) -> dict[str, Any]:
    """`{instalado, sesion, claveApi, version}`. De lo que dice `codex login status` solo se mira
    si hay sesión y de qué tipo: el texto no sale de aquí (con clave de API enseña un trozo)."""
    ruta = binario()
    if ruta is None:
        return {"instalado": False, "sesion": False, "claveApi": False, "version": ""}
    llave = (ruta, str(casa()))
    visto = _cache_estado.get(llave)
    if visto and not refrescar and time.monotonic() - visto[0] < ESTADO_TTL_S:
        return visto[1]
    res: dict[str, Any] = {"instalado": True, "sesion": False, "claveApi": False, "version": ""}
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        codigo, texto = _salida(ruta, "login", "status")
        res["sesion"] = codigo == 0 and "not logged in" not in texto.lower()
        res["claveApi"] = res["sesion"] and "api key" in texto.lower()
        m = re.search(r"\d+\.\d+\.\d+[\w.\-]*", _salida(ruta, "--version")[1])
        res["version"] = m.group(0) if m else ""
    _cache_estado[llave] = (time.monotonic(), res)
    return res


def conectado() -> bool:
    return bool(estado()["sesion"])


def _pedir_modelos(ruta: str) -> list[dict[str, Any]]:
    """`model/list` del `codex app-server` (JSON-RPC por stdio)."""
    peticiones = (
        {
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "bandeja", "version": "1.0"}},
        },
        {"method": "initialized"},
        {"id": 2, "method": "model/list", "params": {}},
    )
    proc = subprocess.Popen(
        [ruta, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL, text=True, env=entorno(), start_new_session=True,
    )  # fmt: skip
    plazo = threading.Timer(TIMEOUT_S, proc.kill)
    plazo.start()
    try:
        assert proc.stdin is not None and proc.stdout is not None
        proc.stdin.write("".join(json.dumps(p) + "\n" for p in peticiones))
        proc.stdin.flush()
        for linea in proc.stdout:
            with contextlib.suppress(ValueError, AttributeError, KeyError, TypeError):
                r = json.loads(linea)
                if r.get("id") == 2:
                    return [m for m in r["result"]["data"] if isinstance(m, dict)]
        return []
    finally:
        plazo.cancel()
        proc.kill()
        proc.wait()


_cache_modelos: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def modelos(*, refrescar: bool = False) -> list[dict[str, Any]]:
    """El modelo por defecto del CLI y, detrás, los que el propio CLI liste. Sin lista (versión
    antigua, sin red), solo el de por defecto: aquí no se inventan nombres."""
    por_defecto = {
        "ref": POR_DEFECTO,
        "nombre": i18n.t("Modelo por defecto"),
        "proveedor": PROVEEDOR,
        "esfuerzos": [],
    }
    ruta = binario()
    if ruta is None:
        return [por_defecto]
    visto = _cache_modelos.get(ruta)
    if visto and not refrescar and time.monotonic() - visto[0] < CATALOGO_TTL_S:
        return visto[1]
    lista: list[dict[str, Any]] = [por_defecto]
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        for m in _pedir_modelos(ruta):
            ref = f"codex/{m.get('model') or m.get('id')}"
            niveles = opencode.esfuerzos_validos(
                [
                    e.get("reasoningEffort")
                    for e in m.get("supportedReasoningEfforts") or []
                    if isinstance(e, dict)
                ]
            )
            if m.get("isDefault"):  # `codex/default` es este
                por_defecto["esfuerzos"] = niveles
            if es_codex(ref) and ref != POR_DEFECTO and not m.get("hidden"):
                nombre = str(m.get("displayName") or ref.partition("/")[2])
                lista.append({"ref": ref, "nombre": nombre, "proveedor": PROVEEDOR,
                              "esfuerzos": niveles})  # fmt: skip
    if len(lista) > 1:
        _cache_modelos[ruta] = (time.monotonic(), lista)
    return lista


# --- errores ------------------------------------------------------------------------------------

SIN_SESION = "Codex no tiene sesión: ejecuta `codex login` en la terminal del PC."
NO_INSTALADO = "Codex no está instalado en el PC (npm i -g @openai/codex)."

_SESION = re.compile(
    r"\b401\b|unauthorized|not logged in|sign in again|refresh token|access token could not", re.I
)
_LIMITE = re.compile(r"usage limit|rate[- ]?limit|too many requests|\b429\b|\bquota\b", re.I)
# El CLI se rindió tras reintentar un 429 sin decir que el plan se agotara: se pasa en un momento.
_PASAJERO = re.compile(r"exceeded retry limit.*\b429\b", re.I | re.S)
_PLAN = re.compile(r"usage limit|\bquota\b", re.I)
SATURADO = "ChatGPT está saturado ahora mismo: vuelve a intentarlo en un minuto."
_MODELO = re.compile(r"model.{0,80}(not supported|does not exist|not found|not have access)", re.I)


def liberar_tras_login(agotados: opencode.Agotados) -> None:
    """Los modelos apartados por un fallo de sesión vuelven en cuanto hay un `codex login` nuevo:
    la credencial cambió después de apartarlos (solo se mira su fecha, nunca se abre)."""
    with contextlib.suppress(OSError, ValueError, KeyError):
        cambiada = (casa() / "auth.json").stat().st_mtime
        for ref, d in agotados.activos().items():
            apartado = opencode._instante(d["hasta"]).timestamp() - opencode.PAUSA_CLAVE_S
            if es_codex(ref) and d["motivo"].startswith("clave:") and cambiada > apartado + 1:
                agotados.liberar(ref)


def clasificar(mensaje: str) -> opencode.Fallo:
    """El mensaje de un `turn.failed` → `clave` (sin sesión), `limite`, `pasajero`, `modelo` u
    `otro`."""
    corto = " ".join(mensaje.split())[:300]
    if _PASAJERO.search(mensaje) and not _PLAN.search(mensaje):
        return opencode.Fallo("pasajero", i18n.t(SATURADO), None)
    if _LIMITE.search(mensaje):
        return opencode.Fallo(
            "limite", i18n.t("Se agotó el límite de tu plan de ChatGPT ({0})").format(corto), None
        )
    if _SESION.search(mensaje):
        return opencode.Fallo("clave", i18n.t(SIN_SESION), None)
    if _MODELO.search(mensaje):
        return opencode.Fallo(
            "modelo", i18n.t("Tu plan no tiene ese modelo ({0})").format(corto), None
        )
    return opencode.Fallo("otro", corto or i18n.t("error de Codex"), None)


def hasta_del_limite(mensaje: str, ahora: datetime) -> datetime:
    """«try again in 2 days 3 hours 5 minutes» → esa hora; si no lo dice así, en una hora."""
    cola = re.search(r"try again in (.+)", mensaje, re.I)
    unidades = {"day": 86400, "hour": 3600, "minute": 60}
    segundos = sum(
        int(n) * unidades[u.lower()]
        for n, u in re.findall(r"(\d+)\s*(day|hour|minute)", cola.group(1) if cola else "", re.I)
    )
    return ahora + timedelta(seconds=segundos or opencode.PAUSA_LIMITE_S)
