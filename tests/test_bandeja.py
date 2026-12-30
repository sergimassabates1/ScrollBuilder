import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import bandeja
from bandeja.config import Config
from bandeja.store import Store, VersionConflict
from bandeja.volcado import importar

FIX = Path(__file__).parent / "fixtures" / "tablero_min"
AHORA = datetime(2026, 11, 19, 12, 0, tzinfo=UTC)


class RunnerFalso:
    def __init__(self) -> None:
        self.sesiones: list[tuple[str, str, str | None, str]] = []
        self.starts: list[tuple[str, str]] = []
        self.adjuntos: list[Any] = []

    def new_session(
        self, scope: str, title: str, task_id: str | None, owner: str, model: str | None = None
    ) -> str:
        self.sesiones.append((scope, title, task_id, owner))
        return f"s{len(self.sesiones)}"

    async def start(
        self,
        session_id: str,
        prompt: str,
        display: str | None = None,
        adjuntos: list[dict[str, Any]] | None = None,
    ) -> str:
        self.adjuntos.append(adjuntos)
        self.starts.append((session_id, prompt))
        return f"r{len(self.starts)}"


@pytest.fixture
def store(tmp_path: Path) -> Store:
    s = Store(tmp_path / "t.db")
    importar(s, FIX)
    return s


def _resp(store: Store, runner: RunnerFalso, **kw: Any) -> str:
    v = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    kw.setdefault("if_version", v)
    kw.setdefault("option", None)
    kw.setdefault("texto", None)
    return asyncio.run(bandeja.responder(store, runner, "T-1", ahora=AHORA, **kw))  # type: ignore[arg-type]


def test_items_solo_preguntas_a_yo(store: Store) -> None:
    store.set(
        "tasks",
        "T-4",
        {
            "status": "blocked-question",
            "scope": "web",
            "question": {"id": "q1", "to": "web-cos", "text": "x"},
        },
        None,
    )
    it = bandeja.items(store, None, AHORA)
    assert [i["id"] for i in it["preguntas"]] == ["T-1"]
    assert [i["id"] for i in it["acciones_tuyas"]] == ["T-2"]


def test_items_filtra_scope(store: Store) -> None:
    assert bandeja.items(store, "otra", AHORA)["preguntas"] == []
    assert len(bandeja.items(store, "web", AHORA)["preguntas"]) == 1


def test_recommended_por_letra() -> None:
    assert bandeja.recomendada(["A) x", "B) y"], "A: porque sí") == 0
    assert bandeja.recomendada(["A) x", "B) y"], "B) y") == 1


def test_recommended_igual() -> None:
    assert bandeja.recomendada(["Publicar", "No"], "Publicar") == 0
    assert bandeja.recomendada(["Publicar", "No"], "otra cosa") is None
    assert bandeja.recomendada([], None) is None


@pytest.mark.parametrize(
    ("opciones", "recomendacion", "indice"),
    [
        (["Antes lo veo", "Publicar ya"], "Publicar ya: es reversible", 1),
        (["No", "Sí, crea una temporal (recomendada)"], "Sí, crea una temporal", 1),
        (["Publicar", "Publicar: solo la web"], "Publicar: solo la web. Lo demás, luego", 1),
        (["No, déjalo", "Sí, fusiónalo"], "Sí: solo quita permisos", 1),
        (["Cancelar las dos", "Mantenerlas"], "Opción 1: ya está descartado", 0),
        (["Pasada final", "Aceptar el canje"], "La primera: el texto se ve antes", 0),
        (["Publicar", "Esperar (Recomendada)"], None, 1),
        # Lo que no está claro no se señala.
        (["Sí, hoy", "Sí, mañana"], "Sí: cuanto antes", None),
        (["Publicar", "Esperar"], "Publicarlo mañana no cambia nada", None),
        (["Publicar", "Esperar"], "La primera vez conviene esperar", None),
        (["No", "Probar"], "No hace falta decidirlo hoy", None),
    ],
)
def test_una_recomendacion_escrita_como_frase(
    opciones: list[str], recomendacion: str | None, indice: int | None
) -> None:
    assert bandeja.recomendada(opciones, recomendacion) == indice


