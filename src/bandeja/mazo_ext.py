"""La extensión «Mazo» de la bandeja: las cartas que esperan una decisión.

El Mazo es la pantalla principal de la bandeja: todo lo que espera una respuesta del usuario
(preguntas de una tarea, preguntas con botones de una conversación, imágenes por juzgar, avisos)
se reparte en cartas, agrupadas por proyecto en montones o en un feed. Se contesta tocando, o
deslizando a la derecha para elegir la recomendada y a la izquierda para descartar, con 50 s para
deshacer. La voz lee las mismas cartas (`mazo_voz`).

- `POST /api/mazo/descartar` `{key}`, `/api/mazo/restaurar` `{key}` y `/api/mazo/posponer`
  `{key, hasta}`: apartar una carta, deshacerlo y dejarla para más tarde (`mazo_rutas`).
- `POST /api/mazo/registrar`: un aviso que el usuario da por visto, sin mensaje a la conversación.
- `POST /api/mazo/vista`: desde qué vista resolvió una carta (`mazo_vistas`).
- `POST /api/tareas/{id}/devolver` y `/descartar`: una pregunta mal planteada o que ya no aplica
  vuelve a quien la hizo, sin contar como decisión del usuario.

Además da a `/api/bandeja` la clave `mazo_prefs` (los tipos de carta que el usuario dijo que no
quiere ver). La web está en `mazo_web/`; la vista «Mazo» ocupa el primer sitio de la barra del
móvil.

**Ganchos para quien añade clases de carta** (una extensión propia): sus tarjetas entran por
`Extension.bandeja` (claves de `/api/bandeja`); su aspecto y sus respuestas, por
`window.SBCARTAS_EXT` (ver `mazo_web/cartas.js`); y la voz las lee con `mazo_voz.registrar_fuente`,
`registrar_cartas` y `registrar_fuera`.

Se carga con `extensiones = ["bandeja.mazo_ext:extension"]`.
"""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.responses import JSONResponse
from starlette.routing import Route

from bandeja import (
    cuotas_carta,
    editor,
    esperan,
    juntar,
    mazo_preferencias,
    mazo_rutas,
    ofrecer_automaticas,
    oportunidades_web,
    parciales,
    piezas,
    recordatorios,
    renovacion,
    repetidas,
    resultados,
    rumbo,
    siguientes_web,
    valoraciones,
    vencimientos,
)
from bandeja.aprendizajes_web import con_aprendizajes
from bandeja.extensiones import Extension, Nucleo, Trabajo, Vista

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import datetime

    from starlette.requests import Request
    from starlette.routing import BaseRoute

    from bandeja.config import Config
    from bandeja.store import Store

WEB = Path(__file__).resolve().parent / "mazo_web"
NOMBRE = "mazo"

# Los iconos (SVG interior de 14 por 14): el de «Tus cambios», un visto; el del Feed, dos cartas.
ICONO_CAMBIOS = (
    '<path d="M2 7.5 5 10.5 12 3.5" fill="none" stroke="currentColor" stroke-width="1.4" '
    'stroke-linecap="round" stroke-linejoin="round"/>'
)
ICONO = (
    '<rect x="2" y="4.4" width="8" height="8" rx="1.8" fill="none" stroke="currentColor" '
    'stroke-width="1.4"/><path d="M4.6 2h5.6A1.8 1.8 0 0 1 12 3.8v5.6" fill="none" '
    'stroke="currentColor" stroke-width="1.4" stroke-linecap="round"/>'
)


def rutas(n: Nucleo) -> Sequence[BaseRoute]:
    assert n.protegido and n.leer_json and n.version and n.ahora  # los pone el servidor
    activas = piezas.propias(n.cfg)

    async def ver_piezas(_request: Request) -> JSONResponse:
        return JSONResponse({"activas": activas})

    return [
        *mazo_rutas.rutas(
            n.store,
            protegido=n.protegido,
            leer_json=n.leer_json,
            version=n.version,
            ahora=n.ahora,
            owner_de=n.cfg.owner_de,
        ),
        Route("/api/mazo/piezas", n.protegido(False)(ver_piezas)),
        *parciales.rutas(n),
        *rumbo.rutas(n),
        *oportunidades_web.rutas(n),
        *siguientes_web.rutas(n),
    ]


def items(store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
    """Lo que el Mazo añade a `/api/bandeja`: los tipos de carta que el usuario silenció y lo ya
    contestado de las consultas a las que les falta alguna pregunta."""
    return {
        "mazo_prefs": {"no_preguntar": sorted(mazo_preferencias.silenciados(store))},
        "parciales": parciales.todas(store),
    }


def extension(cfg: Config) -> Extension:
    """La fábrica que carga `extensiones = ["bandeja.mazo_ext:extension"]`."""
    mazo = Extension(
        nombre=NOMBRE,
        rutas=rutas,
        # Se carga al entrar: aporta las cartas de la Bandeja, la cuenta de la pestaña y el título.
        vistas=(
            Vista(
                "cartas",
                "Feed",
                "cartas.js",
                css=("cartas.css",),
                despues="bandeja",
                icono=ICONO,
            ),
            # En qué va cada cambio de la cola: se encuentra en «Más» y se puede fijar.
            Vista(
                "tus-cambios",
                "Tus cambios",
                "tus-cambios.js",
                css=("tus-cambios.css",),
                grupo="mas",
                icono=ICONO_CAMBIOS,
                demanda="tus-cambios",
            ),
        ),
        estaticos=WEB,
        bandeja=items,
        privadas=(parciales.COLECCION,),
        trabajos=(Trabajo("parciales", parciales.limpiar, cada_minutos=60),),
        al_arrancar=lambda n: piezas.marcar(n.store, piezas.propias(n.cfg)),
    )
    if not piezas.propias(cfg):  # otra extensión trae las suyas: el Mazo solo
        return mazo
    fabrica = lambda _cfg: editor.enganchar(mazo)  # noqa: E731
    # recordatorios, «Resultado», repetidas, valorar de un toque y «Lo que he aprendido de ti»
    # vencimientos, el último: ordena lo que los demás dejan en el Feed
    for sumar in (
        con_aprendizajes,
        recordatorios.enganchar,
        renovacion.enganchar,
        esperan.enganchar,
        resultados.enganchar,
        repetidas.enganchar,
        cuotas_carta.enganchar,
        ofrecer_automaticas.enganchar,
        rumbo.enganchar,
        oportunidades_web.enganchar,
        siguientes_web.enganchar,
        juntar.enganchar,
        vencimientos.enganchar,
    ):
        fabrica = sumar(fabrica)
    return valoraciones.enganchar(fabrica)(cfg)
