"""Hilo del chat al estilo de Claude Code.

Traduce el stream-json de `claude -p` a lo que ve el usuario: el texto y cada herramienta como una
fila plegable con su nombre, un resumen corto de la entrada (`Read src/x.py`, `Bash git status`) y,
al desplegar, la entrada y un extracto del resultado. `Pasos` produce a la vez los eventos del
directo (SSE) y la lista que se guarda en el run para verlo igual al recargar.
"""

from __future__ import annotations

import contextlib
import copy
import json
import re
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any

from bandeja import bloqueo_pc, i18n, imaginar, pedir_permiso, plataforma_mcp, preguntas, visuales
from bandeja.esperas import no_cierra
from bandeja.extensiones import SIN_PERSONA
from bandeja.proyecto_nuevo import desde_chat, quitar_chat
from bandeja.store import Doc

RECORTE = 2000  # caracteres de entrada y de resultado por herramienta
INFORME_MAX = 12000  # el informe de un subagente es su respuesta: se guarda más
AGENTES = ("Agent", "Task")
# Un subagente sigue activo mientras su estado sea uno de estos.
EN_MARCHA = frozenset({"running", "async_launched", "pending"})
# task_type de los subagentes en los eventos task_*: el resto son tareas (Bash en segundo plano,
# Monitor…), que solo se enseñan si van en segundo plano.
TAREA_AGENTE = "local_agent"
TAREA_BASH = "local_bash"
# Con el hand-back de Claude Code (2026-11), el subagente entrega su informe llamando a esta
# herramienta y el resultado del Agent solo dice «delivered as a message».
HANDBACK = "SubagentHandback"
AVISO_HANDBACK = "(el informe se ve en la tarjeta del subagente)"
RESUMEN_MAX = 100
TEXTO_MAX = 20000  # por bloque de texto guardado en el run
PASOS_MAX = 400  # pasos guardados por run; el directo los emite todos
PREGUNTA_TITULO_MIN = 20  # si la pregunta es más corta, el título es el párrafo entero
PREGUNTA_TEXTO_MIN = 4  # «¿Ok?» ya es una pregunta; se mide sobre el párrafo entero
BYTES_MAX = 1_000_000  # lo guardado por run; pasado el tope se corta y se marca
AVISO_RECORTE = "\n… (historial recortado: este run superó 1 MB de pasos guardados)"
# La línea de cada imagen de `imaginar`: «1. (visual <id>) <ruta> · 12 s».
_NUMERO_IMAGEN = re.compile(r"^(\d+)\. \(visual ([0-9a-f]{32})\)", re.MULTILINE)
_SEGUNDOS_IMAGEN = re.compile(r"\(visual ([0-9a-f]{32})\)[^\n]* · (\d+) s$", re.MULTILINE)

# Campo que resume cada herramienta conocida de Claude Code.
_CAMPO = {
    "Read": "file_path",
    "Write": "file_path",
    "Edit": "file_path",
    "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path",
    "Glob": "pattern",
    "WebFetch": "url",
    "WebSearch": "query",
    "Skill": "skill",
    "LS": "path",
}
_RUTA = {"file_path", "notebook_path", "path"}


def _corta(texto: str, maximo: int) -> str:
    return texto if len(texto) <= maximo else texto[: maximo - 1] + "…"


def _recorta(texto: str, maximo: int = RECORTE) -> str:
    if len(texto) <= maximo:
        return texto
    return i18n.t("{0}\n… (recortado: {1} caracteres en total)").format(texto[:maximo], len(texto))


def _ahora() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _entero(valor: Any) -> int | None:
    return valor if isinstance(valor, int) and not isinstance(valor, bool) else None


def _ruta(valor: str, cwd: str) -> str:
    base = cwd.rstrip("/") + "/"
    return valor[len(base) :] if cwd and valor.startswith(base) else valor


def resumen(nombre: str, entrada_: Any, cwd: str) -> str:
    """Resumen de una línea de la entrada de una herramienta."""
    if not isinstance(entrada_, dict):
        return ""
    texto = ""
    campo = _CAMPO.get(nombre)
    if campo and isinstance(entrada_.get(campo), str):
        texto = entrada_[campo]
        if campo in _RUTA:
            texto = _ruta(texto, cwd)
    elif nombre == "Bash" and isinstance(entrada_.get("command"), str):
        lineas = entrada_["command"].strip().splitlines()
        texto = lineas[0] if lineas else ""
    elif nombre == "Grep" and isinstance(entrada_.get("pattern"), str):
        texto = f'"{entrada_["pattern"]}"'
        if isinstance(entrada_.get("path"), str):
            texto += f" en {_ruta(entrada_['path'], cwd)}"
    elif nombre in ("Task", "Agent"):
        texto = str(entrada_.get("description") or entrada_.get("subagent_type") or "")
    elif nombre == "TodoWrite" and isinstance(entrada_.get("todos"), list):
        texto = f"{len(entrada_['todos'])} tareas"
    else:
        texto = next((v for v in entrada_.values() if isinstance(v, str) and v.strip()), "")
        texto = texto.strip().splitlines()[0] if texto.strip() else ""
    return _corta(texto, RESUMEN_MAX)


