"""El gancho `Extension.llamada`: lo que las extensiones suman a la voz."""

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest

from bandeja.config import Config
from bandeja.extensiones import Extension, Nucleo, Registro
from bandeja.llamada import ganchos
from bandeja.llamada.ganchos import (
    AccionMazoVoz,
    AporteLlamada,
    ConsultaVoz,
    ContextoLlamada,
    DeclaracionMazoVoz,
    HerramientaVoz,
)
from bandeja.store import Store


def _decl(nombre: str) -> dict[str, Any]:
    return {"name": nombre, "description": f"La herramienta {nombre}.", "parameters": {}}


def _herr(nombre: str, nivel: int = 0) -> HerramientaVoz:
    return HerramientaVoz(
        nombre, _decl(nombre), lambda n, a: {"ok": True, "texto": nombre}, nivel=nivel
    )


def _accion(nombre: str) -> AccionMazoVoz:
    return AccionMazoVoz(
        nombre,
        planear=lambda n, c, a: {"ok": True, "texto": "voy a " + nombre},
        ejecutar=lambda n, c, a: {"ok": True, "texto": "hecho " + nombre},
    )


def _consulta(clave: str) -> ConsultaVoz:
    return ConsultaVoz(clave, f"`{clave}`: algo.", lambda n, a: clave)


def _ext(nombre: str, aporte: AporteLlamada | None = None, **kw: Any) -> Extension:
    return Extension(nombre=nombre, llamada=(lambda n: aporte) if aporte is not None else None)


@pytest.fixture
def nucleo(tmp_path: Any) -> Nucleo:
    return Nucleo(store=Store(tmp_path / "t.db"), cfg=Config())


def test_sin_extensiones_la_llamada_no_suma_nada(nucleo: Nucleo) -> None:
    a = Registro().llamada(nucleo)
    assert a == AporteLlamada()
    assert a.fuente_voz == "usuario:voz"
    assert Registro([Extension(nombre="sin-voz")]).llamada(nucleo) == AporteLlamada()


def test_junta_lo_de_cada_extension_en_el_orden_en_que_se_cargaron(nucleo: Nucleo) -> None:
    reg = Registro(
        [
            _ext(
                "uno", AporteLlamada(herramientas=[_herr("recursos")], consultas=[_consulta("a")])
            ),
            _ext(
                "dos",
                AporteLlamada(herramientas=[_herr("otra")], acciones_mazo=[_accion("valorar")]),
            ),
            _ext(
                "tres", AporteLlamada(consultas=[_consulta("b")], acciones_mazo=[_accion("fuera")])
            ),
        ]
    )
    a = reg.llamada(nucleo)
    assert [h.nombre for h in a.herramientas] == ["recursos", "otra"]
    assert [c.clave for c in a.consultas] == ["a", "b"]
    assert [x.nombre for x in a.acciones_mazo] == ["valorar", "fuera"]


def test_un_nombre_repetido_entre_extensiones_falla_y_dice_cuales(nucleo: Nucleo) -> None:
    reg = Registro(
        [
            _ext("uno", AporteLlamada(herramientas=[_herr("recursos")])),
            _ext("dos", AporteLlamada(herramientas=[_herr("recursos")])),
        ]
    )
    with pytest.raises(ValueError, match=r"herramienta de voz repetida.*recursos.*uno y dos"):
        reg.llamada(nucleo)


def test_un_nombre_repetido_en_la_misma_extension_tambien_falla(nucleo: Nucleo) -> None:
    reg = Registro([_ext("uno", AporteLlamada(herramientas=[_herr("x"), _herr("x")]))])
    with pytest.raises(ValueError, match="repetida"):
        reg.llamada(nucleo)


def test_consultas_y_acciones_repetidas_fallan(nucleo: Nucleo) -> None:
    c = Registro(
        [
            _ext("uno", AporteLlamada(consultas=[_consulta("demos")])),
            _ext("dos", AporteLlamada(consultas=[_consulta("demos")])),
        ]
    )
    with pytest.raises(ValueError, match="consulta de voz repetida"):
        c.llamada(nucleo)
    a = Registro(
        [
            _ext("uno", AporteLlamada(acciones_mazo=[_accion("valorar")])),
            _ext("dos", AporteLlamada(acciones_mazo=[_accion("valorar")])),
        ]
    )
    with pytest.raises(ValueError, match="acción del Feed por voz repetida"):
        a.llamada(nucleo)


@pytest.mark.parametrize("nombre", sorted(n for n in ganchos.RESERVADOS if "-" not in n))
def test_un_nombre_reservado_se_rechaza(nombre: str, nucleo: Nucleo) -> None:
    """`HerramientaVoz.nombre` es `POST /api/llamada/live/<nombre>`: no puede pisar una ruta del
    paquete ni una herramienta con la que sale la llamada."""
    reg = Registro([_ext("uno", AporteLlamada(herramientas=[_herr(nombre)]))])
    with pytest.raises(ValueError, match="choca con una ruta o una herramienta"):
        reg.llamada(nucleo)


