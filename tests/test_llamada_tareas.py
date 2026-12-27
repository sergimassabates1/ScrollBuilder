"""Fechas habladas, lecturas y acciones sobre tareas de la llamada.

Con un store de mentira (SQLite en `tmp_path`) y sin nada fuera del paquete: lo que antes probaba la
composición real con su servidor aquí se prueba contra las funciones.
"""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import uso
from bandeja.llamada import tareas
from bandeja.store import Store

# Un martes a las 11:00 de Madrid.
AHORA = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


def _tarea(store: Store, tid: str, **extra: Any) -> None:
    store.set(
        "tasks",
        tid,
        {"scope": "proy-a", "title": f"Tarea {tid}", "status": "frontier", "priority": 3, **extra},
        None,
    )


@pytest.mark.parametrize(
    ("dicho", "esperado", "como"),
    [
        ("mañana", "2026-12-09T08:00:00+00:00", "mañana"),
        ("pasado mañana", "2026-12-10T08:00:00+00:00", "pasado mañana"),
        ("el lunes", "2026-12-14T08:00:00+00:00", "el lunes 14 de diciembre"),
        ("el martes", "2026-12-15T08:00:00+00:00", "el martes 15 de diciembre"),  # hoy no cuenta
        ("la semana que viene", "2026-12-14T08:00:00+00:00", "el lunes 14 de diciembre"),
        ("en dos días", "2026-12-10T08:00:00+00:00", "pasado mañana"),
        ("en 3 horas", "2026-12-08T13:00:00+00:00", "hoy a las 14"),
        ("el 15", "2026-12-15T08:00:00+00:00", "el martes 15 de diciembre"),
        ("el 3 de enero", "2027-01-03T08:00:00+00:00", "el domingo 3 de enero"),
        ("2026-12-20", "2026-12-20T08:00:00+00:00", "el domingo 20 de diciembre"),
        ("mañana por la tarde", "2026-12-09T16:00:00+00:00", "mañana a las 17"),
        ("mañana por la mañana", "2026-12-09T08:00:00+00:00", "mañana"),
        ("el lunes a las 10", "2026-12-14T09:00:00+00:00", "el lunes 14 de diciembre a las 10"),
        ("esta noche", "2026-12-08T20:00:00+00:00", "hoy a las 21"),
    ],
)
def test_fecha_hablada_entiende_lo_que_dice_la_persona(
    dicho: str, esperado: str, como: str
) -> None:
    """Si «el lunes» o «en 3 horas» se calculan mal, la tarjeta reaparece un día o una hora
    distintos de los que dijo la persona."""
    r = tareas.fecha_hablada(dicho, AHORA)
    assert not isinstance(r, str), r
    assert r[0].isoformat() == esperado
    assert r[1] == como


@pytest.mark.parametrize("dicho", ["patata", "el 31 de febrero", "en cero días", "2028-01-01", ""])
def test_una_fecha_que_no_vale_se_dice_y_no_se_adivina(dicho: str) -> None:
    assert isinstance(tareas.fecha_hablada(dicho, AHORA), str)


def test_ids_dichos_deletrea_el_prefijo_y_no_inventa_sin_numero() -> None:
    assert tareas.ids_dichos("ABC 362")[0] == "ABC-362"
    assert "ABC-362" in tareas.ids_dichos("a b c 362")
    assert tareas.ids_dichos("la abc-362")[0] == "ABC-362"
    assert tareas.ids_dichos("abece trescientos") == []  # solo cifras
    assert tareas.ids_dichos("la lista de espera") == []


def test_una_instalacion_suma_como_suenan_los_prefijos_de_sus_proyectos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tareas, "_ALIAS_PREFIJO", {})
    assert "ABC-12" not in tareas.ids_dichos("abece 12")
    tareas.registrar_alias_prefijo({"abece": "ABC"})
    assert tareas.ids_dichos("abece 12")[0] == "ABC-12"
    for dicho, prefijo in (("Abece", "ABC"), ("abece", "abc"), ("abece", "A")):
        with pytest.raises(ValueError, match="alias de prefijo"):
            tareas.registrar_alias_prefijo({dicho: prefijo})


