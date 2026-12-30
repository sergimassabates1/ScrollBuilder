"""Proveedores de voz y «configurar al usar».

La voz es una capacidad con proveedores intercambiables (el registro de `extensiones.py`): el
equipo del usuario y la nube compatible con OpenAI (Groq, OpenRouter, OpenAI u «otro» con URL base).

Con Parakeet Ultra (`voz_parakeet`) no hay nada que elegir (`GestorVoz.sencillo`): se dicta en este
equipo desde el primer día y Ajustes → Voz solo tiene el idioma y las palabras que salen mal.

Sin él, nadie queda elegido de serie: la primera vez que se manda un audio sin
proveedor, `/api/voz/*` contesta 428 con `configurar: "voz"` y la web enseña una tarjeta con las
opciones (la recomendada primero según el equipo); el audio espera. Después se cambia en
Ajustes → Voz. Lo elegido va en el store (`config/voz`); las claves, en `claves.py` (0600).

- `GET /api/voz/config`: equipo detectado, proveedor activo y las opciones, claves enmascaradas,
  y el `idioma` predeterminado (`auto`, `es`, `ca`, `en`) con los `idiomas` que se pueden elegir.
- `PUT /api/voz/config`: `{proveedor, clave?, url_base?, modelo?}` elige (y guarda lo que llegue);
  `{idioma}` y `{repaso}`, solos o con lo anterior, cambian el idioma predeterminado del dictado
  y si al parar se repasa el texto entero con large-v3 (apagado de serie: tarda).
  `{vocabulario}` cambia los nombres y términos propios (`voz_vocabulario`).
- `DELETE /api/voz/config/clave/{id}`: quita la clave de ese proveedor (y, si estaba activo, lo
  desactiva: la próxima voz vuelve a preguntar).
- `POST /api/voz/probar`: transcribe un segundo de silencio con el activo y dice si va.
"""

from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import shlex
import sys
import threading
import tomllib
import wave
from collections.abc import Awaitable, Callable, Mapping, Sequence
from importlib.util import find_spec
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import actualizacion, i18n, voz_parakeet, voz_vocabulario
from bandeja import equipo as equipo_mod
from bandeja.claves import Claves, validar
from bandeja.extensiones import Proveedor, Registro
from bandeja.store import Doc, Store, VersionConflict
from bandeja.voz import (
    IDIOMA_AUTO,
    IDIOMAS,
    MUESTREO,
    Transcriptor,
    TranscriptorLike,
    crear_vivo,
    ocioso_por_defecto,
)
from bandeja.voz_nube import TranscriptorNube, valida_url_base

CAPACIDAD = "voz"
log = logging.getLogger("bandeja.voz")

COLECCION = "config"
DOC_ID = "voz"
MODELOS_LOCALES = ("tiny", "base", "small", "medium", "large-v3")
MODELO_MAX = 100
IDIOMAS_ELEGIBLES = (IDIOMA_AUTO, *IDIOMAS)
Handler = Callable[[Request], Awaitable[Response]]


# --- los proveedores del núcleo -----------------------------------------------------------------


def recomendar(equipo: dict[str, Any]) -> dict[str, Any]:
    """El modelo local con el que se dicta. Parakeet Ultra en cualquier equipo: no usa la GPU y se
    equivoca casi tan poco como large-v3. Sin él, el Whisper que diga `equipo.recomendar`."""
    if not voz_parakeet.disponible():
        return equipo_mod.recomendar(equipo)
    return {
        "modelo": voz_parakeet.MODELO,
        "dispositivo": "cpu",
        "compute_type": "int8",
        "motivo": i18n.t("en el procesador, sin tarjeta gráfica"),
        "aviso": None,
    }


def _recibo() -> str | None:
    """El recibo de `uv tool install`: de dónde salió el paquete y con qué más se instaló."""
    try:
        return (Path(sys.prefix) / "uv-receipt.toml").read_text(encoding="utf-8")
    except OSError:
        return None