def test_los_reservados_cubren_las_rutas_del_paquete() -> None:
    for ruta in ("token", "eventos", "audio", "fin", "mazo", "consulta", "tarea", "encargar"):
        assert ruta in ganchos.RESERVADOS
    assert "recursos" not in ganchos.RESERVADOS  # lo añade la bandeja que lo necesita


@pytest.mark.parametrize(
    "nombre", ["", "Recursos", "con-guion", "con espacio", "1abc", "a" * 60, "ñu"]
)
def test_un_nombre_mal_formado_se_rechaza(nombre: str, nucleo: Nucleo) -> None:
    reg = Registro(
        [
            _ext(
                "uno",
                AporteLlamada(herramientas=[HerramientaVoz(nombre, _decl("x"), lambda n, a: {})]),
            )
        ]
    )
    with pytest.raises(ValueError, match="no vale"):
        reg.llamada(nucleo)


def test_la_declaracion_debe_llevar_su_nombre_y_una_descripcion(nucleo: Nucleo) -> None:
    mal = HerramientaVoz("recursos", {"name": "otra", "description": "x"}, lambda n, a: {})
    sin = HerramientaVoz("recursos", {"name": "recursos"}, lambda n, a: {})
    for h in (mal, sin):
        with pytest.raises(ValueError, match="declaración"):
            Registro([_ext("uno", AporteLlamada(herramientas=[h]))]).llamada(nucleo)


def test_el_nivel_debe_ser_de_0_a_3(nucleo: Nucleo) -> None:
    for nivel in (-1, 4):
        with pytest.raises(ValueError, match="nivel"):
            Registro([_ext("uno", AporteLlamada(herramientas=[_herr("x", nivel)]))]).llamada(nucleo)
    for nivel in (0, 1, 2, 3):
        Registro([_ext("uno", AporteLlamada(herramientas=[_herr("x", nivel)]))]).llamada(nucleo)


def test_una_consulta_o_una_accion_del_paquete_no_se_pisa(nucleo: Nucleo) -> None:
    with pytest.raises(ValueError, match="ya la lee la llamada"):
        Registro([_ext("uno", AporteLlamada(consultas=[_consulta("suscripcion")]))]).llamada(nucleo)
    with pytest.raises(ValueError, match="del Feed ya existe"):
        Registro([_ext("uno", AporteLlamada(acciones_mazo=[_accion("aceptar")]))]).llamada(nucleo)
    # lo que hoy hace una extensión sí cabe
    Registro(
        [
            _ext(
                "uno",
                AporteLlamada(
                    consultas=[_consulta("pendiente"), _consulta("demos"), _consulta("en_marcha")],
                    acciones_mazo=[
                        _accion("valorar"),
                        _accion("mal_planteada"),
                        _accion("aun_no_toca"),
                    ],
                ),
            )
        ]
    ).llamada(Nucleo(store=None, cfg=Config()))  # type: ignore[arg-type]


def test_la_fuente_de_voz(nucleo: Nucleo) -> None:
    una = Registro([_ext("uno", AporteLlamada(fuente_voz="ana:voz")), _ext("dos", AporteLlamada())])
    assert una.llamada(nucleo).fuente_voz == "ana:voz"
    igual = Registro(
        [
            _ext("a", AporteLlamada(fuente_voz="ana:voz")),
            _ext("b", AporteLlamada(fuente_voz="ana:voz")),
        ]
    )
    assert igual.llamada(nucleo).fuente_voz == "ana:voz"
    distinta = Registro(
        [
            _ext("a", AporteLlamada(fuente_voz="ana:voz")),
            _ext("b", AporteLlamada(fuente_voz="eva:voz")),
        ]
    )
    with pytest.raises(ValueError, match="fuente_voz distinta"):
        distinta.llamada(nucleo)
    for mala in ("voz", "Ana:voz", "ana:", ":voz", "a b:voz"):
        with pytest.raises(ValueError, match="fuente_voz"):
            Registro([_ext("a", AporteLlamada(fuente_voz=mala))]).llamada(nucleo)


def test_una_extension_que_no_devuelve_un_aporte_falla(nucleo: Nucleo) -> None:
    reg = Registro([Extension(nombre="uno", llamada=lambda n: {"herramientas": []})])  # type: ignore[arg-type,return-value]
    with pytest.raises(TypeError, match="AporteLlamada"):
        reg.llamada(nucleo)