def test_item_trae_opciones_y_version(store: Store) -> None:
    item = bandeja.items(store, None, AHORA)["preguntas"][0]
    assert item["options"] == ["A) Publicar", "B) Cambios", "C) No publicar"]
    assert item["recommended"] == 0
    assert item["version"] == 1
    assert item["text"] == "¿Publico el post?"


def test_responder_escribe_y_lanza(store: Store) -> None:
    runner = RunnerFalso()
    assert _resp(store, runner, option=0, texto="pero mañana") == "r1"
    t = store.get("tasks", "T-1")["data"]  # type: ignore[index]
    assert t["question"]["answer"] == "A) Publicar · pero mañana"
    assert t["question"]["answeredAt"] == "2026-11-19T12:00:00Z"
    assert t["qlog"][-1]["answer"] == "A) Publicar · pero mañana"
    assert t["status"] == "running"
    assert t["timeline"][-1]["status"] == "running"
    assert t["timeline"][-1]["by"] == "yo"
    assert t["lastAction"] == {
        "at": "2026-11-19T12:00:00Z",
        "by": "yo",
        "summary": "Respondida desde la bandeja",
    }
    assert runner.sesiones == [("web", "Pregunta para el usuario", "T-1", "web-cto")]
    _sid, prompt = runner.starts[0]
    assert "El usuario respondió a q1 de T-1: «A) Publicar · pero mañana»" in prompt
    assert bandeja.NOTA_TABLERO in prompt
    assert "bandeja tablero" in prompt  # sin extensión, el tablero se lee con la CLI del paquete


def test_responder_dos_veces_conflicto(store: Store) -> None:
    runner = RunnerFalso()
    v = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    _resp(store, runner, option=0, if_version=v)
    with pytest.raises(VersionConflict):
        _resp(store, runner, option=1, if_version=v)
    assert len(runner.starts) == 1


def test_responder_sin_nada_falla(store: Store) -> None:
    with pytest.raises(ValueError):
        _resp(store, RunnerFalso())


def test_responder_no_apunta_tiempo_del_usuario(store: Store) -> None:
    _resp(store, RunnerFalso(), option=0)
    datos = store.get("tasks", "T-1")["data"]  # type: ignore[index]
    assert not [k for k in datos if k.startswith("tiempo")]


def test_reusa_sesion_de_la_tarea(store: Store) -> None:
    store.set(
        "sessions",
        "vieja",
        {"task": "T-1", "createdAt": "2026-11-18T00:00:00Z", "started": True},
        None,
    )
    store.set(
        "sessions",
        "nueva",
        {"task": "T-1", "createdAt": "2026-11-19T00:00:00Z", "started": True},
        None,
    )
    runner = RunnerFalso()
    _resp(store, runner, option=0)
    assert runner.sesiones == []
    sid, prompt = runner.starts[0]
    assert sid == "nueva"
    assert "Contexto de la tarea" not in prompt


def test_sesion_nueva_lleva_contexto(store: Store) -> None:
    runner = RunnerFalso()
    _resp(store, runner, option=0)
    assert "Contexto de la tarea T-1" in runner.starts[0][1]


def test_owner_yo_lo_lleva_quien_abre_los_chats_del_proyecto(store: Store) -> None:
    v = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    store.update("tasks", "T-1", {"owner": "yo"}, v)
    runner = RunnerFalso()
    _resp(store, runner, option=0, owner_de=Config(owner_chat="{scope}-jefe").owner_de)
    assert runner.sesiones[0][3] == "web-jefe"


