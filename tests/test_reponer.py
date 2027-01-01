"""Con sitio, cuota y ninguna tarea lista, la cola se repone sola (SB-REPONER)."""

from pathlib import Path

import pytest
from test_automaticas import Mundo, _mundo

from bandeja import bloqueos, integradas, sitio


@pytest.fixture
def m(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Mundo:
    monkeypatch.setattr(integradas, "instalado", lambda: None)
    mundo = _mundo(tmp_path)
    mundo.uso()
    return mundo


def _parada(m: Mundo, tid: str = "A-1", **mas: object) -> None:
    """Una tarea de Claude que espera un paso de la persona."""
    m.tarea("B-1", owner="yo")
    m.tarea(tid, blockedBy=["B-1"], **mas)


def _reposiciones(m: Mundo) -> list[str]:
    return sorted(d["id"] for d in m.store.list("tasks") if d["data"].get("repone"))


def test_con_sitio_y_nada_listo_se_lanza_una_sola_a_los_diez_minutos(m: Mundo) -> None:
    _parada(m)
    m.encender("web")
    m.pasada(0)
    m.pasada(5)
    assert _reposiciones(m) == []
    m.pasada(6)
    m.pasada(1)
    assert len(_reposiciones(m)) == 1
    assert m.sesiones("task") == _reposiciones(m)
    assert "A-1" in m.datos(_reposiciones(m)[0])["desc"]
    m.pasada(30)
    assert len(_reposiciones(m)) == 1


def test_con_una_tarea_lista_no_repone(m: Mundo) -> None:
    _parada(m)
    m.tarea("A-2")
    m.encender("web")
    for _ in range(4):
        m.pasada(10)
    assert _reposiciones(m) == []


def test_sin_cuota_no_repone(m: Mundo) -> None:
    _parada(m)
    m.encender("web")
    m.semana = 0.99
    for _ in range(3):
        m.pasada(10)
    assert _reposiciones(m) == []


def test_en_pausa_no_repone(m: Mundo) -> None:
    _parada(m)
    m.encender("web")
    m.store.set("config", "bloqueos", {"todo": False, "scopes": ["web"]}, None)
    for _ in range(3):
        m.pasada(10)
    assert _reposiciones(m) == []


def test_sin_tareas_paradas_ni_objetivos_no_hay_de_donde_sacar(m: Mundo) -> None:
    m.encender("web")
    for _ in range(3):
        m.pasada(10)
    assert _reposiciones(m) == []


def test_al_acabar_se_cierra_sin_revision_y_descansa(m: Mundo) -> None:
    _parada(m)
    m.encender("web")
    m.pasada(0)
    m.pasada(11)
    m.pasada(1)
    (rep,) = _reposiciones(m)
    m.acabar()
    m.pasada(1)
    assert m.datos(rep)["status"] == "done"
    assert m.sesiones("review") == []
    m.pasada(60)
    m.pasada(60)
    assert _reposiciones(m) == [rep]  # no dio fruto: descanso largo
    m.pasada(int(sitio.SIN_FRUTO.total_seconds() // 60))
    m.pasada(11)
    assert len(_reposiciones(m)) == 2


def test_si_dio_fruto_el_descanso_es_corto(m: Mundo) -> None:
    _parada(m)
    m.encender("web")
    m.pasada(0)
    m.pasada(11)
    m.pasada(1)
    m.tarea("A-9")  # lo que soltó
    m.acabar()
    m.pasada(1)
    m.pasada(1)
    assert "A-9" in m.sesiones("task")
    m.acabar()
    m.store.delete("tasks", "A-9", m.store.get("tasks", "A-9")["version"])
    m.pasada(int(sitio.DESCANSO.total_seconds() // 60))
    m.pasada(11)
    m.pasada(1)
    assert len(_reposiciones(m)) == 2


def test_los_objetivos_activos_salen_en_el_encargo(m: Mundo) -> None:
    for gid, estado in (("g1", "activo"), ("g2", "logrado")):
        datos = {"scope": "web", "type": "goal", "status": estado, "title": f"Meta {gid}"}
        m.store.set("goals", gid, datos, None)
    m.encender("web")
    m.pasada(0)
    m.pasada(11)
    m.pasada(1)
    desc = m.datos(_reposiciones(m)[0])["desc"]
    assert "Meta g1" in desc and "Meta g2" not in desc


def test_sin_objetivos_activos_no_se_crea_trabajo_nuevo(m: Mundo) -> None:
    _parada(m)
    texto = sitio.encargo("web", {"A-1": "espera a B-1"}, {}, 5)
    assert "No crees tareas nuevas" in texto


def test_lo_que_aparco_la_persona_no_se_le_ensena(m: Mundo) -> None:
    _parada(m)
    m.tarea("A-7", later=True)
    m.encender("web")
    m.pasada(0)
    m.pasada(11)
    assert "A-7" not in m.datos(_reposiciones(m)[0])["desc"]


def test_una_pendiente_sin_motivo_se_suelta_sola(m: Mundo) -> None:
    m.tarea("A-1", status="pending")
    m.tarea("A-2", status="pending", later=True)
    m.encender("web")
    m.pasada()
    assert m.sesiones("task") == ["A-1"]
    assert m.datos("A-2")["status"] == "pending"


def test_un_objetivo_parado_por_la_persona_no_da_trabajo(m: Mundo) -> None:
    datos = {"scope": "web", "type": "goal", "status": "activo", "title": "Lanzar"}
    m.store.set("goals", "g", datos, None)
    orden = {"scope": "web", "tipo": "pausa", "objetivos": ["g"], "cita": "para"}
    m.store.set("directivas", "d1", orden, None)
    m.encender("web")
    for _ in range(3):
        m.pasada(10)
    assert _reposiciones(m) == []


def test_si_claude_no_llego_a_arrancar_se_reintenta_la_misma(m: Mundo) -> None:
    _parada(m)
    m.encender("web")
    m.pasada(0)
    m.pasada(11)
    m.pasada(1)
    (rep,) = _reposiciones(m)
    m.acabar("failed", error="Not logged in")
    m.pasada(1)
    assert m.datos(rep)["status"] == "running"
    m.pasada(16)
    m.pasada(16)
    m.pasada(1)
    assert _reposiciones(m) == [rep] and m.vivos()


@pytest.mark.parametrize("freno", ["later", "veto", "objetivo", "foco"])
def test_lo_que_freno_la_persona_no_se_ensena_aunque_ademas_espere_a_otra(
    m: Mundo, freno: str
) -> None:
    _parada(m)  # la que sí se enseña
    for g in ("g", "otro"):
        datos = {"scope": "web", "type": "goal", "status": "activo", "title": f"Meta {g}"}
        m.store.set("goals", g, datos, None)
    m.cambiar("A-1", goal="otro")
    m.tarea("A-7", blockedBy=["B-1"], goal="g", area="legal", later=freno == "later")
    orden = {
        "veto": {"tipo": "veto", "areas": ["legal"]},
        "objetivo": {"tipo": "pausa", "objetivos": ["g"]},
        "foco": {"tipo": "foco", "objetivos": ["otro"]},
    }.get(freno)
    if orden:
        m.store.set("directivas", "d1", {"scope": "web", "cita": "no", **orden}, None)
    m.encender("web")
    m.pasada(0)
    m.pasada(11)
    desc = m.datos(_reposiciones(m)[0])["desc"]
    assert "A-1" in desc and "A-7" not in desc


def test_con_solo_lo_prioritario_no_repone(m: Mundo) -> None:
    """Lo prioritario lo elige la persona, y lo demás que se creara no arrancaría."""
    _parada(m, priority=3)
    m.tarea("A-2", priority=3)
    datos = {"scope": "web", "type": "goal", "status": "activo", "title": "Meta"}
    m.store.set("goals", "g", datos, None)
    bloqueos.fijar_prioritarias(m.store, "web", True, m.ahora, "yo")
    m.encender("web")
    for _ in range(3):
        m.pasada(10)
    assert _reposiciones(m) == []


def test_una_tarea_mal_escrita_no_deja_sin_reponer(m: Mundo) -> None:
    _parada(m)
    m.tarea("A-0", blockedBy=[["B-1"]])
    m.encender("web")
    m.pasada(0)
    m.pasada(11)
    assert "A-1" in m.datos(_reposiciones(m)[0])["desc"]