def _requisito(r: Mapping[str, Any]) -> str | None:
    """Un requisito del recibo tal como se le pasa a uv. None si trae algo que no sé repetir."""
    origenes = [k for k in ("editable", "directory", "path", "url", "git") if k in r]
    if len(origenes) > 1 or set(r) - {"name", "extras", "specifier", *origenes}:
        return None
    nombre = str(r["name"])
    if r.get("extras"):
        nombre += f"[{','.join(r['extras'])}]"
    if not origenes:
        return nombre + str(r.get("specifier", ""))
    origen, valor = origenes[0], str(r[origenes[0]])
    if origen in ("editable", "directory", "path"):
        return valor + nombre[len(str(r["name"])) :]
    if origen == "url":
        return f"{nombre} @ {valor}"
    partes = urlsplit(valor)
    consulta = dict(parse_qsl(partes.query))
    refs = [consulta[k] for k in ("tag", "rev", "branch") if k in consulta]
    if (
        partes.fragment
        or set(consulta) - {"tag", "rev", "branch", "subdirectory"}
        or len(refs) > 1
        or any(c in x for x in refs for c in "@#")
    ):
        return None
    url = f"git+{partes._replace(query='').geturl()}" + "".join(f"@{x}" for x in refs)
    if sub := consulta.get("subdirectory"):
        url += f"#subdirectory={sub}"
    return f"{nombre} @ {url}"


def _curl_voz(repo: str, version: str = "") -> str:
    crudo = f"https://raw.githubusercontent.com/{repo}/main/install.sh"
    entorno = f"BANDEJA_VERSION={version} " if version else ""
    return f"curl -LsSf {crudo} | {entorno}sh -s -- --voice"


def _orden_voz_actualizada() -> str | None:
    """Una versión que puso el actualizador no tiene recibo de uv. Solo se activa sin paquetes
    propios, así que vale el instalador, fijado al commit que corre: añade la voz sin cambiar de
    versión (la última etiqueta podría ser anterior y no leer los datos)."""
    m = re.search(r"github\.com/([\w.-]+/[\w.-]+?)(?:\.git)?/?$", actualizacion.repositorio())
    commit = actualizacion.commit_instalado()
    if not m or not re.fullmatch(r"[0-9a-f]{40}", commit):
        return None
    return _curl_voz(m[1], commit)


def orden_voz() -> str | None:
    """El comando que añade el dictado local a ESTA instalación sin perder nada de ella. Desde
    GitHub y sin paquetes propios, el instalador de ese repositorio; si no, `uv tool install`
    repitiendo el origen, los extras y cada `--with`. None si algo no se puede repetir."""
    if _recibo() is None and (Path(sys.prefix) / actualizacion.MARCA_COMMIT).is_file():
        return _orden_voz_actualizada()
    try:
        tool = tomllib.loads(_recibo() or "")["tool"]
        reqs: list[dict[str, Any]] = tool["requirements"]
        (base,) = [r for r in reqs if r["name"] == "bandeja"]
        ajenos = (
            "constraints",
            "overrides",
            "excludes",
            "build-constraint-dependencies",
            "options",
        )
        if any(tool.get(k) for k in ajenos) or any(
            e.get("from", "bandeja") != "bandeja" for e in tool.get("entrypoints", [])
        ):
            return None
        otros = [r for r in reqs if r is not base]
        git = urlsplit(str(base.get("git", "")))
        repo = re.fullmatch(r"/([\w.-]+/[\w.-]+?)(\.git)?/?", git.path)
        if (
            repo
            and git.netloc == "github.com"
            and not otros
            and re.fullmatch(r"((tag|rev)=v\d[\w.]*|rev=main)?", git.query)
        ):
            # Instalada desde `main`, se queda en `main`. El instalador suelta el actualizador.
            return _curl_voz(repo[1], "main" if git.query == "rev=main" else "")
        extras = sorted({*base.get("extras", []), "voz"})
        orden = ["uv", "tool", "install", "--force"]
        if python := tool.get("python"):
            orden += ["--python", str(python)]
        for r in [{**base, "extras": extras}, *otros]:
            texto = _requisito(r)
            if texto is None:
                return None
            editable = "editable" in r
            if r["name"] != "bandeja":
                orden.append("--with-editable" if editable else "--with")
            elif editable:
                orden.append("--editable")
            orden.append(texto)
        return shlex.join(orden)
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def modelos_locales() -> list[str]:
    return [voz_parakeet.MODELO] if voz_parakeet.disponible() else list(MODELOS_LOCALES)


