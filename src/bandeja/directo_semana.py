"""La semana de la suscripción por proyecto, en «En directo»: cuánto lleva cada uno y hasta dónde.

- `GET /api/directo/semana`: `{u, techo, at, resetsAt, porHora, proyectos: [{id, name, color, pct,
  dia, limite, enMarcha, sinCarpeta}], resto, limitable, quitable}`, todo en % de la semana. Salen
  todos los proyectos, también uno recién creado que no ha gastado nada; con `sinCarpeta` no se
  lanza nada en él, así que su límite aún no frena nada. Primero, los que más tienen asignado
  (`bandeja.orden_proyectos`). `{}` si no hay dato de uso;
  `{"calculando": true}` mientras se leen las conversaciones por primera vez.
- `PUT /api/directo/semana/{id}` `{limite}`: hasta qué % de la semana puede llegar; `null` lo quita.

El % de cada proyecto es un reparto del uso que da Claude Code en proporción a sus tokens
ponderados (`bandeja.reparto`), no una medida; `resto` es lo gastado fuera de los proyectos.

El límite se guarda donde siempre, en millones de tokens (`bandeja.circulo`), que es lo que frena un
run: aquí solo se traduce. Ese límite solo cuenta lo gastado desde esta app y el % cuenta todo, así
que se guarda también el % que se pidió y `poner_al_dia` rehace los millones cada minuto y al
renovarse la semana. Sin una semana con uso suficiente para saber cuántos tokens son un 1 %, no se
puede traducir: `limitable` es falso y `conLimite` dice qué proyectos tienen uno igualmente.

Una instalación con su propio reparto lo da en `Directo(semana=...)`. Con `partes: true` el punto es
lo que le toca a cada proyecto (no frena y mover uno reajusta a los demás), y así se dice.
"""

from __future__ import annotations

import asyncio
import math
from datetime import UTC, datetime
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import automaticas, circulo, directo, i18n, orden_proyectos, reparto, uso
from bandeja.directo_concurrencia import MIN_RITMO, VENTANA_RITMO
from bandeja.extensiones import Nucleo, Semana
from bandeja.linea import iso

U_MIN = 0.1  # con menos de un 10 % usado, el redondeo del % pesa demasiado para traducir


def _por_punto(semanas: list[reparto.PorProyecto]) -> float | None:
    """Millones de tokens ponderados que son un 1 % de la semana: la actual o, recién renovada, la
    anterior."""
    for s in semanas:
        if s.u is not None and s.u >= U_MIN and s.total > 0:
            return s.total / 1e6 / (s.u * 100)
    return None


def _ver(nucleo: Nucleo, ahora: datetime) -> dict[str, Any]:
    store, cfg = nucleo.store, nucleo.cfg
    ventana = (uso.leer(store, ahora).get("windows") or {}).get(uso.VENTANA_SEMANAL) or {}
    if not isinstance(ventana.get("utilization"), int | float):
        return {}
    semanas = reparto.compartido(store, cfg).por_proyecto(ahora, espera=3)
    if semanas is None:
        return {"calculando": True}
    actual = semanas[0]
    u = 100 * (actual.u or 0.0)
    escala = u / actual.total if actual.total else 0.0
    punto = _por_punto(semanas)
    registro = nucleo.registro
    # Sin la extensión que lo comprueba al lanzar, un límite no frenaría nada.
    frena = registro is not None and any(e.nombre == "circulo" for e in registro.extensiones)
    limitable = frena and punto is not None
    limites = circulo.limites(store) if frena else {}
    en_pct = circulo.en_pct(store)
    gastado = circulo.consumo(store, ahora) if limites else {}
    en_marcha = directo.en_marcha_por_proyecto(store, ahora)
    proyectos = []
    for p in circulo.proyectos(cfg, store):
        pid = p["id"]
        pct = actual.semana.get(pid, 0.0) * escala
        limite = None
        if pid in limites and pid in en_pct:
            limite = float(en_pct[pid]["pct"])
        elif punto and pid in limites:
            limite = max(0.0, pct + (limites[pid] - gastado.get(pid, 0.0)) / punto)
        proyectos.append(
            {
                **p,
                "pct": round(pct, 1),
                "dia": round(actual.dia.get(pid, 0.0) * escala, 1),
                "limite": None if limite is None else round(limite, 1),
                "conLimite": pid in limites,
                "enMarcha": en_marcha.get(pid, 0),
                "sinCarpeta": pid not in cfg.scopes,
            }
        )
    proyectos.sort(key=lambda x: -float(str(x["pct"])))
    suyo = sum(float(str(x["pct"])) for x in proyectos)
    return {
        "u": round(u, 1),
        "techo": automaticas.limite_semanal(store),
        "at": iso(ahora),
        "resetsAt": ventana.get("resetsAt"),
        "porHora": uso.pendiente(store, ahora, VENTANA_RITMO, MIN_RITMO),
        "proyectos": proyectos,
        "resto": round(max(0.0, u - suyo), 1),
        "limitable": limitable,
        "quitable": True,
    }