def test_el_ejemplo_de_id_de_la_voz_es_neutro_y_una_instalacion_pone_el_suyo(
    store: Store, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tareas, "_EJEMPLO_ID", ["ABC 375"])
    assert "por ejemplo ABC 375" in str(tareas.buscar_tarea(store, ""))
    tareas.registrar_ejemplo_id("PRA 12")
    assert "por ejemplo PRA 12" in str(tareas.buscar_tarea(store, ""))
    for malo in ("pra 12", "PRA-12", "PRA"):
        with pytest.raises(ValueError, match="ejemplo de id"):
            tareas.registrar_ejemplo_id(malo)


def test_buscar_tarea_por_id_dicho_o_por_titulo_y_pregunta_si_hay_varias(store: Store) -> None:
    _tarea(store, "ABC-1", title="Precios de la tienda")
    _tarea(store, "ABC-2", title="Precios del envío")
    _tarea(store, "ABC-3", title="Logo nuevo", status="done")
    assert tareas.buscar_tarea(store, "ABC 3")[0] == "ABC-3"  # type: ignore[index]
    assert tareas.buscar_tarea(store, "logo nuevo")[0] == "ABC-3"  # type: ignore[index]
    varias = tareas.buscar_tarea(store, "precios")
    assert isinstance(varias, str) and varias.startswith("Hay varias")
    assert "No encuentro" in str(tareas.buscar_tarea(store, "zzz"))
    assert str(tareas.buscar_tarea(store, "")).startswith("Dime cuál")


def test_estado_tarea_cuenta_estado_dueno_prioridad_y_lo_ultimo(store: Store) -> None:
    _tarea(
        store,
        "ABC-5",
        title="ABC-5 · Informe",
        status="running",
        owner="proy-a-cto",
        lane={"by": "proy-a-cto", "note": "Va por la mitad"},
        lastAction={"at": "2026-12-08T09:00:00Z", "by": "x", "summary": "algo"},
    )
    texto = tareas.estado_tarea(store, "ABC-5", AHORA)
    assert "en marcha" in texto and "Prioridad 3" in texto and "Va por la mitad" in texto
    assert "hace 1 hora" in texto


