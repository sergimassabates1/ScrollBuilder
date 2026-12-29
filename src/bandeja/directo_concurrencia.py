"""La franja de tareas a la vez de «En directo»: cuántas, con cuánta RAM y hasta qué % de la semana.

- `GET /api/concurrencia`: `{ajustes: {min, media, max, tope, ramMaxGb, techo}, ahora: {enMarcha,
  ramUsadaGb, ramTotalGb, gpuUsadaGb, gpuTotalGb}, estado, uso: {at, u, resetsAt, porHora}}`; `{}`
  si no hay tareas automáticas encendidas, y entonces la franja no sale.
- `PUT /api/concurrencia`: `{min, media, max, ramMaxGb, gpuMaxGb, techo}`, los que cambian (`null`
  lo quita). 400 con el motivo si no vale. Devuelve lo mismo que el GET.

El mínimo y la media vienen sin poner (0). Por debajo de la media, «Repartir el límite en la semana»
no frena; por debajo del mínimo, la franja dice por qué no hay más en marcha.

Una instalación con su propio lanzador los da en `Directo(concurrencia=...)`; si lanza las tareas y
no los da, no sale.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route

from bandeja import automaticas, ciclo, concurrencia, i18n, recursos, ritmo, uso
from bandeja.extensiones import Concurrencia, ErrorHttp, Nucleo
from bandeja.linea import iso

VENTANA_RITMO = timedelta(hours=6)  # con cuánto historial se prevé cuándo se llega al techo
MIN_RITMO = timedelta(minutes=30)


def _estado(nucleo: Nucleo, ahora: datetime, en_marcha: int, minimo: int) -> dict[str, Any]:
    if en_marcha >= minimo:
        return {"nivel": "ok"}
    causa = automaticas.frase_de_parada(automaticas.resumen(nucleo, ahora))
    return {
        "nivel": "bajo_minimo",
        "causaTexto": causa or i18n.t("aún no han arrancado las tareas que faltan"),
    }


def _ver(nucleo: Nucleo, ahora: datetime) -> dict[str, Any]:
    store = nucleo.store
    if not automaticas.leer(store).proyectos:
        return {}
    lectura = recursos.leer()
    a_la_vez = automaticas.a_la_vez(store)
    minimo, media = (min(x, a_la_vez) for x in concurrencia.objetivos(store))
    en_marcha = ciclo.en_marcha(store)
    total = lectura.mem_total_gb if lectura else None
    ram_max = concurrencia.propios(store).ram_max_gb
    if ram_max is None and total is not None:
        # Sin tope propio, la reserva solo se aplica cuando se mira el equipo (más de 3 a la vez).
        reserva = max(automaticas.RAM_LIBRE_GB, total * automaticas.PARTE_LIBRE)
        ram_max = round(total - reserva, 1) if a_la_vez > concurrencia.DE_SERIE else total
    techo = automaticas.limite_semanal(store) / 100
    semana = ritmo.calcular(uso.leer(store, ahora), ahora, techo=techo, zona=UTC)
    return {
        "ajustes": {
            "min": minimo,
            "media": media,
            "max": a_la_vez,
            "tope": concurrencia.TOPE,
            "ramMaxGb": ram_max,
            "techo": techo,
        },
        "ahora": {
            "enMarcha": en_marcha,
            "ramUsadaGb": lectura.ram_usada_gb if lectura else None,
            "ramTotalGb": total,
            "gpuUsadaGb": lectura.gpu_usada_gb if lectura else None,
            "gpuTotalGb": lectura.gpu_total_gb if lectura else None,
        },
        "estado": _estado(nucleo, ahora, en_marcha, minimo),
        "uso": {
            "at": iso(ahora),
            "u": semana.u,
            "resetsAt": iso(semana.resets_at) if semana.resets_at else None,
            "porHora": uso.pendiente(store, ahora, VENTANA_RITMO, MIN_RITMO),
        },
    }


def _guardar(nucleo: Nucleo, cambios: dict[str, Any], ahora: datetime) -> None:
    automaticas.ajustar(nucleo.store, cambios, ahora)


PAQUETE = Concurrencia(_ver, _guardar)


def rutas(nucleo: Nucleo) -> list[Route]:
    assert nucleo.protegido and nucleo.leer_json and nucleo.ahora and nucleo.registro is not None
    protegido, leer_json = nucleo.protegido, nucleo.leer_json
    ahora, registro = nucleo.ahora, nucleo.registro

    def franja() -> Concurrencia | None:
        propia = registro.directo().concurrencia
        return propia or (None if registro.lanza_tareas() else PAQUETE)

    async def respuesta(c: Concurrencia) -> Response:
        return JSONResponse(await asyncio.to_thread(c.ver, nucleo, ahora()))

    @protegido(False)
    async def ver(request: Request) -> Response:
        if (c := franja()) is None:
            return JSONResponse({})
        return await respuesta(c)

    @protegido(True)
    async def poner(request: Request) -> Response:
        if (c := franja()) is None:
            raise ErrorHttp(
                403,
                {
                    "error": "no disponible",
                    "detalle": i18n.t("En esta instalación las tareas ya las lanza una extensión."),
                },
            )
        cambios = await leer_json(request)
        c.guardar(nucleo, cambios, ahora())  # en el bucle: quien lea después ya lo ve
        return await respuesta(c)

    return [
        Route("/api/concurrencia", ver),
        Route("/api/concurrencia", poner, methods=["PUT"]),
    ]
