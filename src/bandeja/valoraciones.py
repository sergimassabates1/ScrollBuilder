"""Valorar de un toque lo que Claude enseña: me gusta o no me gusta.

Se valora un visual enseñado con `pedir_nota` y lo que se da por visto en el Feed. El comentario es
opcional y solo va con «no me gusta». Una valoración por cosa: cambiarla la sustituye y quitarla la
borra. Todo queda en el store de la bandeja (colección `valoraciones`); para leerlas desde Python,
`recientes(store, proyecto=None)`.

- `GET /api/valoraciones`: `{origen, valoraciones}`, las más nuevas primero.
- `POST /api/valoraciones` `{que: {tipo, id}, voto, comentario?, titulo?, clase?, proyecto?,
  sesion?}`, con `voto` `like`, `dislike` o `null` (quitarla).

Se engancha en la extensión «Mazo» con `enganchar`; la web está en `mazo_web/valorar.js`. Si otra
extensión cargada ya recoge valoraciones (tiene `puede_pedir_nota`), esta se aparta.
"""

from __future__ import annotations

import dataclasses
import functools
import hashlib
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from starlette.responses import JSONResponse
from starlette.routing import Route

from bandeja import i18n
from bandeja.store import VersionConflict

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import BaseRoute

    from bandeja.config import Config
    from bandeja.extensiones import Extension, Nucleo
    from bandeja.store import Store

COLECCION = "valoraciones"
ORIGEN = "bandeja"  # la web solo se registra si el GET es de este módulo
VOTOS = ("like", "dislike")
TIPOS = ("visual", "carta")
COMENTARIO_MAX = 280
TITULO_MAX = 80
CLASE_MAX = 20
ID_MAX = 200
LISTA_MAX = 500
# Cuándo puede Claude pedir nota (lo que promete la herramienta `mostrar`).
DIAS_SIN_PEDIR = 7
PETICIONES_POR_CONVERSACION = 1
PETICIONES_POR_DIA = 3


def _linea(valor: Any, maximo: int) -> str:
    texto = "".join(c if c.isprintable() else " " for c in str(valor or ""))
    return " ".join(texto.split())[:maximo].strip()


def _doc_id(tipo: str, ident: str) -> str:
    return hashlib.sha256(f"{tipo}:{ident}".encode()).hexdigest()[:32]


def apuntar(store: Store, entrada: dict[str, Any], *, ahora: datetime) -> dict[str, Any]:
    """Guarda, cambia o quita (`voto` nulo) la valoración de una cosa; `ValueError` si no vale."""
    que = entrada.get("que")
    if not isinstance(que, dict) or que.get("tipo") not in TIPOS:
        raise ValueError(i18n.t("falta qué se valora"))
    ident = _linea(que.get("id"), ID_MAX)
    if not ident:
        raise ValueError(i18n.t("falta qué se valora"))
    voto = entrada.get("voto")
    if voto is not None and voto not in VOTOS:
        raise ValueError(i18n.t("el voto es «like», «dislike» o nulo"))
    doc_id = _doc_id(que["tipo"], ident)
    previo = store.get(COLECCION, doc_id)
    base = {"que": {"tipo": que["tipo"], "id": ident}, "voto": voto}
    if voto is None:
        if previo is not None:
            store.delete(COLECCION, doc_id, previo["version"])
        return base
    proyecto = _linea(entrada.get("proyecto"), ID_MAX)
    if not proyecto and (sesion := _linea(entrada.get("sesion"), ID_MAX)):
        charla = store.get("sessions", sesion)
        proyecto = str(charla["data"].get("scope") or "") if charla else ""
    antes = previo["data"] if previo else {}
    comentario = str(entrada.get("comentario") or "").strip()[:COMENTARIO_MAX]
    datos = {
        **base,
        "comentario": comentario if voto == "dislike" else "",
        "titulo": _linea(entrada.get("titulo"), TITULO_MAX) or antes.get("titulo", ""),
        "clase": _linea(entrada.get("clase"), CLASE_MAX) or antes.get("clase", "otro"),
        "proyecto": proyecto or antes.get("proyecto") or None,
        "at": ahora.astimezone(UTC).isoformat(timespec="seconds"),
    }
    store.set(COLECCION, doc_id, datos, previo["version"] if previo else None)
    return datos