def test_sin_owner_de_el_dueno_de_yo_es_el_proyecto(store: Store) -> None:
    v = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    store.update("tasks", "T-1", {"owner": "yo"}, v)
    runner = RunnerFalso()
    _resp(store, runner, option=0)
    assert runner.sesiones[0][3] == "web"


def test_la_nota_de_la_extension_cambia_el_prompt(store: Store) -> None:
    runner = RunnerFalso()
    _resp(store, runner, option=0, nota="Usa la skill de tareas de la casa.")
    prompt = runner.starts[0][1]
    assert "Usa la skill de tareas de la casa." in prompt
    assert bandeja.NOTA_TABLERO not in prompt


def test_tu_decides(store: Store) -> None:
    runner = RunnerFalso()
    v = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    asyncio.run(bandeja.tu_decides(store, runner, "T-1", if_version=v, ahora=AHORA))
    assert len(runner.starts) == 1  # se retoma la sesión de la tarea
    q = store.get("tasks", "T-1")["data"]["question"]  # type: ignore[index]
    assert q["delegated"] is True
    assert q["answer"] == "Decide tú con tu criterio y apúntalo en qlog."


def test_posponer_saca_de_preguntas(store: Store) -> None:
    v = store.get("tasks", "T-1")["version"]  # type: ignore[index]
    bandeja.posponer(store, "T-1", if_version=v, hasta=AHORA + timedelta(days=1), ahora=AHORA)
    it = bandeja.items(store, None, AHORA)
    assert it["preguntas"] == []
    assert [i["id"] for i in it["pospuestas"]] == ["T-1"]
    manana = bandeja.items(store, None, AHORA + timedelta(days=2))
    assert [i["id"] for i in manana["preguntas"]] == ["T-1"]


def test_algun_dia(store: Store) -> None:
    v = store.get("tasks", "T-2")["version"]  # type: ignore[index]
    bandeja.algun_dia(store, "T-2", if_version=v, ahora=AHORA)
    t = store.get("tasks", "T-2")["data"]  # type: ignore[index]
    assert t["later"] is True
    assert t["lastAction"]["by"] == "yo"
    assert bandeja.items(store, None, AHORA)["acciones_tuyas"] == []


def test_en_marcha(store: Store) -> None:
    store.set("sessions", "s1", {"task": "T-3", "createdAt": "2026-11-19T11:00:00Z"}, None)
    store.set(
        "runs",
        "r1",
        {"session": "s1", "status": "running", "createdAt": "2026-11-19T11:30:00Z"},
        None,
    )
    assert [i["id"] for i in bandeja.items(store, None, AHORA)["en_marcha"]] == ["T-3"]


class RunnerSinScope(RunnerFalso):
    def new_session(self, scope: str, title: str, task_id: str | None, owner: str) -> str:
        raise KeyError(f"scope desconocido: {scope}")


def test_scope_desconocido_no_pierde_la_pregunta(store: Store) -> None:
    antes = store.get("tasks", "T-1")
    with pytest.raises(ValueError, match="proyecto sin configurar"):
        _resp(store, RunnerSinScope(), option=0)
    assert store.get("tasks", "T-1") == antes
    assert [i["id"] for i in bandeja.items(store, None, AHORA)["preguntas"]] == ["T-1"]


def test_no_se_responde_lo_que_no_es_pregunta_abierta(store: Store) -> None:
    v = store.get("tasks", "T-3")["version"]  # type: ignore[index]
    with pytest.raises(ValueError):
        asyncio.run(
            bandeja.responder(
                store,
                RunnerFalso(),
                "T-3",
                if_version=v,
                option=None,
                texto="hola",
                ahora=AHORA,
            )
        )


