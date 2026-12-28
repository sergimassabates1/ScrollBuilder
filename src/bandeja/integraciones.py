"""Integraciones de la bandeja: las claves y cuentas que el usuario da de alta.

Un JSON propio (la ruta de `Config.opencode_claves`, o `[ext.integraciones] ruta`), con permiso
0600 en una carpeta 0700 dedicada a secretos: las sesiones tienen denegada la carpeta entera.
Nunca dentro de un repo ni de la carpeta de datos: el constructor lo rechaza. La web solo ve los 4
últimos caracteres de la clave.

Qué lleva el paquete:
- **OpenCode Zen y Go**: solo clave; lo que se usa y en qué orden se elige en Ajustes.
- **Gmail** (`correo.py`): el correo y una contraseña de aplicación de Google (IMAP para leer, SMTP
  para enviar); sin tope en euros. Leer es libre; enviar siempre lo confirma el usuario.
- **Claude** no se da de alta aquí (usa el login de Claude Code del PC): sale como fila de solo
  lectura con el uso semanal (`uso.py`), que añade `integraciones_ext.py`.

Lo demás lo aportan las extensiones (`Extension.integraciones`): una `Integracion` por proveedor
de imágenes o de voz, con sus modelos, su tope mensual en euros, cómo se mide su gasto y cómo se
prueba la clave. El paquete no sabe de ninguno: guarda, valida y enseña lo que ellas declaran.

`CATALOGO` dice cómo se ve cada integración propia en la web: su grupo, su logo (un SVG
de `integraciones_web/logos/`), qué aporta y los pasos del alta con su enlace.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
import secrets
import threading
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import i18n, opencode
from bandeja.config import dir_config

POR_DEFECTO = dir_config() / "secretos" / "opencode.json"  # el de `Config.opencode_claves`
ENV = "BANDEJA_INTEGRACIONES"  # el servidor MCP y la CLI lo leen de aquí
EXT = "integraciones"  # la extensión del paquete: sirve su web en /ext/integraciones/
LOGOS = f"/ext/{EXT}/logos"  # dónde están los logos de las integraciones del paquete
TOPE_MAX_EUR = 1000.0
CLAVE_MAX = 500
ERROR_MAX = 300
OPENCODE = opencode.PROVEEDORES
# Gmail (`correo.py`): el correo y su contraseña de aplicación (16 letras, con espacios en Google).
CORREO = {"gmail": {"nombre": "Gmail"}}
CAMPOS_CORREO = ("email", "clave")

# Cómo se ve cada integración propia en la web. `logo`: fichero de `integraciones_web/
# logos/` (SVG de una sola tinta, que la web pinta con `color` o con el del texto si no lo hay);
# `alta`: pasos con su enlace. Enlaces comprobados el 2026-11-25.
CATALOGO: dict[str, dict[str, Any]] = {
    "claude": {
        "categoria": "Modelos de IA",
        "logo": "claude-c.svg",
        "color": None,
        "descripcion": "Chat y equipo, por la suscripción",
        "alta": [],
    },
    "opencode-go": {
        "categoria": "Modelos de IA",
        "logo": "opencode.svg",
        "color": None,
        "descripcion": "Desarrollo con modelos abiertos, por suscripción",
        "alta": [
            {
                "texto": "Suscríbete a OpenCode Go (10 $ al mes).",
                "enlace": "https://opencode.ai/go",
            },
            {
                "texto": "Crea una clave de API en la consola de OpenCode.",
                "enlace": "https://opencode.ai/console/account#api-keys",
            },
            {"texto": "Pégala aquí y guarda.", "enlace": None},
        ],
    },
    "opencode": {
        "categoria": "Modelos de IA",
        "logo": "opencode.svg",
        "color": None,
        "descripcion": "Desarrollo con créditos de pago por uso (hay modelos gratis)",
        "alta": [
            {
                "texto": "Crea la cuenta y añade saldo en OpenCode Zen.",
                "enlace": "https://opencode.ai/zen",
            },
            {
                "texto": "Crea una clave de API en la consola de OpenCode.",
                "enlace": "https://opencode.ai/console/account#api-keys",
            },
            {"texto": "Pégala aquí y guarda.", "enlace": None},
        ],
    },
    "atomic": {
        "categoria": "Modelos de IA",
        "logo": "local.svg",
        "color": None,
        "descripcion": "Modelos en tu equipo: gratis y sin que nada salga del PC",
        "alta": [
            {
                "texto": "Instala Atomic Chat en este PC.",
                "enlace": opencode.LOCALES["atomic"]["web"],
            },
            {
                "texto": "Descarga un modelo que sepa usar herramientas y deja la app abierta.",
                "enlace": None,
            },
            {"texto": "Elígelo en el selector de modelo de una conversación.", "enlace": None},
        ],
    },
    "ollama": {
        "categoria": "Modelos de IA",
        "logo": "local.svg",
        "color": None,
        "descripcion": "Modelos en tu equipo: gratis y sin que nada salga del PC",
        "alta": [
            {"texto": "Instala Ollama en este PC.", "enlace": opencode.LOCALES["ollama"]["web"]},
            {
                "texto": "Baja un modelo que sepa usar herramientas (ollama pull …) y súbele el "
                "contexto (OLLAMA_CONTEXT_LENGTH=32000): con el de fábrica se queda corto.",
                "enlace": None,
            },
            {"texto": "Elígelo en el selector de modelo de una conversación.", "enlace": None},
        ],
    },
    "gmail": {
        "categoria": "Correo",
        "logo": "gmail.svg",
        "color": "#EA4335",
        "descripcion": "Tu correo de Google: leer y, con tu OK, enviar",
        "alta": [
            {
                "texto": "Activa la verificación en dos pasos de tu cuenta de Google.",
                "enlace": "https://myaccount.google.com/signinoptions/twosv",
            },
            {
                "texto": "Crea una «contraseña de aplicación» (ponle el nombre «Scroll Builder») y "
                "copia las 16 letras.",
                "enlace": "https://myaccount.google.com/apppasswords",
            },
            {"texto": "Pega tu correo y esa contraseña aquí y guarda.", "enlace": None},
        ],
    },
}


class ErrorIntegracion(Exception):
    """Lo que `Integracion.probar` lanza cuando el proveedor dice que no: el texto va a la web y
    nunca lleva la clave."""


# `probar(conf)` recibe lo guardado (`clave`, `modelo`…) y devuelve el detalle de «Conectado» y, si
# el proveedor lo da, el crédito de la clave (`{limiteUsd, restanteUsd, usadoUsd}`).
Prueba = tuple[str, Mapping[str, Any] | None]


@dataclass(frozen=True)
class Consentimiento:
    """El «sí» explícito que pide un proveedor antes de recibir datos de la persona (regla 3 de
    `CLAUDE.md`: nada sale del equipo sin un sí). No es un aviso: es una casilla propia, junto a la
    clave, que se guarda **por proveedor** y sin la cual quien lo usa no manda nada.

    `texto`: qué se envía y a quién; `region`: dónde se procesa. `version` sube cuando cambia el
    texto o el destino (se vuelve a preguntar). `previo`: el dueño de la instalación ya lo dio
    antes de que existiera la casilla (sus llamadas hechas con su clave): cuenta como dado y no se
    le pide otro, salvo que lo retire: la retirada se guarda y manda sobre `previo`."""

    texto: str
    region: str
    version: int = 1
    previo: bool = False

    def vigente(self, conf: Mapping[str, Any]) -> bool:
        """¿Hay un sí de esta versión del texto en lo guardado del proveedor (`conf`)?"""
        dado = conf.get("consentimiento")
        if isinstance(dado, Mapping) and dado.get("retirado"):
            return False
        if self.previo:
            return True
        return isinstance(dado, Mapping) and dado.get("version") == self.version


@dataclass(frozen=True)
class Integracion:
    """Un proveedor que una extensión da de alta en Integraciones (imágenes, voz…).

    Qué campos se pueden guardar sale de lo que declara: `clave` siempre; `modelo` si hay
    `modelos`; `topeEur` si hay `tope_defecto_eur`; `activo` si es `activable` (solo uno de los
    activables a la vez); `consentimiento` si pide un sí explícito (`Consentimiento`)."""

    id: str
    nombre: str
    tipo: str = "modelos"  # «imagen» (con modelos y «usar para…») o «modelos»
    # categoria, logo, color, descripcion y alta (como `CATALOGO`)
    ficha: Mapping[str, Any] = field(default_factory=dict)
    logos: str = ""  # URL base de sus logos; vacío = los del paquete
    modelos: Mapping[str, str] = field(default_factory=dict)  # id → nombre
    # Una lista que depende de la clave (se pide al proveedor): sustituye a `modelos`.
    modelos_de: Callable[[Mapping[str, Any]], Mapping[str, str]] | None = None
    modelo_defecto: str | None = None
    tope_defecto_eur: float | None = None  # None: sin tope en euros
    activable: bool = False
    # Un servidor propio: URL base editable (la valida `validar_url`), clave y modelo opcionales,
    # el modelo se escribe a mano. Se da de alta guardando la dirección, sin clave.
    url_defecto: str | None = None
    validar_url: Callable[[str], str] | None = None
    estimado: bool = False  # el gasto sale de contar tokens, no de la factura
    gasto_url: str | None = None  # dónde ver el gasto real
    # Gasto del mes (`{"eur": float, "llamadas": int}`) y «Probar» (lanza `ErrorIntegracion`).
    gasto: Callable[[datetime], Mapping[str, Any]] | None = None
    probar: Callable[[Mapping[str, Any]], Prueba] | None = None
    consentimiento: Consentimiento | None = None  # None: no manda datos de la persona a nadie

    @property
    def campos(self) -> tuple[str, ...]:
        return (
            "clave",
            *(("urlBase",) if self.url_defecto else ()),
            *(("modelo",) if self.modelos or self.modelos_de or self.url_defecto else ()),
            *(("topeEur",) if self.tope_defecto_eur is not None else ()),
            *(("activo",) if self.activable else ()),
            *(("consentimiento",) if self.consentimiento is not None else ()),
        )

    def consentido(self, conf: Mapping[str, Any]) -> bool:
        """¿Hay un sí vigente? Sin `consentimiento` declarado no hace falta. `conf` es lo guardado
        de este proveedor: `consentimiento: {version, at}` si la persona marcó la casilla de esta
        versión del texto."""
        c = self.consentimiento
        return True if c is None else c.vigente(conf)


def _probar_opencode(nombre: str) -> Callable[[Mapping[str, Any]], Prueba]:
    return lambda conf: (opencode.probar(nombre, str(conf["clave"])), None)


def propias() -> list[Integracion]:
    """OpenCode Zen y Go: solo clave. Van con el paquete (su motor está en `opencode.py`)."""
    return [
        Integracion(
            id=nombre,
            nombre=datos["nombre"],
            ficha=CATALOGO[nombre],
            probar=_probar_opencode(nombre),
        )
        for nombre, datos in OPENCODE.items()
    ]


def ficha(nombre: str, logos: str = "") -> dict[str, Any]:
    """Los campos de catálogo de una integración (copia: la web no puede cambiar el original).
    `logoUrl` es dónde se sirve su logo (`logos`: la URL base; sin ella, la del paquete)."""
    return fila_ficha(CATALOGO[nombre], logos)


def fila_ficha(c: Mapping[str, Any], logos: str = "") -> dict[str, Any]:
    logo = c.get("logo")
    return {
        "categoria": i18n.t(c["categoria"]),
        "logo": logo,
        "logoUrl": f"{logos or LOGOS}/{logo}" if logo else None,
        "color": c.get("color"),
        "descripcion": i18n.t(c["descripcion"]),
        "alta": [
            {k: i18n.t(v) if isinstance(v, str) else v for k, v in p.items()} for p in c["alta"]
        ],
    }


# Leer-cambiar-escribir de un mismo proceso (la web atiende cada petición en un hilo, `to_thread`)
# va de una en una; entre procesos, el último que escribe gana (solo escribe el servidor).
_CERROJO = threading.Lock()


def _iso(ahora: datetime) -> str:
    return ahora.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def enmascarar(clave: str | None) -> str | None:
    """«…1234»: lo único de la clave que vuelve a la web."""
    if not clave:
        return None
    return "…" + clave[-4:] if len(clave) > 8 else "…"


def _clave(valor: Any) -> str:
    if not isinstance(valor, str):
        raise ValueError(i18n.t("la clave debe ser un texto"))
    limpia = valor.strip()
    if not limpia or len(limpia) > CLAVE_MAX:
        raise ValueError(i18n.t("la clave debe tener de 1 a {0} caracteres").format(CLAVE_MAX))
    if any(c.isspace() or not c.isprintable() for c in limpia):
        raise ValueError(i18n.t("la clave no puede llevar espacios ni caracteres de control"))
    return limpia


def _tope(valor: Any) -> float:
    if isinstance(valor, bool) or not isinstance(valor, (int, float)) or not math.isfinite(valor):
        raise ValueError(i18n.t("el tope debe ser un número de euros"))
    if not 0 < valor <= TOPE_MAX_EUR:
        raise ValueError(
            i18n.t("el tope debe estar entre 0 y {0} €").format(format(TOPE_MAX_EUR, ".0f"))
        )
    return float(valor)


def _migrar(antigua: Path, nueva: Path) -> None:
    """Mueve el fichero de la ruta antigua a la nueva si la nueva aún no existe (nunca la pisa)."""
    if nueva.exists() or not antigua.is_file():
        return
    nueva.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    nueva.parent.chmod(0o700)
    with contextlib.suppress(FileNotFoundError):  # otro proceso ya la movió
        os.replace(antigua, nueva)
        nueva.chmod(0o600)


def _en_orden(catalogo: Iterable[Integracion]) -> list[Integracion]:
    """El orden de la pantalla: primero las de imágenes, luego OpenCode y el resto (estable)."""

    def rango(d: Integracion) -> int:
        return 0 if d.tipo == "imagen" else 1 if d.id in OPENCODE else 2

    return sorted(catalogo, key=rango)


def ids_ordenados(catalogo: Iterable[Integracion] = ()) -> list[str]:
    """Los `id` de las integraciones del `catalogo` (más las propias del paquete: OpenCode) en el
    orden de la pantalla, y al final el correo: lo que `Integraciones.filas` enseña, sin leer
    claves ni gasto."""
    todas = {i.id: i for i in (*catalogo, *propias())}
    return [*(d.id for d in _en_orden(todas.values())), *CORREO]


class Integraciones:
    def __init__(
        self,
        ruta: Path,
        prohibidas: Sequence[Path] = (),
        antigua: Path | None = None,
        catalogo: Sequence[Integracion] = (),
    ) -> None:
        real = ruta.expanduser().resolve()
        for p in prohibidas:
            base = Path(p).expanduser().resolve()
            if real == base or real.is_relative_to(base):
                raise ValueError(
                    i18n.t(
                        "las integraciones (con claves) deben ir fuera de repos y datos: {0}"
                    ).format(ruta)
                )
        self.ruta = ruta.expanduser()
        self.catalogo: dict[str, Integracion] = {i.id: i for i in (*catalogo, *propias())}
        # Con una ruta antigua, se mueve a la nueva si esta aún no existe (nunca la pisa).
        if antigua is not None:
            _migrar(antigua.expanduser(), self.ruta)

    # --- lectura -------------------------------------------------------------------------------

    def _leer(self, *, estricto: bool = False) -> dict[str, Any]:
        try:
            datos = json.loads(self.ruta.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"version": 1, "proveedores": {}}
        except (json.JSONDecodeError, UnicodeDecodeError, OSError):
            if estricto:
                raise ValueError(
                    i18n.t("el fichero de integraciones está roto: {0}").format(self.ruta)
                ) from None
            return {"version": 1, "proveedores": {}}
        if not isinstance(datos, dict) or not isinstance(datos.get("proveedores"), dict):
            if estricto:
                raise ValueError(
                    i18n.t("el fichero de integraciones está roto: {0}").format(self.ruta)
                )
            return {"version": 1, "proveedores": {}}
        return datos

    def proveedor(self, nombre: str) -> dict[str, Any]:
        conf = self._leer()["proveedores"].get(nombre)
        return dict(conf) if isinstance(conf, dict) else {}

    def imagen_activa(self) -> str | None:
        for nombre, conf in self._leer()["proveedores"].items():
            d = self.catalogo.get(nombre)
            if (
                d is not None
                and d.tipo == "imagen"
                and isinstance(conf, dict)
                and conf.get("activo")
            ):
                return str(nombre)
        return None

    def consentido(self, nombre: str) -> bool:
        """¿La persona dio su sí a mandar sus datos a este proveedor? (Para los que lo piden.)"""
        d = self.catalogo.get(nombre)
        return d.consentido(self.proveedor(nombre)) if d is not None else False

    def tope_eur(self, nombre: str) -> float:
        """El tope mensual en euros de un proveedor (el de serie si no hay o no vale)."""
        d = self.catalogo.get(nombre)
        defecto = d.tope_defecto_eur if d is not None and d.tope_defecto_eur is not None else 0.0
        try:
            return _tope(self.proveedor(nombre).get("topeEur"))
        except ValueError:
            return defecto

    # --- escritura -----------------------------------------------------------------------------

    def _escribir(self, datos: dict[str, Any]) -> None:
        """Atómico y 0600 desde el primer byte: nunca hay un momento con la clave legible."""
        carpeta = self.ruta.parent
        carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
        carpeta.chmod(0o700)
        tmp = carpeta / f".{self.ruta.name}.{uuid.uuid4().hex}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(datos, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.ruta)
        finally:
            with contextlib.suppress(FileNotFoundError):
                tmp.unlink()
        self.ruta.chmod(0o600)

    def conocido(self, nombre: str) -> None:
        if nombre == "claude":
            raise ValueError(
                i18n.t("Claude es de solo lectura: usa el login de Claude Code del PC")
            )
        if nombre not in self.catalogo and nombre not in CORREO:
            raise KeyError(f"proveedor desconocido: {nombre}")

    def guardar(self, nombre: str, cambios: dict[str, Any], ahora: datetime) -> dict[str, Any]:
        """Alta o cambio: clave, modelo, topeEur y activo (lo que no venga, se queda)."""
        self.conocido(nombre)
        permitidos = CAMPOS_CORREO if nombre in CORREO else self.catalogo[nombre].campos
        desconocidos = set(cambios) - set(permitidos)
        if desconocidos:
            raise ValueError(f"campo desconocido: {', '.join(sorted(desconocidos))}")
        with _CERROJO:
            return self._guardar(nombre, cambios, ahora)

    def _guardar(self, nombre: str, cambios: dict[str, Any], ahora: datetime) -> dict[str, Any]:
        datos = self._leer(estricto=True)
        conf = dict(datos["proveedores"].get(nombre) or {})
        if nombre in CORREO:
            return self._guardar_correo(datos, nombre, conf, cambios, ahora)
        d = self.catalogo[nombre]
        if "clave" in cambios or "urlBase" in cambios:
            for campo in ("error", "probadoAt", "detalle"):
                conf.pop(campo, None)  # la prueba era de lo anterior
        if "clave" in cambios:
            if d.url_defecto and cambios["clave"] == "":  # la clave es opcional: se quita
                conf.pop("clave", None)
            else:
                conf["clave"] = _clave(cambios["clave"])
            # Marca al azar (no sale de la clave): dice si la clave guardada sigue siendo la misma.
            conf["claveId"] = secrets.token_hex(8)
        if "urlBase" in cambios:
            validar = d.validar_url or str
            url = validar(cambios["urlBase"])
            if url != conf.get("urlBase", d.url_defecto) and "clave" not in cambios:
                conf.pop("clave", None)  # la clave era del otro servidor: no se le manda a este
            conf["urlBase"] = url
        if "modelo" in cambios and d.url_defecto:
            modelo = cambios["modelo"]
            if not isinstance(modelo, str) or len(modelo) > 100 or not modelo.isprintable():
                raise ValueError(i18n.t("el modelo debe ser un texto de hasta 100 caracteres"))
            conf["modelo"] = modelo.strip()
        elif "modelo" in cambios:
            if cambios["modelo"] not in (d.modelos_de(conf) if d.modelos_de else d.modelos):
                raise ValueError(
                    i18n.t("modelo desconocido para {0}: {1}").format(nombre, cambios["modelo"])
                )
            conf["modelo"] = cambios["modelo"]
        if "topeEur" in cambios:
            conf["topeEur"] = _tope(cambios["topeEur"])
        if d.activable:
            alta = "clave" in cambios or "urlBase" in cambios
            if "activo" not in cambios and alta and "activo" not in conf:
                # La primera clave, sin otro activo, ya se usa. Si el usuario lo apagó a mano,
                # cambiar la clave no lo enciende.
                otros = (c for n, c in datos["proveedores"].items() if n != nombre)
                if not any(isinstance(c, dict) and c.get("activo") for c in otros):
                    cambios = {**cambios, "activo": True}
            if "activo" in cambios:
                if not isinstance(cambios["activo"], bool):
                    raise ValueError(i18n.t("activo debe ser true o false"))
                if cambios["activo"] and not (conf.get("clave") or d.url_defecto):
                    raise ValueError(i18n.t("no se puede activar sin clave"))
                if cambios["activo"]:  # uno activo a la vez
                    for otro, c in datos["proveedores"].items():
                        if otro != nombre and isinstance(c, dict):
                            c["activo"] = False
                conf["activo"] = cambios["activo"]
            conf.setdefault("activo", False)
        if d.url_defecto:
            conf.setdefault("urlBase", d.url_defecto)
        if (d.modelos or d.modelos_de) and d.modelo_defecto:
            conf.setdefault("modelo", d.modelo_defecto)
        if d.tope_defecto_eur is not None:
            conf.setdefault("topeEur", d.tope_defecto_eur)
        if "consentimiento" in cambios:
            if not isinstance(cambios["consentimiento"], bool):
                raise ValueError(i18n.t("consentimiento debe ser true o false"))
            if cambios["consentimiento"] and d.consentimiento is not None:
                conf["consentimiento"] = {"version": d.consentimiento.version, "at": _iso(ahora)}
            elif d.consentimiento is not None:
                # Se apunta la retirada (no basta con borrar el sí): manda sobre `previo`.
                conf["consentimiento"] = {"retirado": _iso(ahora)}
        conf["actualizadoAt"] = _iso(ahora)
        datos["proveedores"][nombre] = conf
        self._escribir(datos)
        return conf

    def _guardar_correo(
        self,
        datos: dict[str, Any],
        nombre: str,
        conf: dict[str, Any],
        cambios: dict[str, Any],
        ahora: datetime,
    ) -> dict[str, Any]:
        if "email" in cambios:
            email = cambios["email"]
            if not isinstance(email, str) or not re.fullmatch(
                r"[^\s@<>,;\"']{1,64}@[^\s@<>,;\"']{1,190}", email.strip()
            ):
                raise ValueError(i18n.t("el correo no tiene la forma nombre@dominio"))
            conf["email"] = email.strip().lower()
        if "clave" in cambios:
            clave = cambios["clave"]
            if not isinstance(clave, str):
                raise ValueError(i18n.t("la contraseña de aplicación debe ser un texto"))
            conf["clave"] = _clave(re.sub(r"\s+", "", clave))  # Google la enseña con espacios
        if cambios:
            for campo in ("error", "probadoAt", "detalle"):
                conf.pop(campo, None)  # la prueba era de lo anterior
        conf["actualizadoAt"] = _iso(ahora)
        datos["proveedores"][nombre] = conf
        self._escribir(datos)
        return conf

    def marcar_prueba(
        self, nombre: str, error: str | None, ahora: datetime, detalle: str | None = None
    ) -> None:
        """Resultado de «Probar»: sin error, conectado; con error, su motivo (sin la clave)."""
        self.conocido(nombre)
        with _CERROJO:
            datos = self._leer(estricto=True)
            conf = datos["proveedores"].get(nombre)
            if not isinstance(conf, dict):
                raise KeyError(i18n.t("{0} no está dado de alta").format(nombre))
            conf["probadoAt"] = _iso(ahora)
            if error:
                conf["error"] = error[:ERROR_MAX]
                conf.pop("detalle", None)
            else:
                conf.pop("error", None)
                if detalle:
                    conf["detalle"] = detalle[:ERROR_MAX]
            self._escribir(datos)

    def borrar(self, nombre: str) -> None:
        self.conocido(nombre)
        with _CERROJO:
            datos = self._leer(estricto=True)
            conf = datos["proveedores"].pop(nombre, None)
            if conf is None:
                return
            # Desconectar no olvida que la persona retiró su sí: volver a poner la clave no lo da.
            si = conf.get("consentimiento") if isinstance(conf, dict) else None
            if isinstance(si, dict) and si.get("retirado"):
                datos["proveedores"][nombre] = {"consentimiento": si}
            self._escribir(datos)

    # --- lo que ve la web ----------------------------------------------------------------------

    def filas(self, ahora: datetime) -> list[dict[str, Any]]:
        """Una fila por integración (primero las de imágenes, luego OpenCode y el resto de las
        extensiones) y Gmail, sin la clave. El gasto del mes sale del `gasto` de cada una."""

        orden = _en_orden(self.catalogo.values())
        out = [self._fila(d, ahora) for d in orden]
        for nombre, datos_correo in CORREO.items():
            conf = self.proveedor(nombre)
            completa = bool(conf.get("email") and conf.get("clave"))
            out.append(
                {
                    "id": nombre,
                    "nombre": datos_correo["nombre"],
                    "tipo": "cuenta",
                    "estado": "error"
                    if conf.get("error")
                    else "conectado"
                    if completa
                    else "sin-clave",
                    "cuenta": conf.get("email"),
                    "clave": enmascarar(conf.get("clave")),
                    "error": conf.get("error"),
                    "detalle": conf.get("detalle"),
                    "probadoAt": conf.get("probadoAt"),
                    **ficha(nombre),
                }
            )
        return out

    def _fila(self, d: Integracion, ahora: datetime) -> dict[str, Any]:
        conf = self.proveedor(d.id)
        clave = conf.get("clave")
        listo = bool(clave) or bool(d.url_defecto and conf.get("urlBase"))
        estado = "sin-clave" if not listo else "error" if conf.get("error") else "conectado"
        fila: dict[str, Any] = {
            "id": d.id,
            "nombre": i18n.t(d.nombre),
            "tipo": d.tipo,
            "estado": estado,
            "clave": enmascarar(clave),
        }
        if d.modelos or d.modelos_de:
            lista = d.modelos_de(conf) if d.modelos_de else d.modelos
            fila["modelo"] = conf.get("modelo") or d.modelo_defecto
            fila["modelos"] = [{"id": m, "nombre": n} for m, n in lista.items()]
        if d.activable:
            fila["activo"] = bool(conf.get("activo")) and listo
        if d.url_defecto:
            fila["urlBase"] = conf.get("urlBase") or d.url_defecto
            fila["modelo"] = conf.get("modelo") or ""
        if d.tope_defecto_eur is not None:
            gasto = (d.gasto(ahora) if d.gasto else None) or {}
            fila["topeEur"] = self.tope_eur(d.id)
            fila["gastoMesEur"] = round(float(gasto.get("eur") or 0.0), 4)
            fila["llamadasMes"] = int(gasto.get("llamadas") or 0)
        if d.estimado:
            fila["estimado"] = True
        if d.consentimiento is not None:
            fila["consentimiento"] = {
                "texto": d.consentimiento.texto,
                "region": d.consentimiento.region,
                "version": d.consentimiento.version,
                "previo": d.consentimiento.previo,
                "dado": d.consentido(conf),
            }
        if d.gasto_url:
            fila["gastoUrl"] = d.gasto_url
        fila["error"] = conf.get("error")
        if not (d.modelos or d.modelos_de) and not d.url_defecto:
            fila["detalle"] = conf.get("detalle")
        fila["probadoAt"] = conf.get("probadoAt")
        return {**fila, **fila_ficha(d.ficha, d.logos)}


def desde_entorno() -> Integraciones:
    """La de `BANDEJA_INTEGRACIONES` (la pasa quien lanza el servidor MCP) o, si el run recibió
    la config de la bandeja, la de esa config; si no, la de por defecto."""
    return Integraciones(ruta_de_entorno())


def ruta_de_entorno() -> Path:
    if env := os.environ.get(ENV):
        return Path(env)
    if ruta := os.environ.get("BANDEJA_CONFIG"):
        try:
            from bandeja.config import cargar_config

            return ruta_de(cargar_config(Path(ruta)))
        except Exception:  # sin config legible, la de por defecto
            pass
    return POR_DEFECTO


def ruta_de(cfg: Any) -> Path:
    """Dónde guarda las integraciones una config: `[ext.integraciones] ruta` o, si no, el JSON
    de claves de la bandeja (`opencode_claves`)."""
    ruta = cfg.ext.get(EXT, {}).get("ruta")
    return Path(str(ruta)).expanduser() if ruta else Path(cfg.claves_opencode)
