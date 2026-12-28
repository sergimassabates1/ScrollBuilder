"""Aplicar una decisión de la llamada sobre el Mazo.

Llama a las mismas funciones que las rutas que toca el Mazo táctil: `bandeja.responder` (una
pregunta de tarea), `runner.start` con `respondeA` (una pregunta de conversación, como la ruta
`/api/sesiones/{id}/mensajes`), `bandeja.posponer` y `bandeja.posponer_mazo`,
`bandeja.descartar_tarea` y `bandeja.descartar`. El decisor decide; esto ejecuta.

Cada acción devuelve un `Hecho`: lo que la pantalla enseña como «Hecho: ... · Deshacer». El
`deshacer` apunta a las rutas que el Mazo ya usa (`/api/mazo/restaurar`,
`/api/tareas/{id}/posponer`);
responder a una tarea o a una conversación no se deshace: el equipo ya empezó a trabajar con la
respuesta.

Lo que una extensión añade al Mazo (clases de carta propias, como un recordatorio o un objetivo)
se registra con `registrar_accion(tipo, aceptar, descartar, posponer, deshacer)`, en el mismo
estilo que `mazo_voz.registrar_*`: el Ejecutor trae solo las clases del núcleo (pregunta, imagen y
la tarjeta suelta) y delega el resto en lo registrado. Un tipo sin acción para un verbo cae en lo
que hace el Mazo con cualquier tarjeta suelta.
"""

from __future__ import annotations

import inspect
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from bandeja import bandeja, i18n, sesiones
from bandeja import mazo_plantillas as plantillas
from bandeja.mazo_voz import HEADER_MAX, Carta, posicion_original
from bandeja.store import Store

TEXTO_RESPUESTA_MAX = 500  # lo más que se manda de una respuesta dicha con palabras
POSPUESTA_H = 3  # «déjala para luego»: vuelve sola a las 3 horas


class YaRespondida(Exception):
    """La tarjeta ya no está pendiente (la contestó otro dispositivo o el equipo)."""


@dataclass(frozen=True)
class Hecho:
    texto: str
    key: str | None = None
    deshacer: dict[str, Any] | None = None

    def a_dict(self) -> dict[str, Any]:
        return {"texto": self.texto, "key": self.key, "deshacer": self.deshacer}


def hecho_descartada(carta: Carta) -> Hecho:
    """El `Hecho` de descartar una carta sin vuelta atrás: el que devuelven las acciones
    registradas que descartan de verdad (no se deshace)."""
    t = carta.tarjeta
    return Hecho(i18n.t("Descartada: {0}").format(plantillas.para_voz(t.titulo, 80)), t.key, None)


# --- lo que las extensiones añaden al Ejecutor -----------------------------------------------
# Cada acción recibe el `Ejecutor` (su `store`, `ahora()` y `owner_de`) y la `Carta`; puede ser
# síncrona o `async`.
AccionCarta = Callable[["Ejecutor", Carta], "Hecho | Awaitable[Hecho]"]
AccionPosponer = Callable[["Ejecutor", Carta, datetime | None, str | None], Hecho]
AccionDeshacer = Callable[["Ejecutor", dict[str, Any]], bool]


@dataclass(frozen=True)
class AccionesTipo:
    """Qué hace el Ejecutor con una clase de carta que añade una extensión (`Carta.tipo`)."""

    aceptar: AccionCarta | None = None
    descartar: AccionCarta | None = None
    posponer: AccionPosponer | None = None
    # Para el «deshaz» hablado de un `Hecho` cuyo `deshacer` lleva `"tipo": <este tipo>` en vez de
    # una ruta del Mazo: recibe esa orden y dice si deshizo algo.
    deshacer: AccionDeshacer | None = None


_ACCIONES: dict[str, AccionesTipo] = {}


def registrar_accion(
    tipo: str,
    aceptar: AccionCarta | None = None,
    descartar: AccionCarta | None = None,
    posponer: AccionPosponer | None = None,
    deshacer: AccionDeshacer | None = None,
) -> None:
    """Cómo aceptar, descartar, posponer y deshacer las cartas de la clase `tipo`. Volver a
    registrar la misma clase sustituye lo anterior; lo que no se da, no se hace de esa forma."""
    if not tipo:
        raise ValueError(i18n.t("falta el tipo de carta"))
    _ACCIONES[tipo] = AccionesTipo(aceptar, descartar, posponer, deshacer)