def test_sesion_creada_sin_arrancar_lleva_contexto(store: Store) -> None:
    # Una sesión de la tarea que nunca llegó a arrancar (p. ej. un conflicto tras crearla)
    store.set(
        "sessions",
        "huerfana",
        {"task": "T-1", "createdAt": "2026-11-19T00:00:00Z", "started": False},
        None,
    )
    runner = RunnerFalso()
    _resp(store, runner, option=0)
    sid, prompt = runner.starts[0]
    assert sid == "huerfana"
    assert "Contexto de la tarea T-1" in prompt


# --- preguntas con botones de las conversaciones --------------------------------------

TARJETA = [{"question": "¿Qué color?", "header": "Color", "multiSelect": False, "options": []}]


def _chat(store: Store, sid: str, scope: str, tool: str, at: str, titulo: str = "Charla") -> None:
    store.set("sessions", sid, {"scope": scope, "title": titulo, "createdAt": at}, None)
    store.set(
        "runs",
        f"run-{sid}",
        {"session": sid, "status": "done", "steps": [{"id": tool, "pregunta": TARJETA}]},
        None,
    )
    doc = store.get("sessions", sid)
    assert doc is not None
    pend = {"run": f"run-{sid}", "tool": tool, "at": at}
    store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])


def test_la_pregunta_de_chat_de_una_tarea_cancelada_ya_no_espera_a_nadie(store: Store) -> None:
    _chat(store, "s1", "web", "t1", "2026-11-20T09:00:00Z")
    store.update("sessions", "s1", {"task": "T-9"}, 2)
    store.set("tasks", "T-9", {"title": "x", "scope": "web", "status": "running"}, None)
    assert [p["id"] for p in bandeja.items(store, None, AHORA)["preguntas_chat"]] == ["t1"]
    store.update("tasks", "T-9", {"status": "cancelled"}, 1)
    assert bandeja.items(store, None, AHORA)["preguntas_chat"] == []
    assert "cancelled" in bandeja.CERRADAS  # no frena a las que dependen de ella como abierta


def test_preguntas_de_chat_en_la_bandeja_la_mas_antigua_primero_y_por_empresa(store: Store) -> None:
    _chat(store, "s2", "web", "t2", "2026-11-20T11:00:00Z", "Reciente")
    _chat(store, "s1", "docs", "t1", "2026-11-20T09:00:00Z", "Antigua")
    store.set("sessions", "s3", {"scope": "web", "title": "Sin pregunta"}, None)
    todo = bandeja.items(store, None, AHORA)["preguntas_chat"]
    assert [p["id"] for p in todo] == ["t1", "t2"]
    assert (
        todo[0]["title"] == "Antigua"
        and todo[0]["session"] == "s1"
        and todo[0]["questions"] == TARJETA
    )
    assert [p["id"] for p in bandeja.items(store, "web", AHORA)["preguntas_chat"]] == ["t2"]


def test_pregunta_de_chat_con_run_o_tarjeta_que_ya_no_existen_se_ignora(store: Store) -> None:
    _chat(store, "s1", "web", "t1", "2026-11-20T09:00:00Z")
    store.delete("runs", "run-s1", store.get("runs", "run-s1")["version"])  # type: ignore[index]
    assert bandeja.items(store, None, AHORA)["preguntas_chat"] == []
    _chat(store, "s2", "web", "t2", "2026-11-20T09:00:00Z")
    doc = store.get("sessions", "s2")
    assert doc is not None
    store.update(
        "sessions",
        "s2",
        {"preguntaPendiente": {"run": "run-s2", "tool": "otra", "at": "x"}},
        doc["version"],
    )
    assert bandeja.items(store, None, AHORA)["preguntas_chat"] == []


