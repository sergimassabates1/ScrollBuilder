"""El registro de llamadas: cada turno con lo dicho, lo que decidió el decisor
(acción, motor, confianza, ruta, ms), su valoración «bien»/«mal» y la exportación a JSONL.

Junta tres fuentes en una sola forma de turno, para que la vista y el export no tengan que saber de
dónde viene cada uno:

- una llamada en directo (`eventos`): un turno por cada frase de la persona; la acción es
  la herramienta que llamó la voz (`encargar`, `cambiar_vista`…) o `responder`;
- una llamada antigua por tarjetas (`turnos`): lo que decidió el motor o las reglas;
- la traza del decisor (`decisor_traza`) pedida con el id de esa llamada.

La clave de cada turno (`clave`) es donde se guarda su valoración en `valoraciones` de la llamada:
el índice del evento de la persona (como se guardó siempre), `t<i>` en una llamada por tarjetas y
`d-<id>` en una traza.

Privacidad (PLANTEAMIENTO, «Cuándo se replantea»): una llamada con `tercero: true` no enseña ni
exporta lo dicho; solo qué se decidió, con qué motor y cuánto tardó. Nunca hay audio.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from bandeja import i18n, mazo_preferencias
from bandeja.llamada import gemini, live
from bandeja.llamada.live import COLECCION, es_tercero, latencias, sin_lo_dicho
from bandeja.reunion import contiene
from bandeja.store import Store

TRAZA = "decisor_traza"
CAMPOS_EXPORT = (
    "llamada",
    "turno",
    "at",
    "texto",
    "accion",
    "args",
    "opcion",
    "motor",
    "confianza",
    "ruta",
    "ms",
    "decir",
    "ejecutado",
    "valoracion",
    "motivo",
)
_MINIMO = datetime.min.replace(tzinfo=UTC)


def _instante(valor: Any) -> datetime:
    dt = live.fecha_iso(valor)
    return dt.astimezone(UTC) if dt else _MINIMO


def _valoracion(datos: dict[str, Any], clave: str) -> dict[str, str] | None:
    val = (datos.get("valoraciones") or {}).get(clave)
    if not isinstance(val, dict) or val.get("valor") not in ("bien", "mal"):
        return None
    return {"valor": val["valor"], "comentario": str(val.get("comentario") or "")}


def _fila(**campos: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "clave": "",
        "fuente": "",
        "t": None,
        "at": None,
        "quien": "",
        "texto": None,
        "accion": None,
        "args": None,
        "opcion": None,
        "motor": None,
        "confianza": None,
        "ruta": None,
        "ms": None,
        "decir": None,
        "ejecutado": False,
        "motivo": "",
        "valoracion": None,
        "privada": False,
    }
    base.update(campos)
    if not base["quien"]:
        base["quien"] = live.tipo_usuario()
    return base


def _turnos_live(datos: dict[str, Any]) -> list[dict[str, Any]]:
    eventos = [e for e in (datos.get("eventos") or []) if isinstance(e, dict)]
    inicio = _instante(datos.get("inicio"))
    esperas = latencias(eventos)["turnos"]
    posiciones = [i for i, e in enumerate(eventos) if live.es_turno_usuario(e)]
    filas: list[dict[str, Any]] = []
    for k, i in enumerate(posiciones):
        ev = eventos[i]
        fin = posiciones[k + 1] if k + 1 < len(posiciones) else len(eventos)
        ventana = eventos[i + 1 : fin]
        t = int(ev.get("t") or 0)
        t_sig = int(eventos[fin]["t"] or 0) if fin < len(eventos) else None
        herramientas = [e for e in ventana if e.get("tipo") == "herramienta"]
        # Lo que la voz dice tras un aviso de la Bandeja (`evento_store`) no responde a la persona.
        corte = next((j for j, e in enumerate(ventana) if e.get("tipo") == "evento_store"), None)
        suya = ventana if corte is None else ventana[:corte]
        dijo = " ".join(str(e.get("texto") or "") for e in suya if e.get("tipo") == "ia").strip()
        errores = [
            str(e.get("mensaje") or e.get("texto") or "")
            for e in ventana
            if e.get("tipo") == "error"
        ]
        espera = next(
            (
                w["ms"]
                for w in esperas
                if w["turno_fin"] >= t and (t_sig is None or w["turno_fin"] < t_sig)
            ),
            None,
        )
        primera = herramientas[0] if herramientas else None
        filas.append(
            _fila(
                clave=str(i),
                fuente="live",
                t=t,
                at=(inicio + timedelta(milliseconds=t)).isoformat() if inicio != _MINIMO else None,
                texto=str(ev.get("texto") or ""),
                accion=str(primera.get("nombre") or "herramienta") if primera else "responder",
                args=primera.get("args") if primera else None,
                motor=datos.get("motor") or gemini.MODELO,
                ms=espera if espera is not None else (primera.get("ms") if primera else None),
                decir=dijo or None,
                ejecutado=bool(herramientas)
                and all(h.get("enviada") is not False for h in herramientas),
                motivo="; ".join(errores),
            )
        )
    return filas


def _turnos_tarjetas(datos: dict[str, Any]) -> list[dict[str, Any]]:
    filas: list[dict[str, Any]] = []
    for i, t in enumerate(datos.get("turnos") or []):
        if not isinstance(t, dict) or "texto" not in t:
            continue  # «inicio», «deshacer» y «colgar» no son turnos de la persona
        ms = t.get("ms")
        filas.append(
            _fila(
                clave=f"t{i}",
                fuente="turno",
                at=t.get("at"),
                texto=t.get("texto"),
                accion=t.get("accion"),
                opcion=t.get("opcion"),
                motor=t.get("motor"),
                confianza=t.get("confianza"),
                ruta=t.get("ruta"),
                ms=ms.get("decidir") if isinstance(ms, dict) else ms,
                decir=t.get("decir"),
                ejecutado=bool(t.get("hecho")),
            )
        )
    return filas


def _turnos_traza(store: Store, id: str) -> list[dict[str, Any]]:
    filas: list[dict[str, Any]] = []
    for doc in store.query(TRAZA, [("llamada", "==", id)]):
        d = doc["data"]
        filas.append(
            _fila(
                clave=f"d-{doc['id']}",
                fuente="traza",
                at=d.get("at"),
                quien="sistema" if d.get("tipo") == "evento" else live.tipo_usuario(),
                texto=d.get("texto"),
                accion=d.get("accion"),
                opcion=d.get("opcion"),
                motor=d.get("motor"),
                confianza=d.get("confianza"),
                ruta=d.get("ruta"),
                ms=d.get("ms"),
                decir=d.get("decir"),
                ejecutado=bool(d.get("ejecutado")),
                motivo=str(d.get("motivo") or ""),
            )
        )
    return filas


def turnos(store: Store, id: str) -> list[dict[str, Any]]:
    """Los turnos de una llamada en orden, con decisión y valoración (`KeyError` si no existe)."""
    doc = store.get(COLECCION, id)
    if doc is None:
        raise KeyError(id)
    datos = doc["data"]
    filas = [*_turnos_live(datos), *_turnos_tarjetas(datos), *_turnos_traza(store, id)]
    privada = es_tercero(datos)
    for f in filas:
        f["valoracion"] = _valoracion(datos, f["clave"])
        if privada:
            f.update(texto=None, decir=None, args=None, motivo="", privada=True)
    filas.sort(key=lambda f: _instante(f["at"]))
    return filas


def detalle(store: Store, id: str, data_dir: Path | None = None) -> dict[str, Any]:
    """El detalle más `registro` (los turnos); en un tercero, sin lo dicho ni audio."""
    d = live.detalle(store, id, data_dir)
    d["registro"] = turnos(store, id)
    if es_tercero(d):
        d["transcripcion"] = []
        d["turnos"] = []
        d["eventos"] = [sin_lo_dicho(e) for e in d["eventos"]]
        d["mejoras"] = []
        d["audio"] = False
        d["nota"] = ""
    return d


# Lo que hizo la voz, dicho para quien llamó. Lo que solo consulta no cuenta como hecho.
HECHOS = {
    "encargar": ("encargo", "encargos"),
    "mazo": ("acción en el Feed", "acciones en el Feed"),
    "tarea": ("cambio en tareas", "cambios en tareas"),
    "conversaciones": ("acción en conversaciones", "acciones en conversaciones"),
    "recursos": ("ajuste del equipo", "ajustes del equipo"),
    "integraciones": ("acción en integraciones", "acciones en integraciones"),
    "preferencia": ("preferencia guardada", "preferencias guardadas"),
    "anotar_mejora": ("mejora anotada", "mejoras anotadas"),
}
TITULO_MAX = 80


def conversacion(datos: dict[str, Any]) -> list[dict[str, Any]]:
    """Lo dicho en una llamada, seguido y sin nada técnico: `{yo, t, texto}` (`t` en segundos o
    None). Vale para las tres formas en que se han guardado. En un tercero, vacía."""
    if es_tercero(datos):
        return []
    dicho: list[tuple[bool, float | None, str]] = []
    eventos = [e for e in (datos.get("eventos") or []) if isinstance(e, dict)]
    if any(live.es_turno_usuario(e) or e.get("tipo") == "ia" for e in eventos):
        for e in eventos:
            if live.es_turno_usuario(e) or e.get("tipo") == "ia":
                yo = live.es_turno_usuario(e)
                dicho.append((yo, int(e.get("t") or 0) / 1000, str(e.get("texto") or "")))
    elif datos.get("turnos"):
        inicio = _instante(datos.get("inicio"))
        for x in datos["turnos"]:
            if not isinstance(x, dict):
                continue
            at = _instante(x.get("at"))
            t = max(0.0, (at - inicio).total_seconds()) if _MINIMO not in (at, inicio) else None
            dicho.append((True, t, str(x.get("texto") or "")))
            dicho.append((False, t, str(x.get("decir") or "")))
    else:
        for x in datos.get("transcripcion") or []:
            if isinstance(x, dict):
                # La web guarda el nombre con mayúscula («El usuario»); las de antes, sin ella.
                nombres = (
                    mazo_preferencias.nombre_usuario(),
                    mazo_preferencias.nombre_usuario(inicio=True),
                )
                # Con la app en inglés la web guarda el nombre traducido («The user»).
                yo = x.get("quien") in {*nombres, *(i18n.t(n) for n in nombres)}
                dicho.append((yo, None, str(x.get("texto") or "")))
    out: list[dict[str, Any]] = []
    for yo, seg, texto in dicho:
        texto = texto.strip()
        if not texto:
            continue
        if out and out[-1]["yo"] == yo:  # la voz llega a trozos: seguido, es una sola intervención
            out[-1]["texto"] += f" {texto}"
        else:
            out.append({"yo": yo, "t": seg, "texto": texto})
    return out


def hechos(datos: dict[str, Any]) -> list[str]:
    """«2 encargos», «1 acción en el Feed»…: lo que salió de la llamada."""
    n: dict[str, int] = {}
    for e in datos.get("eventos") or []:
        if isinstance(e, dict) and e.get("tipo") == "herramienta" and e.get("nombre") in HECHOS:
            n[e["nombre"]] = n.get(e["nombre"], 0) + 1
    if not n.get("encargar") and datos.get("encargos"):
        n["encargar"] = len(datos["encargos"])
    return [f"{n[k]} {i18n.t(HECHOS[k][0 if n[k] == 1 else 1])}" for k in HECHOS if n.get(k)]


def titulo(datos: dict[str, Any], charla: list[dict[str, Any]]) -> str:
    """Lo primero que se pidió con más de dos palabras («hola» no dice de qué fue la llamada)."""
    if es_tercero(datos):
        return i18n.t("Llamada a otra persona")
    suyas = [str(x["texto"]) for x in charla if x["yo"]]
    texto = " ".join(next((x for x in suyas if len(x.split()) > 2), "").split())
    if not texto:
        return i18n.t("Llamada con Scroll Builder")
    if len(texto) > TITULO_MAX:
        texto = texto[:TITULO_MAX].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"
    return texto[0].upper() + texto[1:]


def registro(store: Store, q: str = "") -> list[dict[str, Any]]:
    """La lista del apartado «Llamadas», la última primero, sin nada de cómo decidió la voz.
    Con `q`, solo donde aparezca en lo que se enseña (lo dicho a un tercero no se busca)."""
    filas = []
    for doc in store.list(COLECCION):
        d = doc["data"]
        charla = conversacion(d)
        texto = " ".join([titulo(d, charla), *hechos(d), *(str(x["texto"]) for x in charla)])
        if q and not contiene(texto, q):
            continue
        filas.append(
            {
                "id": doc["id"],
                "titulo": titulo(d, charla),
                "inicio": d.get("inicio"),
                "segundos": float(d.get("segundos") or 0),
                "hechos": hechos(d),
                "tercero": es_tercero(d),
            }
        )
    filas.sort(key=lambda x: str(x["inicio"] or ""), reverse=True)
    return filas


def leer(store: Store, id: str, data_dir: Path | None = None) -> dict[str, Any]:
    """Una llamada para leerla (`KeyError` si no existe)."""
    doc = store.get(COLECCION, id)
    if doc is None:
        raise KeyError(id)
    d = doc["data"]
    charla, tercero = conversacion(d), es_tercero(d)
    return {
        "id": id,
        "titulo": titulo(d, charla),
        "inicio": d.get("inicio"),
        "segundos": float(d.get("segundos") or 0),
        "tercero": tercero,
        "hechos": hechos(d),
        "sesiones": list(
            dict.fromkeys(
                str(x["sesion"])
                for x in d.get("encargos") or []
                if isinstance(x, dict) and x.get("sesion")
            )
        ),
        "conversacion": charla,
        "audio": not tercero and data_dir is not None and live._ruta_audio(data_dir, id).is_file(),
    }


def exportar(store: Store, llamada: str | None = None, todas: bool = False) -> list[dict[str, Any]]:
    """Las filas del JSONL para afinar el decisor: texto, acción, motor y valoración. Sin `todas`,
    solo los turnos valorados. Nunca las llamadas a terceros."""
    docs = (
        [store.get(COLECCION, llamada)]
        if llamada
        else sorted(store.list(COLECCION), key=lambda x: str(x["data"].get("inicio") or ""))
    )
    filas: list[dict[str, Any]] = []
    for doc in docs:
        if doc is None or es_tercero(doc["data"]):
            continue
        for f in turnos(store, doc["id"]):
            if not todas and f["valoracion"] is None:
                continue
            val = f["valoracion"]
            filas.append(
                {
                    **{k: f.get(k) for k in CAMPOS_EXPORT},
                    "llamada": doc["id"],
                    "turno": f["clave"],
                    "valoracion": val["valor"] if val else None,
                    "motivo": (val["comentario"] or None) if val else None,
                }
            )
    return filas


def a_jsonl(filas: list[dict[str, Any]]) -> str:
    """Una línea JSON por fila (UTF-8 sin escapar), con salto final; vacío si no hay filas."""
    return "".join(json.dumps(f, ensure_ascii=False) + "\n" for f in filas)