def entrada(nombre: str, entrada_: Any) -> str:
    """Entrada completa (recortada) que se ve al desplegar la fila."""
    if nombre == "Bash" and isinstance(entrada_, dict) and isinstance(entrada_.get("command"), str):
        return _recorta(entrada_["command"])
    return _recorta(json.dumps(entrada_, ensure_ascii=False, indent=2))


def salida(contenido: Any, maximo: int = RECORTE) -> str:
    """Extracto del resultado de una herramienta (texto o lista de bloques)."""
    if contenido is None:
        return ""
    if isinstance(contenido, str):
        return _recorta(contenido, maximo)
    if isinstance(contenido, list):
        partes = []
        for b in contenido:
            if isinstance(b, dict) and b.get("type") == "text":
                partes.append(str(b.get("text") or ""))
            elif isinstance(b, dict) and b.get("type") == "image":
                partes.append("[imagen]")
            else:
                partes.append(json.dumps(b, ensure_ascii=False))
        return _recorta("\n".join(partes), maximo)
    return _recorta(json.dumps(contenido, ensure_ascii=False), maximo)


def ficha_agente(entrada_: Any, inicio: str | None = None) -> dict[str, Any]:
    """Lo que se ve de un subagente al lanzarlo: tipo, encargo, modelo pedido, estado y desde
    cuándo (`inicio`, la hora del evento)."""
    e = entrada_ if isinstance(entrada_, dict) else {}
    return {
        "type": str(e.get("subagent_type") or "general-purpose"),
        "description": _corta(str(e.get("description") or ""), RESUMEN_MAX),
        "model": str(e["model"]) if e.get("model") else None,
        "background": bool(e.get("run_in_background")),
        "status": "running",
        "startedAt": inicio or _ahora(),
    }


def _poner_origen(ficha: dict[str, Any], vid: Any, texto: str) -> None:
    """El origen de la imagen (generada, captura o dibujo) que da la respuesta de la
    herramienta; manda sobre lo que se declaró al llamarla."""
    if not isinstance(vid, str):
        return
    for linea_id, origen, modelo in preguntas.ORIGEN_EN_RESPUESTA.findall(texto):
        if linea_id == vid:
            ficha["origen"] = origen
            if modelo:
                ficha["modelo"] = modelo


EtiquetaPersona = Callable[[str | None], str]


def sin_etiqueta(_valor: str | None) -> str:
    """Sin extensión que sepa quién es quién, el autor de una respuesta es «Claude»."""
    return SIN_PERSONA


def etiqueta_skill(valor: str | None) -> str | None:
    """`plugin:cpo-diseno` → `cpo-diseno`; None si no hay."""
    skill = (valor or "").rsplit(":", 1)[-1].strip()
    return skill or None


def autor(etiqueta: EtiquetaPersona, persona: str | None, skill: str | None) -> dict[str, Any]:
    """El autor de lo que se enseña tal como se guarda: persona (nunca vacía) y skill (o None)."""
    return {"persona": etiqueta(persona), "skill": etiqueta_skill(skill)}