def test_las_preguntas_de_conversaciones_ocultas_no_salen_en_la_bandeja(store: Store) -> None:
    # Decidido: una conversación que el usuario ocultó no le reclama en la Bandeja. Escribir en
    # ella la devuelve a la lista y su pregunta sigue pendiente.
    _chat(store, "s1", "web", "t1", "2026-11-20T09:00:00Z")
    _chat(store, "s2", "web", "t2", "2026-11-20T10:00:00Z")
    doc = store.get("sessions", "s1")
    assert doc is not None
    store.update("sessions", "s1", {"hiddenAt": "2026-11-20T11:00:00Z"}, doc["version"])
    assert [p["id"] for p in bandeja.items(store, None, AHORA)["preguntas_chat"]] == ["t2"]
    doc = store.get("sessions", "s1")
    assert doc is not None
    store.update("sessions", "s1", {"hiddenAt": {"__delete__": True}}, doc["version"])
    assert [p["id"] for p in bandeja.items(store, None, AHORA)["preguntas_chat"]] == ["t1", "t2"]


def test_la_pregunta_con_imagenes_sale_la_primera_y_lleva_su_tarea(store: Store) -> None:
    # Elegir concepto es lo que bloquea el trabajo: arriba, aunque sea la más reciente.
    _chat(store, "s1", "web", "t1", "2026-11-20T09:00:00Z", "Antigua sin imagen")
    _chat(store, "s2", "web", "t2", "2026-11-20T11:00:00Z", "Concepto de la casa")
    con_imagen = [
        {
            "question": "¿Cuál se acerca más?",
            "header": "Dirección",
            "multiSelect": False,
            "options": [{"label": "Piedra", "imagen": "a" * 32}, {"label": "Pergamino"}],
        }
    ]
    run = store.get("runs", "run-s2")
    assert run is not None
    pasos = [{"id": "t2", "pregunta": con_imagen}]
    store.update("runs", "run-s2", {"steps": pasos}, run["version"])
    doc = store.get("sessions", "s2")
    assert doc is not None
    store.update("sessions", "s2", {"task": "PRA-7"}, doc["version"])
    todo = bandeja.items(store, None, AHORA)["preguntas_chat"]
    assert [(p["id"], p["conImagen"], p["task"]) for p in todo] == [
        ("t2", True, "PRA-7"),
        ("t1", False, None),
    ]


def test_bandeja_dice_que_tareas_esperan_al_usuario(store: Store) -> None:
    store.set("tasks", "PRA-7", {"scope": "web", "status": "running"}, None)
    store.set("tasks", "PRB-1", {"scope": "docs", "status": "running"}, None)
    _chat(store, "s2", "web", "t2", "2026-11-20T11:00:00Z")
    _chat(store, "s3", "docs", "t3", "2026-11-20T11:00:00Z")
    for sid, tid in (("s2", "PRA-7"), ("s3", "PRB-1")):
        doc = store.get("sessions", sid)
        assert doc is not None
        store.update("sessions", sid, {"task": tid}, doc["version"])
    esp = bandeja.items(store, None, AHORA)["esperando"]
    assert {t: e["session"] for t, e in esp.items()} == {"PRA-7": "s2", "PRB-1": "s3"}
    assert esp["PRA-7"]["desde"] == "2026-11-20T11:00:00Z"
    assert list(bandeja.items(store, "web", AHORA)["esperando"]) == ["PRA-7"]


def test_la_bandeja_marca_los_dias_que_lleva_esperando(store: Store) -> None:
    # «esperando desde hace N días» en la tarjeta y en la pastilla.
    store.set("tasks", "PRA-7", {"scope": "web", "status": "running"}, None)
    _chat(store, "s2", "web", "t2", "2026-11-17T09:00:00Z")
    doc = store.get("sessions", "s2")
    assert doc is not None
    store.update("sessions", "s2", {"task": "PRA-7"}, doc["version"])
    ahora = datetime(2026, 11, 21, 10, 0, tzinfo=UTC)
    it = bandeja.items(store, None, ahora)
    assert it["preguntas_chat"][0]["diasEsperando"] == 4
    assert it["esperando"]["PRA-7"]["dias"] == 4