def recientes(store: Store, proyecto: str | None = None, limite: int = 50) -> list[dict[str, Any]]:
    """Las valoraciones vigentes, las más nuevas primero; con `proyecto`, solo las suyas."""
    datos = [d["data"] for d in store.list(COLECCION)]
    if proyecto is not None:
        datos = [d for d in datos if d.get("proyecto") == proyecto]
    return sorted(datos, key=lambda d: str(d.get("at", "")), reverse=True)[:limite]


def _instante(valor: Any) -> datetime | None:
    try:
        dt = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None


def motivo_para_no_pedir(
    *,
    clase: str,
    sesion: str | None,
    valoraciones: Sequence[dict[str, Any]],
    peticiones: Sequence[dict[str, Any]],
    ahora: datetime,
) -> str | None:
    """`None` si Claude puede pedir nota; si no, por qué (se lo cuenta la herramienta): nada del
    mismo tipo valorado en 7 días, una petición por conversación y tres al día."""
    desde = ahora - timedelta(days=DIAS_SIN_PEDIR)
    for v in valoraciones:
        instante = _instante(v.get("at"))
        if instante and instante >= desde and v.get("clase") == clase:
            return (
                f"el usuario ya valoró algo del mismo tipo ({clase}) en los últimos "
                f"{DIAS_SIN_PEDIR} días"
            )
    if sesion and sum(p.get("sesion") == sesion for p in peticiones) >= PETICIONES_POR_CONVERSACION:
        return "ya pediste nota en esta conversación (máximo 1)"
    hoy = ahora.astimezone().date()
    del_dia = [
        p for p in peticiones if (i := _instante(p.get("at"))) and i.astimezone().date() == hoy
    ]
    if len(del_dia) >= PETICIONES_POR_DIA:
        return f"ya se pidieron {PETICIONES_POR_DIA} notas hoy (máximo)"
    return None


def _otra_valora(n: Nucleo) -> bool:
    extensiones = n.registro.extensiones if n.registro else []
    return any(e.puede_pedir_nota not in (None, puede_pedir_nota) for e in extensiones)


def puede_pedir_nota(
    nucleo: Nucleo, sesion: str | None, clase: str, peticiones: list[dict[str, Any]]
) -> str | None:
    """El gancho de `Extension.puede_pedir_nota`."""
    if _otra_valora(nucleo):
        return None  # manda la suya
    return motivo_para_no_pedir(
        clase=clase,
        sesion=sesion,
        valoraciones=recientes(nucleo.store, limite=LISTA_MAX),
        peticiones=peticiones,
        ahora=datetime.now(UTC),
    )


def rutas(n: Nucleo) -> list[BaseRoute]:
    assert n.protegido and n.leer_json and n.ahora  # los pone el servidor
    if _otra_valora(n):
        return []
    store, leer_json, ahora = n.store, n.leer_json, n.ahora

    @n.protegido(False)
    async def listar(request: Request) -> Response:
        lista = recientes(store, limite=LISTA_MAX)
        return JSONResponse({"origen": ORIGEN, "valoraciones": lista})

    @n.protegido(True)
    async def guardar(request: Request) -> Response:
        body = await leer_json(request)
        try:
            return JSONResponse(apuntar(store, body, ahora=ahora()))
        except ValueError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        except VersionConflict:
            return JSONResponse({"error": "conflicto"}, status_code=409)

    return [
        Route("/api/valoraciones", listar),
        Route("/api/valoraciones", guardar, methods=["POST"]),
    ]


def enganchar(fabrica: Callable[[Config], Extension]) -> Callable[[Config], Extension]:
    """Suma a la extensión que devuelve `fabrica` las rutas y el gancho de valorar."""

    @functools.wraps(fabrica)
    def con_valorar(cfg: Config) -> Extension:
        ext = fabrica(cfg)
        base = ext.rutas
        return dataclasses.replace(
            ext,
            rutas=lambda n: [*(base(n) if base else []), *rutas(n)],
            puede_pedir_nota=puede_pedir_nota,
        )

    return con_valorar