class Pasos:
    """Acumula el hilo de un run y devuelve, por cada trozo, los eventos que hay que emitir."""

    def __init__(
        self, cwd: str, persona: str | None = None, etiqueta: EtiquetaPersona | None = None
    ) -> None:
        self.cwd = cwd
        # Quién trabaja en la sesión: de ahí sale el «cuenta para» de lo que se enseña.
        self.persona = persona
        self._etiqueta = etiqueta or sin_etiqueta
        self._skills: dict[str, str] = {}  # tool_use_id del padre ("" = hilo principal) → su skill
        self._pasos: list[dict[str, Any]] = []
        self._herramientas: dict[str, dict[str, Any]] = {}
        self._proyectos: dict[str, dict[str, Any]] = {}  # tool_use_id → el proyecto que se pide
        self._tareas: dict[str, str] = {}  # task_id del subagente → tool_use_id de su Agent
        self._fondo: dict[str, dict[str, Any]] = {}  # task_id → tarea en segundo plano
        self._otras: dict[str, dict[str, Any]] = {}  # task_id → tarea en primer plano, por si pasa
        self._bytes = 0
        self._lleno = False
        self._hora: str | None = None  # la del evento que se está leyendo
        # Solo nombres y recuentos de lo usado en este run (telemetría opt-in): nunca su entrada.
        self._n_herramientas: dict[str, int] = {}
        self._n_skills: dict[str, int] = {}

    def hora(self, ev: dict[str, Any]) -> None:
        """La hora a la que Claude escribió este evento. Al releer el log tras un reinicio, la del
        reloj es la de la relectura: con ella, los tramos de los subagentes saldrían movidos."""
        valor = ev.get("timestamp") or ev.get("written_at")
        self._hora = None
        if isinstance(valor, str):
            with contextlib.suppress(ValueError):
                if datetime.fromisoformat(valor.replace("Z", "+00:00")).tzinfo is not None:
                    self._hora = valor

    def _cerrar_tramo(self, agente: dict[str, Any]) -> None:
        """Cuándo acabó: la primera vez que deja de estar en marcha. Si se retoma, se borra."""
        if agente.get("status") in EN_MARCHA:
            agente.pop("endedAt", None)
        elif not agente.get("endedAt"):
            agente["endedAt"] = self._hora or _ahora()

    def conteo(self) -> tuple[dict[str, int], dict[str, int]]:
        """Veces que este run usó cada herramienta y cada skill (solo nombres)."""
        return dict(self._n_herramientas), dict(self._n_skills)

    def _cabe(self, *textos: str) -> bool:
        """Suma lo que se va a guardar; si no cabe, cierra el historial con un aviso."""
        if self._lleno:
            return False
        n = sum(len(t.encode()) for t in textos) + 80  # 80: claves y comillas del JSON
        if self._bytes + n > BYTES_MAX:
            self._lleno = True
            self._pasos.append({"type": "text", "text": i18n.t(AVISO_RECORTE)})
            return False
        self._bytes += n
        return True

    def texto(self, delta: str, parent: str | None = None) -> list[dict[str, Any]]:
        if parent or not delta:
            return []  # el texto de un subagente no es del hilo principal
        ev = [{"type": "text", "delta": delta}]
        if not self._cabe(delta):
            return ev
        ultimo = self._pasos[-1] if self._pasos else None
        if ultimo is not None and ultimo["type"] == "text":
            if len(ultimo["text"]) < TEXTO_MAX:
                ultimo["text"] = (ultimo["text"] + delta)[:TEXTO_MAX]
        elif len(self._pasos) < PASOS_MAX:
            self._pasos.append({"type": "text", "text": delta[:TEXTO_MAX]})
        return ev

    def herramienta(
        self, bloque: dict[str, Any], parent: str | None = None
    ) -> list[dict[str, Any]]:
        if bloque.get("id") and str(bloque["id"]) in self._herramientas:
            return []  # el mismo tool_use repetido (p. ej. un mensaje reenviado): una sola fila
        nombre = str(bloque.get("name") or "?")
        entrada_ = bloque.get("input")
        self._n_herramientas[nombre] = self._n_herramientas.get(nombre, 0) + 1
        if nombre == "Skill" and isinstance(entrada_, dict) and entrada_.get("skill"):
            skill = str(entrada_["skill"])
            self._n_skills[skill] = self._n_skills.get(skill, 0) + 1
        ev: dict[str, Any] = {
            "type": "tool",
            "id": str(bloque.get("id") or ""),
            "name": nombre,
            "summary": resumen(nombre, entrada_, self.cwd),
            "input": entrada(nombre, entrada_),
            "parent": parent,
        }
        if nombre in AGENTES:  # su tarjeta se ve aunque el detalle esté apagado
            ev["agent"] = ficha_agente(entrada_, self._hora)
        if nombre == "Skill" and isinstance(entrada_, dict) and entrada_.get("skill"):
            self._skills[parent or ""] = str(entrada_["skill"])
        extra: list[str] = []
        direcciones = False  # `imaginar` con `prompts`: cada imagen, el número de su dirección
        if nombre == preguntas.NOMBRE_COMPLETO and not parent:
            # Una pregunta válida sale como tarjeta con botones, no como fila. Las
            # imágenes de sus opciones llegan con el resultado: aquí, sin la ruta.
            with contextlib.suppress(preguntas.PreguntaInvalida):
                # La tarjeta es la que valida el servidor MCP (con contexto y acortando lo que se
                # pasa por poco); sin contexto, una pregunta antigua se pinta como siempre.
                try:
                    validadas = preguntas.validar(entrada_, exigir_contexto=True, avisos=[])
                except preguntas.PreguntaInvalida:
                    validadas = preguntas.validar(entrada_, avisos=[])
                ev["pregunta"] = preguntas.para_web(validadas)
                ev["summary"] = _corta(ev["pregunta"][0]["question"], RESUMEN_MAX)
                extra.append(json.dumps(ev["pregunta"], ensure_ascii=False))
        if nombre == pedir_permiso.NOMBRE_COMPLETO and not parent:
            # Una petición de permiso válida sale como pregunta con tres botones fijos y
            # el `permiso` que la respuesta concede; el servidor MCP la rechaza si no vale.
            with contextlib.suppress(pedir_permiso.PermisoInvalido):
                ev["pregunta"] = pedir_permiso.pregunta_web(entrada_)
                ev["summary"] = _corta(ev["pregunta"][0]["question"], RESUMEN_MAX)
                extra.append(json.dumps(ev["pregunta"], ensure_ascii=False))
        if nombre == bloqueo_pc.NOMBRE_COMPLETO and not parent:
            # «Acción en tu PC»: lo que solo el usuario puede hacer en su PC, como pregunta
            # con dos botones fijos y el sello propio; el servidor MCP la rechaza si no vale.
            with contextlib.suppress(bloqueo_pc.BloqueoInvalido):
                ev["pregunta"] = bloqueo_pc.pregunta_web(entrada_)
                ev["summary"] = _corta(ev["pregunta"][0]["question"], RESUMEN_MAX)
                extra.append(json.dumps(ev["pregunta"], ensure_ascii=False))
        if nombre == visuales.NOMBRE_COMPLETO:
            # Lo que Claude enseña sale como tarjeta visual (también el de un subagente).
            with contextlib.suppress(visuales.VisualInvalido):
                ev["visual"] = {
                    **visuales.ficha(visuales.validar(entrada_)),
                    "autor": self._autor(parent),
                }
                ev["summary"] = ev["visual"]["titulo"]
                extra.append(json.dumps(ev["visual"], ensure_ascii=False))
        if nombre == imaginar.NOMBRE_COMPLETO:
            # Una tarjeta por imagen pedida; los ids llegan con el resultado.
            with contextlib.suppress(imaginar.ImaginarInvalido):
                validado = imaginar.validar(entrada_)
                direcciones = len(validado["prompts"]) > 1
                autor = self._autor(parent)
                ev["visuales"] = [{**f, "autor": autor} for f in imaginar.fichas(validado)]
                ev["summary"] = validado["titulo"]
                extra.append(json.dumps(ev["visuales"], ensure_ascii=False))
        if nombre == desde_chat.NOMBRE_COMPLETO:
            with contextlib.suppress(ValueError):
                datos = desde_chat.validar(entrada_)
                ev["summary"] = datos["nombre"]
                self._proyectos[ev["id"]] = datos
        if nombre == quitar_chat.NOMBRE_COMPLETO:
            with contextlib.suppress(ValueError):
                ev["summary"] = _corta(quitar_chat.validar(entrada_)["proyecto"], RESUMEN_MAX)
        padre = self._herramientas.get(parent or "")
        if nombre == HANDBACK and padre is not None and "agent" in padre:
            ev["input"] = i18n.t(
                AVISO_HANDBACK
            )  # el informe se guarda una vez, en la tarjeta del agente
        paso = dict(ev)  # el paso guardado lleva además output e isError al llegar el resultado
        for clave in ("agent", "visual"):  # el directo emite una foto: lo que cambie, en su evento
            if clave in ev:
                paso[clave] = dict(ev[clave])
        for clave in ("pregunta", "visuales"):  # listas anidadas: los ids llegan después
            if clave in ev:
                paso[clave] = copy.deepcopy(ev[clave])
        if direcciones:
            paso["direcciones"] = True
        if ev["id"]:
            self._herramientas[ev["id"]] = paso
        if len(self._pasos) < PASOS_MAX and self._cabe(
            ev["name"], ev["summary"], ev["input"], *extra
        ):
            self._pasos.append(paso)
        return [ev, *self._informe(nombre, entrada_, parent)]

    def autor_turno(self) -> dict[str, Any]:
        """Persona y skill de la respuesta de este run (la última skill del hilo principal)."""
        return autor(self._etiqueta, self.persona, _skill_del_turno(self._pasos))

    def _autor(self, parent: str | None) -> dict[str, Any]:
        """Quién produjo lo que se enseña, del registro del run y no del texto de Claude: la
        persona del subagente que lo mostró (o la de la sesión) y la última skill que cargó
        quien lo mostró."""
        padre = self._herramientas.get(parent or "")
        tipo = (padre or {}).get("agent", {}).get("type") if padre else None
        persona = self._etiqueta(tipo)
        if persona == SIN_PERSONA:
            persona = self._etiqueta(self.persona)
        return {"persona": persona, "skill": etiqueta_skill(self._skills.get(parent or ""))}

    def _informe(self, nombre: str, entrada_: Any, parent: str | None) -> list[dict[str, Any]]:
        padre = self._herramientas.get(parent or "")
        agente = padre.get("agent") if padre else None
        if nombre != HANDBACK or agente is None or not isinstance(entrada_, dict):
            return []
        mensaje = entrada_.get("message")
        if not isinstance(mensaje, str) or not mensaje.strip():
            return []
        informe = _recorta(mensaje, INFORME_MAX)
        if self._cabe(informe):  # guardarlo cuenta en el tope del run; el directo lo lleva siempre
            agente["report"] = informe
        return [{"type": "agent", "id": parent, "agent": {**agente, "report": informe}}]

    def resultado(self, bloque: dict[str, Any], meta: Any = None) -> list[dict[str, Any]]:
        """`meta` es el `tool_use_result` del stream-json: en un subagente, su informe y cifras."""
        tid = str(bloque.get("tool_use_id") or "")
        paso = self._herramientas.get(tid)
        if paso is None:
            return []
        agente = paso.get("agent")
        meta = meta if isinstance(meta, dict) and agente is not None else None
        if agente is not None and agente.get("report"):
            texto = str(agente["report"])  # ya llegó con el hand-back
        elif meta is not None and meta.get("status") == "async_launched":
            texto = ""  # «Async agent launched…» no es el informe: llega con task_notification
        elif meta is not None and meta.get("content"):
            # El tool_result de un subagente envuelve su informe («[Subagent hand-back]…»).
            texto = salida(meta["content"], INFORME_MAX)
        else:
            texto = salida(bloque.get("content"), INFORME_MAX if agente is not None else RECORTE)
        error = bool(bloque.get("is_error"))
        ev: dict[str, Any] = {"type": "tool_result", "id": tid, "output": texto, "isError": error}
        if agente is not None:
            cambios: dict[str, Any] = {"status": "failed" if error else "completed"}
            if meta is not None:
                cambios.update(
                    {
                        "status": str(meta.get("status") or cambios["status"]),
                        "model": meta.get("resolvedModel") or agente.get("model"),
                        "tokens": _entero(meta.get("totalTokens")),
                        "tools": _entero(meta.get("totalToolUseCount")),
                        "ms": _entero(meta.get("totalDurationMs")),
                    }
                )
                if meta.get("agentId"):
                    self._tareas[str(meta["agentId"])] = tid
            agente.update({k: v for k, v in cambios.items() if v is not None})
            self._cerrar_tramo(agente)
            ev["agent"] = dict(agente)
        visual = self._visual(paso, texto, error)
        if visual is not None:
            ev["visual"] = visual
        varios = self._visuales(paso, texto, error)
        if varios is not None:
            ev["visuales"] = varios
        con_id = "visuales" in ev or ev.get("visual", {}).get("clase") not in (None, "url")
        if con_id and not any(p is paso for p in self._pasos):
            self._sumar_tardio(paso)  # un enlace no lo necesita: ya está entero en su run
        if paso.get("pregunta"):
            if error:
                # Una imagen que no se pudo copiar: el modelo la corrige y vuelve a
                # preguntar. Esta deja de ser tarjeta (ni en el hilo ni en la bandeja).
                del paso["pregunta"]
                ev["preguntaFallida"] = True
            elif preguntas.poner_imagenes(paso["pregunta"], texto):
                ev["pregunta"] = copy.deepcopy(paso["pregunta"])
        if tid in self._proyectos and not error:
            self._proyecto(paso, ev, texto)
        ensenada = paso.get("name") == plataforma_mcp.NOMBRE_ENSENAR and not error
        if ensenada and (
            ficha := plataforma_mcp.ficha_ensenada(salida(bloque.get("content"), INFORME_MAX))
        ):
            self._poner(paso, ev, "carta", ficha)
        quita = paso.get("name") == quitar_chat.NOMBRE_COMPLETO and not error
        if quita and (tarjeta := quitar_chat.pregunta(texto)):
            self._poner(paso, ev, "pregunta", [tarjeta])
        # Con el informe ya en la ficha del agente, no se guarda dos veces.
        guardar = "" if agente is not None and agente.get("report") else texto
        if self._cabe(guardar):
            paso["output"] = guardar
            paso["isError"] = error
        return [ev]

    def _proyecto(self, paso: dict[str, Any], ev: dict[str, Any], texto: str) -> None:
        """`crear_proyecto` deja una tarjeta: el proyecto creado, o la pregunta que lo confirma con
        los datos que de verdad se van a usar."""
        valor: Any
        if ficha := desde_chat.creado(texto):
            clave, valor = "proyecto", ficha
        elif accion := desde_chat.por_confirmar(texto):
            clave, valor = "pregunta", [desde_chat.pregunta(self._proyectos[ev["id"]], accion)]
        else:
            return
        self._poner(paso, ev, clave, valor)

    def _poner(self, paso: dict[str, Any], ev: dict[str, Any], clave: str, valor: Any) -> None:
        """La tarjeta que llega con el resultado, en el paso guardado y en el directo."""
        paso[clave] = valor
        ev[clave] = copy.deepcopy(valor)
        if not any(p is paso for p in self._pasos):
            self._sumar_tardio(paso)
        else:
            self._cabe(json.dumps(valor, ensure_ascii=False))

    def _sumar_tardio(self, paso: dict[str, Any]) -> None:
        """El resultado de `mostrar`, `imaginar` o `crear_proyecto` llegó después de que un mensaje
        del usuario cortara el run en el que empezó (`cortar`): ese run ya se guardó sin él. La
        tarjeta se añade al run en curso, para que no se pierda del historial."""
        if len(self._pasos) >= PASOS_MAX:
            return
        tarjeta = ("visual", "visuales", "proyecto", "pregunta", "carta")
        extra = json.dumps([paso[c] for c in tarjeta if c in paso], ensure_ascii=False)
        if self._cabe(str(paso["name"]), str(paso["summary"]), str(paso["input"]), extra):
            self._pasos.append(paso)

    @staticmethod
    def _visual(paso: dict[str, Any], texto: str, error: bool) -> dict[str, Any] | None:
        """El visual ya mostrado: con el id del almacén que da la respuesta de `mostrar` (un
        enlace no lo necesita). Sin él o con error, la web enseña el motivo."""
        visual = paso.get("visual")
        if not isinstance(visual, dict) or error:
            return None
        if visual.get("clase") != "url":
            m = visuales.ID_EN_RESPUESTA.search(texto)
            if m is None:
                return None
            visual["id"] = m.group(1)
        _poner_origen(visual, visual.get("id"), texto)
        for vid, pasos, partes, capturas in visuales.RECORRIDO_EN_RESPUESTA.findall(texto):
            if vid == visual.get("id"):
                visual["recorrido"] = {
                    "pasos": int(pasos),
                    "partes": int(partes),
                    "capturas": capturas.split(","),
                }
        pide = visuales.PIDE_NOTA_EN_RESPUESTA.search(texto)
        if pide is not None:  # La herramienta aceptó la petición de nota (cumple la regla)
            visual["pideNota"] = pide.group(1)
        return dict(visual)

    @staticmethod
    def _visuales(paso: dict[str, Any], texto: str, error: bool) -> list[dict[str, Any]] | None:
        """Las imágenes de `imaginar`, en orden, con el id que da su respuesta."""
        fichas = paso.get("visuales")
        if not isinstance(fichas, list) or error:
            return None
        ids = visuales.ID_EN_RESPUESTA.findall(texto)
        if not ids:
            return None
        # Los segundos de cada imagen, al final de su línea («… · 12 s»).
        segundos = dict(_SEGUNDOS_IMAGEN.findall(texto))
        numeradas = [(int(n), vid) for n, vid in _NUMERO_IMAGEN.findall(texto)]
        if paso.get("direcciones") and numeradas:
            # Con `prompts`, la línea «3.» es la tarjeta de la dirección 3, aunque cayera la 2.
            reales = []
            for n, vid in numeradas:
                if 1 <= n <= len(fichas):
                    fichas[n - 1]["id"] = vid
                    reales.append(fichas[n - 1])
        else:
            # `n` es un máximo para el proveedor: si dio menos, solo esas, sobre las reales.
            reales = fichas[: len(ids)]
            base = paso.get("summary")
            for i, (ficha, vid) in enumerate(zip(reales, ids, strict=False), 1):
                ficha["id"] = vid
                if len(reales) < len(fichas) and isinstance(base, str) and base:
                    ficha["titulo"] = imaginar.titulo_de(base, i, len(reales))
        for ficha in reales:
            if ficha.get("id") in segundos:
                ficha["nota"] = imaginar.nota(float(segundos[ficha["id"]]))
            _poner_origen(ficha, ficha.get("id"), texto)
        paso["visuales"] = reales
        return [dict(f) for f in reales]

    def tarea(self, ev: dict[str, Any]) -> list[dict[str, Any]]:
        """Eventos `system` task_* de un subagente: en qué está, tokens, herramientas y tiempo."""
        task_id = str(ev.get("task_id") or "")
        # Primero por tarea: al retomarlo, `tool_use_id` es el del SendMessage y no el de su Agent.
        tid = self._tareas.get(task_id) or str(ev.get("tool_use_id") or "")
        paso = self._herramientas.get(tid)
        agente = paso.get("agent") if paso else None
        if agente is None:
            return self._tarea_fondo(ev, task_id)
        if task_id:
            self._tareas[task_id] = tid
        tipo = ev.get("subtype")
        bruto = ev.get("usage")
        usage: dict[str, Any] = bruto if isinstance(bruto, dict) else {}
        cambios: dict[str, Any] = {
            "tokens": _entero(usage.get("total_tokens")),
            "tools": _entero(usage.get("tool_uses")),
            "ms": _entero(usage.get("duration_ms")),
        }
        if tipo == "task_progress" and ev.get("description"):
            cambios["activity"] = _corta(str(ev["description"]), RESUMEN_MAX)
        elif tipo == "task_notification":
            cambios["status"] = ev.get("status")
            resumen_ = _corta(str(ev.get("summary") or ""), RECORTE)
            if resumen_ and not agente.get("report") and self._cabe(resumen_):
                cambios["summary"] = resumen_
        elif tipo == "task_updated" and isinstance(ev.get("patch"), dict):
            cambios["status"] = ev["patch"].get("status")
        elif tipo == "task_started" and agente.get("status") not in EN_MARCHA:
            cambios["status"] = "running"  # retomado (SendMessage) tras acabar
        agente.update({k: v for k, v in cambios.items() if v is not None})
        self._cerrar_tramo(agente)
        return [{"type": "agent", "id": tid, "agent": dict(agente)}]

    def _tarea_fondo(self, ev: dict[str, Any], task_id: str) -> list[dict[str, Any]]:
        """Una tarea que no es un subagente (Bash en segundo plano, Monitor…): sale en el mapa de
        subagentes. Las de primer plano (cada Bash normal) no se enseñan."""
        if not task_id:
            return []
        tipo = ev.get("subtype")
        tarea = self._fondo.get(task_id) or self._otras.get(task_id)
        if tipo == "task_started" and tarea is None:
            clase = str(ev.get("task_type") or "")
            if clase == TAREA_AGENTE:
                return []  # un subagente cuyo Agent no vimos: no es una tarea
            tarea = {
                "type": "fondo",
                "id": task_id,
                "kind": clase or "tarea",
                "description": _corta(str(ev.get("description") or ""), RESUMEN_MAX),
                "parent": str(ev.get("tool_use_id") or "") or None,
                "status": "running",
                "startedAt": self._hora or _ahora(),
            }
            if ev.get("is_backgrounded") or clase != TAREA_BASH:
                return self._mostrar(tarea)
            self._otras[task_id] = tarea
            return []
        if tarea is None:
            return []
        bruto = ev.get("patch") if tipo == "task_updated" else ev
        cambios: dict[str, Any] = bruto if isinstance(bruto, dict) else {}
        if cambios.get("status"):
            tarea["status"] = str(cambios["status"])
        if isinstance(cambios.get("end_time"), (int, float)) and tarea.get("startedAt"):
            inicio = datetime.fromisoformat(str(tarea["startedAt"]).replace("Z", "+00:00"))
            ms = int(cambios["end_time"] - inicio.timestamp() * 1000)
            # Sin la hora del evento (log antiguo), al releerlo `startedAt` es el de la relectura.
            if ms >= 0:
                tarea["ms"] = ms
        if task_id in self._otras:  # una de primer plano que pasó a segundo plano
            if not cambios.get("is_backgrounded"):
                if tarea["status"] not in EN_MARCHA:
                    del self._otras[task_id]  # acabó en primer plano: ya no hace falta
                return []
            return self._mostrar(self._otras.pop(task_id))
        return [{"type": "fondo", "id": task_id, "tarea": dict(tarea)}]

    def _mostrar(self, tarea: dict[str, Any]) -> list[dict[str, Any]]:
        self._fondo[tarea["id"]] = tarea
        if len(self._pasos) < PASOS_MAX and self._cabe(tarea["description"]):
            self._pasos.append(tarea)
        return [{"type": "fondo", "id": tarea["id"], "tarea": dict(tarea)}]

    def activos(self) -> int:
        """Subagentes en marcha en este run, a cualquier profundidad."""
        return sum(
            1
            for p in self._herramientas.values()
            if isinstance(p.get("agent"), dict) and p["agent"].get("status") in EN_MARCHA
        )

    def lista(self) -> list[dict[str, Any]]:
        return [dict(p) for p in self._pasos]

    def cortar(self) -> Pasos:
        """Lo hecho hasta aquí, para cerrar su run; este sigue con el run siguiente del
        mismo proceso (con sus herramientas y subagentes, que pueden acabar después)."""
        hecho = Pasos(self.cwd, self.persona, self._etiqueta)
        hecho._pasos, self._pasos = self._pasos, []
        hecho._n_herramientas, self._n_herramientas = self._n_herramientas, {}
        hecho._n_skills, self._n_skills = self._n_skills, {}
        self._bytes, self._lleno = 0, False
        return hecho

    def accion_en_texto(self, run_id: str) -> str | None:
        """Si el turno acabó pidiendo al usuario un paso en su equipo solo con palabras («Pega esto
        en tu terminal»), lo añade como «Acción en tu PC» para que salga en el Feed. Devuelve el id
        del paso, o None si no pide nada o ya lo pidió con su herramienta (o con un permiso). Va
        después de `pregunta_en_texto`: un mensaje puede pedir un paso y además preguntar."""
        if not self._pasos or any(
            q.get("bloqueoPc") is True or q.get("permiso")
            for p in self._pasos
            if not p.get("isError")  # una llamada rechazada no dejó tarjeta que valga
            for q in p.get("pregunta") or []
        ):
            return None
        ultimo: dict[str, Any] = next(
            (p for p in reversed(self._pasos) if not p.get("enTexto")), {}
        )
        if ultimo.get("type") != "text" or not isinstance(ultimo.get("text"), str):
            return None
        entrada = bloqueo_pc.desde_texto(ultimo["text"])
        if entrada is None:
            return None
        paso_id = f"texto-pc-{run_id}"
        self._pasos.append(
            {
                "type": "tool",
                "id": paso_id,
                "name": bloqueo_pc.NOMBRE_COMPLETO,
                "summary": _corta(entrada["accion"], RESUMEN_MAX),
                "input": "",
                "parent": None,
                "pregunta": [bloqueo_pc.pregunta(entrada)],
                "enTexto": True,  # la escribió el modelo en texto: no pasó por la herramienta
            }
        )
        return paso_id

    def pregunta_en_texto(self, run_id: str) -> str | None:
        """Si el turno acabó con una pregunta al usuario escrita en texto plano (sin la herramienta
        de preguntas), la añade como tarjeta con respuestas (`_opciones_de_texto`) para que llegue
        también al mazo y su respuesta vuelva a la conversación. Devuelve el id del paso, o None si
        no hay pregunta.

        Solo cuenta el último párrafo del último texto, desde su último «¿», y si acaba en «?».
        Una pregunta con botones, de permiso o de bloqueo ya enviada la deja como está."""
        if self.ultima_pregunta() is not None or not self._pasos:
            return None
        if any(
            p.get("visuales") or (p.get("visual") and p["visual"].get("para") != "prueba")
            for p in self._pasos
            if not p.get("isError")  # una llamada rechazada no enseñó nada
        ):
            return (
                None  # el bucle visual ya tiene su carta («Por juzgar»): no la sustituye un aviso
            )
        ultimo = self._pasos[-1]
        if ultimo.get("type") != "text" or not isinstance(ultimo.get("text"), str):
            return None
        parrafo = ultimo["text"].strip().split("\n\n")[-1].strip()
        # Solo se quita el formato: una pregunta citada o entre paréntesis al final no cuenta.
        texto = parrafo.strip(" \t*_")
        if not texto.endswith("?") or len(texto) < PREGUNTA_TEXTO_MIN:
            return None
        if "¿" in texto:
            desde = texto[texto.rindex("¿") :]
            texto = desde if len(desde) >= PREGUNTA_TITULO_MIN else texto  # corta: va el párrafo
        texto = " ".join(texto.split())
        paso_id = f"texto-{run_id}"
        pregunta = [
            {
                "question": _corta(texto, preguntas.TITULO_MAX),
                "header": "Pregunta",
                "multiSelect": False,
                "options": _opciones_de_texto(texto),
            }
        ]
        self._pasos.append(
            {
                "type": "tool",
                "id": paso_id,
                "name": preguntas.NOMBRE_COMPLETO,
                "summary": _corta(texto, RESUMEN_MAX),
                "input": "",
                "parent": None,
                "pregunta": pregunta,
                "enTexto": True,  # la escribió el modelo en texto: no pasó por la herramienta
            }
        )
        return paso_id

    def preguntas(self) -> list[str]:
        """Los `tool_use_id` de todas las preguntas con botones del hilo principal, en orden y sin
        repetir: una conversación puede dejar varias sin contestar."""
        ids: list[str] = []
        for paso in self._pasos:
            pid = paso.get("id")
            if paso.get("pregunta") and pid and str(pid) not in ids:
                ids.append(str(pid))
        return ids

    def ultima_pregunta(self) -> str | None:
        """El `tool_use_id` de la última pregunta con botones del hilo principal."""
        for paso in reversed(self._pasos):
            if paso.get("pregunta") and paso.get("id"):
                return str(paso["id"])
        return None


