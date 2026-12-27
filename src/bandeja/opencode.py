"""OpenCode (Zen y Go) como motor alternativo de los runs de desarrollo.

Dos productos de la misma cuenta de OpenCode, con clave propia cada uno:
- **Zen** (`opencode/<modelo>`): créditos de pago por uso; incluye modelos gratis.
- **Go** (`opencode-go/<modelo>`): suscripción mensual. Cada modelo cuenta con su propio límite en
  dólares (`go.monthly_usage` de su ficha: 15 $ gasta la bolsa 6 veces más rápido que 100 $), pero
  la bolsa de 5 h, semanal y mensual es una sola para todos los modelos de pago.

Este módulo es lógica pura y de red mínima: el catálogo de modelos (público, sin clave), el uso de
Go, la lista de modelos agotados y cómo se clasifica un error de `opencode run`. El proceso que
lanza `opencode` y lo traduce al formato del runner es `opencode_adapter`.

Una **cadena** es la lista ordenada de modelos (`proveedor/modelo`) de un tipo de tarea
(`modelos.py`, `config/modelos`.`opencode`): se usa el primero que no esté agotado.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from bandeja import i18n

PROVEEDORES: dict[str, dict[str, str]] = {
    "opencode-go": {"nombre": "OpenCode Go", "url": "https://opencode.ai/inference/go/v1"},
    "opencode": {"nombre": "OpenCode Zen", "url": "https://opencode.ai/inference/v1"},
}
# Modelos que sirve un programa en este equipo, con la API de OpenAI (`/v1`): sin clave, sin coste
# y sin que nada salga del PC. Corren por el mismo motor (`opencode run`), así que tienen sus
# herramientas. `env` cambia la dirección si el programa escucha en otra.
LOCALES: dict[str, dict[str, str]] = {
    "atomic": {
        "nombre": "Atomic Chat",
        "url": "http://127.0.0.1:1337/v1",
        "env": "BANDEJA_ATOMIC_URL",
        "web": "https://atomic.chat",
    },
    "ollama": {
        "nombre": "Ollama",
        "url": "http://127.0.0.1:11434/v1",
        "env": "BANDEJA_OLLAMA_URL",
        "web": "https://ollama.com",
    },
}
TIMEOUT_LOCAL_S = 2
CATALOGO_TTL_S = 3600
CATALOGO_FALLO_S = 60
TIMEOUT_S = 15
BIN = "opencode"
ENV_BIN = "BANDEJA_OPENCODE_BIN"
ENV_CLAVES = "BANDEJA_OPENCODE_CLAVES"  # el JSON de claves, para el adaptador de cada run

# Cuánto se aparta un modelo según lo que falló (si no hay una hora de reinicio mejor).
PAUSA_LIMITE_S = 3600
PAUSA_SALDO_S = 6 * 3600
PAUSA_OTRO_S = 600
PAUSA_PASAJERO_S = 60  # un 429 suelto: no es el plan agotado
PAUSA_CLAVE_S = 3600  # clave rechazada: se aparta el proveedor una hora
PAUSA_MODELO_S = 6 * 3600  # modelo o región no permitidos en el workspace (lo arregla el usuario)

Fetch = Callable[..., Any]  # (url, clave, cuerpo=None) -> JSON ya leído; con cuerpo, POST


def _ahora() -> datetime:
    return datetime.now(UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _instante(valor: str) -> datetime:
    dt = datetime.fromisoformat(valor.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


_ID_NUBE = re.compile(r"[\w.\-]{1,100}")
# Los locales nombran como quieren (`qwen3:8b`, `hf.co/org/modelo:Q4_K_M`); sin comas ni espacios
# (la cadena va separada por comas en argv) y sin empezar por guion.
_ID_LOCAL = re.compile(r"\w[\w.\-:/@+]{0,199}")


def partir(ref: str) -> tuple[str, str]:
    """`opencode-go/kimi-k3` → (`opencode-go`, `kimi-k3`). ValueError si no es de un proveedor
    que corra con OpenCode (los suyos o uno local)."""
    proveedor, _, modelo = str(ref).partition("/")
    patron = _ID_LOCAL if proveedor in LOCALES else _ID_NUBE
    conocido = proveedor in PROVEEDORES or proveedor in LOCALES
    if not conocido or not patron.fullmatch(modelo):
        raise ValueError(
            i18n.t("modelo de OpenCode no válido: {0} (proveedor/modelo)").format(repr(ref))
        )
    return proveedor, modelo


def es_local(ref: Any) -> bool:
    """¿Lo sirve un programa de este equipo? Uno local nunca se cambia solo por uno de la nube."""
    return es_opencode(ref) and str(ref).partition("/")[0] in LOCALES


def nombre_proveedor(pid: str) -> str:
    return str((LOCALES.get(pid) or PROVEEDORES.get(pid) or {}).get("nombre") or pid)


def url_local(pid: str) -> str:
    return (os.environ.get(LOCALES[pid]["env"]) or LOCALES[pid]["url"]).rstrip("/")


def _fetch_local(url: str, clave: str | None) -> Any:
    abre = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # loopback: sin proxy
    with abre.open(url, timeout=TIMEOUT_LOCAL_S) as r:
        return json.loads(r.read().decode("utf-8"))


_NO_CONVERSA = re.compile(r"embed|bge-|minilm|rerank", re.I)


def modelos_locales(pid: str, fetch: Fetch | None = None) -> list[dict[str, Any]]:
    """Lo que el programa local sirve ahora mismo, en la misma ficha que los de la nube. Fuera los
    de embeddings (no conversan) y los `cloud` de Ollama (no corren en este equipo). `OSError` si
    no contesta."""
    if urllib.parse.urlsplit(url_local(pid)).hostname not in ("127.0.0.1", "localhost", "::1"):
        raise OSError(
            i18n.t("{0}: {1} no apunta a este equipo").format(
                nombre_proveedor(pid), LOCALES[pid]["env"]
            )
        )
    try:
        datos = (fetch or _fetch_local)(f"{url_local(pid)}/models", None)
        ids = [
            str(m.get("id") or "")
            for m in datos.get("data") or []
            # Atomic Chat sirve también los de la nube que tengas con clave: esos no son locales.
            if isinstance(m, dict) and m.get("owned_by") != "remote"
        ]
    except Exception:  # apagado, otro programa en el puerto o una respuesta rara
        raise OSError(
            i18n.t("{0} no responde en {1}").format(nombre_proveedor(pid), url_local(pid))
        ) from None
    return [
        {
            "ref": f"{pid}/{i}",
            "id": i,
            "proveedor": pid,
            "nombre": i,
            "entradaUsd": 0,
            "salidaUsd": 0,
            "gratis": True,
            "limiteGoUsd": None,
            "contexto": None,
            "chatUrl": None,
        }
        for i in ids
        if es_opencode(f"{pid}/{i}")
        and not _NO_CONVERSA.search(i)
        and not i.lower().endswith("cloud")
    ]


def es_opencode(ref: Any) -> bool:
    try:
        partir(str(ref))
    except ValueError:
        return False
    return True


def gratis(ref: str) -> bool:
    """Los de Zen que no cuestan nada (no necesitan clave ni gastan saldo)."""
    return ref.endswith("-free") or ref == "opencode/big-pickle"


# --- red ----------------------------------------------------------------------------------------


USER_AGENT = "bandeja/1.0"


def _fetch_http(url: str, clave: str | None, cuerpo: dict[str, Any] | None = None) -> Any:
    """GET (o POST con `cuerpo`, JSON) y la respuesta ya leída.

    Con el `User-Agent` de `urllib` («Python-urllib/3.x»), Cloudflare de OpenCode contesta 403
    «error 1010: browser_signature_banned» a todo, también con una clave buena. Las llamadas de
    chat de Go piden además un `x-opencode-session` para enrutarlas."""
    cabeceras = {"Accept": "application/json", "User-Agent": USER_AGENT}
    datos = None
    if cuerpo is not None:
        cabeceras["Content-Type"] = "application/json"
        cabeceras["x-opencode-session"] = f"bandeja-prueba-{uuid.uuid4().hex[:12]}"
        datos = json.dumps(cuerpo).encode()
    req = urllib.request.Request(url, data=datos, headers=cabeceras)
    if clave:
        req.add_header("Authorization", f"Bearer {clave}")
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as r:
        return json.loads(r.read().decode("utf-8"))


# Niveles de esfuerzo (cuánto piensa el modelo antes de contestar), de menos a más. Cada modelo
# admite unos cuantos; los de Claude Code son los cinco últimos.
ESFUERZOS = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
ESFUERZOS_CLAUDE = ESFUERZOS[2:]


def esfuerzos_validos(valor: Any) -> list[str]:
    return [e for e in ESFUERZOS if isinstance(valor, list) and e in valor]


def _modelo(proveedor: str, m: Mapping[str, Any]) -> dict[str, Any] | None:
    """Una ficha compacta, o None si no sirve para programar (imagen, voz, embeddings…)."""
    caps = m.get("capabilities") or {}
    if m.get("type") != "chat" or not (caps.get("tools") or {}).get("supported"):
        return None
    texto = (m.get("cost") or {}).get("text") or {}
    entrada = (texto.get("input") or {}).get("price")
    salida = (texto.get("output") or {}).get("price")
    go = ((m.get("go") or {}).get("monthly_usage") or {}).get("go")
    ident = str(m.get("id") or "")
    ref = f"{proveedor}/{ident}"
    if not ident or not es_opencode(ref):
        return None
    return {
        "ref": ref,
        "id": ident,
        "proveedor": proveedor,
        "nombre": str(m.get("name") or ident),
        "entradaUsd": entrada,  # por millón de tokens
        "salidaUsd": salida,
        "gratis": bool(entrada == 0 and salida == 0) or gratis(ref),
        # Límite mensual del modelo dentro de Go, en dólares: más alto = más uso por la misma bolsa.
        "limiteGoUsd": go,
        "contexto": (m.get("limit") or {}).get("context"),
        "esfuerzos": esfuerzos_validos((caps.get("reasoning") or {}).get("effort")),
        # Solo los de «chat completions» (formato OpenAI) sirven para la prueba mínima.
        "chatUrl": (
            ((m.get("api") or {}).get("chat-completions") or {}).get("base_url")
            if m.get("recommended_api") == "chat-completions"
            else None
        ),
    }


class Catalogo:
    """Modelos de cada proveedor, con caché de una hora (la lista es pública)."""

    def __init__(self, fetch: Fetch | None = None, reloj: Callable[[], float] = time.time) -> None:
        self._fetch, self._reloj = fetch, reloj
        self._cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._cerrojos = {p: threading.Lock() for p in PROVEEDORES}
        self._fallo: dict[str, float] = {}

    def modelos(self, proveedor: str, *, refrescar: bool = False) -> list[dict[str, Any]]:
        """Los modelos de chat con herramientas de un proveedor. Si la red falla, lo último que se
        vio; sin nada, `OSError`. Los locales se preguntan cada vez: se abren y se cierran."""
        if proveedor in LOCALES:
            return modelos_locales(proveedor, self._fetch)
        if proveedor not in PROVEEDORES:
            raise KeyError(proveedor)
        with self._cerrojos[proveedor]:
            visto = self._cache.get(proveedor)
            if visto and not refrescar and self._reloj() - visto[0] < CATALOGO_TTL_S:
                return visto[1]
            sin_lista = i18n.t("no se pudo leer la lista de modelos de {0}").format(proveedor)
            hace = self._reloj() - self._fallo.get(proveedor, float("-inf"))
            if not visto and not refrescar and hace < CATALOGO_FALLO_S:
                raise OSError(sin_lista)
            try:
                datos = (self._fetch or _fetch_http)(
                    f"{PROVEEDORES[proveedor]['url']}/models", None
                )
                lista = [
                    f
                    for m in datos.get("data", [])
                    if isinstance(m, dict) and (f := _modelo(proveedor, m))
                ]
            except (OSError, ValueError, AttributeError, urllib.error.URLError):
                if visto:
                    return visto[1]
                self._fallo[proveedor] = self._reloj()
                raise OSError(sin_lista) from None
            self._cache[proveedor] = (self._reloj(), lista)
            return lista


def _dicho_por_opencode(exc: urllib.error.HTTPError, clave: str = "") -> str:
    """Lo que OpenCode contesta en el cuerpo de un error (`{"error": {"type", "message"}}`), corto,
    sin saltos y sin la clave si la repitiera: sirve para saber de verdad por qué la rechazó.
    Lee como mucho 16 kB; cualquier cuerpo raro (HTML, JSON muy hondo, ya leído) da `""`."""
    try:
        cuerpo = json.loads(exc.read(16384).decode("utf-8", "replace"))
        e = cuerpo.get("error") if isinstance(cuerpo, dict) else None
        if isinstance(e, dict):
            texto = " · ".join(str(e[k]) for k in ("type", "code", "message") if e.get(k))
            if clave:
                texto = texto.replace(clave, "…")
            return " ".join(texto.split())[:160]
    except Exception:  # un cuerpo hostil no puede tumbar «Probar» (RecursionError incluido)
        pass
    return ""


def _rechazo(
    exc: urllib.error.HTTPError, que: str, clave: str, dicho: str | None = None
) -> ValueError:
    """`dicho`: lo que ya se leyó del cuerpo (se lee una sola vez: un segundo `read()` da vacío)."""
    dicho = _dicho_por_opencode(exc, clave) if dicho is None else dicho
    if exc.code == 401:
        base = i18n.t("OpenCode no acepta la clave (no vale o ha caducado)")
    elif exc.code == 403 and que == "Go" and "entitlement" in dicho.lower():
        base = i18n.t(
            "esa clave no tiene la suscripción OpenCode Go: usa una clave creada en el espacio "
            "de trabajo que tiene Go activo"
        )
    elif exc.code == 403:
        base = i18n.t("OpenCode rechaza la clave para {0} (403)").format(que)
    else:
        base = i18n.t("OpenCode respondió {0}").format(exc.code)
    return ValueError(f"{base}. OpenCode dice: {dicho}" if dicho else base)


class _ContadorCaido(ValueError):
    """El contador de uso de Go falla por su lado (5xx o sin red): la clave no está en duda."""


def uso_go(clave: str, fetch: Fetch | None = None) -> dict[str, Any]:
    """`/go/v1/usage`: `{rolling, weekly, monthly}`, cada uno con `status` (ok | rate-limited),
    `percent` y `resetsAt`. ValueError con el motivo si la clave no vale."""
    fetch = fetch or _fetch_http
    try:
        datos = fetch(f"{PROVEEDORES['opencode-go']['url']}/usage", clave)
    except urllib.error.HTTPError as exc:
        error = _rechazo(exc, "Go", clave)
        raise (_ContadorCaido(str(error)) if exc.code >= 500 else error) from None
    except (OSError, ValueError):
        raise _ContadorCaido(i18n.t("no se pudo hablar con OpenCode Go")) from None
    uso = datos.get("usage") if isinstance(datos, dict) else None
    if not isinstance(uso, dict):
        raise ValueError(i18n.t("OpenCode Go devolvió algo inesperado"))
    return uso


def _mas_baratos(modelos: Sequence[Mapping[str, Any]], cuantos: int = 3) -> list[Mapping[str, Any]]:
    """Los modelos de chat de pago más baratos (precio de entrada + salida) con URL de chat."""
    candidatos = [
        m
        for m in modelos
        if m.get("chatUrl") and not m["gratis"] and m.get("entradaUsd") is not None
    ]
    precio = lambda m: float(m["entradaUsd"] or 0) + float(m["salidaUsd"] or 0)  # noqa: E731
    return sorted(candidatos, key=precio)[:cuantos]


def _desactivado(exc: urllib.error.HTTPError, dicho: str) -> bool:
    """403 «Model access is disabled»: la clave vale, ese modelo está apagado en el workspace."""
    return exc.code == 403 and "disabled" in dicho.lower()


def _respuesta_minima(proveedor: str, clave: str, fetch: Fetch) -> str:
    """Pide UNA respuesta de un token a los modelos de pago más baratos del proveedor: es la
    prueba que de verdad valida la clave (la lista de modelos es pública y no la mira). Devuelve
    el detalle o `ValueError` con el motivo. Un 429 es una clave válida con el límite alcanzado;
    un modelo desactivado en el workspace, se prueba con el siguiente."""
    try:
        datos = fetch(f"{PROVEEDORES[proveedor]['url']}/models", None)
        fichas = [
            f for m in datos.get("data", []) if isinstance(m, dict) and (f := _modelo(proveedor, m))
        ]
    except (OSError, ValueError, AttributeError):
        raise ValueError(i18n.t("no se pudo leer la lista de modelos de OpenCode")) from None
    candidatos = _mas_baratos(fichas)
    if not candidatos:
        raise ValueError(i18n.t("no hay un modelo de pago con el que probar la clave"))
    apagados = 0
    for modelo in candidatos:
        try:
            fetch(
                f"{modelo['chatUrl']}/chat/completions",
                clave,
                {
                    "model": modelo["id"],
                    "messages": [{"role": "user", "content": "ok"}],
                    "max_tokens": 1,
                },
            )
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                return i18n.t("clave válida, pero {0} ya alcanzó su límite").format(
                    modelo["nombre"]
                )
            if exc.code == 402:
                return i18n.t(
                    "clave válida, pero sin saldo: los modelos de pago de Zen piden créditos "
                    "(recarga en la consola de OpenCode); los gratis funcionan sin ellos"
                )
            dicho = _dicho_por_opencode(exc, clave)  # el cuerpo se lee una vez
            if _desactivado(exc, dicho):
                apagados += 1
                continue
            que = "Go" if proveedor == "opencode-go" else "Zen"
            raise _rechazo(exc, que, clave, dicho) from None
        except (OSError, ValueError):
            raise ValueError(i18n.t("no se pudo hablar con OpenCode")) from None
        return i18n.t("clave válida (probada con {0})").format(modelo["nombre"])
    return i18n.t(
        "clave válida, pero los {0} modelos probados están desactivados en "
        "tu workspace (actívalos en la consola de OpenCode, apartado "
        "Models)"
    ).format(apagados)


def probar(proveedor: str, clave: str, fetch: Fetch | None = None) -> str:
    """«Probar» una clave. Go lee su uso (de paso valida la clave); si ese contador falla
    por su lado (5xx, sin red) se valida pidiendo una respuesta mínima. Zen pide siempre esa
    respuesta mínima: su lista de modelos es pública y daría «conectado» con cualquier clave."""
    fetch = fetch or _fetch_http
    if proveedor == "opencode-go":
        try:
            uso = uso_go(clave, fetch)
        except _ContadorCaido as caido:
            valida = _respuesta_minima(proveedor, clave, fetch)
            return i18n.t(
                "Conectado, {0}; el contador de uso de OpenCode falla ahora ({1})."
            ).format(valida, caido)
        mensual = (uso.get("monthly") or {}).get("percent")
        return (
            i18n.t("Conectado · bolsa mensual al {0} %.").format(mensual)
            if mensual is not None
            else i18n.t("Conectado.")
        )
    return i18n.t("Conectado · {0}.").format(_respuesta_minima(proveedor, clave, fetch))


# --- el binario ---------------------------------------------------------------------------------


def binario() -> str | None:
    """La ruta de `opencode` (`BANDEJA_OPENCODE_BIN` o el PATH); None si no está instalado."""
    return shutil.which(os.environ.get(ENV_BIN) or BIN)


def auth_json(claves: Mapping[str, str]) -> str:
    """El `auth.json` de `opencode` con las claves de la bandeja (el de los runs, en su carpeta
    propia: no se toca el login personal del usuario en `~/.local/share/opencode`)."""
    return json.dumps(
        {p: {"type": "api", "key": c} for p, c in claves.items() if p in PROVEEDORES and c}
    )


# --- las claves ----------------------------------------------------------------------------------


class Claves:
    """Las claves de OpenCode en un JSON propio (0600, fuera de cualquier repo):
    `{"version": 1, "proveedores": {"opencode-go": {"clave": "...", "error": "..."}}}`.

    Lo escribe quien las gestione (Ajustes de la bandeja o una extensión, con el mismo formato) y
    lo leen el núcleo y el adaptador de cada run, que son procesos distintos. Sin fichero, no hay
    claves: solo corren los modelos gratis de Zen."""

    def __init__(self, ruta: Path | None) -> None:
        self.ruta = ruta

    def _leer(self) -> dict[str, dict[str, Any]]:
        if self.ruta is None:
            return {}
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        crudo = datos.get("proveedores") if isinstance(datos, dict) else None
        return {k: v for k, v in crudo.items() if isinstance(v, dict)} if crudo else {}

    def proveedor(self, nombre: str) -> dict[str, Any]:
        """`{clave?, error?}` del proveedor; vacío si no hay nada guardado."""
        return dict(self._leer().get(nombre) or {})

    def claves(self) -> dict[str, str]:
        """`{proveedor: clave}` de los proveedores de OpenCode (vacía si no hay)."""
        return {p: str(self.proveedor(p).get("clave") or "") for p in PROVEEDORES}

    def _escribir(self, proveedores: dict[str, dict[str, Any]]) -> None:
        if self.ruta is None:
            raise ValueError(
                i18n.t("no hay dónde guardar las claves de OpenCode (opencode_claves)")
            )
        self.ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:  # conserva lo que otros proveedores (de una extensión) tengan en el mismo fichero
            previo = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previo = {}
        datos = previo if isinstance(previo, dict) else {}
        datos["version"] = 1
        datos["proveedores"] = {**(datos.get("proveedores") or {}), **proveedores}
        fd, tmp = tempfile.mkstemp(dir=self.ruta.parent, prefix=f".{self.ruta.name}.")  # 0600
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.ruta)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)

    def guardar(self, nombre: str, clave: str) -> None:
        """Guarda la clave (sin error: aún no se ha probado); vacía, la borra."""
        if nombre not in PROVEEDORES:
            raise KeyError(nombre)
        clave = clave.strip()
        if len(clave) > 500 or any(c.isspace() for c in clave):
            raise ValueError(
                i18n.t("la clave no tiene buena pinta (sin espacios, hasta 500 caracteres)")
            )
        previo = self._leer()
        if clave:
            self._escribir({nombre: {**previo.get(nombre, {}), "clave": clave, "error": None}})
        elif nombre in previo:
            self._escribir({nombre: {k: v for k, v in previo[nombre].items() if k != "clave"}})

    def marcar_prueba(self, nombre: str, error: str | None) -> None:
        """Apunta el resultado de la última prueba de la clave (`error` None = vale)."""
        previo = self._leer().get(nombre)
        if previo and previo.get("clave"):
            self._escribir({nombre: {**previo, "error": error}})


# --- modelos agotados ---------------------------------------------------------------------------


class Agotados:
    """Modelos apartados hasta una hora, en un JSON propio (lo escribe el adaptador de cada run y
    lo lee el núcleo: procesos distintos). Atómico; el último que escribe gana."""

    def __init__(self, ruta: Path) -> None:
        self.ruta = ruta

    def _leer(self) -> dict[str, dict[str, str]]:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return (
            {k: v for k, v in datos.items() if isinstance(v, dict)}
            if isinstance(datos, dict)
            else {}
        )

    def activos(self, ahora: datetime | None = None) -> dict[str, dict[str, str]]:
        """Los que siguen apartados (con `hasta` y `motivo`); lo vencido no sale."""
        ahora = ahora or _ahora()
        out: dict[str, dict[str, str]] = {}
        for ref, d in self._leer().items():
            with contextlib.suppress(ValueError, KeyError):
                if _instante(d["hasta"]) > ahora:
                    out[ref] = d
        return out

    def _escribir(self, datos: dict[str, dict[str, str]]) -> None:
        self.ruta.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=self.ruta.parent, prefix=f".{self.ruta.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=2)
            os.replace(tmp, self.ruta)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)

    def marcar(self, refs: Sequence[str], hasta: datetime, motivo: str) -> None:
        datos = {k: v for k, v in self._leer().items()}
        for ref in refs:
            datos[ref] = {"hasta": _iso(hasta), "motivo": motivo[:200]}
        self._escribir(datos)

    def liberar(self, ref: str) -> None:
        datos = self._leer()
        if datos.pop(ref, None) is not None:
            self._escribir(datos)


def disponibles(
    cadena: Sequence[str], agotados: Mapping[str, Any], *, con_clave: Sequence[str] | None = None
) -> list[str]:
    """La cadena, en su orden, sin los agotados y (si se dice) solo de proveedores con clave."""
    return [
        ref
        for ref in cadena
        if ref not in agotados
        and (
            con_clave is None or es_local(ref) or gratis(ref) or ref.partition("/")[0] in con_clave
        )
    ]


# --- errores ------------------------------------------------------------------------------------

# Frases enteras y palabras sueltas con `\b`: «gene-rate-d» o «load balancer» no son un límite.
_LIMITE = re.compile(
    r"\b(rate[- ]?limit(ed)?|too many requests|quota|usage limit|limit (reached|exceeded)"
    r"|(reached|exceeded) (the |your )?(\w+ )?limit)\b",
    re.I,
)
_SALDO = re.compile(
    r"\b(insufficient (credits?|funds|balance)|out of credits?|no credits?( left)?"
    r"|credit balance|payment required|add (credits?|funds))\b",
    re.I,
)


@dataclass(frozen=True)
class Fallo:
    tipo: str  # limite | saldo | clave | otro
    motivo: str
    estado: int | None


_SUSCRIPCION = re.compile(r"entitlement|subscription|suscripci", re.I)


def clasificar(error: Mapping[str, Any]) -> Fallo:
    """Un evento `error` de `opencode run --format json` → qué hacer.

    `limite` y `saldo` apartan el modelo (o la bolsa de su proveedor) y se pasa al siguiente;
    `clave` (401, o 403 de suscripción) aparta al proveedor entero y se sigue con los de otro;
    `modelo` (otro 403: modelo apagado en el workspace, región de privacidad…) aparta solo ese
    modelo; `otro` lo aparta unos minutos y sigue."""
    crudo = error.get("data")
    datos: Mapping[str, Any] = crudo if isinstance(crudo, Mapping) else {}
    codigo = datos.get("statusCode")
    estado = codigo if isinstance(codigo, int) else None
    mensaje = str(datos.get("message") or error.get("name") or i18n.t("error de OpenCode"))[:300]
    cuerpo = str(datos.get("responseBody") or "")
    texto = f"{mensaje} {cuerpo}"
    if estado == 401 or (estado == 403 and _SUSCRIPCION.search(texto)):
        return Fallo("clave", mensaje, estado)
    if estado == 403:
        return Fallo("modelo", mensaje, estado)
    if estado == 402 or (estado != 429 and _SALDO.search(texto)):
        return Fallo("saldo", mensaje, estado)
    if estado == 429 or _LIMITE.search(texto):
        return Fallo("limite", mensaje, estado)
    return Fallo("otro", mensaje, estado)


def hasta_del_limite(uso: Mapping[str, Any] | None, ahora: datetime) -> datetime:
    """Cuándo vuelve la bolsa de Go: la última hora de reinicio entre las ventanas agotadas
    (5 h, semanal, mensual); sin dato, una hora."""
    fechas: list[datetime] = []
    for v in (uso or {}).values():
        if isinstance(v, Mapping) and v.get("status") == "rate-limited" and v.get("resetsAt"):
            with contextlib.suppress(ValueError):
                fechas.append(_instante(str(v["resetsAt"])))
    return max(fechas) if fechas else ahora + timedelta(seconds=PAUSA_LIMITE_S)


def a_apartar(fallo: Fallo, ref: str, cadena: Sequence[str]) -> list[str]:
    """Qué modelos de la cadena se apartan por este fallo. La bolsa de Go es una sola para sus
    modelos de pago y el saldo de Zen también: si se acaba, no sirve probar el siguiente del mismo
    proveedor de pago. Un límite en Zen, un saldo «agotado» en Go (que no se paga por saldo), un
    modelo no permitido o un fallo suelto aparta solo el modelo. Una clave rechazada, todo el
    proveedor."""
    proveedor = partir(ref)[0]
    if fallo.tipo == "clave":  # la clave (o la suscripción) es del proveedor: todos sus modelos
        return [r for r in cadena if partir(r)[0] == proveedor]
    comparte = (fallo.tipo == "saldo" and proveedor == "opencode") or (
        fallo.tipo == "limite" and proveedor == "opencode-go"
    )
    if comparte and not gratis(ref):
        return [r for r in cadena if partir(r)[0] == proveedor and not gratis(r)]
    return [ref]