def test_hablar_abre_la_sesion_de_la_tarea_con_su_contexto_y_la_nota(store: Store) -> None:
    runner = RunnerFalso()
    sid, run = asyncio.run(
        bandeja.hablar(
            store,
            runner,
            "T-1",
            "¿Qué opinas?",
            owner_de=Config(owner_chat="{scope}-jefe").owner_de,
            nota="Nota de la casa.",
        )
    )
    assert (sid, run) == ("s1", "r1")
    assert runner.sesiones[0][3] == "web-cto"  # la tarea tiene dueño propio
    prompt = runner.starts[0][1]
    assert "Contexto de la tarea T-1" in prompt
    assert "«¿Qué opinas?»" in prompt and "Nota de la casa." in prompt
    assert "Pregunta abierta q1 para yo" in prompt


def test_hablar_dos_veces_no_deja_dos_sesiones(store: Store) -> None:
    store.set("sessions", "ya", {"task": "T-1", "createdAt": "2026-11-18T00:00:00Z"}, None)
    runner = RunnerFalso()
    sid, _ = asyncio.run(bandeja.hablar(store, runner, "T-1", "hola"))
    assert sid == "ya" and runner.sesiones == []


def test_las_extensiones_anaden_claves_a_la_bandeja(store: Store) -> None:
    from bandeja.extensiones import Extension, Registro

    visto: list[tuple[str | None, datetime]] = []

    def extra(_store: Store, scope: str | None, ahora: datetime) -> dict[str, Any]:
        visto.append((scope, ahora))
        return {"mis_cosas": [1, 2]}

    registro = Registro([Extension(nombre="mia", bandeja=extra)])
    it = bandeja.items(store, "web", AHORA, registro=registro)
    assert it["mis_cosas"] == [1, 2]
    assert visto == [("web", AHORA)]
    assert "preguntas" in it  # lo del núcleo sigue ahí
    assert "mis_cosas" not in bandeja.items(store, "web", AHORA)


# --- La pregunta de una tarea lleva sus visuales (question.visuales) ---------------------

ID_A, ID_B, ID_C, ID_D = ("a" * 32, "b" * 32, "c" * 32, "d" * 32)
FICHAS = {
    ID_A: {"id": ID_A, "clase": "html", "titulo": "galería", "nota": "mira", "ruta": "/secreto"},
    ID_B: {"id": ID_B, "clase": "imagen", "titulo": "C8 a", "nota": ""},
    ID_C: {"id": ID_C, "clase": "imagen", "titulo": "C8 b", "nota": ""},
    ID_D: {"id": ID_D, "clase": "imagen", "titulo": "captura de DEMO-12", "nota": ""},
}


def _ficha(vid: str) -> dict[str, Any] | None:
    return FICHAS.get(vid)


def _pregunta_con(store: Store, **campos: Any) -> dict[str, Any]:
    doc = store.get("tasks", "T-1")
    assert doc is not None
    q = {**doc["data"]["question"], **campos}
    store.update("tasks", "T-1", {"question": q}, doc["version"])
    return bandeja.items(store, None, AHORA, _ficha)["preguntas"][0]  # type: ignore[no-any-return]


def test_la_pregunta_trae_los_visuales_que_lleva_en_su_orden(store: Store) -> None:
    item = _pregunta_con(store, visuales=[ID_B, ID_A])
    assert [(v["id"], v["clase"], v["titulo"]) for v in item["visuales"]] == [
        (ID_B, "imagen", "C8 a"),
        (ID_A, "html", "galería"),
    ]
    assert "ruta" not in item["visuales"][1]  # nada de rutas del PC en la respuesta


def test_una_pregunta_sin_visuales_no_trae_ninguno(store: Store) -> None:
    # Lo que la sesión enseñó no se adivina por tiempo: sin ids en la pregunta, no hay visuales.
    store.set("sessions", "s1", {"task": "T-1"}, None)
    store.set(
        "runs",
        "r1",
        {"session": "s1", "createdAt": "2026-11-19T11:39:50Z", "steps": [{"visual": FICHAS[ID_A]}]},
        None,
    )
    assert bandeja.items(store, None, AHORA, _ficha)["preguntas"][0]["visuales"] == []
    assert bandeja.items(store, None, AHORA)["preguntas"][0]["visuales"] == []  # sin almacén


