"""Atiende las peticiones de `crear_proyecto` (`desde_chat.py`) y de `quitar_proyecto`
(`quitar_chat.py`) dentro de Scroll Builder.

El orden importa: antes de crear nada se comprueba que el límite se puede poner, y se pone antes de
arrancar la conversación, que es lo que gasta. Si algo falla antes de dar de alta el proyecto, no
queda nada; si falla después, el proyecto se queda y se dice qué falta.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import shutil
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from bandeja import (
    directo_semana,
    github_estado,
    i18n,
    plataforma_mcp,
    proyecto_nuevo,
    proyectos,
)
from bandeja.config import Config
from bandeja.extensiones import Nucleo
from bandeja.plugins_mcp import NOMBRE_COMPLETO as PLUGIN_ENTREGAR
from bandeja.proyecto_nuevo import desde_chat, quitar_chat
from bandeja.proyecto_nuevo.desde_chat import COLECCION
from bandeja.store import Doc, Store, VersionConflict

log = logging.getLogger("bandeja.proyecto_nuevo")

CADA_S = 0.5
GUARDAR_DIAS = 7  # lo que espera una tarjeta sin contestar
CALCULANDO_INTENTOS = 6  # `Semana.ver` ya espera unos segundos en cada uno
RESUMEN_MAX = 200
VER_PASOS_S = 3.0  # la llamada ya está en los pasos del run en curso; si no, algo falta por leer
# En un chat sin proyecto, lo único que puede haber usado sin leer nada que no escribiera el usuario
SIN_LEER = frozenset(
    {
        desde_chat.NOMBRE_COMPLETO,
        quitar_chat.NOMBRE_COMPLETO,
        PLUGIN_ENTREGAR,
        plataforma_mcp.NOMBRE_CREAR_TAREA,
        "ToolSearch",
    }
)

Clonar = Callable[[str, Path], None]
Abrir = Callable[[str, str, str], Awaitable[str]]


def clonar(repo: str, destino: Path) -> None:
    """Con `gh` si está (también vale para los privados); si no, con git. No pregunta nada."""
    ordenes = (
        ["gh", "repo", "clone", repo, str(destino)],
        ["git", "clone", "--", f"https://github.com/{repo}.git", str(destino)],
    )
    for orden in ordenes:
        codigo, _ = github_estado.ejecutar(orden, plazo=desde_chat.CLONAR_S)
        if codigo == 0:
            return
        if codigo < 0:  # lo han matado (Scroll Builder se apaga): no se empieza otro
            break
        if codigo == 124:
            raise ValueError(
                i18n.t("github.com/{0} tarda demasiado en clonarse.").format(repo)
                + " "
                + i18n.t("Clónalo tú y añade su carpeta.")
            )
    raise ValueError(
        i18n.t("no pude clonar github.com/{0}: ¿existe y tu sesión de GitHub puede verlo?").format(
            repo
        )
    )


def _hace(segundos: float) -> str:
    return (datetime.now(UTC) - timedelta(seconds=segundos)).strftime("%Y-%m-%dT%H:%M:%SZ")


class Creador:
    """`al_anadir` avisa a Scroll Builder de que hay un proyecto más; `abrir(proyecto, mensaje,
    origen)` empieza una conversación como si el usuario escribiera ese mensaje."""

    def __init__(
        self,
        nucleo: Nucleo,
        config_ruta: Path | None,
        *,
        al_anadir: Callable[[], object],
        abrir: Abrir,
        clonar: Clonar = clonar,
    ) -> None:
        self.nucleo = nucleo
        self.store: Store = nucleo.store
        self.cfg: Config = nucleo.cfg
        self.config_ruta = config_ruta
        self.al_anadir = al_anadir
        self.abrir = abrir
        self.clonar = clonar
        self._en_curso: set[asyncio.Task[None]] = set()

    # --- la cola -------------------------------------------------------------------

    async def bucle(self) -> None:
        with contextlib.suppress(Exception):
            await asyncio.to_thread(self._recoger)
        while True:
            try:
                if self.nucleo.runner.hay_en_marcha():  # solo un chat vivo puede pedir algo
                    await self.ronda()
            except Exception:
                log.exception("no se pudieron mirar los proyectos pedidos desde un chat")
            await asyncio.sleep(CADA_S)

    async def ronda(self) -> list[asyncio.Task[None]]:
        """Empieza lo que esté pedido, cada cosa en su tarea."""
        nuevas = []
        caduca = _hace(desde_chat.ESPERA_S)
        pedidas = await asyncio.to_thread(
            self.store.query, COLECCION, [("estado", "==", desde_chat.PEDIDA)]
        )
        for doc in pedidas:
            if str(doc["data"].get("at") or "") < caduca:  # quien la pidió ya no espera
                self._pasar(doc, estado=desde_chat.FALLIDA, datos={"__delete__": True})
                continue
            if not self._pasar(doc, estado=desde_chat.EN_MARCHA):
                continue
            tarea = asyncio.create_task(self._atender(doc["id"], doc["data"]))
            self._en_curso.add(tarea)
            tarea.add_done_callback(self._en_curso.discard)
            nuevas.append(tarea)
        return nuevas

    def _pasar(self, doc: Doc, **cambios: Any) -> bool:
        try:
            self.store.update(COLECCION, doc["id"], cambios, doc["version"])
        except VersionConflict:  # otro se adelantó
            return False
        return True

    def _recoger(self) -> None:
        """Al arrancar: lo que un reinicio cortó no se repite (el proyecto pudo crearse), y lo
        viejo se borra."""
        viejo = _hace(GUARDAR_DIAS * 86400)
        for doc in self.store.list(COLECCION):
            if str(doc["data"].get("at") or "") < viejo:
                with contextlib.suppress(VersionConflict):
                    self.store.delete(COLECCION, doc["id"], doc["version"])
            elif doc["data"].get("estado") == desde_chat.EN_MARCHA:
                if doc["data"].get("herramienta") == quitar_chat.HERRAMIENTA:
                    corte = i18n.t("Scroll Builder se reinició a medias: vuelve a pedirlo.")
                elif doc["data"].get("herramienta") == plataforma_mcp.CREAR_TAREA:
                    corte = i18n.t("Scroll Builder se reinició a medias. Mira el tablero.")
                else:
                    corte = i18n.t(
                        "Scroll Builder se reinició a medias. Mira si el proyecto ya está en la "
                        "lista antes de volver a pedirlo."
                    )
                self._pasar(doc, estado=desde_chat.FALLIDA, respuesta=corte)

    async def _atender(self, accion: str, peticion: dict[str, Any]) -> None:
        if peticion.get("herramienta") == quitar_chat.HERRAMIENTA:
            await self._atender_quitar(accion, peticion)
            return
        if peticion.get("herramienta") == plataforma_mcp.CREAR_TAREA:
            await self._atender_tarea(accion, peticion)
            return
        try:
            estado, respuesta = await self._resolver(accion, peticion)
        except ValueError as exc:
            estado, respuesta = desde_chat.FALLIDA, i18n.t("No se ha creado: {0}").format(exc)
        except Exception:
            log.exception("no se pudo crear el proyecto pedido desde un chat")
            estado = desde_chat.FALLIDA
            respuesta = i18n.t("Algo ha fallado. Mira si el proyecto ya está antes de repetirlo.")
        # El encargo solo hace falta mientras espera el botón; después está en su conversación.
        cambios: dict[str, Any] = {"estado": estado, "respuesta": respuesta}
        if estado != desde_chat.POR_CONFIRMAR:
            cambios["datos"] = {"__delete__": True}
        doc = self.store.get(COLECCION, accion)
        if doc is not None:
            self._pasar(doc, **cambios)

    def _sesion(self, origen: str) -> tuple[dict[str, Any], bool]:
        """La conversación que pide, y si es automática (sin ningún mensaje del usuario)."""
        sesion = self.store.get("sessions", origen)
        if sesion is None:
            raise ValueError(i18n.t("no se sabe desde qué conversación se pide."))
        s = sesion["data"]
        return s, bool(s.get("auto") and not s.get("usuarioAt"))

    # --- crear una tarea desde un chat sin proyecto --------------------------------

    async def _atender_tarea(self, accion: str, peticion: dict[str, Any]) -> None:
        estado = desde_chat.FALLIDA
        try:
            origen = str(peticion.get("sesion") or "")
            s, automatica = self._sesion(origen)
            if automatica:
                raise ValueError(i18n.t("una tarea solo se crea cuando la pide el usuario."))
            datos = plataforma_mcp.validar_tarea(self.cfg, peticion.get("datos"), None)
            leido = await asyncio.to_thread(
                self._ha_leido, origen, s, plataforma_mcp.NOMBRE_CREAR_TAREA
            )
            respuesta = await asyncio.to_thread(
                plataforma_mcp.crear_tarea, self.store, self.cfg, datos, leido=leido
            )
            estado = desde_chat.HECHA
        except ValueError as exc:
            respuesta = i18n.t("No se ha creado: {0}").format(exc)
        except Exception:
            log.exception("no se pudo crear la tarea pedida desde un chat")
            respuesta = i18n.t("Algo ha fallado. Mira el tablero antes de repetirlo.")
        doc = self.store.get(COLECCION, accion)
        if doc is not None:
            self._pasar(doc, estado=estado, respuesta=respuesta, datos={"__delete__": True})

    # --- quitar y recuperar --------------------------------------------------------

    async def _atender_quitar(self, accion: str, peticion: dict[str, Any]) -> None:
        """Aquí solo se mira qué proyecto es: se hace al pulsar el botón (`quitar_chat`)."""
        cambios: dict[str, Any] = {"estado": desde_chat.FALLIDA, "datos": {"__delete__": True}}
        try:
            s, automatica = self._sesion(str(peticion.get("sesion") or ""))
            if automatica:
                raise ValueError(
                    i18n.t("un proyecto solo se quita o se recupera cuando lo pide el usuario.")
                )
            datos = quitar_chat.validar(peticion.get("datos"))
            ficha = await asyncio.to_thread(
                quitar_chat.resolver, self.store, self.cfg, self.config_ruta, s, datos
            )
            cambios = {
                "estado": desde_chat.POR_CONFIRMAR,
                "datos": ficha,
                "respuesta": quitar_chat.respuesta_por_confirmar(accion, ficha),
            }
        except ValueError as exc:
            cambios["respuesta"] = i18n.t("No se ha hecho nada: {0}").format(exc)
        except Exception:
            log.exception("no se pudo mirar el proyecto que se pide quitar o recuperar")
            cambios["respuesta"] = i18n.t("Algo ha fallado. No se ha hecho nada.")
        doc = self.store.get(COLECCION, accion)
        if doc is not None:
            self._pasar(doc, **cambios)

    # --- crear ---------------------------------------------------------------------

    async def _resolver(self, accion: str, peticion: dict[str, Any]) -> tuple[str, str]:
        origen = str(peticion.get("sesion") or "")
        s, automatica = self._sesion(origen)
        if automatica:
            raise ValueError(i18n.t("un proyecto solo se crea cuando lo pide el usuario."))
        confirmada = await asyncio.to_thread(self._tomar_confirmada, origen)
        datos = confirmada or desde_chat.validar(peticion.get("datos"))
        if confirmada is None and await asyncio.to_thread(self._ha_leido, origen, s):
            return desde_chat.POR_CONFIRMAR, desde_chat.respuesta_por_confirmar(accion)
        hecho = await asyncio.to_thread(self._alta, datos)
        if not hecho["creado"]:  # dos peticiones iguales a la vez: la otra ya lo ha arrancado
            raise ValueError(self._repetido(datos["nombre"]))
        self.al_anadir()
        limite = datos.get("limite")
        if limite is not None:
            try:
                await asyncio.to_thread(self._limitar, hecho["id"], limite)
            except Exception:
                log.exception("proyecto %s creado sin su límite", hecho["id"])
                return desde_chat.FALLIDA, i18n.t(
                    "El proyecto «{0}» ya está, pero no se le pudo poner el límite y por eso no ha "
                    "empezado su conversación. El límite se pone en «En directo»."
                ).format(hecho["name"])
        try:
            nueva = await self.abrir(hecho["id"], datos["encargo"], origen)
        except Exception:
            log.exception("proyecto %s creado sin su conversación", hecho["id"])
            return desde_chat.FALLIDA, i18n.t(
                "El proyecto «{0}» ya está, pero su primera conversación no ha arrancado. Se abre "
                "desde su nombre, encima de donde se escribe."
            ).format(hecho["name"])
        encargo = " ".join(datos["encargo"].split())
        ficha: dict[str, Any] = {
            "sesion": nueva,
            "proyecto": hecho["id"],
            "nombre": hecho["name"],
            "encargo": encargo[: RESUMEN_MAX - 1] + "…" if len(encargo) > RESUMEN_MAX else encargo,
            **{k: datos[k] for k in ("repo", "limite") if k in datos},
        }
        avisos = []
        if limite is not None:
            avisos.append(i18n.t("Límite: el {0} % de la semana.").format(desde_chat.cifra(limite)))
        donde = proyectos.corta(Path(hecho["carpeta"]), Path.home().resolve())
        return desde_chat.HECHA, desde_chat.respuesta_creado(ficha, donde, avisos)

    def _tomar_confirmada(self, sesion: str) -> dict[str, Any] | None:
        """Los datos que el usuario vio y aceptó en la tarjeta, si su último mensaje fue ese botón.
        Valen una vez, y son esos aunque Claude mande ahora otros."""
        esperan = self.store.query(
            COLECCION, [("sesion", "==", sesion), ("estado", "==", desde_chat.CONFIRMADA)]
        )
        if not esperan:
            return None
        runs = self.store.query("runs", [("session", "==", sesion)], sin=("steps",))
        ultimo = sorted(runs, key=lambda r: str(r["data"].get("createdAt") or ""))[-1]["data"]
        pulsada = desde_chat.accion_de(self.store, sesion, str(ultimo.get("respondeA") or ""))
        vista = None
        for doc in esperan:
            gastada = self._pasar(doc, estado=desde_chat.HECHA, datos={"__delete__": True})
            if gastada and doc["id"] == pulsada:
                vista = desde_chat.validar(doc["data"].get("datos"))
                vista.pop("idea", None)  # la tarjeta no la enseña
        return vista

    def _ha_leido(
        self, sesion: str, s: dict[str, Any], llamada: str = desde_chat.NOMBRE_COMPLETO
    ) -> bool:
        """¿Ha entrado en este chat sin proyecto algo que no escribió el usuario? En uno con
        proyecto no se mira: ahí Claude ya puede ejecutar órdenes."""
        if s.get("scope"):
            return False
        # El asesor recibe en cada mensaje textos de las tareas; el espacio de un plugin, los suyos
        if s.get("asesor") or s.get("espacio"):
            return True
        fin = time.monotonic() + VER_PASOS_S
        usadas = set(self.nucleo.runner.herramientas_en_curso(sesion))
        while llamada not in usadas:
            if time.monotonic() > fin:  # tras un reinicio sus pasos aún no están: no se sabe
                return True
            time.sleep(0.1)
            usadas = set(self.nucleo.runner.herramientas_en_curso(sesion))
        for run in self.store.query("runs", [("session", "==", sesion)]):
            for paso in run["data"].get("steps") or []:
                if isinstance(paso, dict) and paso.get("type") == "tool":
                    usadas.add(str(paso.get("name")))
        return bool(usadas - SIN_LEER)

    # Siempre con la del paquete, que es la que frena un run: la de una instalación con su propio
    # reparto (`Directo(semana=...)`) puede no frenar nada. Si aquí no se puede, no se crea.
    def _limitar(self, proyecto: str, limite: float) -> None:
        directo_semana.PAQUETE.guardar(self.nucleo, proyecto, limite, datetime.now(UTC))

    def _se_puede_limitar(self) -> bool:
        for _ in range(CALCULANDO_INTENTOS):
            semana = directo_semana.PAQUETE.ver(self.nucleo, datetime.now(UTC))
            if not semana.get("calculando"):
                return bool(semana.get("limitable"))
        return False

    def _repetido(self, nombre: str) -> str:
        return i18n.t(
            "ya hay un proyecto «{0}». Si el usuario quiere otro, ponle otro nombre."
        ).format(nombre)

    def _alta(self, datos: dict[str, Any]) -> dict[str, Any]:
        nombre = datos["nombre"]
        if any(s.name.casefold() == nombre.casefold() for s in self.cfg.scopes.values()):
            raise ValueError(self._repetido(nombre))
        if not proyectos.editable(self.config_ruta):
            raise ValueError(i18n.t("esta instalación no deja añadir proyectos desde la app."))
        if datos.get("limite") is not None and not self._se_puede_limitar():
            raise ValueError(
                i18n.t(
                    "ahora no se puede poner un límite en % (falta uso para calcularlo). "
                    "Pregunta al usuario si lo quiere sin límite."
                )
            )
        cuerpo = {"nombre": nombre, "tipo": datos["tipo"], "idea": datos.get("idea")}
        donde = proyectos.madre(self.cfg)
        repo = datos.get("repo")
        if not repo:
            cuerpo |= {"origen": "cero", "madre": donde}
            return proyecto_nuevo.crear(self.store, self.cfg, self.config_ruta, cuerpo)
        carpeta = proyectos.crear_carpeta(self.cfg, donde, repo.partition("/")[2], self.config_ruta)
        try:
            self.clonar(repo, carpeta)
            cuerpo |= {"origen": "empezado", "carpeta": str(carpeta)}
            return proyecto_nuevo.crear(self.store, self.cfg, self.config_ruta, cuerpo)
        except BaseException:
            shutil.rmtree(carpeta, ignore_errors=True)  # la acaba de crear esta petición
            raise