def test_suscripcion_dice_cuanto_queda_y_cuando_se_acaba_con_el_ritmo_de_la_extension(
    store: Store,
) -> None:
    resets = (AHORA + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    store.set(
        uso.COLECCION,
        uso.DOC,
        {"at": "2026-12-08T09:59:00Z", "windows": {uso.VENTANA_SEMANAL: {"utilization": 0.4}}},
        None,
    )
    doc = store.get(uso.COLECCION, uso.DOC)
    assert doc is not None
    ventana = {"utilization": 0.4, "resetsAt": resets}
    store.update(
        uso.COLECCION, uso.DOC, {"windows": {uso.VENTANA_SEMANAL: ventana}}, doc["version"]
    )
    sin_ritmo = tareas.suscripcion(store, AHORA)
    assert "Llevas el 40 %" in sin_ritmo and "te queda el 60 %" in sin_ritmo
    assert "Se renueva" in sin_ritmo and "Al ritmo" not in sin_ritmo
    # Se acabaría en 120 h al ritmo de 0,005 por hora: después de la renovación (72 h).
    lento = tareas.suscripcion(store, AHORA, lambda s, a: 0.005)
    assert "te llega hasta la renovación" in lento
    # Con 0,05 por hora se acaba en 12 h: antes de renovarse.
    rapido = tareas.suscripcion(store, AHORA, lambda s, a: 0.05)
    assert "se acaba" in rapido and "antes de renovarse" in rapido


def test_suscripcion_sin_dato_manda_a_ajustes(store: Store) -> None:
    assert "mira Ajustes" in tareas.suscripcion(store, AHORA)


def test_cambiar_prioridad_sube_baja_y_se_deshace_con_la_orden_que_devuelve(store: Store) -> None:
    _tarea(store, "ABC-7", priority=3)
    r = tareas.cambiar_prioridad(store, {"id": "ABC-7", "sentido": "subir"}, AHORA)
    assert r["ok"] and "prioridad 2" in r["texto"]
    assert store.get("tasks", "ABC-7")["data"]["priority"] == 2  # type: ignore[index]
    assert r["deshacer"]["body"] == {"accion": "prioridad", "id": "ABC-7", "nivel": 3}
    tareas.cambiar_prioridad(store, {"id": "ABC-7", "nivel": 1}, AHORA)
    tope = tareas.cambiar_prioridad(store, {"id": "ABC-7", "sentido": "subir"}, AHORA)
    assert tope["ok"] is False and "la más alta" in tope["texto"]
    # `nivel` fuera de 1-4 sin «subir» ni «bajar» se pregunta, no se adivina.
    assert tareas.cambiar_prioridad(store, {"id": "ABC-7", "nivel": 9}, AHORA)["ok"] is False


def test_posponer_tarea_fija_snooze_y_el_deshacer_devuelve_la_fecha_anterior(store: Store) -> None:
    _tarea(store, "ABC-8")
    r = tareas.posponer_tarea(store, {"id": "ABC-8", "cuando": "el lunes"}, AHORA)
    assert r["ok"] and "pospuesta para el lunes 14 de diciembre" in r["texto"]
    assert store.get("tasks", "ABC-8")["data"]["snoozeUntil"] == "2026-12-14T08:00:00Z"  # type: ignore[index]
    assert r["deshacer"]["body"]["hasta"] is None  # no lo estaba
    assert tareas.posponer_tarea(store, r["deshacer"]["body"], AHORA)["ok"]
    assert "snoozeUntil" not in store.get("tasks", "ABC-8")["data"]  # type: ignore[index]
    mal = tareas.posponer_tarea(store, {"id": "ABC-8", "cuando": "patata"}, AHORA)
    assert mal["ok"] is False
    _tarea(store, "ABC-9", status="done")
    assert (
        "ya está terminada"
        in tareas.posponer_tarea(store, {"id": "ABC-9", "cuando": "mañana"}, AHORA)["texto"]
    )


def test_deshacer_de_una_pospuesta_de_mas_de_un_ano_vuelve_a_lo_mas_lejos(store: Store) -> None:
    _tarea(store, "ABC-8", snoozeUntil="2030-01-01T09:00:00Z")
    r = tareas.posponer_tarea(store, {"id": "ABC-8", "cuando": "el lunes"}, AHORA)
    assert tareas.posponer_tarea(store, r["deshacer"]["body"], AHORA)["ok"]
    hasta = store.get("tasks", "ABC-8")["data"]["snoozeUntil"]  # type: ignore[index]
    assert hasta == (AHORA + timedelta(days=366)).strftime("%Y-%m-%dT%H:%M:%SZ")


def test_apartadas_y_volver_recuperan_lo_que_se_dejo_para_luego(store: Store) -> None:
    """Una pregunta de tarea dejada para luego sale de «apartadas» y `volver` la recupera."""
    _tarea(
        store,
        "ABC-10",
        status="blocked-question",
        question={"id": "q1", "text": "¿Qué precio?", "to": "yo", "options": ["9", "12"]},
        snoozeUntil="2026-12-12T08:00:00Z",
        lastAction={"at": "2026-12-08T09:00:00Z", "by": "yo", "summary": "luego"},
    )
    (fila,) = tareas.apartadas(store, AHORA)
    assert fila["estado"] == "pospuesta" and fila["id"] == "ABC-10"
    r = tareas.volver(store, {"estado": "luego"}, AHORA)
    assert r["ok"] and "Recuperada" in r["texto"] and r["deshacer"]["url"].endswith("/posponer")
    assert tareas.apartadas(store, AHORA) == []
    assert "No hay nada apartado" in tareas.volver(store, {}, AHORA)["texto"]


def test_sin_carta_dice_que_la_tarea_existe_aunque_no_sea_una_carta(store: Store) -> None:
    _tarea(store, "ABC-11", title="Revisar precios", owner="yo")
    assert "no es una carta del Feed" in str(tareas.sin_carta(store, "ABC 11", AHORA))
    assert tareas.sin_carta(store, "nada de nada", AHORA) is None