def test_caso_fig51_q3_a_q4_cada_pregunta_lleva_sus_visuales(store: Store) -> None:
    """La sesión enseñó la galería C8 y después capturas de otra tarea. La pregunta
    sobre C8 lleva la galería, no lo último que enseñó la sesión; y si se repite tras una
    respuesta sin volver a llamar a `mostrar`, conserva los suyos (los copia en `question`)."""
    q3 = _pregunta_con(store, id="q3", visuales=[ID_B, ID_C])
    assert [v["id"] for v in q3["visuales"]] == [ID_B, ID_C]
    doc = store.get("tasks", "T-1")
    assert doc is not None
    store.update(
        "tasks",
        "T-1",
        {
            "qlog": [{**doc["data"]["question"], "answer": "iterar", "answeredAt": "2026-11-19Z"}],
            "question": {**doc["data"]["question"], "id": "q4", "visuales": [ID_B, ID_C]},
        },
        doc["version"],
    )
    q4 = bandeja.items(store, None, AHORA, _ficha)["preguntas"][0]
    assert q4["id"] == "T-1" and [v["id"] for v in q4["visuales"]] == [ID_B, ID_C]
    assert ID_D not in [v["id"] for v in q4["visuales"]]


def test_ids_perdidos_repetidos_o_raros_se_saltan_y_hay_tope(store: Store) -> None:
    item = _pregunta_con(store, visuales=[ID_A, "no-es-un-id", 7, ID_A, "e" * 32, ID_B])
    assert [v["id"] for v in item["visuales"]] == [ID_A, ID_B]
    ids = [f"{i:032x}" for i in range(1, bandeja.VISUALES_MAX + 4)]
    doc = store.get("tasks", "T-1")
    assert doc is not None
    store.update(
        "tasks", "T-1", {"question": {**doc["data"]["question"], "visuales": ids}}, doc["version"]
    )
    item = bandeja.items(
        store, None, AHORA, lambda v: {"id": v, "clase": "imagen", "titulo": v[-2:]}
    )["preguntas"][0]
    assert [v["id"] for v in item["visuales"]] == ids[: bandeja.VISUALES_MAX]


def test_visuales_que_no_es_una_lista_no_rompe_la_bandeja(store: Store) -> None:
    assert _pregunta_con(store, visuales="a" * 32)["visuales"] == []


def test_la_pregunta_de_un_turno_anterior_sale_con_sus_imagenes_y_sus_dias(store: Store) -> None:
    def turno(rid: str, tool: str, vid: str) -> None:
        ficha = {"id": vid, "clase": "imagen", "titulo": vid[0]}
        pasos = [{"visual": ficha}, {"id": tool, "pregunta": TARJETA}]
        store.set("runs", rid, {"session": "s1", "status": "done", "steps": pasos}, None)

    turno("r-antes", "q1", "a" * 32)
    turno("r-ahora", "q2", "b" * 32)
    pend = {
        "run": "r-ahora",
        "tool": "q2",
        "tambien": ["q1"],
        "deAntes": {"q1": {"run": "r-antes", "at": "2026-11-15T09:00:00Z"}},
        "at": "2026-11-19T09:00:00Z",
    }
    store.set("sessions", "s1", {"scope": "web", "title": "x", "preguntaPendiente": pend}, None)
    cartas = bandeja.items(store, None, AHORA)["preguntas_chat"]
    visto = {c["id"]: ([v["id"][0] for v in c["visuales"]], c["diasEsperando"]) for c in cartas}
    assert visto == {"q1": (["a"], 4), "q2": (["b"], 0)}