# Empieza por un interrogativo («¿Qué…?», «¿A cuál…?», «Which…?»): no se contesta con sí o no.
_ABIERTA = re.compile(
    r"^¿?\s*(?:(?:y|a|con|de|en|para|por|entonces)\s+){0,2}"
    r"(?:qué|cuál(?:es)?|cómo|cuándo|a?dónde|quién(?:es)?|cuánt[oa]s?|"
    r"what|which|how|when|where|who|why)\b",
    re.IGNORECASE,
)
# Da a elegir («¿Lo hago o espero?»); «¿… o no?» sigue siendo de sí o no.
_ALTERNATIVA = re.compile(r"\s(?:o|u|or)\s(?!(?:no|not)\b)", re.IGNORECASE)


def _opciones_de_texto(texto: str) -> list[dict[str, str]]:
    """Las respuestas de una pregunta escrita en texto. «Sí / No» solo si se puede contestar así;
    si pide un dato o da a elegir, se deja en manos de Claude o se para. Con otra respuesta, el
    usuario la escribe («Otra…», que ya trae toda pregunta)."""
    # La última frase: desde su «¿» o, en inglés, desde el último punto.
    desde = texto.rfind("¿")
    frase = texto[desde:] if desde >= 0 else re.split(r"(?<=[.!?:])\s+", texto)[-1]
    if _ABIERTA.match(frase) or _ALTERNATIVA.search(frase):
        opciones = (
            (i18n.t("Lo que recomiendes"), i18n.t("Claude sigue con lo que él recomienda")),
            (i18n.t("Ahora no"), i18n.t("Claude lo deja como está")),
        )
    else:
        opciones = (
            (i18n.t("Sí"), i18n.t("Claude sigue con lo que propone")),
            (i18n.t("No"), i18n.t("Claude no lo hace")),
        )
    return [{"label": label, "description": efecto} for label, efecto in opciones]