def _millones(
    actual: reparto.PorProyecto, pid: str, punto: float, gastado: float, limite: float
) -> float:
    """El límite en millones: lo gastado desde la app más lo que falta hasta ese %."""
    pct = 100 * (actual.u or 0.0) * actual.semana.get(pid, 0.0) / (actual.total or 1.0)
    return round(max(0.0, gastado + (limite - pct) * punto), 3)


def _guardar(nucleo: Nucleo, pid: str, limite: float | None, ahora: datetime) -> None:
    cfg, store = nucleo.cfg, nucleo.store
    if limite is None:
        circulo.fijar(cfg, store, pid, None)
        return
    semanas = reparto.compartido(store, cfg).por_proyecto(ahora, espera=20, exigir=True)
    if semanas is None:
        raise ValueError(i18n.t("aún se están leyendo tus conversaciones: vuelve a probar"))
    punto = _por_punto(semanas)
    if punto is None:
        raise ValueError(i18n.t("todavía no hay uso suficiente para poner un límite en %"))
    gastado = circulo.consumo(store, ahora).get(pid, 0.0)
    m = _millones(semanas[0], pid, punto, gastado, limite)
    circulo.fijar(cfg, store, pid, m, {"pct": limite, "punto": punto})


def poner_al_dia(nucleo: Nucleo, ahora: datetime) -> bool:
    """Rehace los millones de los límites puestos en %, para que frenen en ese % aunque se gaste
    fuera de la app y también en la semana nueva. Sin ninguno no lee nada."""
    store = nucleo.store
    puestos = circulo.en_pct(store)
    if not puestos:
        return False
    semanas = reparto.compartido(store, nucleo.cfg).por_proyecto(ahora, espera=20, exigir=True)
    if semanas is None:
        return False
    gastado, punto = circulo.consumo(store, ahora), _por_punto(semanas)
    nuevos = {}
    for pid, x in puestos.items():
        por_punto = punto or x["punto"]
        if semanas[0].u is None:
            # Recién renovada y sin dato aún: el límite entero, o nada arrancaría para traerlo.
            nuevos[pid] = (x["pct"], round(x["pct"] * por_punto, 3))
        else:
            m = _millones(semanas[0], pid, por_punto, gastado.get(pid, 0.0), x["pct"])
            nuevos[pid] = (x["pct"], m)
    circulo.recalcular(store, nuevos)
    return True


PAQUETE = Semana(_ver, _guardar)


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json and nucleo.ahora and nucleo.registro is not None
    protegido, leer_json = nucleo.protegido, nucleo.leer_json
    ahora, registro = nucleo.ahora, nucleo.registro

    def fuente() -> Semana:
        return registro.directo().semana or PAQUETE

    async def respuesta() -> Response:
        return JSONResponse(await asyncio.to_thread(_ordenada))

    def _ordenada() -> dict[str, Any]:
        datos = fuente().ver(nucleo, ahora().astimezone(UTC))
        if not datos.get("proyectos"):
            return datos
        partes = orden_proyectos.asignado(nucleo.store, nucleo.cfg, registro)
        return {**datos, "proyectos": orden_proyectos.ordenar(datos["proyectos"], partes)}

    @protegido(False)
    async def ver(request: Request) -> Response:
        return await respuesta()

    @protegido(True)
    async def poner(request: Request) -> Response:
        cuerpo = await leer_json(request)
        limite = cuerpo.get("limite", "")
        if limite is not None and (
            isinstance(limite, bool)
            or not isinstance(limite, int | float)
            or not math.isfinite(limite)
            or not 0 <= limite <= 100
        ):
            raise ValueError(i18n.t("el límite es un % de la semana, de 0 a 100, o nada"))
        pid = request.path_params["id"]
        await asyncio.to_thread(fuente().guardar, nucleo, pid, limite, ahora().astimezone(UTC))
        return await respuesta()

    return [
        Route("/api/directo/semana", ver),
        Route("/api/directo/semana/{id}", poner, methods=["PUT"]),
    ]