def test_los_ganchos_de_funcion_se_combinan(nucleo: Nucleo) -> None:
    ctx = ContextoLlamada(proyectos=[{"id": "proy-a", "nombre": "Proy A"}])
    colgadas: list[str] = []
    ahora = datetime(2026, 1, 1, tzinfo=UTC)
    reg = Registro(
        [
            _ext(
                "uno",
                AporteLlamada(
                    instrucciones=lambda n, c: "\nUno ve " + c.proyectos[0]["id"],
                    es_encargo=lambda t: t.get("source") == "a",
                    eventos=lambda n, ahora: [{"id": "e1"}],
                    al_colgar=lambda n, ll: colgadas.append("uno:" + ll["id"]),
                ),
            ),
            _ext(
                "dos",
                AporteLlamada(
                    instrucciones=lambda n, c: "\nDos",
                    es_encargo=lambda t: t.get("source") == "b",
                    eventos=lambda n, ahora: [{"id": "e2"}],
                    al_colgar=lambda n, ll: colgadas.append("dos:" + ll["id"]),
                ),
            ),
        ]
    )
    a = reg.llamada(nucleo)
    assert a.instrucciones is not None and a.instrucciones(nucleo, ctx) == "\nUno ve proy-a\nDos"
    assert a.es_encargo is not None
    assert a.es_encargo({"source": "a"}) and a.es_encargo({"source": "b"})
    assert not a.es_encargo({"source": "c"})
    assert a.eventos is not None and [e["id"] for e in a.eventos(nucleo, ahora)] == ["e1", "e2"]
    assert a.al_colgar is not None
    a.al_colgar(nucleo, {"id": "ll-1"})
    assert colgadas == ["uno:ll-1", "dos:ll-1"]


def test_el_fallo_de_un_gancho_no_calla_a_los_demas(nucleo: Nucleo) -> None:
    def roto(*args: Any) -> Any:
        raise RuntimeError("roto")

    colgadas: list[str] = []
    reg = Registro(
        [
            _ext(
                "uno",
                AporteLlamada(instrucciones=roto, es_encargo=roto, eventos=roto, al_colgar=roto),
            ),
            _ext(
                "dos",
                AporteLlamada(
                    instrucciones=lambda n, c: "bien",
                    es_encargo=lambda t: True,
                    eventos=lambda n, ahora: [{"id": "e2"}],
                    al_colgar=lambda n, ll: colgadas.append("dos"),
                ),
            ),
        ]
    )
    a = reg.llamada(nucleo)
    assert a.instrucciones and a.instrucciones(nucleo, ContextoLlamada()) == "bien"
    assert a.es_encargo and a.es_encargo({}) is True
    assert a.eventos and len(a.eventos(nucleo, datetime.now(UTC))) == 1
    assert a.al_colgar
    a.al_colgar(nucleo, {})
    assert colgadas == ["dos"]


def test_resolver_acepta_una_respuesta_directa_o_una_corrutina() -> None:
    async def hecho() -> dict[str, Any]:
        return {"ok": True}

    assert asyncio.run(ganchos.resolver({"ok": False})) == {"ok": False}
    assert asyncio.run(ganchos.resolver(hecho())) == {"ok": True}


def test_el_contexto_lleva_proyectos_vistas_conversacion_y_preferencias() -> None:
    c = ContextoLlamada(
        proyectos=[{"id": "p", "nombre": "P"}],
        vistas=[{"id": "v", "nombre": "V"}],
        conversacion={"titulo": "t"},
        preferencias="frases cortas",
    )
    assert (c.proyectos[0]["id"], c.vistas[0]["id"], c.preferencias) == ("p", "v", "frases cortas")
    assert ContextoLlamada().conversacion is None


def test_la_declaracion_de_mazo_de_las_extensiones_se_junta_en_su_orden(nucleo: Nucleo) -> None:
    def decl(n: str) -> dict[str, Any]:
        return {"type": "STRING", "description": f"Con `{n}`."}

    reg = Registro(
        [
            _ext(
                "uno",
                AporteLlamada(
                    mazo=DeclaracionMazoVoz(
                        "`a` hace a. ", {"pa": decl("a")}, {"texto": " Con `a`: x."}
                    )
                ),
            ),
            _ext(
                "dos",
                AporteLlamada(
                    mazo=DeclaracionMazoVoz(
                        "`b` hace b. ", {"pb": decl("b")}, {"texto": " Con `b`: y."}
                    )
                ),
            ),
        ]
    )
    m = reg.llamada(nucleo).mazo
    assert m.descripcion == "`a` hace a. `b` hace b. "
    assert list(m.parametros) == ["pa", "pb"]
    assert m.notas == {"texto": " Con `a`: x. Con `b`: y."}


def test_un_parametro_de_mazo_que_ya_existe_o_se_repite_falla(nucleo: Nucleo) -> None:
    d = {"type": "STRING", "description": "x"}
    choca = Registro([_ext("uno", AporteLlamada(mazo=DeclaracionMazoVoz(parametros={"texto": d})))])
    with pytest.raises(ValueError, match="ya existe"):
        choca.llamada(nucleo)
    repetido = Registro(
        [
            _ext("uno", AporteLlamada(mazo=DeclaracionMazoVoz(parametros={"pa": d}))),
            _ext("dos", AporteLlamada(mazo=DeclaracionMazoVoz(parametros={"pa": d}))),
        ]
    )
    with pytest.raises(ValueError, match="parámetro de `mazo` repetida"):
        repetido.llamada(nucleo)
    sin_destino = Registro(
        [_ext("uno", AporteLlamada(mazo=DeclaracionMazoVoz(notas={"inventado": " x"})))]
    )
    with pytest.raises(ValueError, match="no tiene un parámetro"):
        sin_destino.llamada(nucleo)
