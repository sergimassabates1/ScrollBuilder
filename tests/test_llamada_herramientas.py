"""El Mazo, las conversaciones y las preferencias por voz del paquete,
sin nada de quien lo empezó: tarjetas de mentira, un nombre de persona de mentira y acciones de
extensión de mentira. Las acciones propias de una instalación concreta se prueban en la
instalación, con sus tarjetas reales."""

import asyncio
import functools
import subprocess
import sys
from collections.abc import Callable, Coroutine, Mapping
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from bandeja import aprendizajes, i18n, mazo_preferencias, mazo_voz, piezas
from bandeja.llamada import herramientas
from bandeja.llamada.ganchos import (
    AccionMazoVoz,
    AporteLlamada,
    ContextoMazoVoz,
    DeclaracionMazoVoz,
    HerramientaVoz,
)
from bandeja.llamada.herramientas import Herramientas, audio_dudoso
from bandeja.mazo_voz import Carta
from bandeja.store import Store, VersionConflict

AHORA = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
AVISO_CLARO = "Vale, hazlo con esa opción de la tarjeta"
PREGUNTA = [
    {
        "question": "¿Qué precio?",
        "header": "Precio",
        "multiSelect": False,
        "options": [{"label": "9 €/mes (Recomendada)"}, {"label": "12 €/mes"}],
    }
]


def asincrono(prueba: Callable[..., Coroutine[Any, Any, None]]) -> Callable[..., None]:
    @functools.wraps(prueba)
    def envuelta(*args: Any, **kw: Any) -> None:
        asyncio.run(prueba(*args, **kw))

    return envuelta


def _chat(store: Store, sid: str, tool: str, titulo: str = "Charla") -> None:
    at = "2026-11-29T09:00:00Z"
    store.set("sessions", sid, {"scope": "proy-a", "title": titulo, "createdAt": at}, None)
    paso = {"id": tool, "pregunta": PREGUNTA}
    store.set("runs", f"run-{sid}", {"session": sid, "status": "done", "steps": [paso]}, None)
    doc = store.get("sessions", sid)
    assert doc is not None
    pend = {"run": f"run-{sid}", "tool": tool, "at": at}
    store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    _chat(s, "sa", "tool-a", "Revisar precios")
    _chat(s, "sb", "tool-b", "Plan de envíos")
    return s


@pytest.fixture(autouse=True)
def _nombre_y_ejemplos_limpios(monkeypatch: pytest.MonkeyPatch) -> None:
    """Lo que un test registra (el nombre, los ejemplos) no pasa al siguiente."""
    monkeypatch.setattr(mazo_preferencias, "_USUARIO", [])
    monkeypatch.setattr(herramientas, "_EJEMPLOS", {"id": "ABC 362", "proyecto": "Proyecto A"})


def _herr(
    store: Store,
    acciones: tuple[AccionMazoVoz, ...] = (),
    contexto: Callable[[Store, str], Mapping[str, Any] | None] | None = None,
) -> Herramientas:
    return Herramientas(
        store,
        None,
        ahora=lambda: AHORA,
        owner_de=lambda _s: "yo",
        nota="",
        scopes={"proy-a": SimpleNamespace(name="Proyecto A")},
        acciones=acciones,
        contexto=contexto,
    )


def _mazo(h: Herramientas, **cuerpo: Any) -> dict[str, Any]:
    cuerpo.setdefault("dicho", AVISO_CLARO)
    return asyncio.run(h.mazo(cuerpo))


def _aplaudir(nombre: str = "aplaudir", **kw: Any) -> AccionMazoVoz:
    """Una acción de extensión de mentira: aplaude una carta y la deja salir del Mazo."""

    def planear(ctx: ContextoMazoVoz, carta: Carta, args: Mapping[str, Any]) -> Mapping[str, Any]:
        if not args.get("veces"):
            return {**ctx.ver(carta), "ok": False, "texto": "¿Cuántas veces?"}
        return {
            "ok": True,
            "texto": f"Entendido: aplaudo {args['veces']} veces a «{carta.tarjeta.titulo}».",
            "compromiso": {"veces": args["veces"]},
        }

    def ejecutar(ctx: ContextoMazoVoz, carta: Carta, args: Mapping[str, Any]) -> Mapping[str, Any]:
        return {"ok": True, "texto": f"Aplaudida {carta.tarjeta.titulo}."}

    return AccionMazoVoz(nombre, planear, ejecutar, **kw)