def _local(conf: Mapping[str, Any]) -> TranscriptorLike:
    rec = equipo_mod.recomendar(conf.get("equipo") or {})
    ligero = voz_parakeet.crear()
    modelo = conf.get("modelo")
    # Con Ultra, Whisper queda para las reuniones; apagado, su nombre guardado no es un Whisper.
    if ligero is not None or modelo in (None, "", voz_parakeet.MODELO):
        modelo = os.environ.get("BANDEJA_WHISPER_MODELO") or rec["modelo"]
    gpu = rec["dispositivo"] == "cuda"  # hay GPU NVIDIA con sitio para large-v3: cualquiera cabe
    return Transcriptor(
        modelo,
        dispositivo="cuda" if gpu else "cpu",
        compute_type="float16" if gpu else "int8",
        ocioso_s=ocioso_por_defecto(),  # siempre encendido salvo que se pida soltarlo
        vivo=None if ligero is not None else crear_vivo(),  # el oído de la GPU, si está
        ligero=ligero,
    )


def _nube(conf: Mapping[str, Any]) -> TranscriptorLike:
    return TranscriptorNube(
        str(conf["url_base"]), str(conf["clave"]), str(conf["modelo"]), nombre=str(conf["nombre"])
    )


def proveedores_nucleo() -> list[Proveedor]:
    return [
        Proveedor(
            id="local",
            nombre="En este equipo",
            capacidad=CAPACIDAD,
            crear=_local,
            disponible=lambda: find_spec("faster_whisper") is not None,
            tipo="local",
            descripcion="Gratis y privado: el audio no sale de tu equipo.",
        ),
        Proveedor(
            id="groq",
            nombre="Groq",
            capacidad=CAPACIDAD,
            crear=_nube,
            descripcion="Muy rápido, con Whisper large-v3.",
            precio="Unos 0,11 $ por hora de audio",
            necesita_clave=True,
            enlace_clave="https://console.groq.com/keys",
            url_base="https://api.groq.com/openai/v1",
            modelo="whisper-large-v3",
        ),
        Proveedor(
            id="openrouter",
            nombre="OpenRouter",
            capacidad=CAPACIDAD,
            crear=_nube,
            descripcion="La misma clave que usas para el chat, si ya tienes cuenta.",
            necesita_clave=True,
            enlace_clave="https://openrouter.ai/settings/keys",
            url_base="https://openrouter.ai/api/v1",
            modelo="openai/whisper-1",
        ),
        Proveedor(
            id="openai",
            nombre="OpenAI",
            capacidad=CAPACIDAD,
            crear=_nube,
            descripcion="Whisper de OpenAI.",
            precio="Unos 0,36 $ por hora de audio",
            necesita_clave=True,
            enlace_clave="https://platform.openai.com/api-keys",
            url_base="https://api.openai.com/v1",
            modelo="whisper-1",
        ),
        Proveedor(
            id="otro",
            nombre="Otro compatible con OpenAI",
            capacidad=CAPACIDAD,
            crear=_nube,
            descripcion="Cualquier servicio con /audio/transcriptions: pon su URL base.",
            necesita_clave=True,
            url_editable=True,
        ),
    ]


def registrar_nucleo(registro: Registro) -> None:
    """Mete los proveedores del núcleo (sin repetir los que una extensión ya haya puesto)."""
    for p in proveedores_nucleo():
        try:
            registro.proveedor(CAPACIDAD, p.id)
        except KeyError:
            registro.anadir_proveedor(p)


# --- el gestor ----------------------------------------------------------------------------------