def _skill_del_turno(pasos: Sequence[Any]) -> str | None:
    """La última skill que cargó el hilo principal del turno (no un subagente), si cargó alguna."""
    for p in reversed(pasos):
        if isinstance(p, dict) and p.get("name") == "Skill" and not p.get("parent"):
            return str(p.get("summary") or "") or None
    return None


def mensajes(
    runs: Sequence[Doc], persona: str | None = None, etiqueta: EtiquetaPersona | None = None
) -> list[dict[str, Any]]:
    """Historial de una sesión: un turno por run, en orden, con sus pasos.

    `persona` es quien trabaja la sesión; cada turno lleva su `autor` (persona y skill) para que
    el usuario pueda valorar la respuesta.

    Los runs antiguos no tienen `steps`: su resultado se ve como un bloque de texto.
    """
    out = []
    for doc in sorted(runs, key=lambda d: str(d["data"].get("createdAt") or "")):
        r = doc["data"]
        pasos = r.get("steps")
        if not isinstance(pasos, list):
            pasos = [{"type": "text", "text": str(r["result"])}] if r.get("result") else []
        out.append(
            {
                "run": doc["id"],
                "status": r.get("status"),
                # Un mensaje con solo adjuntos tiene `display` vacío: no se sustituye por el prompt.
                "texto": r["display"] if r.get("display") is not None else r.get("prompt") or "",
                "prompt": r.get("prompt") or "",
                "createdAt": r.get("createdAt"),
                "endedAt": r.get("endedAt"),
                "seconds": r.get("seconds"),
                "tokens": r.get("tokens"),
                "error": r.get("error"),
                "steps": pasos,
                "autor": r.get("autor")
                or autor(etiqueta or sin_etiqueta, persona, _skill_del_turno(pasos)),
                "adjuntos": r.get("adjuntos") or [],
                # Este mensaje contesta a la pregunta con botones `respondeA`.
                "respondeA": r.get("respondeA"),
                # las demás preguntas de un grupo que este mensaje también contesta.
                "tambienRespondeA": r.get("tambienRespondeA") or [],
                "respuestas": r.get("respuestas"),
                # Sigue sola tras un corte: no cierra las preguntas sin contestar.
                "sola": no_cierra(r),
                # Automática que cargó skills de estos plugins.
                "skillsPlugins": r.get("skillsPlugins") or [],
                # Ya está dentro del `claude` en marcha; lo lee enseguida.
                "inyectado": bool(r.get("inyectado")),
                # Tareas de fondo que se cortaron al cerrar y el mensaje para reanudarlas.
                "cortadas": r.get("cortadas") or [],
                "reanudar": r.get("reanudar"),
                # Un modelo cayó a mitad: con cuál seguir, con un toque.
                **({"seguir": r["seguir"]} if r.get("seguir") else {}),
                **({"limite": r["limite"]} if r.get("limite") else {}),
                # Espera una plaza del tope global de runs (se explica).
                "esperaPlaza": r.get("esperaPlaza") if r.get("status") == "queued" else None,
                "esperaMotor": r.get("esperaMotor") if r.get("status") == "queued" else None,
            }
        )
    return out