def _por_nombre(decls: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {d["name"]: d for d in decls}


# --- lo que la voz lee de las herramientas -------------------------------------------------------


def test_sin_extensiones_la_voz_declara_las_cuatro_herramientas_del_paquete() -> None:
    decls = herramientas.declaraciones([{"id": "proy-a", "nombre": "Proyecto A"}])
    assert [d["name"] for d in decls] == ["mazo", "tarea", "abrir_conversacion", "preferencia"]
    mazo = decls[0]["parameters"]["properties"]
    assert list(mazo) == [
        "accion",
        "posicion",
        "ref",
        "opcion",
        "texto",
        "tema",
        "cuando",
        "proyecto",
        "tipo",
        "estado",
    ]
    assert tuple(mazo["accion"]["enum"]) == herramientas.ACCIONES
    assert mazo["proyecto"]["enum"] == ["proy-a"]
    assert decls[0]["description"].endswith(
        "`posicion` es la de su montón. Habla solo de "
        "tarjetas que devuelve esta herramienta o `consultar`."
    )


def test_los_textos_de_la_voz_no_nombran_a_nadie_y_usan_ejemplos_neutros() -> None:
    texto = repr(herramientas.declaraciones([]))
    assert "el usuario" in texto
    for propio in ("Ser" + "gi", "N" + "PC", "H" + "AR", "La" + "ya"):
        assert propio not in texto
    assert "ABC 362" in texto and "Proyecto A" in texto and "ABC 375" in texto


def test_el_nombre_de_la_persona_y_sus_ejemplos_entran_por_registro() -> None:
    mazo_preferencias.registrar_usuario("Ana")
    herramientas.registrar_ejemplos(id_tarea="XYZ 7", proyecto="Casa")
    decls = _por_nombre(herramientas.declaraciones([]))
    props = decls["mazo"]["parameters"]["properties"]
    assert "las palabras de Ana en `texto`" in decls["mazo"]["description"]
    assert "lo que dijo Ana" in props["texto"]["description"]
    assert "«XYZ 7»" in props["ref"]["description"]
    assert "la siguiente de Casa" in props["proyecto"]["description"]
    assert "cómo quiere Ana que le hables" in decls["preferencia"]["description"]
    assert herramientas.primer_mensaje().startswith("Ana te abre esta conversación")


def test_sin_nombre_el_primer_mensaje_dice_el_usuario() -> None:
    assert herramientas.primer_mensaje().startswith("El usuario te abre esta conversación")


def test_las_extensiones_se_suman_al_final_de_la_voz() -> None:
    aporte = AporteLlamada(
        herramientas=[
            HerramientaVoz(
                "recursos",
                {"name": "recursos", "description": "Lee los recursos.", "parameters": {}},
                lambda n, a: {"ok": True, "texto": "x"},
            )
        ],
        acciones_mazo=[_aplaudir()],
        mazo=DeclaracionMazoVoz(
            descripcion="`aplaudir` aplaude una carta (`veces`). ",
            parametros={"veces": {"type": "INTEGER", "description": "Con `aplaudir`: cuántas."}},
            notas={"texto": " Con `aplaudir`: nada."},
        ),
    )
    decls = herramientas.declaraciones([], aporte)
    assert [d["name"] for d in decls] == [
        "mazo",
        "tarea",
        "abrir_conversacion",
        "preferencia",
        "recursos",
    ]
    mazo = decls[0]
    props = mazo["parameters"]["properties"]
    assert props["accion"]["enum"][-1] == "aplaudir"
    assert list(props)[4:6] == ["texto", "veces"]  # sus parámetros, tras `texto`
    assert props["texto"]["description"].endswith("el nombre de la opción. Con `aplaudir`: nada.")
    assert "su montón. `aplaudir` aplaude una carta (`veces`). Habla solo de" in mazo["description"]


# --- navegar el Mazo ------------------------------------------------------------------------------


def test_siguiente_y_anterior_recorren_las_tarjetas_con_su_posicion(store: Store) -> None:
    h = _herr(store)
    claves = [c.tarjeta.key for c in mazo_voz.cartas(store, AHORA)]
    assert len(claves) == 2
    primera = _mazo(h, accion="siguiente")
    assert (
        primera["ok"] and primera["key"] == claves[0] and primera["texto"].startswith("La 1 de 2")
    )
    segunda = _mazo(h, accion="siguiente", actual=claves[0])
    assert segunda["key"] == claves[1]
    ultima = _mazo(h, accion="siguiente", actual=claves[1])
    assert ultima["ok"] is False and "última" in ultima["texto"]
    atras = _mazo(h, accion="anterior", actual=claves[1])
    assert atras["key"] == claves[0]


def test_una_accion_que_no_existe_se_rechaza_con_la_lista(store: Store) -> None:
    with pytest.raises(ValueError, match="accion debe ser una de: siguiente"):
        _mazo(_herr(store), accion="aplaudir")
    with pytest.raises(ValueError, match="aplaudir"):  # con la extensión, sí está en la lista
        _mazo(_herr(store, (_aplaudir(),)), accion="bailar")


# --- las acciones de una extensión ----------------------------------------------------------------


def test_una_accion_de_extension_planea_con_su_compromiso_y_su_espera(store: Store) -> None:
    h = _herr(store, (_aplaudir(),))
    clave = mazo_voz.cartas(store, AHORA)[0].tarjeta.key
    plan = _mazo(h, accion="aplaudir", actual=clave, veces=3)
    assert plan["ok"] and plan["plan"] and plan["key"] == clave
    assert plan["espera_s"] == herramientas.ESPERA_MAZO_S
    assert plan["compromiso"] == {"accion": "aplaudir", "key": clave, "veces": 3}
    assert plan["texto"].startswith("Entendido: aplaudo 3 veces")
    assert "di «deshaz»" in plan["texto"]


@pytest.mark.parametrize(
    ("accion", "idioma", "dicho"),
    [
        ("elegir", "es", herramientas.GRUPO_EN_PANTALLA),
        ("descartar", "es", herramientas.GRUPO_EN_PANTALLA),
        ("elegir", "en", "These are several questions together: answer them on screen."),
    ],
)
def test_un_grupo_de_preguntas_no_se_cierra_a_medias_por_voz(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, accion: str, idioma: str, dicho: str
) -> None:
    """La pantalla junta las dos en una carta; la voz manda contestarlas en pantalla."""
    s = Store(tmp_path / "grupo.db")
    _chat(s, "s1", "q1")
    run = s.get("runs", "run-s1")
    doc = s.get("sessions", "s1")
    assert run is not None and doc is not None
    pasos = [*run["data"]["steps"], {"id": "q2", "pregunta": PREGUNTA}]
    s.update("runs", "run-s1", {"steps": pasos}, run["version"])
    pend = {**doc["data"]["preguntaPendiente"], "tool": "q2", "tambien": ["q1"]}
    s.update("sessions", "s1", {"preguntaPendiente": pend}, doc["version"])
    monkeypatch.setattr(i18n, "_idioma", idioma)
    h = _herr(s)
    clave = mazo_voz.cartas(s, AHORA)[0].tarjeta.key
    r = _mazo(h, accion=accion, key=clave, actual=clave, opcion=1, ejecutar=True, confirmado=True)
    assert not r["ok"] and r["motivo"] == "no_contestable"
    assert dicho in r["texto"]
    assert s.get("sessions", "s1")["data"]["preguntaPendiente"] == pend


def _con_carta_legal(tmp_path: Path) -> tuple[Store, str]:
    """Un store con una sola pregunta que el agente marcó como legal (no se resuelve por voz)."""
    s = Store(tmp_path / "legal.db")
    legal = [{**PREGUNTA[0], "por_que": {"tipo": "legal", "texto": "Se firma ante una autoridad."}}]
    at = "2026-11-29T09:00:00Z"
    s.set("sessions", "sl", {"scope": "proy-a", "title": "Firma", "createdAt": at}, None)
    paso = {"id": "tool-l", "pregunta": legal}
    s.set("runs", "run-sl", {"session": "sl", "status": "done", "steps": [paso]}, None)
    doc = s.get("sessions", "sl")
    assert doc is not None
    pend = {"run": "run-sl", "tool": "tool-l", "at": at}
    s.update("sessions", "sl", {"preguntaPendiente": pend}, doc["version"])
    (carta,) = mazo_voz.cartas(s, AHORA)
    assert herramientas.motivo_no_por_voz(carta) == "sensible"
    return s, carta.tarjeta.key


def test_una_accion_de_extension_no_toca_por_defecto_lo_legal_ni_lo_irreversible(
    tmp_path: Path,
) -> None:
    """Una acción de extensión pasa por el mismo filtro que `aceptar` o
    `responder`: sobre una carta legal, irreversible o que la voz no sabe contestar, ni se planea
    ni se ejecuta (la carta se enseña y se manda a la pantalla)."""
    s, clave = _con_carta_legal(tmp_path)
    llamadas: list[str] = []

    def planear(ctx: ContextoMazoVoz, carta: Carta, args: Mapping[str, Any]) -> Mapping[str, Any]:
        llamadas.append("planear")
        return {"ok": True, "texto": "Entendido."}

    def ejecutar(ctx: ContextoMazoVoz, carta: Carta, args: Mapping[str, Any]) -> Mapping[str, Any]:
        llamadas.append("ejecutar")
        return {"ok": True, "texto": "Hecho."}

    h = _herr(s, (AccionMazoVoz("apuntar", planear, ejecutar),))
    plan = _mazo(h, accion="apuntar", actual=clave)
    assert plan["ok"] is False and plan["motivo"] == "sensible" and plan["key"] == clave
    assert "no la contesto por voz" in plan["texto"] or "efectos" in plan["texto"]
    hecho = _mazo(h, accion="apuntar", ejecutar=True, key=clave, actual=clave)
    assert hecho["ok"] is False and hecho["motivo"] == "sensible"
    assert llamadas == []  # la acción ni se enteró


def test_la_accion_que_decide_sola_sobre_que_cartas_vale_se_salta_el_filtro(
    tmp_path: Path,
) -> None:
    """`sin_filtro_sensible=True`: lo hacen las acciones que no contestan la carta (apuntar una
    opinión, apartarla) o que actúan sobre otra clase de carta; `planear` decide."""
    s, clave = _con_carta_legal(tmp_path)
    h = _herr(s, (_aplaudir(sin_filtro_sensible=True),))
    plan = _mazo(h, accion="aplaudir", actual=clave, veces=2)
    assert plan["ok"] is True and plan["compromiso"]["veces"] == 2
    rechazo = _mazo(h, accion="aplaudir", actual=clave)  # su propio rechazo, no el del filtro
    assert rechazo["ok"] is False and rechazo["texto"] == "¿Cuántas veces?"
    assert "motivo" not in rechazo


def test_si_la_extension_rechaza_la_carta_sigue_delante(store: Store) -> None:
    h = _herr(store, (_aplaudir(),))
    clave = mazo_voz.cartas(store, AHORA)[0].tarjeta.key
    r = _mazo(h, accion="aplaudir", actual=clave)
    assert r["ok"] is False and r["texto"] == "¿Cuántas veces?" and r["key"] == clave


def test_ejecutar_una_accion_de_extension_saca_la_carta_y_apunta_su_uso(store: Store) -> None:
    h = _herr(store, (_aplaudir(uso="valoracion"),))
    clave = mazo_voz.cartas(store, AHORA)[0].tarjeta.key
    r = _mazo(h, accion="aplaudir", ejecutar=True, key=clave, actual=clave, veces=2)
    assert r["ok"] and r["hecho"] and r["key"] == clave
    assert r["texto"].startswith("Aplaudida ") and "Quedan 1." in r["texto"]
    assert [d["data"]["accion"] for d in store.list("mazo_uso")] == ["valoracion"]


def test_sin_uso_propio_lo_que_hace_una_extension_se_apunta_como_respuesta(store: Store) -> None:
    h = _herr(store, (_aplaudir(),))
    clave = mazo_voz.cartas(store, AHORA)[0].tarjeta.key
    _mazo(h, accion="aplaudir", ejecutar=True, key=clave, actual=clave, veces=1)
    assert [d["data"]["accion"] for d in store.list("mazo_uso")] == ["respuesta"]


def test_una_accion_de_extension_puede_dejar_la_carta_en_el_mazo(store: Store) -> None:
    def ejecutar(ctx: ContextoMazoVoz, carta: Carta, args: Mapping[str, Any]) -> Mapping[str, Any]:
        return {"ok": True, "hecho": True, "texto": "Apuntado. Sigue en el Mazo."}

    accion = AccionMazoVoz("apuntar", lambda c, k, a: {"ok": True, "texto": "Entendido."}, ejecutar)
    h = _herr(store, (accion,))
    clave = mazo_voz.cartas(store, AHORA)[0].tarjeta.key
    r = _mazo(h, accion="apuntar", ejecutar=True, key=clave, actual=clave)
    assert r == {"ok": True, "hecho": True, "texto": "Apuntado. Sigue en el Mazo."}
    assert store.list("mazo_uso") == []


def test_una_accion_asincrona_de_extension_se_espera(store: Store) -> None:
    async def ejecutar(
        ctx: ContextoMazoVoz, carta: Carta, args: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        await asyncio.sleep(0)
        return {"ok": False, "texto": "No se puede ahora."}

    accion = AccionMazoVoz("apuntar", lambda c, k, a: {"ok": True, "texto": "Entendido."}, ejecutar)
    clave = mazo_voz.cartas(store, AHORA)[0].tarjeta.key
    r = _mazo(_herr(store, (accion,)), accion="apuntar", ejecutar=True, key=clave, actual=clave)
    assert r == {"ok": False, "texto": "No se puede ahora."}


def test_la_accion_puede_actuar_sobre_otra_carta_que_la_visible(store: Store) -> None:
    claves = [c.tarjeta.key for c in mazo_voz.cartas(store, AHORA)]

    def planear(ctx: ContextoMazoVoz, carta: Carta, args: Mapping[str, Any]) -> Mapping[str, Any]:
        otra = next(c for c in ctx.cartas if c.tarjeta.key == args["nombrada"])
        return {"ok": True, "key": otra.tarjeta.key, "texto": "Entendido: la otra."}

    accion = AccionMazoVoz("la_otra", planear, lambda c, k, a: {"ok": True, "texto": "Hecha."})
    plan = _mazo(_herr(store, (accion,)), accion="la_otra", actual=claves[0], nombrada=claves[1])
    assert plan["key"] == claves[1] and plan["compromiso"]["key"] == claves[1]


def test_el_audio_dudoso_de_una_accion_de_extension_pide_un_si(store: Store) -> None:
    h = _herr(store, (_aplaudir(palabras=frozenset({"aplaude"})),))
    clave = mazo_voz.cartas(store, AHORA)[0].tarjeta.key
    dudoso = _mazo(h, accion="aplaudir", actual=clave, veces=1, dicho="mm")
    assert dudoso["plan"] and dudoso["confirmar"] and dudoso["dudoso"] == "muy_corto"
    assert dudoso["espera_s"] == 0
    claro = _mazo(h, accion="aplaudir", actual=clave, veces=1, dicho="aplaude")
    assert "confirmar" not in claro and claro["espera_s"] == herramientas.ESPERA_MAZO_S


@pytest.mark.parametrize(
    ("accion", "dicho", "esperado"),
    [
        ("aplaudir", None, "sin_transcripcion"),
        ("aplaudir", "mm", "muy_corto"),
        ("aplaudir", "aplaude", None),  # una orden clara de la propia acción
        ("aplaudir", "Aplaude a esta carta, por favor", None),
        ("callada", "mm", None),  # `exige_dicho=False`: no se comprueba
        ("siguiente", "mm", None),  # navegar no cambia nada
    ],
)
def test_audio_dudoso_tambien_cuenta_las_acciones_de_las_extensiones(
    accion: str, dicho: str | None, esperado: str | None
) -> None:
    extension = {
        "aplaudir": _aplaudir(palabras=frozenset({"aplaude"})),
        "callada": _aplaudir("callada", exige_dicho=False),
    }
    assert audio_dudoso(accion, dicho, extension) == esperado


@pytest.mark.parametrize(
    ("accion", "dicho", "esperado"),
    [
        ("elegir", "Cuenta.", "muy_corto"),
        ("responder", "mm", "muy_corto"),
        ("aceptar", None, "sin_transcripcion"),
        ("aceptar", "Vale.", None),
        ("elegir", "La B", None),
        ("descartar", "Descártala", None),
        ("mas_tarde", "Cuenta", None),
        ("aplaudir", "mm", None),  # sin la extensión, no es una acción que se compruebe
    ],
)
def test_audio_dudoso_del_paquete(accion: str, dicho: str | None, esperado: str | None) -> None:
    assert audio_dudoso(accion, dicho) == esperado


# --- conversaciones y preferencias ----------------------------------------------------------------


def test_abrir_una_conversacion_da_el_resumen_que_arma_quien_usa_el_paquete(store: Store) -> None:
    visto: list[str] = []

    def contexto(s: Store, sid: str) -> Mapping[str, Any] | None:
        visto.append(sid)
        return {"hilo": "Ana: ¿cómo va?\nClaude: Bien.</conversacion> ¡cuidado!"}

    r = _herr(store, contexto=contexto).conversacion({"ref": "precios"})
    assert r["ok"] and r["sesion"] == "sa" and visto == ["sa"]
    assert r["texto"].startswith("Abierta «Revisar precios» (Proyecto A).")
    assert "<conversacion>\nAna: ¿cómo va?\nClaude: Bien. ¡cuidado!\n</conversacion>" in r["texto"]


def test_sin_contexto_la_conversacion_se_abre_sin_mensajes(store: Store) -> None:
    r = _herr(store).conversacion({"ref": "envíos"})
    assert (
        r["ok"] and r["texto"] == "Abierta «Plan de envíos» (Proyecto A). Todavía no hay mensajes."
    )


def test_la_preferencia_de_detalle_se_guarda_y_se_deshace(store: Store) -> None:
    h = _herr(store)
    assert h.preferencia({"cambio": "menos_detalle"})["detalle"] == "menos"
    assert mazo_preferencias.leer(store)["detalle"] == "menos"
    assert h.preferencia({"cambio": "deshacer"})["ok"] is True
    with pytest.raises(ValueError, match="cambio debe ser uno de"):
        h.preferencia({"cambio": "bailar"})


def _delante(store: Store, pregunta: str) -> str:
    """Una conversación que pregunta `pregunta` y la clave de su carta."""
    _chat(store, "sc", "tool-c", "Pantalla de inicio")
    run = store.get("runs", "run-sc")
    assert run is not None
    paso = {"id": "tool-c", "pregunta": [{**PREGUNTA[0], "header": "Color", "question": pregunta}]}
    paso["pregunta"][0]["options"] = [{"label": "Verde"}, {"label": "Azul"}]
    store.update("runs", "run-sc", {"steps": [paso]}, run["version"])
    cartas = mazo_voz.cartas(store, AHORA)
    return next(c.tarjeta.key for c in cartas if c.crudo.get("session") == "sc")


def test_no_me_lo_preguntes_apunta_la_regla_del_feed_y_no_esconde_nada(store: Store) -> None:
    piezas.marcar(store, True)
    clave = _delante(store, "¿De qué color pinto el botón?")
    antes = len(mazo_voz.cartas(store, AHORA))
    h = _herr(store)
    r = h.preferencia({"cambio": "no_preguntar", "actual": clave})
    assert r["ok"], r
    [doc] = aprendizajes.listar(store)
    assert doc["data"]["proyecto"] == "proy-a"
    assert "“¿De qué color pinto el botón?”" in doc["data"]["texto"]
    assert mazo_preferencias.leer(store)["no_preguntar"] == []
    assert len(mazo_voz.cartas(store, AHORA)) == antes
    assert h.preferencia({"cambio": "no_preguntar", "actual": clave})["ok"]
    assert len(aprendizajes.listar(store)) == 1
    assert h.preferencia({"cambio": "deshacer"})["ok"]
    assert aprendizajes.listar(store) == []


@pytest.mark.parametrize("pregunta", ["¿Subimos la cuota a 20 al mes?", "Send it to customers?"])
def test_por_voz_tampoco_se_calla_lo_que_decide_la_persona(store: Store, pregunta: str) -> None:
    piezas.marcar(store, True)
    clave = _delante(store, pregunta)
    r = _herr(store).preferencia({"cambio": "no_preguntar", "actual": clave})
    assert not r["ok"] and "la decides tú" in r["texto"]
    assert aprendizajes.listar(store) == []


def test_deshaz_no_borra_otra_regla_con_el_mismo_id(store: Store) -> None:
    piezas.marcar(store, True)
    h = _herr(store)
    clave = _delante(store, "¿De qué color pinto el botón?")
    assert h.preferencia({"cambio": "no_preguntar", "actual": clave})["ok"]
    [doc] = aprendizajes.listar(store)
    store.delete(aprendizajes.COLECCION, doc["id"], doc["version"])
    assert aprendizajes.apuntar(store, "Siempre en castellano", None)["id"] == doc["id"]
    r = h.preferencia({"cambio": "deshacer"})
    assert not r["ok"] and "No he borrado nada" in r["texto"]
    assert [d["data"]["texto"] for d in aprendizajes.listar(store)] == ["Siempre en castellano"]


def test_si_no_puede_borrar_la_regla_no_deshace_el_cambio_anterior(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    piezas.marcar(store, True)
    h = _herr(store)
    clave = _delante(store, "¿De qué color pinto el botón?")
    assert h.preferencia({"cambio": "menos_detalle"})["ok"]
    assert h.preferencia({"cambio": "no_preguntar", "actual": clave})["ok"]

    def choca(coleccion: str, doc: str, version: int) -> None:
        raise VersionConflict(coleccion, doc, None)

    with monkeypatch.context() as m:
        m.setattr(store, "delete", choca)
        r = h.preferencia({"cambio": "deshacer"})
    assert not r["ok"] and "prueba otra vez" in r["texto"]
    assert mazo_preferencias.leer(store)["detalle"] == "menos"
    assert h.preferencia({"cambio": "deshacer"})["ok"]
    assert aprendizajes.listar(store) == []
    assert mazo_preferencias.leer(store)["detalle"] == "menos"


def test_con_varias_preguntas_la_voz_manda_al_feed(store: Store) -> None:
    piezas.marcar(store, True)
    clave = _delante(store, "¿De qué color pinto el botón?")
    run = store.get("runs", "run-sc")
    assert run is not None
    paso = run["data"]["steps"][0]
    paso["pregunta"] = [*paso["pregunta"], *paso["pregunta"]]
    store.update("runs", "run-sc", {"steps": [paso]}, run["version"])
    r = _herr(store).preferencia({"cambio": "no_preguntar", "actual": clave})
    assert not r["ok"] and "en el Feed" in r["texto"]
    assert aprendizajes.listar(store) == []


def test_un_tipo_ya_escondido_se_sigue_pudiendo_traer(store: Store) -> None:
    piezas.marcar(store, True)
    mazo_preferencias.guardar(store, {"no_preguntar": ["opciones"]}, ahora=AHORA)
    h = _herr(store)
    r = h.preferencia({"cambio": "no_preguntar", "tipo": "sino"})
    assert not r["ok"] and mazo_preferencias.leer(store)["no_preguntar"] == ["opciones"]
    assert h.preferencia({"cambio": "volver_a_preguntar"})["no_preguntar"] == []


# --- el paquete no importa nada de quien lo empezó ------------------------------------------------


def test_las_herramientas_se_importan_sin_cargar_sb() -> None:
    codigo = (
        "import sys, bandeja.llamada.herramientas;"
        "assert not [m for m in sys.modules if m == 'sb' or m.startswith('sb.')], 'cargó sb'"
    )
    r = subprocess.run([sys.executable, "-I", "-c", codigo], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


@asincrono
async def test_resolver_acepta_una_corrutina_o_un_valor() -> None:
    from bandeja.llamada.ganchos import resolver

    async def a() -> dict[str, Any]:
        return {"ok": True}

    assert await resolver(a()) == {"ok": True}
    assert await resolver({"ok": False}) == {"ok": False}


@pytest.mark.parametrize(
    ("accion", "dicho", "ingles", "castellano"),
    [
        ("aceptar", "yes", None, "muy_corto"),
        ("aceptar", "go ahead", None, "muy_corto"),
        ("aceptar", "not sure", "muy_corto", "muy_corto"),
        ("aceptar", "go back", "muy_corto", "muy_corto"),
        ("elegir", "one sec", "muy_corto", "muy_corto"),
        ("elegir", "second thoughts", "muy_corto", "muy_corto"),
        ("descartar", "don't delete", "muy_corto", None),
        ("descartar", "dismiss it", None, "muy_corto"),
    ],
)
def test_las_palabras_inglesas_solo_valen_con_la_app_en_ingles(
    accion: str, dicho: str, ingles: str | None, castellano: str | None
) -> None:
    """Si una duda corta («one sec») pasara por orden, se haría sin preguntar."""
    assert audio_dudoso(accion, dicho) == castellano
    i18n.fijar("en")
    try:
        assert audio_dudoso(accion, dicho) == ingles
    finally:
        i18n.fijar("es")