class GestorVoz:
    """Qué proveedor de voz hay elegido y su transcriptor (uno vivo, con el modelo cargado)."""

    def __init__(
        self,
        store: Store,
        claves: Claves,
        registro: Registro,
        *,
        defecto: str | None = None,
        fijo: TranscriptorLike | None = None,
        detectar: Callable[[], dict[str, Any]] = equipo_mod.detectar,
        nombres: tuple[str, ...] = (),
    ) -> None:
        registrar_nucleo(registro)
        self.store = store
        self.claves = claves
        self.registro = registro
        self.defecto = defecto
        self.fijo = fijo
        self._detectar = detectar
        self.nombres = nombres  # de los proyectos: el dictado los escribe bien sin apuntarlos
        self._conversacion: tuple[str, ...] = ()
        self._candado = threading.Lock()
        self._vivo: tuple[Any, TranscriptorLike] | None = None

    # --- lo guardado ---

    def _doc(self) -> Doc | None:
        return self.store.get(COLECCION, DOC_ID)

    def _guardado(self) -> tuple[str | None, dict[str, dict[str, str]]]:
        doc = self._doc()
        data = doc["data"] if doc else {}
        ajustes = data.get("ajustes")
        ajustes = ajustes if isinstance(ajustes, dict) else {}
        activo = data.get("proveedor") if "proveedor" in data else self.defecto
        return (activo if isinstance(activo, str) and activo else None), ajustes

    def sencillo(self) -> bool:
        """No hay nada que elegir: está Parakeet Ultra y ninguna extensión trae otra voz."""
        if self.fijo is not None or not voz_parakeet.disponible():
            return False
        nucleo = {p.id for p in proveedores_nucleo()}
        todos = self.registro.proveedores(CAPACIDAD)
        return {p.id for p in todos} <= nucleo and any(p.crear is _local for p in todos)

    def activo(self) -> str | None:
        """El id del proveedor elegido (si sigue existiendo), o None: hay que preguntar."""
        id_, _ = self._guardado()
        if id_ is None:
            return "local" if self.sencillo() else None
        try:
            self.registro.proveedor(CAPACIDAD, id_)
        except KeyError:
            return None
        return id_

    def idioma(self) -> str:
        """El idioma predeterminado: `auto` si no se eligió ninguno (o ya no se puede elegir)."""
        doc = self._doc()
        valor = doc["data"].get("idioma") if doc else None
        return valor if valor in self.idiomas() else IDIOMA_AUTO

    def idiomas(self) -> tuple[str, ...]:
        """Los que se pueden elegir. Parakeet Ultra no entiende el catalán: no se ofrece."""
        con_ultra = (
            self.fijo is None
            and voz_parakeet.disponible()
            and self.activo() == "local"
            and self.registro.proveedor(CAPACIDAD, "local").crear is _local
        )
        return tuple(i for i in IDIOMAS_ELEGIBLES if i != "ca" or not con_ultra)

    def elegir_idioma(self, idioma: Any) -> None:
        """ValueError con un texto para el usuario si no es uno de los elegibles."""
        if idioma not in self.idiomas():
            raise ValueError(i18n.t("ese idioma no se puede elegir"))
        self._escribir(lambda a: a, idioma=str(idioma))

    def repaso(self) -> bool:
        doc = self._doc()
        return bool(doc and doc["data"].get("repaso") is True)

    def elegir_repaso(self, repaso: Any) -> None:
        if not isinstance(repaso, bool):
            raise ValueError(i18n.t("el repaso se enciende o se apaga"))
        self._escribir(lambda a: a, repaso=repaso)

    def vocabulario(self) -> list[dict[str, Any]]:
        doc = self._doc()
        guardado = doc["data"].get("vocabulario") if doc else None
        try:
            return voz_vocabulario.validar(guardado or [])
        except ValueError:  # escrito a mano y mal: el dictado sigue sin él
            log.warning(i18n.t("el vocabulario guardado no vale: no se usa"), exc_info=True)
            return []

    def elegir_vocabulario(self, vocabulario: Any) -> None:
        self._escribir(lambda a: a, vocabulario=voz_vocabulario.validar(vocabulario))

    def poner_conversacion(self, terminos: Sequence[str]) -> None:
        """Los nombres de la conversación en la que se va a dictar (`de_conversacion`): valen
        hasta el dictado siguiente y no se guardan."""
        self._conversacion = tuple(terminos)

    def _con_ajustes(self, t: TranscriptorLike) -> TranscriptorLike:
        """Le pone al transcriptor lo elegido para el dictado, sin volver a crearlo (sus modelos
        siguen cargados)."""
        idioma = self.idioma()
        t.idioma = None if idioma == IDIOMA_AUTO else idioma  # type: ignore[attr-defined]
        t.repaso = self.repaso()  # type: ignore[attr-defined]
        poner = getattr(t, "poner_vocabulario", None)
        if callable(poner):
            poner(self.vocabulario(), self.nombres, self._conversacion)
        return t

    # --- la configuración de cada proveedor ---

    def _conf(
        self, p: Proveedor, ajustes: Mapping[str, Any], equipo: dict[str, Any]
    ) -> dict[str, Any]:
        propios: dict[str, Any] = ajustes.get(p.id) or {}
        if not isinstance(propios, dict):
            propios = {}
        conf: dict[str, Any] = {
            "id": p.id,
            "nombre": p.nombre,
            "equipo": equipo,
            "url_base": propios.get("url_base") or p.url_base,
            "modelo": propios.get("modelo") or p.modelo,
        }
        if p.tipo == "local":
            guardado = propios.get("modelo")
            conf["modelo"] = (
                (voz_parakeet.disponible() and voz_parakeet.MODELO)
                or (guardado if guardado != voz_parakeet.MODELO else None)
                or os.environ.get("BANDEJA_WHISPER_MODELO")
                or recomendar(equipo)["modelo"]
            )
        if p.necesita_clave:
            conf["clave"] = self.claves.obtener(p.id)
        return conf

    def actual(self) -> TranscriptorLike | None:
        """El transcriptor del proveedor elegido; None si falta elegir o falta su clave."""
        if self.fijo is not None:
            return self._con_ajustes(self.fijo)
        id_ = self.activo()
        if id_ is None:
            return None
        p = self.registro.proveedor(CAPACIDAD, id_)
        _, ajustes = self._guardado()
        propios = ajustes.get(id_)
        propios = propios if isinstance(propios, dict) else {}
        clave = self.claves.obtener(id_) if p.necesita_clave else None
        if p.necesita_clave and not clave:
            return None
        if not p.disponible():
            return None
        # La llave solo lleva lo elegido: el equipo se mira al crear y no más (con la GPU justa,
        # cargar el modelo baja la memoria libre y la recomendación cambiaría a cada petición).
        llave = (
            id_,
            propios.get("url_base"),
            propios.get("modelo"),
            clave,
            os.environ.get("BANDEJA_WHISPER_MODELO"),
        )
        with self._candado:
            if self._vivo is not None and self._vivo[0] == llave:
                return self._con_ajustes(self._vivo[1])
            viejo = self._vivo[1] if self._vivo else None
            conf = self._conf(p, ajustes, self._detectar() if p.tipo == "local" else {})
            nuevo: TranscriptorLike = p.crear(conf)
            self._vivo = (llave, nuevo)
        self._soltar(viejo)
        return self._con_ajustes(nuevo)

    def precargar(self) -> bool:
        """Carga ya el transcriptor elegido (al arrancar el núcleo), para que dictar y llamar no
        esperen al modelo. Con `BANDEJA_VOZ_PRECARGA=off` no hace nada. Devuelve si lo intentó;
        un fallo no tumba nada: el modelo se cargará al primer uso, como antes.

        Parakeet Ultra no se carga: tarda 1,5 s y ocuparía memoria sin nadie dictando. Solo se
        baja, y si la voz se eligió alguna vez: quien nunca dicta no gasta 490 MB."""
        if os.environ.get("BANDEJA_VOZ_PRECARGA", "").strip().lower() in ("off", "0", "no"):
            return False
        try:
            t = self.actual()
            if t is None:
                return False
            ligero = getattr(t, "ligero", None)
            if ligero is None:
                t.preparar()
            elif self._guardado()[0] is not None:
                ligero.descarga.lanzar()
        except Exception:
            log.warning(
                i18n.t("no se pudo precargar la voz: se cargará al primer uso"), exc_info=True
            )
            return False
        return True

    @staticmethod
    def _soltar(t: Any) -> None:
        soltar = getattr(t, "soltar", None)
        if callable(soltar):
            soltar()

    # --- para la web ---

    def recomendado(self, equipo: dict[str, Any]) -> str | None:
        """El que se enseña primero: el local si el equipo lo aguanta; si no, la nube."""
        disponibles = [
            p for p in self.registro.proveedores(CAPACIDAD) if p.en_tarjeta and p.disponible()
        ]
        if not disponibles:
            return None
        marcados = [p for p in disponibles if p.recomendado]
        if marcados:
            return marcados[0].id
        local = next((p for p in disponibles if p.tipo == "local"), None)
        minimo = 2 if voz_parakeet.disponible() else 4
        if local and (equipo.get("cuda") or equipo.get("hilos", 1) >= minimo):
            return local.id
        nube = next((p for p in disponibles if p.tipo != "local"), None)
        return (nube or disponibles[0]).id

    def estado(self) -> dict[str, Any]:
        equipo = self._detectar()
        rec = recomendar(equipo)
        _, ajustes = self._guardado()
        activo = self.activo()
        primero = self.recomendado(equipo)
        opciones = []
        for p in self.registro.proveedores(CAPACIDAD):
            if not p.en_tarjeta:
                continue
            conf = self._conf(p, ajustes, equipo)
            libre = p.disponible()
            op: dict[str, Any] = {
                "id": p.id,
                "nombre": i18n.t(p.nombre),
                "tipo": p.tipo,
                "descripcion": i18n.t(p.descripcion) if p.descripcion else p.descripcion,
                "precio": i18n.t(p.precio) if p.precio else p.precio,
                "aviso": None,
                "recomendado": p.id == primero,
                "activo": p.id == activo,
                "disponible": libre,
                "necesita_clave": p.necesita_clave,
                "clave_mascara": self.claves.mascara(p.id) if p.necesita_clave else None,
                "url_base": conf.get("url_base"),
                "url_editable": p.url_editable,
                "modelo": conf.get("modelo"),
                "enlace_clave": p.enlace_clave,
            }
            if p.tipo == "local":
                op["modelos"] = modelos_locales()
                op["motivo"] = rec["motivo"]
                op["aviso"] = rec["aviso"] if libre else None
                op["dispositivo"] = rec["dispositivo"]
                if not libre:
                    orden = orden_voz()
                    op["orden"] = orden
                    if orden is None:
                        op["no_disponible"] = i18n.t(
                            "Para dictar sin clave, reinstala Scroll Builder con bandeja[voz], "
                            "conservando los paquetes que añadiste con --with, y reinícialo."
                        )
                    else:
                        # El instalador reinicia el servicio; `uv` no.
                        reinicia = (
                            ""
                            if orden.startswith("curl ")
                            else i18n.t(" y reinicia Scroll Builder")
                        )
                        op["no_disponible"] = i18n.t(
                            "Para dictar sin clave, ejecuta esto en el equipo donde corre{0}:"
                        ).format(reinicia)
            opciones.append(op)
        # El recomendado primero; el resto en el orden del registro.
        opciones.sort(key=lambda o: not o["recomendado"])
        ligero = getattr(self.actual(), "ligero", None) if activo else None
        return {
            "proveedor": activo,
            # ¿Se puede dictar ya, sin preguntar nada? (la hoja del micrófono)
            "lista": self.fijo is not None or (activo is not None and self.actual() is not None),
            "sencillo": self.sencillo(),
            "de_serie": ligero is not None,  # se dicta con Parakeet Ultra
            "descarga": None
            if ligero is None or ligero.listo()
            else {
                "bajando": ligero.descarga.bajando(),
                "hecho": ligero.descarga.hecho,
                "error": ligero.descarga.error,
            },
            "en_vivo": bool(getattr(self.actual(), "en_vivo", False)) if activo else False,
            "idioma": self.idioma(),
            "idiomas": list(self.idiomas()),
            "repaso": self.repaso(),
            "repaso_posible": bool(activo and getattr(self.actual(), "repasable", False)),
            "vocabulario": self.vocabulario(),
            "vocabulario_max": voz_vocabulario.TERMINOS_MAX,
            "equipo": equipo,
            "recomendacion": rec,
            "opciones": opciones,
        }

    def elegir(
        self,
        id_: str,
        *,
        clave: Any = None,
        url_base: Any = None,
        modelo: Any = None,
    ) -> None:
        """Elige `id_`. ValueError con un texto para el usuario si algo no vale."""
        try:
            p = self.registro.proveedor(CAPACIDAD, id_)
        except KeyError:
            raise ValueError(i18n.t("ese proveedor de voz no existe")) from None
        if not p.disponible():
            raise ValueError(i18n.t("ese proveedor no está disponible en este equipo"))
        nuevos: dict[str, str] = {}
        if url_base not in (None, ""):
            if not p.url_editable and p.tipo != "local":
                raise ValueError(i18n.t("la URL base de este proveedor no se cambia"))
            nuevos["url_base"] = valida_url_base(str(url_base))
        if modelo not in (None, ""):
            m = str(modelo).strip()
            if not m or len(m) > MODELO_MAX or any(c.isspace() or not c.isprintable() for c in m):
                raise ValueError(i18n.t("el modelo no vale: sin espacios y de 1 a 100 caracteres"))
            nuevos["modelo"] = m
        if clave not in (None, ""):
            if not p.necesita_clave:
                raise ValueError(i18n.t("este proveedor no usa clave"))
            clave = validar(clave)
        if p.necesita_clave and not clave and not self.claves.obtener(id_):
            raise ValueError(i18n.t("falta la clave de este proveedor"))
        _, ajustes = self._guardado()
        if p.url_editable and not (
            nuevos.get("url_base") or (ajustes.get(id_) or {}).get("url_base")
        ):
            raise ValueError(i18n.t("falta la URL base"))
        if clave:  # lo último que puede fallar ya pasó: la clave solo se escribe si todo vale
            self.claves.guardar(id_, str(clave))
        self._escribir(lambda a: {**a, id_: {**(a.get(id_) or {}), **nuevos}}, activo=id_)

    def quitar_clave(self, id_: str) -> None:
        try:
            self.registro.proveedor(CAPACIDAD, id_)
        except KeyError:
            raise ValueError(i18n.t("ese proveedor de voz no existe")) from None
        self.claves.borrar(id_)
        if self.activo() == id_:
            self._escribir(lambda a: a, activo=None)

    def _escribir(
        self,
        ajustar: Callable[[dict[str, Any]], dict[str, Any]],
        *,
        activo: str | None = None,
        idioma: str | None = None,
        repaso: bool | None = None,
        vocabulario: list[dict[str, Any]] | None = None,
    ) -> None:
        """Con `idioma`, `repaso` o `vocabulario`, solo se cambia eso; el proveedor, no."""
        for _ in range(3):
            doc = self._doc()
            data = dict(doc["data"]) if doc else {}
            previos = data.get("ajustes")
            data["ajustes"] = ajustar(dict(previos) if isinstance(previos, dict) else {})
            if idioma is not None:
                data["idioma"] = idioma
                resumen = i18n.t("Idioma del dictado cambiado en Ajustes")
            elif repaso is not None:
                data["repaso"] = repaso
                resumen = i18n.t("Repaso del dictado cambiado en Ajustes")
            elif vocabulario is not None:
                data["vocabulario"] = vocabulario
                resumen = i18n.t("Vocabulario del dictado cambiado en Ajustes")
            else:
                data["proveedor"] = activo
                resumen = i18n.t("Proveedor de voz cambiado en Ajustes")
            data["lastAction"] = {"by": "yo", "summary": resumen}
            try:
                self.store.set(COLECCION, DOC_ID, data, doc["version"] if doc else None)
                return
            except VersionConflict:
                continue
        raise ValueError(i18n.t("otro cambio se cruzó: inténtalo de nuevo"))

    def probar(self) -> dict[str, Any]:
        """Un segundo de silencio por el proveedor activo: dice si la clave, la URL y el modelo
        valen (la nube) o si el modelo carga (local)."""
        t = self.actual()
        if t is None:
            return {"ok": False, "mensaje": i18n.t("No hay ningún proveedor listo.")}
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(MUESTREO)
            w.writeframes(b"\x00\x00" * MUESTREO)
        try:
            ligero = getattr(t, "ligero", None)
            if ligero is not None:
                ligero.probar()  # con el silencio, `transcribir` ni lo carga
            r = t.transcribir(buf.getvalue(), 0.0)
        except (RuntimeError, ValueError) as exc:
            return {"ok": False, "mensaje": str(exc)}
        except Exception as exc:  # el modelo no carga, falta ffmpeg…
            return {"ok": False, "mensaje": i18n.t("No arranca: {0}").format(exc)}
        return {"ok": True, "mensaje": i18n.t("Funciona."), "modelo": r.get("modelo")}


