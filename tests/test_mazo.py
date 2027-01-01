"""La bandeja en mazo: descartar, más tarde, calidad de las preguntas y devolver."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import bandeja
from bandeja.store import Store, VersionConflict
from bandeja.volcado import importar

FIX = Path(__file__).parent / "fixtures" / "tablero_min"
AHORA = datetime(2026, 11, 30, 12, 0, tzinfo=UTC)
CONTEXTO = {
    "por_que": {"tipo": "estrategia", "texto": "Gasta dinero y cambia lo decidido."},
    "desbloquea": "Las pruebas de impresión.",
    "si_no": "Nada se rompe: siguen paradas.",
}


def _cos(scope: str) -> str:
    """Quién abre los chats de un proyecto en estas pruebas (`Config.owner_chat = {scope}-cos`)."""
    return f"{scope}-cos"


def _q(**extra: Any) -> list[dict[str, Any]]:
    base: dict[str, Any] = {
        "question": "¿Qué precio?",
        "header": "Precio",
        "multiSelect": False,
        "options": [
            {"label": "9 €/mes (Recomendada)", "description": "Más altas, menos margen."},
            {"label": "12 €/mes", "description": "Equilibrio entre altas y margen."},
        ],
        **CONTEXTO,
    }
    return [{**base, **extra}]


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    importar(s, FIX)
    return s


def _chat(store: Store, sid: str, tool: str, preguntas: list[dict[str, Any]], at: str) -> None:
    store.set("sessions", sid, {"scope": "proy-a", "title": "Charla", "createdAt": at}, None)
    paso = {"id": tool, "pregunta": preguntas}
    store.set("runs", f"run-{sid}", {"session": sid, "status": "done", "steps": [paso]}, None)
    doc = store.get("sessions", sid)
    assert doc is not None
    pend = {"run": f"run-{sid}", "tool": tool, "at": at}
    store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])


def _con_imagen(store: Store, sid: str, vid: str, at: str) -> None:
    store.set(
        "sessions",
        sid,
        {
            "scope": "proy-a",
            "title": "Visual",
            "lastRun": {"id": "r-" + sid, "status": "done", "endedAt": at},
        },
        None,
    )
    paso = {"visual": {"id": vid, "clase": "imagen", "titulo": "Casa", "origen": "generada"}}
    store.set(
        "runs", "r-" + sid, {"session": sid, "status": "done", "endedAt": at, "steps": [paso]}, None
    )


# --- calidad: «mal planteada» -------------------------------------------------------------------


def test_una_pregunta_completa_esta_bien_planteada() -> None:
    assert bandeja.calidad_chat(_q()) == {"ok": True, "motivos": []}


def test_sin_resumen_la_pregunta_esta_mal_planteada() -> None:
    sin = _q()
    del sin[0]["por_que"]
    c = bandeja.calidad_chat(sin)
    assert c["ok"] is False and any("resumen" in m for m in c["motivos"])


def test_un_aviso_informativo_no_esta_mal_planteado() -> None:
    """No pide decidir, así que no necesita resumen ni efecto en su opción «Entendido»."""
    aviso = [
        {
            "question": "El PR ya está en main.",
            "header": "Aviso",
            "multiSelect": False,
            "informativo": True,
            "options": [{"label": "Entendido", "description": ""}],
        }
    ]
    assert bandeja.calidad_chat(aviso) == {"ok": True, "motivos": []}


def test_opciones_sin_efecto_estan_mal_planteadas() -> None:
    q = _q(options=[{"label": "A", "description": ""}, {"label": "B", "description": "B"}])
    c = bandeja.calidad_chat(q)
    assert c["ok"] is False and any("efecto" in m for m in c["motivos"])


def test_la_pregunta_antigua_sin_contexto_sale_mal_planteada(store: Store) -> None:
    antigua = [{"question": "¿Color?", "header": "Color", "multiSelect": False, "options": []}]
    _chat(store, "s1", "t1", antigua, "2026-11-29T09:00:00Z")
    _chat(store, "s2", "t2", _q(), "2026-11-29T10:00:00Z")
    por_id = {p["id"]: p for p in bandeja.items(store, None, AHORA)["preguntas_chat"]}
    assert por_id["t1"]["calidad"]["ok"] is False
    assert por_id["t2"]["calidad"] == {"ok": True, "motivos": []}


def test_la_pregunta_de_tarea_lleva_calidad(store: Store) -> None:
    store.set(
        "tasks",
        "T-9",
        {
            "status": "blocked-question",
            "scope": "proy-a",
            "title": "Precio",
            "question": {
                "id": "q1",
                "to": "yo",
                "text": "¿Qué precio de lanzamiento ponemos al plan Pro?",
                "options": ["A) 9 € al mes: más altas, menos margen", "B) 12 € al mes: equilibrio"],
            },
        },
        None,
    )
    it = {i["id"]: i for i in bandeja.items(store, None, AHORA)["preguntas"]}
    assert it["T-9"]["calidad"]["ok"] is True
    assert it["T-1"]["calidad"]["ok"] is False  # «A) Publicar»: sin efecto que decidir


# --- descartar / restaurar -------------------------------------------------------------------


def test_los_items_llevan_clave_y_plazo(store: Store) -> None:
    it = bandeja.items(store, None, AHORA)["preguntas"][0]
    assert it["key"].startswith("t:T-1@") and "due" in it
    _chat(store, "s1", "t1", _q(), "2026-11-29T09:00:00Z")
    assert bandeja.items(store, None, AHORA)["preguntas_chat"][0]["key"] == "c:t1"


def test_descartar_saca_la_tarjeta_y_no_vuelve(store: Store) -> None:
    clave = bandeja.items(store, None, AHORA)["preguntas"][0]["key"]
    bandeja.descartar(store, clave, ahora=AHORA)
    assert bandeja.items(store, None, AHORA)["preguntas"] == []
    # ni más tarde, ni con otra lectura: queda en el almacén
    assert bandeja.items(store, None, AHORA + timedelta(days=30))["preguntas"] == []
    assert store.get("tasks", "T-1")["data"]["status"] == "blocked-question"  # type: ignore[index]


def test_descartar_una_pregunta_de_la_tarea_no_toca_la_siguiente_pregunta(store: Store) -> None:
    clave = bandeja.items(store, None, AHORA)["preguntas"][0]["key"]
    bandeja.descartar(store, clave, ahora=AHORA)
    doc = store.get("tasks", "T-1")
    assert doc is not None
    q = dict(
        doc["data"]["question"], text="¿Y si lo dejamos para enero?", at="2026-11-30T11:00:00Z"
    )
    store.update("tasks", "T-1", {"question": q}, doc["version"])
    assert [i["id"] for i in bandeja.items(store, None, AHORA)["preguntas"]] == ["T-1"]


def test_restaurar_devuelve_la_tarjeta_y_es_idempotente(store: Store) -> None:
    clave = bandeja.items(store, None, AHORA)["preguntas"][0]["key"]
    bandeja.descartar(store, clave, ahora=AHORA)
    assert bandeja.restaurar(store, clave) is True
    assert [i["id"] for i in bandeja.items(store, None, AHORA)["preguntas"]] == ["T-1"]
    assert bandeja.restaurar(store, clave) is False


def test_descartar_dos_veces_no_falla(store: Store) -> None:
    clave = bandeja.items(store, None, AHORA)["preguntas"][0]["key"]
    bandeja.descartar(store, clave, ahora=AHORA)
    bandeja.descartar(store, clave, ahora=AHORA + timedelta(minutes=1))
    assert bandeja.items(store, None, AHORA)["preguntas"] == []


def test_descartar_pregunta_de_chat_e_imagen(store: Store) -> None:
    _chat(store, "s1", "t1", _q(), "2026-11-29T09:00:00Z")
    _con_imagen(store, "s2", "a" * 32, "2026-11-30T11:00:00Z")
    b = bandeja.items(store, None, AHORA)
    assert [p["key"] for p in b["preguntas_chat"]] == ["c:t1"]
    assert [v["key"] for v in b["visuales_por_juzgar"]] == ["v:" + "a" * 32]
    bandeja.descartar(store, "c:t1", ahora=AHORA)
    bandeja.descartar(store, "v:" + "a" * 32, ahora=AHORA)
    b = bandeja.items(store, None, AHORA)
    assert b["preguntas_chat"] == [] and b["visuales_por_juzgar"] == []


@pytest.mark.parametrize(
    "clave", ["", "1:1", "X:1", "xy:1", "t:", "c:a b", "c:../x", "c:" + "a" * 300, 5, None]
)
def test_una_clave_mal_formada_se_rechaza(store: Store, clave: Any) -> None:
    with pytest.raises(ValueError):
        bandeja.descartar(store, clave, ahora=AHORA)


def test_una_extension_puede_apartar_tarjetas_con_su_propio_prefijo(store: Store) -> None:
    """`a:` y `o:` (tarjetas de una extensión) se descartan, posponen y restauran igual."""
    bandeja.descartar(store, "a:DEMO-12", ahora=AHORA)
    bandeja.posponer_mazo(store, "o:g-1", hasta=AHORA + timedelta(hours=2), ahora=AHORA)
    assert store.get(bandeja.MAZO, "a:DEMO-12")["data"]["estado"] == "descartada"  # type: ignore[index]
    assert store.get(bandeja.MAZO, "o:g-1")["data"]["estado"] == "pospuesta"  # type: ignore[index]
    assert bandeja.restaurar(store, "a:DEMO-12") is True
    assert bandeja.restaurar(store, "o:g-1") is True


# --- más tarde de lo que no es una tarea ------------------------------------------------------


def test_posponer_una_pregunta_de_chat_la_aparta_hasta_su_hora(store: Store) -> None:
    _chat(store, "s1", "t1", _q(), "2026-11-29T09:00:00Z")
    hasta = AHORA + timedelta(hours=1)
    bandeja.posponer_mazo(store, "c:t1", hasta=hasta, ahora=AHORA)
    b = bandeja.items(store, None, AHORA)
    assert b["preguntas_chat"] == []
    assert [(p["key"], p["tipo"], p["hasta"]) for p in b["pospuestas_mazo"]] == [
        ("c:t1", "chat", "2026-11-30T13:00:00Z")
    ]
    later = bandeja.items(store, None, AHORA + timedelta(hours=2))  # a su hora vuelve sola
    assert [p["id"] for p in later["preguntas_chat"]] == ["t1"] and later["pospuestas_mazo"] == []


def test_posponer_en_el_pasado_o_demasiado_lejos_se_rechaza(store: Store) -> None:
    _chat(store, "s1", "t1", _q(), "2026-11-29T09:00:00Z")
    with pytest.raises(ValueError):
        bandeja.posponer_mazo(store, "c:t1", hasta=AHORA - timedelta(minutes=1), ahora=AHORA)
    with pytest.raises(ValueError):
        bandeja.posponer_mazo(store, "c:t1", hasta=AHORA + timedelta(days=400), ahora=AHORA)


def test_restaurar_una_pospuesta_la_trae_ahora(store: Store) -> None:
    _chat(store, "s1", "t1", _q(), "2026-11-29T09:00:00Z")
    bandeja.posponer_mazo(store, "c:t1", hasta=AHORA + timedelta(hours=5), ahora=AHORA)
    bandeja.restaurar(store, "c:t1")
    assert [p["id"] for p in bandeja.items(store, None, AHORA)["preguntas_chat"]] == ["t1"]


# --- devolver al equipo -----------------------------------------------------------------------


def test_devolver_pasa_la_pregunta_al_cos_sin_contar_como_decision(store: Store) -> None:
    doc = store.get("tasks", "T-1")
    assert doc is not None
    bandeja.devolver(store, "T-1", if_version=doc["version"], ahora=AHORA, owner_de=_cos)
    t = store.get("tasks", "T-1")["data"]  # type: ignore[index]
    assert t["question"]["to"] == "web-cos" and not t["question"].get("answer")
    assert t["status"] == "blocked-question"
    assert "tiempoUsuario" not in t and "qlog" not in t
    assert t["lastAction"]["by"] == "yo" and "mal planteada" in t["lastAction"]["summary"]
    assert bandeja.items(store, None, AHORA)["preguntas"] == []


def test_devolver_con_version_vieja_o_sin_pregunta_abierta_falla(store: Store) -> None:
    with pytest.raises(VersionConflict):
        bandeja.devolver(store, "T-1", if_version=99, ahora=AHORA)
    doc = store.get("tasks", "T-2")
    assert doc is not None
    with pytest.raises(ValueError):
        bandeja.devolver(store, "T-2", if_version=doc["version"], ahora=AHORA)


def test_el_texto_de_devolver_una_pregunta_de_chat_dice_que_no_es_una_decision() -> None:
    # La devolución de una pregunta de conversación es un mensaje que cita la pregunta
    # (`respondeA`), como cualquier respuesta; el texto deja claro que el usuario no decidió.
    t = bandeja.texto_devolucion("Precio")
    assert "no es una decisión" in t.lower() and "Precio" in t


# --- descartar una pregunta de tarea la cierra de verdad ---


def test_descartar_una_tarea_la_pasa_al_cos_con_su_nota_y_sin_contar_como_decision(
    store: Store,
) -> None:
    doc = store.get("tasks", "T-1")
    assert doc is not None
    bandeja.descartar_tarea(store, "T-1", if_version=doc["version"], ahora=AHORA, owner_de=_cos)
    t = store.get("tasks", "T-1")["data"]  # type: ignore[index]
    assert t["question"]["to"] == "web-cos" and not t["question"].get("answer")
    assert t["status"] == "blocked-question"
    assert "tiempoUsuario" not in t and "qlog" not in t
    assert t["lastAction"]["by"] == "yo" and "ya no aplica" in t["lastAction"]["summary"]
    assert "Descartada" in t["lastAction"]["summary"]
    assert bandeja.items(store, None, AHORA)["preguntas"] == []  # ya no es «a el usuario»


def test_descartar_una_tarea_con_version_vieja_o_ya_cerrada_falla(store: Store) -> None:
    with pytest.raises(VersionConflict):
        bandeja.descartar_tarea(store, "T-1", if_version=99, ahora=AHORA)
    doc = store.get("tasks", "T-2")
    assert doc is not None
    with pytest.raises(ValueError):
        bandeja.descartar_tarea(store, "T-2", if_version=doc["version"], ahora=AHORA)


def test_el_texto_de_descartar_una_pregunta_de_chat_la_cierra_sin_pedir_respuesta() -> None:
    t = bandeja.texto_descarte("Precio").lower()
    assert "descarta" in t and "ya no aplica" in t and "no es una decisión" in t


def test_la_pregunta_de_chat_trae_los_textos_de_cierre(store: Store) -> None:
    _chat(store, "s1", "t1", _q(), "2026-11-29T09:00:00Z")
    it = bandeja.items(store, None, AHORA)["preguntas_chat"][0]
    assert "devuelve" in it["devolucion"].lower() and "descarta" in it["descarte"].lower()


def test_devolver_y_descartar_quitan_el_aplazamiento_de_la_tarea(store: Store) -> None:
    for task_id, accion in (("T-1", bandeja.devolver), ("T-5", bandeja.descartar_tarea)):
        if task_id == "T-5":
            store.set(
                "tasks",
                "T-5",
                {
                    "status": "blocked-question",
                    "scope": "proy-a",
                    "title": "Otra",
                    "question": {"id": "q1", "to": "yo", "text": "¿Algo que decidir de verdad?"},
                },
                None,
            )
        doc = store.get("tasks", task_id)
        assert doc is not None
        v = bandeja.posponer(
            store, task_id, if_version=doc["version"], hasta=AHORA + timedelta(days=2), ahora=AHORA
        )
        accion(store, task_id, if_version=v["version"], ahora=AHORA)
        assert "snoozeUntil" not in store.get("tasks", task_id)["data"]  # type: ignore[index]


def test_los_items_de_tarea_dicen_su_estado(store: Store) -> None:
    it = bandeja.items(store, None, AHORA)["preguntas"][0]
    assert it["status"] == "blocked-question"


def test_visuales_por_juzgar_no_lee_los_runs_ya_vencidos(store: Store, monkeypatch: Any) -> None:
    """La sesión dice cuándo acabó su último run: pasada la ventana de 7 días no se lee el run (con
    sus pasos, hasta 1 MB cada uno) para descartarlo; si no, cada sondeo costaba tanto como el
    historial entero."""
    _con_imagen(store, "s-vieja", "b" * 32, "2026-11-01T10:00:00Z")
    _con_imagen(store, "s-nueva", "a" * 32, "2026-11-30T11:00:00Z")
    leidos: list[str] = []
    original = store.get

    def get(coll: str, doc_id: str) -> Any:
        if coll == "runs":
            leidos.append(doc_id)
        return original(coll, doc_id)

    monkeypatch.setattr(store, "get", get)
    b = bandeja.items(store, None, AHORA)
    assert [v["key"] for v in b["visuales_por_juzgar"]] == ["v:" + "a" * 32]
    assert not any("s-vieja" in r or "b" * 32 in r for r in leidos)
    assert len(leidos) == 1


def _enseno(
    store: Store, sid: str, pasos: list[dict[str, Any]], at: str, scope: str = "proy-a"
) -> None:
    store.set("sessions", sid, {"scope": scope, "title": "Charla", "createdAt": at}, None)
    run = {"session": sid, "status": "done", "endedAt": at, "steps": pasos}
    store.set("runs", f"r-{sid}", run, None)
    s = store.get("sessions", sid)
    assert s is not None
    store.update("sessions", sid, {"lastRun": {"id": f"r-{sid}", "endedAt": at}}, s["version"])


def test_todo_lo_que_el_chat_ensena_llega_al_mazo(store: Store) -> None:
    pasos = [
        {"visual": {"clase": c, "id": c[0] * 32, "titulo": c}} for c in ("video", "html", "pdf")
    ]
    pasos.append({"visual": {"clase": "url", "url": "https://demo.example/", "titulo": "Demo"}})
    pasos.append({"visual": {"clase": "video", "titulo": "falló: sin id"}})
    _enseno(store, "s1", pasos, "2026-11-30T11:00:00Z")
    ficha = {"vista": True, "nombre": "informe.pdf"}
    lista = bandeja.visuales_por_juzgar(store, None, AHORA, lambda _id: ficha)
    assert [v["clase"] for v in lista] == ["video", "html", "pdf", "url"]
    assert lista[2]["vista"] is True and lista[2]["nombre"] == "informe.pdf"
    assert lista[3]["url"] == "https://demo.example/"
    assert lista[3]["id"] == bandeja.id_de_enlace("r-s1", "https://demo.example/")


def _img(letra: str, origen: str) -> dict[str, Any]:
    v = {"clase": "imagen", "id": letra * 32, "titulo": letra, "origen": origen}
    return {"visual": v}


def test_un_concepto_ya_construido_no_sale_pero_el_del_siguiente_cambio_si(store: Store) -> None:
    pasos = [_img("a", "generada"), _img("b", "captura"), _img("c", "generada")]
    _enseno(store, "s1", pasos, "2026-11-30T11:00:00Z")
    lista = bandeja.visuales_por_juzgar(store, None, AHORA)
    assert [v["titulo"] for v in lista] == ["b", "c"]


def test_el_concepto_de_otra_conversacion_sale_hasta_que_su_tarea_se_entrega_con_captura(
    store: Store,
) -> None:
    _enseno(store, "s1", [_img("a", "generada")], "2026-11-30T11:00:00Z")
    s = store.get("sessions", "s1")
    assert s is not None
    store.update("sessions", "s1", {"task": "T-9"}, s["version"])
    entrega = {"at": "2026-11-30T11:30:00Z", "visuales": ["a" * 32, "b" * 32]}
    origenes = {"a" * 32: {"origen": "generada"}, "b" * 32: {"origen": "captura"}}

    def salen(**tarea: Any) -> int:
        previa = store.get("tasks", "T-9")
        store.set("tasks", "T-9", tarea, previa["version"] if previa else None)
        return len(bandeja.visuales_por_juzgar(store, None, AHORA, origenes.get))

    assert salen(status="running", deliverable=entrega) == 1
    assert salen(status="done", deliverable={**entrega, "visuales": ["a" * 32]}) == 1
    # un concepto posterior a la entrega es el siguiente cambio
    assert salen(status="done", deliverable={**entrega, "at": "2026-11-30T10:00:00Z"}) == 1
    # datos mal formados: sale, y la bandeja no se cae
    for mala in ("hecho", ["x"], {"at": None, "visuales": "x"}):
        assert salen(status="done", deliverable=mala) == 1
    assert salen(status="running", lane="cto", deliverable=entrega) == 1
    assert salen(status="running", lane={"entregada": "x"}, deliverable=entrega) == 0
    assert salen(status="done", deliverable=entrega) == 0


def test_las_pruebas_no_llegan_a_por_juzgar(store: Store) -> None:
    pasos = [
        {"visual": {"clase": "imagen", "id": i * 32, "titulo": i, **extra}}
        for i, extra in (("a", {"para": "prueba"}), ("b", {"para": "mirar"}), ("c", {}))
    ]
    _enseno(store, "s1", pasos, "2026-11-30T11:00:00Z")
    lista = bandeja.visuales_por_juzgar(store, None, AHORA)
    assert [v["titulo"] for v in lista] == ["b", "c"]  # lo anterior a `para` sigue llegando


def test_lo_de_un_turno_en_marcha_lleva_la_hora_en_que_se_enseno(store: Store) -> None:
    """Con la hora de inicio, lo recién enseñado en un encargo largo nacería viejo y hundido."""
    ensenado = {"at": "2026-11-30T11:59:00Z", "pasos": [_img("a", "dibujo")]}
    run = {"status": "running", "createdAt": "2026-11-30T08:00:00Z", "ensenado": ensenado}
    store.set("runs", "r1", run, None)
    ultimo = {"id": "r1", "status": "running"}
    store.set("sessions", "s1", {"scope": "proy-a", "title": "Charla", "lastRun": ultimo}, None)
    (v,) = bandeja.visuales_por_juzgar(store, None, AHORA)
    assert (v["titulo"], v["since"]) == ("a", "2026-11-30T11:59:00Z")


def test_la_pregunta_de_un_chat_lleva_lo_ensenado_en_su_turno(store: Store) -> None:
    _chat(store, "s1", "t1", _q(), "2026-11-29T09:00:00Z")
    run = store.get("runs", str(store.get("sessions", "s1")["data"]["preguntaPendiente"]["run"]))  # type: ignore[index]
    assert run is not None
    pasos = [{"visual": {"clase": "html", "id": "b" * 32, "titulo": "Maqueta"}}]
    store.update("runs", run["id"], {"steps": pasos + run["data"]["steps"]}, run["version"])
    (p,) = bandeja.preguntas_chat(store, None, AHORA)
    assert [(v["clase"], v["id"]) for v in p["visuales"]] == [("html", "b" * 32)]


def test_el_veredicto_de_un_video_no_habla_de_una_imagen() -> None:
    t = bandeja.texto_veredicto("ajustar", "Recorrido", None, "más corto", clase="video")
    assert "sobre el vídeo «Recorrido»" in t and "imagen" not in t
    assert "vuelve a enseñármelo" in t


def test_un_enlace_ya_juzgado_vuelve_al_ensenarlo_de_nuevo_y_no_se_repite(store: Store) -> None:
    paso = {"visual": {"clase": "url", "url": "https://demo.example/", "titulo": "Demo"}}
    _enseno(store, "s1", [paso, paso], "2026-11-30T10:00:00Z")
    (primera,) = bandeja.visuales_por_juzgar(store, None, AHORA)
    store.set("veredictos", primera["id"], {"tipo": "ajustar"}, None)
    _enseno(store, "s2", [paso], "2026-11-30T11:00:00Z")
    (nueva,) = bandeja.visuales_por_juzgar(store, None, AHORA)
    assert nueva["session"] == "s2" and nueva["id"] != primera["id"]


def test_un_enlace_se_puede_juzgar_aunque_la_conversacion_haya_seguido(store: Store) -> None:
    vid = bandeja.id_de_enlace("r1", "https://demo.example/")
    paso = {"visual": {"clase": "url", "url": "https://demo.example/", "titulo": "Demo"}}
    store.set("runs", "r1", {"session": "s1", "status": "done", "steps": [paso]}, None)
    assert bandeja.enlace_de(store, "s1", vid) is not None
    assert bandeja.enlace_de(store, "s2", vid) is None


def _tanda(titulo: str, *letras: str) -> dict[str, Any]:
    """Una llamada a `imaginar`: varias alternativas de lo mismo."""
    n = len(letras)
    return {
        "visuales": [
            {
                "clase": "imagen",
                "id": letra * 32,
                "titulo": f"{titulo} ({i}/{n})",
                "origen": "generada",
            }
            for i, letra in enumerate(letras, 1)
        ]
    }


def test_las_alternativas_de_una_decision_son_una_carta_y_los_temas_distintos_otra(
    store: Store,
) -> None:
    """Elegir una entre cuatro no puede costar cuatro cartas con su pulgar."""
    portadas = [_img(x, "dibujo") for x in "ef"]
    for p in portadas:
        p["visual"]["opcion_de"] = "¿Qué portada usamos?"
    pasos = [_tanda("Logo", *"abcd"), *portadas, _img("9", "captura")]
    pasos = [*pasos[1:], pasos[0]]  # la captura no deja viejos a los conceptos de después
    _enseno(store, "s1", pasos, "2026-11-30T11:00:00Z")
    b = bandeja.items(store, None, AHORA)
    assert [v["titulo"] for v in b["visuales_por_juzgar"]] == ["9"]
    vistas = {
        c["questions"][0]["question"]: [
            (o["label"], o["imagen"][0]) for o in c["questions"][0]["options"]
        ]
        for c in b["preguntas_chat"]
    }
    logos = [(f"Opción {x.upper()}", x) for x in "abcd"]
    assert vistas == {
        "Logo: ¿cuál eliges?": logos,
        "¿Qué portada usamos?": [("e", "e"), ("f", "f")],
    }


@pytest.mark.parametrize("tipo", ["esta", "ajustar"])
def test_elegir_una_en_el_chat_quita_la_eleccion_entera(store: Store, tipo: str) -> None:
    _enseno(store, "s1", [_tanda("Logo", *"abc")], "2026-11-30T11:00:00Z")
    store.set("veredictos", "b" * 32, {"tipo": tipo}, None)
    b = bandeja.items(store, None, AHORA)
    assert b["preguntas_chat"] == [] and b["visuales_por_juzgar"] == []


def test_descartar_una_en_el_chat_no_cambia_las_letras(store: Store) -> None:
    _enseno(store, "s1", [_tanda("Logo", *"abc")], "2026-11-30T11:00:00Z")
    store.set("veredictos", "a" * 32, {"tipo": "descartar"}, None)
    (c,) = bandeja.items(store, None, AHORA)["preguntas_chat"]
    assert [o["imagen"][0] for o in c["questions"][0]["options"]] == ["a", "b", "c"]
    store.set("veredictos", "b" * 32, {"tipo": "descartar"}, None)
    b = bandeja.items(store, None, AHORA)  # con una sola no hay nada que elegir
    assert b["preguntas_chat"] == [] and [v["id"][0] for v in b["visuales_por_juzgar"]] == ["c"]


def test_contestar_con_palabras_cierra_la_eleccion_y_deja_lo_demas(store: Store) -> None:
    pasos = [_img("9", "captura"), _tanda("Logo", *"ab")]
    _enseno(store, "s1", pasos, "2026-11-30T11:00:00Z")
    (c,) = bandeja.items(store, None, AHORA)["preguntas_chat"]
    fin = {"status": "done", "endedAt": "2026-11-30T11:30:00Z", "steps": []}
    run = {**fin, "session": "s1", "tras": "r-s1", "respondeA": c["id"]}
    store.set("runs", "r2", run, None)
    s = store.get("sessions", "s1")
    assert s is not None
    store.update("sessions", "s1", {"lastRun": {"id": "r2"}}, s["version"])
    b = bandeja.items(store, None, AHORA)
    assert b["preguntas_chat"] == [] and [v["id"][0] for v in b["visuales_por_juzgar"]] == ["9"]


def test_las_opciones_de_mostrar_esperan_a_estar_todas(store: Store) -> None:
    """Llegan de una en una: con el turno en marcha se elegiría sin ver las que faltan."""
    pasos = [_img(x, "dibujo") for x in "ab"]
    for p in pasos:
        p["visual"]["opcion_de"] = "¿Qué portada usamos?"
    ensenado = {"at": "2026-11-30T11:59:00Z", "pasos": pasos}
    store.set("runs", "r1", {"status": "running", "ensenado": ensenado}, None)
    ultimo = {"id": "r1", "status": "running"}
    store.set("sessions", "s1", {"scope": "proy-a", "title": "Charla", "lastRun": ultimo}, None)
    b = bandeja.items(store, None, AHORA)
    assert b["preguntas_chat"] == [] and b["visuales_por_juzgar"] == []


@pytest.mark.parametrize("en_opciones", ["ab", "ef", ""])
def test_un_turno_que_pregunta_no_pierde_ni_repite_las_alternativas(
    store: Store, en_opciones: str
) -> None:
    """Si son las opciones de la pregunta, van en ella; si son de otra decisión, en su carta."""
    q = _q()
    if en_opciones:
        q[0]["options"] = [{"label": x, "imagen": x * 32} for x in en_opciones]
    at = "2026-11-30T09:00:00Z"
    _chat(store, "s1", "t1", q, at)
    run, s = store.get("runs", "run-s1"), store.get("sessions", "s1")
    assert run is not None and s is not None
    pasos = [_img("9", "captura"), _tanda("Logo", *"ab"), *run["data"]["steps"]]
    store.update("runs", run["id"], {"steps": pasos, "endedAt": at}, run["version"])
    store.update("sessions", "s1", {"lastRun": {"id": "run-s1", "endedAt": at}}, s["version"])
    b = bandeja.items(store, None, AHORA)
    cartas = {c["id"]: c for c in b["preguntas_chat"]}
    assert [v["id"][0] for v in cartas["t1"]["visuales"]] == ["9"]
    otras = set() if en_opciones == "ab" else {"elige-" + "a" * 32}
    assert set(cartas) == {"t1", *otras} and b["visuales_por_juzgar"] == []


@pytest.mark.parametrize("contestada", [False, True])
@pytest.mark.parametrize("turnos", [1, 2])
@pytest.mark.parametrize("copias", ["ab", "ef"])  # con el mismo id, o de antes: copias con otro
def test_las_opciones_de_una_pregunta_no_vuelven_como_eleccion(
    store: Store, copias: str, turnos: int, contestada: bool
) -> None:
    at = "2026-11-30T09:00:00Z"
    q = _q()
    q[0]["options"] = [{"label": x, "imagen": x * 32} for x in copias]
    pregunta = {"id": "t1", "pregunta": q}
    fin = {"session": "s1", "status": "done", "endedAt": at}
    pasos = [[_tanda("Logo", *"ab"), pregunta]]
    if turnos == 2:  # la conversación siguió sola y preguntó por lo que ya había enseñado
        pasos = [[_tanda("Logo", *"ab")], [pregunta]]
    if contestada:
        pasos.append([])
    for n, p in enumerate(pasos):
        extra: dict[str, Any] = {"tras": f"r{n - 1}"} if n else {}
        if not p:
            extra["respondeA"] = "t1"
        store.set("runs", f"r{n}", {**fin, "steps": p, **extra}, None)
    sesion: dict[str, Any] = {"scope": "proy-a", "title": "Charla"}
    sesion["lastRun"] = {"id": f"r{len(pasos) - 1}", "status": "done", "endedAt": at}
    if not contestada:
        sesion["preguntaPendiente"] = {"run": f"r{turnos - 1}", "tool": "t1", "at": at}
    store.set("sessions", "s1", sesion, None)
    tamanos = {"a": 101, "b": 102, "e": 101, "f": 102}

    def ficha_de(vid: str) -> dict[str, Any]:
        return {"id": vid, "origen": "generada", "tamano": tamanos[vid[0]]}

    b = bandeja.items(store, None, AHORA, ficha_de)
    assert [c["id"] for c in b["preguntas_chat"]] == ([] if contestada else ["t1"])
    assert b["visuales_por_juzgar"] == []


def test_la_de_antes_junto_a_una_nueva_es_otra_eleccion(store: Store) -> None:
    at = "2026-11-30T09:00:00Z"
    q = _q()
    q[0]["options"] = [{"label": x, "imagen": x * 32} for x in "ab"]
    fin = {"session": "s1", "status": "done", "endedAt": at}
    store.set("runs", "r1", {**fin, "steps": [{"id": "t1", "pregunta": q}]}, None)
    pasos = [_img("e", "generada"), _img("f", "generada")]
    for p, nombre in zip(pasos, ("La de antes", "En verde"), strict=True):
        p["visual"].update(opcion_de="¿Cuál se queda?", titulo=nombre)
    store.set("runs", "r2", {**fin, "steps": pasos, "tras": "r1", "respondeA": "t1"}, None)
    ultimo = {"id": "r2", "status": "done", "endedAt": at}
    store.set("sessions", "s1", {"scope": "proy-a", "title": "Charla", "lastRun": ultimo}, None)
    tamanos = {"a": 101, "b": 102, "e": 101, "f": 103}  # «e» es otra copia de «a»

    def ficha_de(vid: str) -> dict[str, Any]:
        return {"id": vid, "origen": "generada", "tamano": tamanos[vid[0]]}

    (c,) = bandeja.items(store, None, AHORA, ficha_de)["preguntas_chat"]
    assert [o["label"] for o in c["questions"][0]["options"]] == ["La de antes", "En verde"]


def test_contestada_con_el_turno_en_marcha_no_vuelve_a_salir(store: Store) -> None:
    """La respuesta está en cola y el último turno de la conversación sigue siendo el que enseñó."""
    ensenado = {"at": "2026-11-30T11:59:00Z", "pasos": [_tanda("Logo", *"abcd")]}
    store.set("runs", "r1", {"session": "s1", "status": "running", "ensenado": ensenado}, None)
    ultimo = {"id": "r1", "status": "running"}
    store.set("sessions", "s1", {"scope": "proy-a", "title": "Charla", "lastRun": ultimo}, None)
    (c,) = bandeja.items(store, None, AHORA)["preguntas_chat"]
    run = {"session": "s1", "status": "queued", "tras": "r1", "respondeA": c["id"]}
    store.set("runs", "r2", run, None)
    b = bandeja.items(store, None, AHORA)
    assert b["preguntas_chat"] == [] and b["visuales_por_juzgar"] == []


def test_si_falla_una_direccion_las_letras_van_seguidas(store: Store) -> None:
    """La letra del botón, la de la imagen y la que lee Claude tienen que ser la misma."""
    tanda = _tanda("Logo", *"abcd")
    del tanda["visuales"][1]
    _enseno(store, "s1", [tanda], "2026-11-30T11:00:00Z")
    (c,) = bandeja.items(store, None, AHORA)["preguntas_chat"]
    assert [o["label"] for o in c["questions"][0]["options"]] == [
        "Opción A",
        "Opción B",
        "Opción C",
    ]


def test_a_claude_le_llega_la_letra_y_el_nombre_sin_la_marca(store: Store) -> None:
    pasos = [_img("a", "dibujo"), _img("b", "dibujo")]
    for p, nombre in zip(pasos, ("Azul", "Teja (Recomendada)"), strict=True):
        p["visual"].update(opcion_de="¿Qué portada usamos?", titulo=nombre)
    _enseno(store, "s1", pasos, "2026-11-30T11:00:00Z")
    run = store.get("runs", "r-s1")
    assert run is not None
    store.update("runs", "r-s1", {"session": "s1"}, run["version"])
    opciones = bandeja.opciones_de(store, "s1", "elige-" + "a" * 32)
    assert [f["opcion"] for f in opciones] == ["Azul", "Teja"]
    texto = bandeja.texto_eleccion(opciones, None, "la B, más clara")
    assert f"A: Azul (visual {'a' * 32}); B: Teja (visual {'b' * 32})" in texto


def _turnos(
    store: Store, sid: str, turnos: list[tuple[str, list[dict[str, Any]]]], scope: str = "proy-a"
) -> None:
    """Una cadena de turnos (cada uno sigue al anterior), con su hora y sus pasos."""
    for n, (at, pasos) in enumerate(turnos):
        run = {"session": sid, "status": "done", "endedAt": at, "steps": pasos}
        if n:
            run["tras"] = f"{sid}-{n - 1}"
        store.set("runs", f"{sid}-{n}", run, None)
    ultimo = {"id": f"{sid}-{len(turnos) - 1}", "status": "done", "endedAt": turnos[-1][0]}
    store.set("sessions", sid, {"scope": scope, "title": sid, "lastRun": ultimo}, None)


def _variantes(store: Store, scope: str = "proy-a") -> None:
    """16 imágenes en 4 turnos de un chat, y una de otro chat más nueva que los primeros."""
    turnos = [
        (f"2026-11-{26 + t}T10:00:00Z", [_img(x, "dibujo") for x in letras])
        for t, letras in enumerate(("0123", "4567", "89ab", "cdef"))
    ]
    _turnos(store, "s1", turnos, scope)
    _enseno(store, "s2", [_img("z", "dibujo")], "2026-11-28T12:00:00Z")


def test_las_variantes_viejas_no_tapan_la_imagen_de_otro_chat(store: Store) -> None:
    _variantes(store)
    salen = [v["titulo"] for v in bandeja.items(store, None, AHORA)["visuales_por_juzgar"]]
    assert len(salen) == bandeja.POR_JUZGAR_MAX and "z" in salen


@pytest.mark.parametrize("motivo", ["quitado", "descartadas"])
def test_lo_que_no_se_ve_no_ocupa_sitio_en_la_lista(store: Store, motivo: str) -> None:
    _variantes(store, "proy-b")
    _enseno(store, "s3", [_img("y", "dibujo")], "2026-11-25T10:00:00Z")  # la más vieja
    if motivo == "quitado":
        store.set("scopes", "proy-b", {"fuera": True, "quitado": "2026-11-30T00:00:00Z"}, None)
    else:
        for x in "0123456789abcdef":
            store.set("mazo", f"v:{x * 32}", {"estado": "descartada"}, None)
    salen = [v["titulo"] for v in bandeja.items(store, None, AHORA)["visuales_por_juzgar"]]
    assert salen == ["z", "y"]


@pytest.mark.parametrize("donde", ["imagen", "adjunto", "adjunto_y_mostrada", "otro_chat"])
def test_ninguna_imagen_sale_en_dos_cartas(store: Store, donde: str) -> None:
    vid = "a" * 32
    q = _q()
    if donde == "imagen" or donde == "otro_chat":
        q[0]["options"] = [{"label": "Esta", "imagen": vid}, {"label": "Otra"}]
    else:
        q[0]["visual"] = {"id": vid, "clase": "imagen"}
    pregunta: list[dict[str, Any]] = [{"id": "t1", "pregunta": q}]
    if donde == "adjunto_y_mostrada":
        pregunta.insert(0, _img("a", "dibujo"))
    antes = ("2026-11-30T09:00:00Z", [_img("a", "dibujo")])
    despues = ("2026-11-30T10:00:00Z", pregunta)
    if donde == "otro_chat":  # `preguntar` reutiliza el id de la misma imagen
        _turnos(store, "s2", [antes])
        _turnos(store, "s1", [despues])
    else:
        _turnos(store, "s1", [antes, despues])
    s = store.get("sessions", "s1")
    assert s is not None
    pend = {"run": s["data"]["lastRun"]["id"], "tool": "t1", "at": despues[0]}
    store.update("sessions", "s1", {"preguntaPendiente": pend}, s["version"])
    b = bandeja.items(store, None, AHORA)
    assert [c["id"] for c in b["preguntas_chat"]] == ["t1"]
    assert b["visuales_por_juzgar"] == []


@pytest.mark.parametrize("captura", ["mostrada", "opcion", "adjunto"])
def test_un_concepto_con_la_captura_en_una_pregunta_ya_no_sale(store: Store, captura: str) -> None:
    q = _q()
    pasos: list[dict[str, Any]] = [{"id": "t1", "pregunta": q}]
    if captura == "mostrada":
        pasos.insert(0, _img("b", "captura"))
    elif captura == "opcion":
        q[0]["options"] = [{"label": "Así", "imagen": "b" * 32, "origen": "captura"}]
    else:
        q[0]["visual"] = {"id": "b" * 32, "clase": "imagen", "origen": "captura"}
    _turnos(
        store,
        "s1",
        [("2026-11-30T09:00:00Z", [_img("a", "generada")]), ("2026-11-30T10:00:00Z", pasos)],
    )
    salen = bandeja.visuales_por_juzgar(store, None, AHORA)
    assert "a" not in [v["titulo"] for v in salen]


def test_la_captura_de_una_pregunta_no_quita_la_eleccion_de_su_mismo_turno(store: Store) -> None:
    q = _q()
    q[0]["visual"] = {"id": "9" * 32, "clase": "imagen", "origen": "captura"}
    _turnos(
        store,
        "s1",
        [("2026-11-30T10:00:00Z", [_tanda("Logo", *"ab"), {"id": "t1", "pregunta": q}])],
    )
    s = store.get("sessions", "s1")
    assert s is not None
    pend = {"run": "s1-0", "tool": "t1", "at": "2026-11-30T10:00:00Z"}
    store.update("sessions", "s1", {"preguntaPendiente": pend}, s["version"])
    b = bandeja.items(store, None, AHORA)
    assert {c["id"] for c in b["preguntas_chat"]} == {"t1", "elige-" + "a" * 32}


def test_lo_que_fue_opcion_y_se_vuelve_a_ensenar_sale(store: Store) -> None:
    q = _q()
    q[0]["options"] = [{"label": "Esta", "imagen": "a" * 32}]
    _turnos(
        store,
        "s1",
        [
            ("2026-11-30T09:00:00Z", [{"id": "t1", "pregunta": q}]),
            ("2026-11-30T10:00:00Z", [_img("a", "dibujo")]),
        ],
    )
    assert [v["titulo"] for v in bandeja.visuales_por_juzgar(store, None, AHORA)] == ["a"]


def _con(letra: str, titulo: str, **extra: Any) -> dict[str, Any]:
    v = {"clase": "imagen", "id": letra * 32, "titulo": titulo, "origen": "captura", **extra}
    return {"visual": v}


def _salen(store: Store) -> list[str]:
    return sorted(v["id"][0] for v in bandeja.items(store, None, AHORA)["visuales_por_juzgar"])


def _dos_turnos(store: Store, antes: list[Any], despues: list[Any]) -> None:
    _turnos(store, "s1", [("2026-11-30T10:30:00Z", antes), ("2026-11-30T11:00:00Z", despues)])


def test_volver_a_ensenar_lo_mismo_deja_solo_lo_ultimo(store: Store) -> None:
    antes = [_con("a", "El panel nuevo"), _con("b", "El panel, en el móvil")]
    prueba = _con("d", "El panel, en el móvil", para="prueba")  # no sale: no quita nada
    _dos_turnos(store, antes, [_con("c", "El  panel NUEVO"), prueba])
    _enseno(store, "s2", [_con("e", "El panel nuevo")], "2026-11-30T10:00:00Z")  # otra charla
    assert _salen(store) == ["b", "c"]  # también la de la otra charla, que es anterior
    juicio = {"session": "s1", "tipo": "esta", "titulo": "El  panel NUEVO", "origen": "captura"}
    store.set("veredictos", "c" * 32, {**juicio, "at": "2026-11-30T11:30:00Z"}, None)
    assert _salen(store) == ["b"]  # contestada la última, las de antes no vuelven


def test_el_mismo_titulo_en_un_turno_o_de_otra_clase_son_dos_cosas(store: Store) -> None:
    _enseno(store, "s1", [_con("a", "Portada"), _con("b", "Portada")], "2026-11-30T11:00:00Z")
    assert _salen(store) == ["a", "b"]


def test_un_enlace_o_un_boceto_no_quitan_una_captura_con_su_titulo(store: Store) -> None:
    antes = [_con("a", "Portada"), _con("b", "Panel")]
    despues = [_con("c", "Portada", clase="video"), _con("d", "Panel", origen="generada")]
    # el concepto de «Panel» queda superado por la última captura: la de antes no cae con él
    _dos_turnos(store, antes, [*despues, _con("e", "Otra")])
    assert _salen(store) == ["a", "b", "c", "e"]


def test_si_vuelve_solo_una_de_dos_con_el_mismo_titulo_siguen_todas(store: Store) -> None:
    dos = [_con("a", "Portada"), _con("b", "Portada")]
    _dos_turnos(store, dos, [_con("c", "Portada")])
    assert _salen(store) == ["a", "b", "c"]  # no se sabe a cuál sustituye


def _captura(vid: str, titulo: str = "Workstation nueva") -> dict[str, Any]:
    return {"visual": {"clase": "imagen", "id": vid, "titulo": titulo, "origen": "captura"}}


def _juzgar(store: Store, vid: str, sid: str, at: str, **mas: str) -> None:
    datos = {"session": sid, "tipo": "esta", "titulo": "Workstation nueva", "origen": "captura"}
    store.set("veredictos", vid, {**datos, "at": at, **mas}, None)


def test_al_valorar_la_ultima_no_sale_la_copia_de_otra_conversacion(store: Store) -> None:
    _enseno(store, "s1", [_captura("a" * 32)], "2026-11-30T09:00:00Z")
    _enseno(store, "s2", [_captura("b" * 32)], "2026-11-30T10:00:00Z")
    (sale,) = bandeja.visuales_por_juzgar(store, None, AHORA)
    assert sale["id"] == "b" * 32
    _juzgar(store, "b" * 32, "s2", "2026-11-30T10:30:00Z")
    assert bandeja.visuales_por_juzgar(store, None, AHORA) == []
    _enseno(store, "s3", [_captura("c" * 32)], "2026-11-30T11:00:00Z")  # una posterior sí sale
    assert [v["id"] for v in bandeja.visuales_por_juzgar(store, None, AHORA)] == ["c" * 32]


def test_lo_identico_a_algo_ya_visto_no_vuelve_aunque_cambie_el_titulo(store: Store) -> None:
    _juzgar(store, "a" * 32, "s1", "2026-11-30T09:00:00Z", huella="x")
    _enseno(store, "s2", [_captura("b" * 32, "Otra vez")], "2026-11-30T10:00:00Z")
    assert bandeja.visuales_por_juzgar(store, None, AHORA, lambda _: {"huella": "x"}) == []
    assert bandeja.visuales_por_juzgar(store, None, AHORA, lambda _: {"huella": "y"})


def test_valorar_una_captura_no_quita_otra_del_mismo_turno_con_su_titulo(store: Store) -> None:
    dos = [_captura("a" * 32), _captura("b" * 32)]
    _enseno(store, "s1", dos, "2026-11-30T10:00:00Z")
    _juzgar(store, "a" * 32, "s1", "2026-11-30T10:30:00Z")
    assert _salen(store) == ["b"]


def test_valorar_un_pdf_no_quita_el_html_con_su_titulo(store: Store) -> None:
    titulo = "Workstation nueva"
    _enseno(store, "s1", [_con("a", titulo, clase="html")], "2026-11-30T09:00:00Z")
    _enseno(store, "s2", [_con("b", titulo, clase="pdf")], "2026-11-30T10:00:00Z")
    _juzgar(store, "b" * 32, "s2", "2026-11-30T10:30:00Z")
    assert _salen(store) == ["a"]


def test_valorar_la_copia_vieja_no_quita_la_nueva_de_otra_conversacion(store: Store) -> None:
    _enseno(store, "s1", [_captura("a" * 32)], "2026-11-30T09:00:00Z")
    _enseno(store, "s2", [_captura("b" * 32)], "2026-11-30T10:00:00Z")
    _juzgar(store, "a" * 32, "s1", "2026-11-30T10:30:00Z")  # desde su chat, tras verse la nueva
    assert _salen(store) == ["b"]


def test_sin_proyecto_una_conversacion_no_tapa_a_otra_por_llamarse_igual(store: Store) -> None:
    _enseno(store, "s1", [_captura("a" * 32)], "2026-11-30T09:00:00Z", scope="")
    _enseno(store, "s2", [_captura("b" * 32)], "2026-11-30T10:00:00Z", scope="")
    assert _salen(store) == ["a", "b"]
    _juzgar(store, "b" * 32, "s2", "2026-11-30T10:30:00Z")
    assert _salen(store) == ["a"]


def test_una_sola_de_otra_conversacion_no_quita_las_dos_de_un_turno(store: Store) -> None:
    _enseno(store, "s1", [_captura("a" * 32), _captura("b" * 32)], "2026-11-30T09:00:00Z")
    _enseno(store, "s2", [_captura("c" * 32)], "2026-11-30T10:00:00Z")
    assert _salen(store) == ["a", "b", "c"]  # no se sabe a cuál sustituye
    _juzgar(store, "c" * 32, "s2", "2026-11-30T10:30:00Z")
    assert _salen(store) == ["a", "b"]
    _juzgar(store, "a" * 32, "s1", "2026-11-30T10:40:00Z")  # la que queda sigue siendo de dos
    assert _salen(store) == ["b"]


def test_dos_de_otra_conversacion_si_dejan_atras_las_dos_de_antes(store: Store) -> None:
    _enseno(store, "s1", [_captura("a" * 32), _captura("b" * 32)], "2026-11-30T09:00:00Z")
    _enseno(store, "s2", [_captura("c" * 32), _captura("d" * 32)], "2026-11-30T10:00:00Z")
    assert _salen(store) == ["c", "d"]
    _juzgar(store, "c" * 32, "s2", "2026-11-30T10:30:00Z")
    assert _salen(store) == ["d"]


def test_lo_que_no_sale_por_ya_visto_no_tapa_lo_de_antes_sin_ver(store: Store) -> None:
    _juzgar(store, "f" * 32, "s0", "2026-11-30T08:00:00Z", huella="x", titulo="Otra cosa")
    _enseno(store, "s1", [_captura("a" * 32)], "2026-11-30T09:00:00Z")
    _enseno(store, "s2", [_captura("b" * 32)], "2026-11-30T10:00:00Z")
    fichas = {"a" * 32: {"huella": "y"}, "b" * 32: {"huella": "x"}}
    sale = bandeja.visuales_por_juzgar(store, None, AHORA, fichas.get)
    assert [v["id"] for v in sale] == ["a" * 32]