async def _resultado(valor: Hecho | Awaitable[Hecho]) -> Hecho:
    return await valor if inspect.isawaitable(valor) else valor


def _instante(valor: Any) -> datetime | None:
    if not valor:
        return None
    dt = datetime.fromisoformat(str(valor))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class Ejecutor:
    def __init__(
        self,
        store: Store,
        runner: Any,
        *,
        ahora: Callable[[], datetime],
        owner_de: Callable[[str], str],
        nota: str = bandeja.NOTA_TABLERO,
    ) -> None:
        self.store = store
        self.runner = runner
        self.ahora = ahora
        self.owner_de = owner_de
        self.nota = nota

    # --- responder -----------------------------------------------------------------------------

    async def resolver(self, carta: Carta, opcion: int) -> Hecho:
        t = carta.tarjeta
        if not 0 <= opcion < len(t.opciones):
            raise ValueError(i18n.t("opción fuera de rango: {0}").format(opcion))
        elegida = plantillas.titulo_opcion(t.opciones[opcion].texto)
        opcion = posicion_original(t, opcion)  # el servidor cuenta las opciones como venían
        if carta.tipo == "pregunta":
            rid = await bandeja.responder(
                self.store,
                self.runner,
                carta.crudo["id"],
                if_version=carta.crudo["version"],
                option=opcion,
                texto=None,
                ahora=self.ahora(),
                owner_de=self.owner_de,
                nota=self.nota,
            )
            run = self.store.get("runs", rid)
            sid = str(run["data"].get("session") or "") if run else ""
        else:
            sid = str(carta.crudo["session"])
            await self._responder_chat(carta, sid, opcion)
        if sid:  # contestar es intervenir: la conversación pasa a ser del usuario
            sesiones.del_usuario(self.store, sid, self.ahora())
        return Hecho(
            i18n.t("Respondida «{0}»: {1}").format(elegida, plantillas.para_voz(t.titulo, 80)),
            t.key,
            None,
        )

    async def tu_decides(self, carta: Carta) -> Hecho:
        """«Tú decides»: lo mismo que el botón del Mazo (`/api/tareas/{id}/tu-decides`).
        Solo una pregunta de tarea; el equipo ya empieza a trabajar con ello: no se deshace."""
        if carta.tipo != "pregunta":
            raise ValueError(i18n.t("«Tú decides» solo vale en una pregunta de tarea"))
        t = carta.tarjeta
        rid = await bandeja.tu_decides(
            self.store,
            self.runner,
            carta.crudo["id"],
            if_version=carta.crudo["version"],
            ahora=self.ahora(),
            owner_de=self.owner_de,
            nota=self.nota,
        )
        run = self.store.get("runs", rid)
        sid = str(run["data"].get("session") or "") if run else ""
        if sid:  # contestar es intervenir: la conversación pasa a ser del usuario
            sesiones.del_usuario(self.store, sid, self.ahora())
        return Hecho(
            i18n.t("Lo decide el equipo: {0}").format(plantillas.para_voz(t.titulo, 80)),
            t.key,
            None,
        )

    async def _responder_chat(self, carta: Carta, sid: str, opcion: int) -> None:
        """Lo mismo que la ruta `mensaje` de la bandeja con `respondeA`: una sola respuesta."""
        q = carta.crudo["questions"][0]
        tool = str(carta.crudo["id"])
        self._no_respondida_ya(sid, tool)
        label = str(q["options"][opcion].get("label") or "")
        header = str(q.get("header") or "")[:HEADER_MAX]
        texto = i18n.t("Respuestas del usuario:\n- {0}: {1}").format(header, label)
        await self.runner.start(
            sid,
            texto,
            responde_a=tool,
            respuestas=[{"header": header, "elegidas": [label[:500]], "otra": "", "nota": ""}],
        )

    async def responder_texto(self, carta: Carta, texto: str) -> Hecho:
        """Contesta con palabras del usuario («Otra…» del Mazo): una pregunta de tarea o una de
        conversación con botones. Lo mismo que el Mazo con la respuesta escrita."""
        texto = " ".join(str(texto).split())[:TEXTO_RESPUESTA_MAX]
        if not texto:
            raise ValueError(i18n.t("falta la respuesta"))
        t = carta.tarjeta
        if carta.tipo == "pregunta":
            rid = await bandeja.responder(
                self.store,
                self.runner,
                carta.crudo["id"],
                if_version=carta.crudo["version"],
                option=None,
                texto=texto,
                ahora=self.ahora(),
                owner_de=self.owner_de,
                nota=self.nota,
            )
            run = self.store.get("runs", rid)
            sid = str(run["data"].get("session") or "") if run else ""
        else:
            sid = str(carta.crudo["session"])
            q = carta.crudo["questions"][0]
            tool = str(carta.crudo["id"])
            self._no_respondida_ya(sid, tool)
            header = str(q.get("header") or "")[:HEADER_MAX]
            await self.runner.start(
                sid,
                i18n.t("Respuestas del usuario:\n- {0}: {1}").format(header, texto),
                responde_a=tool,
                respuestas=[{"header": header, "elegidas": [], "otra": texto, "nota": ""}],
            )
        if sid:
            sesiones.del_usuario(self.store, sid, self.ahora())
        return Hecho(
            i18n.t("Respondida con tus palabras: {0}").format(plantillas.para_voz(t.titulo, 80)),
            t.key,
        )

    async def devolver_chat(self, carta: Carta) -> Hecho:
        """Descartar la pregunta de una conversación: como el Mazo, se le contesta que ya no aplica
        (cierra lo que esperaba; no es una decisión del usuario). Sin esto la conversación seguiría
        esperando."""
        t = carta.tarjeta
        sid, tool = str(carta.crudo["session"]), str(carta.crudo["id"])
        self._no_respondida_ya(sid, tool)
        texto = str(carta.crudo.get("descarte") or bandeja.texto_descarte(t.titulo))
        await self.runner.start(sid, texto, responde_a=tool, respuestas=[])
        return Hecho(
            i18n.t("Descartada: {0}").format(plantillas.para_voz(t.titulo, 80)), t.key, None
        )

    def _no_respondida_ya(self, sid: str, tool: str) -> None:
        # Un grupo de preguntas cierra varias con un mensaje (`tambienRespondeA`)
        if any(
            tool == d["data"].get("respondeA") or tool in (d["data"].get("tambienRespondeA") or [])
            for d in self.store.query("runs", [("session", "==", sid)], sin=("steps",))
        ):
            raise YaRespondida(tool)

    # --- apartar -------------------------------------------------------------------------------

    def posponer(
        self, carta: Carta, hasta: datetime | None = None, para: str | None = None
    ) -> Hecho:
        """«Más tarde». Sin `hasta`, `POSPUESTA_H` horas; con él («para el lunes») hasta
        ese instante. `para` es cómo lo dice la voz («el lunes 14 de diciembre»)."""
        t, ahora = carta.tarjeta, self.ahora()
        fin = hasta or ahora + timedelta(hours=POSPUESTA_H)
        titulo = plantillas.para_voz(t.titulo, 80)
        texto = (
            i18n.t("Pospuesta para {0}: {1}").format(para, titulo)
            if para
            else i18n.t("Pospuesta: {0}").format(titulo)
        )
        if carta.tipo == "pregunta":
            doc = bandeja.posponer(
                self.store,
                carta.crudo["id"],
                if_version=carta.crudo["version"],
                hasta=fin,
                ahora=ahora,
            )
            deshacer = {
                "url": f"/api/tareas/{carta.crudo['id']}/posponer",
                "body": {"if_version": doc["version"], "hasta": None},
            }
        elif (acciones := _ACCIONES.get(carta.tipo)) and acciones.posponer:
            return acciones.posponer(self, carta, hasta, para)
        else:
            bandeja.posponer_mazo(self.store, t.key, hasta=fin, ahora=ahora)
            deshacer = {"url": "/api/mazo/restaurar", "body": {"key": t.key}}
        return Hecho(texto, t.key, deshacer)

    async def descartar(self, carta: Carta) -> Hecho:
        t, ahora = carta.tarjeta, self.ahora()
        texto = i18n.t("Descartada: {0}").format(plantillas.para_voz(t.titulo, 80))
        if carta.tipo == "pregunta":
            # La pregunta pasa a quien coordina el equipo, sin contar como decisión del usuario:
            # no se deshace.
            bandeja.descartar_tarea(
                self.store,
                carta.crudo["id"],
                if_version=carta.crudo["version"],
                ahora=ahora,
                owner_de=self.owner_de,
            )
            return Hecho(texto, t.key, None)
        acciones = _ACCIONES.get(carta.tipo)
        if acciones and acciones.descartar:
            return await _resultado(acciones.descartar(self, carta))
        if carta.tipo == "imagen":
            await self._descartar_imagen(carta)
            return Hecho(texto, t.key, None)
        bandeja.descartar(self.store, t.key, ahora=ahora)
        return Hecho(texto, t.key, {"url": "/api/mazo/restaurar", "body": {"key": t.key}})

    async def _descartar_imagen(self, carta: Carta) -> None:
        """El veredicto «descartar» de una imagen: se registra en `veredictos` sin mensaje a la
        conversación (como `POST /api/visuales/{id}/veredicto`, que solo reactiva con «ajustar»)."""
        it = carta.crudo
        vid = str(it.get("id") or "")
        sid = str(it.get("session") or "")
        if not vid or not sid:
            raise ValueError(i18n.t("la imagen no tiene conversación"))
        if self.store.get("veredictos", vid) is not None:
            raise YaRespondida(vid)
        self.store.set(
            "veredictos",
            vid,
            {
                "session": sid,
                "tipo": "descartar",
                "comentario": "",
                "titulo": str(it.get("titulo") or it.get("title") or ""),
                "origen": it.get("origen"),
                "at": self.ahora().isoformat(timespec="seconds"),
            },
            None,
        )

    async def aceptar(self, carta: Carta) -> Hecho:
        """Aceptar una carta de una clase que añade una extensión. El núcleo no acepta ninguna por
        sí solo (una pregunta se responde, una imagen se juzga): sin acción registrada, no sabe."""
        acciones = _ACCIONES.get(carta.tipo)
        if not acciones or not acciones.aceptar:
            raise ValueError(i18n.t("no sé aceptar una carta de tipo {0}").format(carta.tipo))
        return await _resultado(acciones.aceptar(self, carta))

    def aplicar_deshacer(self, orden: dict[str, Any] | None) -> bool:
        """Hace en el servidor lo que el botón «Deshacer» hace en el navegador (`Hecho.deshacer`),
        para el «deshaz» hablado. Solo las rutas del Mazo que genera este módulo, las
        de las tareas y las órdenes de un tipo registrado con `registrar_accion`. `False` si no
        había nada que deshacer (el botón ya lo había hecho)."""
        if not orden:
            return False
        url, body = str(orden.get("url") or ""), orden.get("body") or {}
        ahora = self.ahora()
        key = str(body.get("key") or "")
        if url == "/api/mazo/restaurar":
            return bool(bandeja.restaurar(self.store, key))
        if url == "/api/mazo/descartar":
            bandeja.descartar(self.store, key, ahora=ahora)
            return True
        hasta = _instante(body.get("hasta")) or ahora
        if url == "/api/mazo/posponer":
            bandeja.posponer_mazo(self.store, key, hasta=hasta, ahora=ahora)
            return True
        m = re.fullmatch(r"/api/tareas/([^/]+)/posponer", url)
        if m:
            doc = self.store.get("tasks", m.group(1))
            if doc is None:
                return False
            # La versión de ahora: la del botón es la de cuando se hizo, y puede haber cambiado.
            bandeja.posponer(
                self.store,
                doc["id"],
                if_version=doc["version"],
                # Una hora que ya pasó es «que vuelva ya»
                hasta=h if (h := _instante(body.get("hasta"))) and h > ahora else None,
                ahora=ahora,
            )
            return True
        acciones = _ACCIONES.get(str(orden.get("tipo") or ""))
        if acciones and acciones.deshacer:
            return acciones.deshacer(self, dict(orden))
        raise ValueError(i18n.t("no sé deshacer {0}").format(url))

    @staticmethod
    def requiere_confirmacion(accion: str, carta: Carta) -> bool:
        """Lo que no se deshace nunca se ejecuta sin un «sí» hablado: descartar una tarea o una
        tarjeta que la voz no puede contestar (permiso, imagen, regla, objetivo...)."""
        return accion == "descartar" and (carta.tipo == "pregunta" or not carta.resoluble)