# --- rutas --------------------------------------------------------------------------------------


def configurar() -> JSONResponse:
    """Lo que contestan `/api/voz/*` si falta elegir cómo transcribir (428: falta algo previo)."""
    return JSONResponse(
        {"error": i18n.t("Falta elegir cómo transcribir tu voz."), "configurar": CAPACIDAD},
        status_code=428,
    )


def rutas(
    gestor: GestorVoz,
    *,
    protegido: Callable[[bool], Callable[[Handler], Handler]],
    leer_json: Callable[[Request], Awaitable[dict[str, Any]]],
) -> list[Route]:
    @protegido(False)
    async def ver(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(gestor.estado))

    @protegido(True)
    async def poner(request: Request) -> Response:
        body = await leer_json(request)
        id_ = body.get("proveedor")
        idioma = body.get("idioma")
        if idioma is not None and idioma not in await asyncio.to_thread(gestor.idiomas):
            raise ValueError(i18n.t("ese idioma no se puede elegir"))  # antes de guardar nada
        repaso = body.get("repaso")
        if repaso is not None and not isinstance(repaso, bool):
            raise ValueError(i18n.t("el repaso se enciende o se apaga"))
        vocabulario = body.get("vocabulario")
        if vocabulario is not None:
            voz_vocabulario.validar(vocabulario)
        if id_ is not None or (idioma is None and repaso is None and vocabulario is None):
            if not isinstance(id_, str):
                raise ValueError(i18n.t("falta el proveedor"))
            await asyncio.to_thread(
                gestor.elegir,
                id_,
                clave=body.get("clave"),
                url_base=body.get("url_base"),
                modelo=body.get("modelo"),
            )
        if idioma is not None:
            await asyncio.to_thread(gestor.elegir_idioma, idioma)
        if repaso is not None:
            await asyncio.to_thread(gestor.elegir_repaso, repaso)
        if vocabulario is not None:
            await asyncio.to_thread(gestor.elegir_vocabulario, vocabulario)
        return JSONResponse(await asyncio.to_thread(gestor.estado))

    @protegido(True)
    async def quitar(request: Request) -> Response:
        await asyncio.to_thread(gestor.quitar_clave, request.path_params["id"])
        return JSONResponse(await asyncio.to_thread(gestor.estado))

    @protegido(True)
    async def probar(request: Request) -> Response:
        return JSONResponse(await asyncio.to_thread(gestor.probar))

    return [
        Route("/api/voz/config", ver),
        Route("/api/voz/config", poner, methods=["PUT"]),
        Route("/api/voz/config/clave/{id}", quitar, methods=["DELETE"]),
        Route("/api/voz/probar", probar, methods=["POST"]),
    ]
