"""La cola de publicación (`bandeja.cola`), con repos de git de verdad y pruebas de juguete: cada
«prueba» es un fichero `test_*.sh` y la orden del proyecto corre los que haya."""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from bandeja import automaticas, bloqueos, cola, cola_mcp, cola_servicio, solo_carpeta
from bandeja.config import Config
from bandeja.store import Store

# Corre cada prueba y dice cuál falla como lo diría pytest.
ORDEN = 'r=0; for f in test_*.sh; do sh "$f" || { echo "FAILED $f"; r=1; }; done; exit $r'


def git(cwd: Path, *args: str) -> str:
    base = ["git", "-C", str(cwd), "-c", "user.name=Ana", "-c", "user.email=ana@example.com"]
    r = subprocess.run([*base, *args], check=True, capture_output=True, text=True)
    return r.stdout.strip()


def commit(carpeta: Path, ficheros: dict[str, str], titulo: str) -> str:
    for nombre, texto in ficheros.items():
        (carpeta / nombre).parent.mkdir(parents=True, exist_ok=True)
        (carpeta / nombre).write_text(texto)
    git(carpeta, "add", "-A")
    git(carpeta, "commit", "-qm", titulo)
    return git(carpeta, "rev-parse", "HEAD")


class Mundo:
    """Un proyecto `demo`, con origen (como en GitHub) o solo local."""

    def __init__(self, tmp: Path, *, origen: bool, pid: str = "demo") -> None:
        self.tmp, self.pid = tmp, pid
        self.repo = tmp / pid
        self.origen = tmp / f"{pid}.git" if origen else None
        subprocess.run(["git", "init", "-q", "-b", "main", str(self.repo)], check=True)
        git(self.repo, "config", "user.name", "Ana")
        git(self.repo, "config", "user.email", "ana@example.com")
        commit(self.repo, {"test_base.sh": "true\n"}, "base")
        if self.origen:
            subprocess.run(
                ["git", "clone", "-q", "--bare", str(self.repo), str(self.origen)], check=True
            )
            git(self.repo, "remote", "add", "origin", str(self.origen))

    def montar(self, cfg: Config, **kw: Any) -> None:
        kw.setdefault("instalar", lambda clon, sha, c: ("sin_instalar", ""))
        self.store = Store(cfg.store_path)
        self.cola = cola.Cola(cfg, self.store, carpeta=self.tmp / "cola", **kw)
        self.cola.poner(self.pid, encendida=True, pruebas=ORDEN)

    def agente(self, nombre: str, ficheros: dict[str, str]) -> Path:
        carpeta = self.tmp / f"wt-{self.pid}-{nombre}"
        git(self.repo, "worktree", "add", "-q", "--detach", str(carpeta), "main")
        commit(carpeta, ficheros, f"cambio {nombre}")
        return carpeta

    def entra(self, nombre: str, ficheros: dict[str, str], revisor: str = "otra") -> str:
        hecho = self.cola.pedir(self.pid, self.agente(nombre, ficheros), f"autor-{nombre}")
        if revisor:
            self.cola.revisar(self.pid, hecho["sha"], revisor, True)
        return str(hecho["sha"])

    def main(self) -> list[str]:
        donde = self.origen or self.repo
        return git(donde, "log", "--format=%s", "main").splitlines()

    def estados(self) -> dict[str, str]:
        return {c["titulo"]: c["estado"] for c in self.cola.estado(self.pid)["cambios"]}


@pytest.fixture(params=["con_origen", "solo_local"])
def mundo(tmp_path: Path, request: pytest.FixtureRequest) -> Mundo:
    m = Mundo(tmp_path, origen=request.param == "con_origen")
    m.montar(config(tmp_path, m.pid))
    return m


def config(tmp: Path, *pids: str) -> Config:
    return Config(
        data_dir=tmp / "datos", scopes={p: {"name": p, "repo": str(tmp / p)} for p in pids}
    )


ROTO = {"test_roto.sh": "false\n"}


def test_con_automaticas_lo_apartado_lo_arregla_claude_sin_avisar(mundo: Mundo) -> None:
    mundo.store.set(automaticas.COLECCION, automaticas.DOC, {"proyectos": ["demo"]}, None)
    mundo.entra("roto", ROTO)

    def pasar() -> list[dict[str, Any]]:
        mundo.cola.reintentar("demo")
        mundo.cola.pasada("demo")
        return mundo.store.list("tasks")

    for n in range(1, cola.MAX_ARREGLOS + 1):
        abierta = [d for d in pasar() if d["data"]["status"] == "frontier"]
        assert [d["data"]["title"] for d in abierta] == ["Arreglar y publicar: cambio roto"]
        assert abierta[0]["data"]["owner"] != "yo"
        assert len(pasar()) == n  # mientras siga abierta no se crea otra
        hecha = {**abierta[0]["data"], "status": "done"}
        mundo.store.set("tasks", abierta[0]["id"], hecha, abierta[0]["version"])
    titulos = [d["data"]["title"] for d in pasar()]  # agotados los arreglos, se avisa
    assert titulos.count("No se ha publicado: cambio roto") == 1


def tarea(mundo: Mundo, tid: str, **datos: Any) -> None:
    doc = {"scope": "demo", "owner": "tech", "status": "running", "title": tid, **datos}
    mundo.store.set("tasks", tid, doc, None)


def otra_vez(mundo: Mundo) -> list[str]:
    mundo.cola.reintentar("demo")
    mundo.cola.pasada("demo")
    return sorted(d["data"]["title"] for d in mundo.store.list("tasks"))


def test_con_su_tarea_abierta_ni_avisa_ni_crea_otra_hasta_agotar_arreglos(mundo: Mundo) -> None:
    mundo.store.set(automaticas.COLECCION, automaticas.DOC, {"proyectos": ["demo"]}, None)
    tarea(mundo, "T-1")
    for n in range(cola.MAX_ARREGLOS + 1):  # cada vuelta, un commit nuevo de la misma tarea
        carpeta = mundo.agente(f"roto{n}", {**ROTO, f"{n}.txt": "x"})
        hecho = mundo.cola.pedir("demo", carpeta, "autor", "roto", "T-1")
        mundo.cola.revisar("demo", hecho["sha"], "otra", True)
        mundo.cola.pasada("demo")
        titulos = sorted(d["data"]["title"] for d in mundo.store.list("tasks"))
        agotados = n == cola.MAX_ARREGLOS
        assert titulos == (["No se ha publicado: roto", "T-1"] if agotados else ["T-1"])


def con_foco(mundo: Mundo) -> None:
    mundo.store.set(automaticas.COLECCION, automaticas.DOC, {"proyectos": ["demo"]}, None)
    for meta in ("dentro", "fuera"):
        datos = {"scope": "demo", "title": meta, "status": "activo"}
        mundo.store.set("goals", meta, datos, None)
    foco = {"scope": "demo", "tipo": "foco", "estado": "vigente", "objetivos": ["dentro"]}
    mundo.store.set("directivas", "dir-demo-1", foco, None)


def cae_el_de(mundo: Mundo, tid: str) -> None:
    hecho = mundo.cola.pedir("demo", mundo.agente("roto", ROTO), "autor", "roto", tid)
    mundo.cola.revisar("demo", hecho["sha"], "otra", True)
    mundo.cola.pasada("demo")


def test_con_foco_el_arreglo_hereda_madre_y_objetivo(mundo: Mundo) -> None:
    con_foco(mundo)
    tarea(mundo, "T-1", status="done", goal="dentro")
    cae_el_de(mundo, "T-1")
    (arreglo,) = [d for d in mundo.store.list("tasks") if d["id"] != "T-1"]
    assert arreglo["id"] == "ARREGLO-1"
    assert (arreglo["data"]["from"], arreglo["data"]["goal"]) == ("T-1", "dentro")
    assert automaticas.la_dejan(mundo.store, mundo.cola.cfg, arreglo["data"], datetime.now(UTC))


@pytest.mark.parametrize("estado", ["done", "running"])
def test_con_foco_lo_de_fuera_del_foco_avisa(mundo: Mundo, estado: str) -> None:
    con_foco(mundo)
    tarea(mundo, "T-1", status=estado, goal="fuera")
    cae_el_de(mundo, "T-1")
    titulos = sorted(d["data"]["title"] for d in mundo.store.list("tasks"))
    assert titulos == ["No se ha publicado: roto", "T-1"]


@pytest.mark.parametrize(
    "orden",
    [
        ("config", "bloqueos", {"scopes": ["demo"]}),
        ("goals", "dentro", {"scope": "demo", "title": "dentro", "status": "abandonado"}),
    ],
    ids=["proyecto_en_pausa", "objetivo_abandonado"],
)
def test_pausa_o_abandono_de_la_persona_no_se_saltan(
    mundo: Mundo, orden: tuple[str, str, dict[str, Any]]
) -> None:
    con_foco(mundo)
    tarea(mundo, "T-1", status="done", goal="dentro")
    previo = mundo.store.get(*orden[:2])
    mundo.store.set(*orden, previo["version"] if previo else None)
    cae_el_de(mundo, "T-1")
    titulos = sorted(d["data"]["title"] for d in mundo.store.list("tasks"))
    assert titulos == ["No se ha publicado: roto", "T-1"]


def test_con_main_roto_y_foco_el_arreglo_toma_un_objetivo_del_foco(mundo: Mundo) -> None:
    con_foco(mundo)
    mundo.entra("a", {"a.txt": "a"})
    commit(mundo.repo, ROTO, "main roto")
    if mundo.origen:
        git(mundo.repo, "push", "-q", "origin", "main")
    mundo.cola.pasada("demo")
    (arreglo,) = mundo.store.list("tasks")
    assert arreglo["data"]["goal"] == "dentro" and "from" not in arreglo["data"]


def cambia(mundo: Mundo, **datos: Any) -> None:
    (doc,) = mundo.store.list("tasks")
    mundo.store.set("tasks", doc["id"], {**doc["data"], **datos}, doc["version"])


def titulos(mundo: Mundo) -> list[str]:
    return [d["data"]["title"] for d in mundo.store.list("tasks")]


def rompe_main(mundo: Mundo) -> None:
    mundo.store.set(automaticas.COLECCION, automaticas.DOC, {"proyectos": ["demo"]}, None)
    mundo.entra("a", {"a.txt": "a"})
    commit(mundo.repo, ROTO, "main roto")
    if mundo.origen:
        git(mundo.repo, "push", "-q", "origin", "main")
    mundo.cola.pasada("demo")


@pytest.mark.parametrize("fin", ["done", "failed"])
def test_con_main_roto_un_arreglo_que_se_cierra_sin_arreglar_no_calla(
    mundo: Mundo, fin: str
) -> None:
    rompe_main(mundo)
    for n in range(cola.MAX_ARREGLOS):  # cada uno que se cierra, otro; tras el último, el aviso
        abierta = mundo.store.list("tasks")[-1]
        assert abierta["id"] == f"ARREGLO-{n + 1}"
        mundo.store.set(
            "tasks", abierta["id"], {**abierta["data"], "status": fin}, abierta["version"]
        )
        mundo.cola.pasada("demo")
        mundo.cola.pasada("demo")
    assert len(titulos(mundo)) == cola.MAX_ARREGLOS + 1
    assert titulos(mundo).count("La publicación está parada") == 1


@pytest.mark.parametrize(
    "suya",
    [{"later": True}, {"owner": "yo"}, {"status": "cancelled"}],
    ids=["later", "de_la_persona", "cancelado"],
)
def test_con_main_roto_y_el_arreglo_apartado_se_avisa_una_vez(
    mundo: Mundo, suya: dict[str, Any]
) -> None:
    rompe_main(mundo)
    cambia(mundo, **suya)
    for _ in range(3):
        mundo.cola.pasada("demo")
    assert len(titulos(mundo)) == 2
    assert titulos(mundo).count("La publicación está parada") == 1


@pytest.mark.parametrize(
    "datos",
    [
        {"status": "failed"},
        {"status": "blocked-question"},
        {"status": "pending"},
        {"status": "frontier", "blockedBy": ["T-2"]},
        {"status": "frontier", "start": "2999-01-01"},
    ],
    ids=["failed", "pregunta", "pendiente_sin_bloqueo", "espera_otra", "empieza_tarde"],
)
def test_con_su_tarea_que_nadie_va_a_coger_se_avisa(mundo: Mundo, datos: dict[str, Any]) -> None:
    mundo.store.set(automaticas.COLECCION, automaticas.DOC, {"proyectos": ["demo"]}, None)
    tarea(mundo, "T-1", **datos)
    cae_el_de(mundo, "T-1")
    assert "No se ha publicado: roto" in titulos(mundo)


@pytest.mark.parametrize("caso", ["apagado", "solo_carpeta"])
def test_con_claude_apagado_o_encerrado_en_la_carpeta_se_avisa(
    mundo: Mundo, caso: str, tmp_path: Path
) -> None:
    mundo.store.set(automaticas.COLECCION, automaticas.DOC, {"proyectos": ["demo"]}, None)
    tarea(mundo, "T-1", status="frontier")
    if caso == "solo_carpeta":
        mundo.cola.cfg.auth_path = tmp_path / "config" / "auth.json"
        solo_carpeta.poner(mundo.cola.cfg, True)
    else:
        bloqueos.guardar(mundo.store, {"todo": True}, datetime.now(UTC), "yo", {"demo"})
    cae_el_de(mundo, "T-1")
    assert "No se ha publicado: roto" in titulos(mundo)


@pytest.mark.parametrize("caso", ["al_tope", "la_paro"])
def test_sin_mas_intentos_o_parada_por_la_persona_se_avisa(mundo: Mundo, caso: str) -> None:
    mundo.store.set(automaticas.COLECCION, automaticas.DOC, {"proyectos": ["demo"]}, None)
    tarea(mundo, "T-1", status="frontier")
    veces = automaticas.MAX_INTENTOS if caso == "al_tope" else 1
    run = {"status": "done", "steps": [{"type": "tool"}]}
    if caso == "la_paro":
        run = {"status": "stopped"}
    for n in range(veces):
        sesion = {"scope": "demo", "task": "T-1", "launcher": "automaticas"}
        mundo.store.set("sessions", f"s{n}", sesion, None)
        mundo.store.set("runs", f"r{n}", {**run, "session": f"s{n}"}, None)
    cae_el_de(mundo, "T-1")
    assert "No se ha publicado: roto" in titulos(mundo)


@pytest.mark.parametrize("suya", [{"owner": "yo"}, {"later": True}, {"status": "cancelled"}])
def test_lo_de_la_persona_o_apartado_se_avisa_como_siempre(
    mundo: Mundo, suya: dict[str, Any]
) -> None:
    mundo.store.set(automaticas.COLECCION, automaticas.DOC, {"proyectos": ["demo"]}, None)
    tarea(mundo, "T-1", **suya)
    hecho = mundo.cola.pedir("demo", mundo.agente("roto", ROTO), "autor", "roto", "T-1")
    mundo.cola.revisar("demo", hecho["sha"], "otra", True)
    mundo.cola.pasada("demo")
    titulos = sorted(d["data"]["title"] for d in mundo.store.list("tasks"))
    assert titulos == ["No se ha publicado: roto", "T-1"]


def test_con_main_roto_su_arreglo_pasa_delante_y_entra(mundo: Mundo) -> None:
    mundo.store.set(automaticas.COLECCION, automaticas.DOC, {"proyectos": ["demo"]}, None)
    for n in "abc":  # una tanda entera delante: sin pasar delante, el arreglo no entraría nunca
        mundo.entra(n, {f"{n}.txt": n})
    commit(mundo.repo, ROTO, "main roto")
    if mundo.origen:
        git(mundo.repo, "push", "-q", "origin", "main")
    mundo.cola.pasada("demo")
    (arreglo,) = mundo.store.list("tasks")
    assert arreglo["data"]["arregla"] == "rama:main"

    def pide(nombre: str, ficheros: dict[str, str]) -> None:
        carpeta = mundo.agente(nombre, ficheros)
        hecho = mundo.cola.pedir("demo", carpeta, "autor", nombre, arreglo["id"])
        mundo.cola.revisar("demo", hecho["sha"], "otra", True)
        mundo.cola.pasada("demo")

    pide("flojo", {"flojo.txt": "x"})  # no basta: se aparta, sin aviso ni otra tarea
    assert mundo.estados()["flojo"] == cola.PARADO
    assert [d["id"] for d in mundo.store.list("tasks")] == [arreglo["id"]]
    pide("bueno", {"test_roto.sh": "true\n"})
    assert mundo.estados()["bueno"] == cola.DENTRO
    log = mundo.main()  # el más nuevo primero: el arreglo entró antes que lo que esperaba
    assert log.index("bueno") > log.index("cambio a")


def test_junta_cuatro_aparta_el_roto_y_entran_los_otros_tres(mundo: Mundo) -> None:
    mundo.entra("a", {"a.txt": "a"})
    mundo.entra("roto", ROTO)
    mundo.entra("b", {"b.txt": "b"})
    mundo.entra("c", {"c.txt": "c"})
    assert mundo.cola.pasada("demo") == "hecho"
    assert mundo.estados() == {
        "cambio a": cola.DENTRO,
        "cambio b": cola.DENTRO,
        "cambio c": cola.DENTRO,
        "cambio roto": cola.PARADO,
    }
    # En línea, un commit por cambio y sin uniones; nada de ramas en el origen.
    assert sorted(mundo.main()) == ["base", "cambio a", "cambio b", "cambio c"]
    donde = mundo.origen or mundo.repo
    assert git(donde, "log", "--merges", "--oneline", "main") == ""
    if mundo.origen:
        assert git(mundo.origen, "branch", "--format=%(refname:short)") == "main"
    else:  # la carpeta del proyecto avanza con la rama
        assert (mundo.repo / "a.txt").is_file() and git(mundo.repo, "status", "-s") == ""
    motivo = next(c for c in mundo.cola.estado("demo")["cambios"] if c["estado"] == cola.PARADO)
    assert motivo["motivo"] == "falla test_roto.sh"
    avisos = [d["data"]["title"] for d in mundo.store.list("tasks")]
    assert avisos == ["No se ha publicado: cambio roto"]
    carta = next(d["data"]["desc"] for d in mundo.store.list("tasks"))
    assert carta == "No ha pasado las comprobaciones. Lo anterior sigue funcionando."


def test_ocho_cambios_se_prueban_de_una_vez(mundo: Mundo) -> None:
    """Probar de tres en tres repetía la batería sobre casi el mismo código."""
    for n in range(8):
        mundo.entra(f"c{n}", {f"c{n}.txt": "x"})
    mundo.cola.pasada("demo")
    assert set(mundo.estados().values()) == {cola.DENTRO}
    assert mundo.cola._uno("SELECT COUNT(*) AS n FROM pruebas")["n"] == 1


def test_con_avisos_apagados_se_aparta_sin_recordatorio(mundo: Mundo) -> None:
    mundo.cola.poner("demo", avisos=False)
    mundo.entra("roto", ROTO)
    mundo.cola.pasada("demo")
    assert mundo.estados() == {"cambio roto": cola.PARADO}
    assert mundo.store.list("tasks") == []
    assert mundo.cola.ajustes("demo")["avisos"] is False


def test_con_avisos_apagados_main_roto_sigue_avisando(mundo: Mundo) -> None:
    mundo.cola.poner("demo", avisos=False)
    mundo.entra("a", {"a.txt": "a"})
    commit(mundo.repo, ROTO, "main roto")
    if mundo.origen:
        git(mundo.repo, "push", "-q", "origin", "main")
    mundo.cola.pasada("demo")
    assert mundo.cola.estado("demo")["aviso"] == "main ya falla: test_roto.sh"
    titulos = [d["data"]["title"] for d in mundo.store.list("tasks")]
    assert any(t.startswith("La publicación está parada") for t in titulos)


def test_sin_revisar_o_aprobado_por_su_autor_no_entra(mundo: Mundo) -> None:
    sha = mundo.entra("a", {"a.txt": "a"}, revisor="")
    for quien in ("autor-a", ""):
        with pytest.raises(cola.ErrorCola, match="nadie aprueba lo suyo"):
            mundo.cola.revisar("demo", sha, quien, True)
    with pytest.raises(cola.ErrorCola, match="sha completo"):
        mundo.cola.revisar("demo", sha[:9], "otra", True)
    mundo.cola.pasada("demo")
    assert mundo.main() == ["base"] and mundo.estados() == {"cambio a": cola.ESPERANDO}
    mundo.cola.revisar("demo", sha, "otra", False, "falta el test")
    mundo.cola.pasada("demo")
    assert mundo.main() == ["base"] and mundo.estados() == {"cambio a": cola.DEVUELTO}


def test_un_commit_posterior_a_la_revision_no_entra(mundo: Mundo) -> None:
    mundo.entra("a", {"a.txt": "a"})
    commit(mundo.tmp / "wt-demo-a", {"despues.txt": "sin revisar"}, "posterior")
    mundo.cola.pasada("demo")
    assert mundo.main() == ["cambio a", "base"]


def test_la_carpeta_del_agente_puede_borrarse(mundo: Mundo) -> None:
    mundo.entra("a", {"a.txt": "a"})
    git(mundo.repo, "worktree", "remove", "--force", str(mundo.tmp / "wt-demo-a"))
    mundo.cola.pasada("demo")
    assert mundo.main() == ["cambio a", "base"]


def test_si_main_ya_falla_para_y_lo_dice_sin_culpar(mundo: Mundo) -> None:
    mundo.entra("a", {"a.txt": "a"})
    commit(mundo.repo, ROTO, "main roto")
    if mundo.origen:
        git(mundo.repo, "push", "-q", "origin", "main")
    mundo.cola.pasada("demo")
    e = mundo.cola.estado("demo")
    assert e["aviso"] == "main ya falla: test_roto.sh"
    assert mundo.estados() == {"cambio a": cola.ESPERANDO}
    assert mundo.main() == ["main roto", "base"]


def test_dos_que_solo_fallan_juntos(mundo: Mundo) -> None:
    junto = {"test_junto.sh": "test ! -f uno.txt || test ! -f dos.txt\n"}
    commit(mundo.repo, junto, "regla")
    if mundo.origen:
        git(mundo.repo, "push", "-q", "origin", "main")
    mundo.entra("uno", {"uno.txt": "1"})
    mundo.entra("dos", {"dos.txt": "2"})
    mundo.cola.pasada("demo")
    assert mundo.estados() == {"cambio uno": cola.DENTRO, "cambio dos": cola.PARADO}


def test_el_que_choca_va_despues_y_se_aparta(mundo: Mundo) -> None:
    mundo.entra("uno", {"x.txt": "uno\n"})
    mundo.entra("dos", {"x.txt": "dos\n"})
    mundo.cola.pasada("demo")
    assert mundo.estados() == {"cambio uno": cola.DENTRO, "cambio dos": cola.PARADO}


def test_apagada_no_admite_ni_publica(mundo: Mundo) -> None:
    mundo.entra("a", {"a.txt": "a"})
    mundo.cola.poner("demo", encendida=False)
    assert mundo.cola.pasada("demo") == "la cola está apagada" and mundo.main() == ["base"]
    with pytest.raises(cola.ErrorCola, match="apagada"):
        mundo.cola.pedir("demo", mundo.agente("b", {"b.txt": "b"}), "autor")


def test_de_serie_apagada_y_pide_revision(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=False)
    c = cola.Cola(config(tmp_path, "demo"), Store(tmp_path / "s.db"), carpeta=tmp_path / "cola")
    assert c.ajustes("demo") == {
        "encendida": False,
        "revision": True,
        "avisos": True,
        "pruebas": "",
        "aviso": "",
    }
    assert c.encendidos() == [] and m.main() == ["base"]


def test_instala_antes_de_guardar_y_si_no_arranca_main_no_cambia(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=True)
    visto: list[list[str]] = []

    def instalar(clon: Path, sha: str, cfg: Config) -> tuple[str, str]:
        visto.append(m.main())  # lo que hay en main en el momento de instalar
        return ("fallo", "no arrancó") if (clon / "malo.txt").is_file() else ("instalada", "")

    m.montar(config(tmp_path, "demo"), instalar=instalar)
    m.entra("bueno", {"a.txt": "a"})
    m.cola.pasada("demo")
    m.entra("malo", {"malo.txt": "x"})
    m.cola.pasada("demo")
    assert visto == [["base"], ["cambio bueno", "base"]]
    assert m.main() == ["cambio bueno", "base"]
    assert m.estados() == {"cambio bueno": cola.DENTRO, "cambio malo": cola.PARADO}


def test_dos_proyectos_no_se_estorban(tmp_path: Path) -> None:
    uno, dos = Mundo(tmp_path, origen=False, pid="uno"), Mundo(tmp_path, origen=False, pid="dos")
    cfg = config(tmp_path, "uno", "dos")
    uno.montar(cfg)
    dos.montar(cfg)
    uno.entra("a", {"a.txt": "a"})
    dos.entra("b", {"b.txt": "b"})
    # Con el turno de `uno` cogido (su pasada en marcha), la de `dos` sigue.
    import fcntl

    (tmp_path / "cola" / "uno").mkdir(exist_ok=True)
    with (tmp_path / "cola" / "uno" / "turno").open("w") as turno:
        fcntl.flock(turno, fcntl.LOCK_EX)
        assert uno.cola.pasada("uno") == "ya hay otra pasada"
        assert dos.cola.pasada("dos") == "hecho"
    assert dos.main() == ["cambio b", "base"] and uno.main() == ["base"]


def test_matar_el_proceso_en_plena_prueba(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=True)
    cfg = config(tmp_path, "demo")
    m.montar(cfg)
    marca = tmp_path / "probando"
    lento = f"test -f {marca} || {{ touch {marca}; sleep 60; }}; {ORDEN}"
    m.cola.poner("demo", pruebas=lento)
    for n, f in (
        ("a", {"a.txt": "a"}),
        ("roto", ROTO),
        ("b", {"b.txt": "b"}),
        ("c", {"c.txt": ""}),
    ):
        m.entra(n, f)
    codigo = (
        "import sys; from pathlib import Path; from bandeja import cola; "
        "from bandeja.config import Config; from bandeja.store import Store; "
        "t = Path(sys.argv[1]); "
        "cfg = Config(data_dir=t/'datos', scopes={'demo': {'name': 'demo', 'repo': str(t/'demo')}}); "
        "cola.Cola(cfg, Store(cfg.store_path), carpeta=t/'cola', "
        "instalar=lambda *a: ('sin_instalar', '')).pasada('demo')"
    )
    proc = subprocess.Popen([sys.executable, "-c", codigo, str(tmp_path)], start_new_session=True)
    for _ in range(200):
        if marca.exists():
            break
        time.sleep(0.1)
    os.killpg(proc.pid, signal.SIGKILL)
    proc.wait()
    assert marca.exists() and m.main() == ["base"]
    assert m.cola.pasada("demo") == "hecho"
    assert sorted(m.main()) == ["base", "cambio a", "cambio b", "cambio c"]
    assert m.estados()["cambio roto"] == cola.PARADO


def pr(sha: str, **kw: Any) -> dict[str, Any]:
    return {
        "number": 7,
        "title": "un PR",
        "headRefOid": sha,
        "state": "OPEN",
        "isDraft": False,
        "isCrossRepository": False,
        "baseRefName": "main",
        "statusCheckRollup": [],
        "reviewDecision": "",
        "comments": [
            {
                "authorAssociation": "OWNER",
                "body": f"APROBADO (revisión independiente, commit {sha})",
            }
        ],
        **kw,
    }


@pytest.mark.parametrize(
    "cambios,motivo",
    [
        ({}, None),
        # El nombre del CI da igual (PK-35): las pruebas las pasa la cola.
        ({"statusCheckRollup": [{"name": "ci", "conclusion": "SUCCESS"}]}, None),
        ({"statusCheckRollup": [{"name": "ci", "conclusion": "FAILURE"}]}, "en rojo"),
        ({"comments": []}, "no tiene una revisión"),
        ({"headRefOid": "b" * 40}, "commit posterior"),
        ({"isCrossRepository": True}, "de fuera"),
        ({"isDraft": True}, "no está abierto"),
    ],
)
def test_que_pr_entra(cambios: dict[str, Any], motivo: str | None) -> None:
    visto = cola.motivo_pr({**pr("a" * 40), **cambios}, "main")
    assert visto is None if motivo is None else motivo in str(visto)


def test_un_pr_aprobado_entra_y_se_cierra_y_uno_que_cambia_no(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = Mundo(tmp_path, origen=True)
    monkeypatch.setattr(cola.ci, "repo_de", lambda repo, remoto="origin": "ana/demo")
    carpeta = m.agente("pr", {"p.txt": "p"})
    sha = git(carpeta, "rev-parse", "HEAD")
    git(carpeta, "push", "-q", "origin", f"{sha}:refs/pull/7/head")
    ahora = {"pr": pr(sha)}
    ordenes: list[list[str]] = []

    def gh(args: list[str]) -> str:
        ordenes.append(args)
        if args[:2] == ["pr", "list"]:
            return json.dumps([ahora["pr"]])
        # Entre la lista y la prueba, alguien sube otro commit.
        return json.dumps({**ahora["pr"], "headRefOid": "c" * 40})

    cfg = config(tmp_path, "demo")
    cfg.git.merge = True
    m.montar(cfg, gh=gh)
    m.cola.pasada("demo")
    assert m.main() == ["base"] and m.estados() == {"un PR (#7)": cola.DEVUELTO}

    def gh_quieto(args: list[str]) -> str:
        ordenes.append(args)
        return json.dumps([ahora["pr"]] if args[1] == "list" else ahora["pr"])

    m.cola.gh = gh_quieto  # vuelve a estar aprobado sobre su commit actual
    m.cola.pasada("demo")
    assert m.main() == ["un PR (#7)", "base"]
    assert ordenes[-1][:3] == ["pr", "close", "7"]


def test_un_pr_fusionado_por_fuera_deja_de_contar_como_atascado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = Mundo(tmp_path, origen=True)
    monkeypatch.setattr(cola.ci, "repo_de", lambda repo, remoto="origin": "ana/demo")
    cfg = config(tmp_path, "demo")
    cfg.git.merge = True
    abiertos = [{**pr("d" * 40), "number": 8, "comments": []}]
    m.montar(cfg, gh=lambda args: json.dumps(abiertos))
    for n in (7, 8):
        m.cola._hacer(
            "INSERT INTO cambios(pid, sha, autor, titulo, pr, estado, motivo, at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            *("demo", str(n) * 40, "pr", f"PR {n}", n, cola.DEVUELTO),
            *("hay un commit posterior a la revisión", "2030-05-10T08:00:00Z"),
        )
    m.cola.pasada("demo")
    motivos = [cola.devuelto_por(f["motivo"]) for f in m.cola._todos("SELECT * FROM cambios")]
    assert motivos == ["cerrado", "posterior"]


def test_la_herramienta_toma_autor_y_revisor_de_la_conversacion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bandeja import mcp_bandeja

    m = Mundo(tmp_path, origen=False)
    cfg = config(tmp_path, "demo")
    m.montar(cfg)
    monkeypatch.setattr(cola, "carpeta_cola", lambda cfg: tmp_path / "cola")
    nucleo = type("N", (), {"cfg": cfg, "store": m.store})()
    monkeypatch.setattr(mcp_bandeja, "_nucleo", lambda: nucleo)
    assert [d["name"] for d in cola_mcp.disponibles()] == ["cola"]

    def usar(sesion: str, **args: Any) -> tuple[str, bool]:
        monkeypatch.setenv(mcp_bandeja.ENV_SESION, sesion)
        r = cola_mcp.llamar({"proyecto": "demo", **args})
        return r["content"][0]["text"], r["isError"]

    carpeta = str(m.agente("a", {"a.txt": "a"}))
    assert usar("", accion="pedir", carpeta=carpeta)[1]
    assert not usar("autor", accion="pedir", carpeta=carpeta)[1]
    sha = git(Path(carpeta), "rev-parse", "HEAD")
    texto, error = usar("autor", accion="revisar", sha=sha, aprueba=True, revisor="otra")
    assert error and "nadie aprueba lo suyo" in texto
    assert not usar("otra", accion="revisar", sha=sha, aprueba=True)[1]
    assert not usar("otra", accion="avisos", activo=False)[1]
    assert m.cola.ajustes("demo")["avisos"] is False
    m.cola.pasada("demo")
    assert m.main() == ["cambio a", "base"]
    assert "en producción" in usar("otra", accion="estado")[0]


def test_una_carpeta_de_otro_repositorio_no_entra(mundo: Mundo) -> None:
    ajeno = Mundo(mundo.tmp, origen=False, pid="ajeno")
    with pytest.raises(cola.ErrorCola, match="no es del repositorio"):
        mundo.cola.pedir("demo", ajeno.repo, "autor")


def test_el_servicio_pone_un_temporizador_por_proyecto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    ordenes: list[list[str]] = []

    def ejec(orden: Any, timeout: float = 30) -> subprocess.CompletedProcess[str]:
        ordenes.append(list(orden))
        return subprocess.CompletedProcess(list(orden), 0, "", "")

    monkeypatch.setattr(sys, "platform", "linux")
    assert cola_servicio.activar("demo", tmp_path / "config.toml", ejec) == ""
    unidades = sorted((tmp_path / ".config" / "systemd" / "user").glob("*-cola@.*"))
    assert [u.suffix for u in unidades] == [".service", ".timer"]
    assert "cola pasada %i" in unidades[0].read_text()
    unidad = ordenes[-1][-1]
    assert unidad.startswith(unidades[0].name.split("@")[0]) and unidad.endswith("demo.timer")
    cola_servicio.desactivar("demo", ejec)
    assert ordenes[-1][2] == "disable"
    # La versión periódica: su propio temporizador, dos veces al día y sin recuperar de más.
    assert cola_servicio.activar_version("demo", tmp_path / "config.toml", ejec) == ""
    servicio, reloj = sorted((tmp_path / ".config/systemd/user").glob("*-version@.*"))
    assert "cola version %i" in servicio.read_text()
    assert "OnCalendar=*-*-* 09,21:00:00\nPersistent=true" in reloj.read_text()
    assert ordenes[-1][-1].partition("-version@")[2] == "demo.timer"
    cola_servicio.desactivar_version("demo", ejec)
    assert ordenes[-1][2] == "disable"


def test_con_pytest_solo_repite_lo_que_fallo_y_la_bateria_entera_una_vez_al_final(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = Mundo(tmp_path, origen=False)
    m.montar(config(tmp_path, "demo"))
    m.cola.poner("demo", pruebas="bateria")
    ordenes: list[str] = []

    def pruebas(orden: str, clon: Path, registros: Path) -> tuple[bool, str]:
        ordenes.append(orden)
        roto = (clon / "test_roto.py").is_file()
        return not roto, "FAILED test_roto.py::test_x - AssertionError\n" if roto else ""

    monkeypatch.setattr(cola, "ejecutar_pruebas", pruebas)
    m.entra("a", {"a.txt": "a"})
    m.entra("roto", {"test_roto.py": ""})
    m.entra("b", {"b.txt": "b"})
    m.cola.pasada("demo")
    assert m.estados()["cambio roto"] == cola.PARADO
    assert sorted(m.main()) == ["base", "cambio a", "cambio b"]
    # Dos baterías enteras (la roja y la del final); lo demás, solo la prueba que falló.
    assert ordenes.count("bateria") == 2
    assert all(" test_roto.py::test_x " in o for o in ordenes if o != "bateria")


# Un `uv` de mentira: como en un proyecto con varios paquetes, sin `sync` las pruebas ni se importan.
UV_FALSO = """#!/usr/bin/env bash
if [ "$1" = sync ]; then mkdir -p .venv; exit 0; fi
if [ ! -d .venv ]; then echo "ModuleNotFoundError: No module named 'demo'"; exit 4; fi
if grep -q test_x test_demo.py; then echo "FAILED test_demo.py::test_x - AssertionError"; exit 1; fi
echo "(no match in any of [<Module test_demo.py>])"; exit 4
"""


def test_lo_apartado_dice_que_prueba_falla_aunque_el_entorno_no_estuviera_puesto(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si la prueba suelta ni se importa y se toma por verde, el motivo sale vacío (póker, PR 50)."""
    uv = tmp_path / "bin" / "uv"
    uv.parent.mkdir()
    uv.write_text(UV_FALSO)
    uv.chmod(0o755)
    monkeypatch.setenv("PATH", f"{uv.parent}:{os.environ['PATH']}")
    m = Mundo(tmp_path, origen=False)
    commit(m.repo, {"test_demo.py": "def test_y(): ...\n"}, "pruebas")
    m.montar(config(tmp_path, "demo"))
    # La batería prepara su propio entorno en otra carpeta (`ci-local.sh`): aquí no deja `.venv`.
    bateria = "! grep -q test_x test_demo.py || { echo 'FAILED test_demo.py::test_x - x'; false; }"
    m.cola.poner("demo", pruebas=bateria, aviso="main ya falla: algo de antes")
    m.entra("roto", {"test_demo.py": "def test_x(): assert False\n"})
    m.cola.pasada("demo")
    e = m.cola.estado("demo")
    assert (e["cambios"][0]["estado"], e["aviso"]) == (cola.PARADO, "")
    assert e["cambios"][0]["motivo"] == "falla test_demo.py::test_x"
    assert m.main() == ["pruebas", "base"]


def test_si_la_prueba_suelta_falla_por_su_entorno_no_se_culpa_a_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Un extra que solo instala la orden entera: suelta falla también en `main`, que está bien."""
    m = Mundo(tmp_path, origen=False)
    commit(m.repo, {"test_demo.py": ""}, "pruebas")
    m.montar(config(tmp_path, "demo"))
    m.cola.poner("demo", pruebas="bateria")

    def pruebas(orden: str, clon: Path, registros: Path) -> tuple[bool, str]:
        mal = orden != "bateria" or (clon / "roto.txt").is_file()
        return not mal, "FAILED test_demo.py::test_x - falta un extra\n" if mal else ""

    monkeypatch.setattr(cola, "ejecutar_pruebas", pruebas)
    m.entra("roto", {"roto.txt": ""})
    m.entra("b", {"b.txt": "b"})
    m.cola.pasada("demo")
    e = m.cola.estado("demo")
    assert e["aviso"] == ""
    assert m.estados() == {"cambio roto": cola.PARADO, "cambio b": cola.DENTRO}
    assert [c["motivo"] for c in e["cambios"] if c["motivo"]] == ["falla test_demo.py::test_x"]


def test_la_app_se_instala_con_el_actualizador_antes_de_main(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bandeja import actualizacion as act
    from bandeja import actualizador

    m = Mundo(tmp_path, origen=True)
    clon, cfg = tmp_path / "clon", config(tmp_path, "demo")
    subprocess.run(["git", "clone", "-q", str(m.origen), str(clon)], check=True)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))

    def pedir() -> tuple[str, str]:
        return actualizador.instalar_probada(clon, "c" * 40, cfg, ruta=lambda: None)

    monkeypatch.setattr(act, "repositorio", lambda: "https://example.com/otro/repo")
    assert pedir() == ("sin_instalar", "")
    monkeypatch.setattr(act, "repositorio", lambda: str(m.origen))
    assert pedir()[0] == "sin_instalar" and "apagada" in pedir()[1]
    act.guardar_estado(consentimiento="si", canal="main")
    (act.dir_versiones() / "actual").symlink_to(tmp_path)
    ocupada = {"ocupada": True}
    monkeypatch.setattr(actualizador, "construir", lambda *a: tmp_path / "nueva")
    monkeypatch.setattr(actualizador, "salud", lambda puerto: ocupada)
    monkeypatch.setattr(actualizador, "podar", lambda: None)
    probadas: list[str] = []
    monkeypatch.setattr(actualizador, "probar", lambda *a: probadas.append(a[-1]))
    # Ocupada: probado el arranque, no frena ni reinicia; la pone después el actualizador.
    assert pedir() == ("sin_instalar", "") and pedir() == ("sin_instalar", "")
    assert probadas == ["c" * 40] and "de_la_cola" not in act.leer_estado()
    # Instalan otra cosa mientras prueba: esa prueba no vale para la próxima vez.
    act.guardar_estado(probada=None)
    monkeypatch.setattr(actualizador, "probar", lambda *a: act.guardar_estado(soltado=1))
    assert pedir() == ("sin_instalar", "") and not act.leer_estado().get("probada")
    ocupada.clear()

    def mala(*a: Any) -> None:
        raise actualizador.Fallo("no arranca")

    monkeypatch.setattr(actualizador, "probar", mala)
    assert pedir() == ("fallo", "no arranca")
    monkeypatch.setattr(actualizador, "probar", lambda *a: None)
    monkeypatch.setattr(actualizador, "cambiar", lambda *a: False)
    assert pedir()[0] == "fallo" and "de_la_cola" not in act.leer_estado()
    monkeypatch.setattr(actualizador, "cambiar", lambda *a: True)
    assert pedir() == ("instalada", "")
    assert act.leer_estado()["de_la_cola"] == "c" * 40
    # Como el público: en «publicadas» la cola no le pone nada antes de que salga firmado.
    act.guardar_estado(canal="publicadas", de_la_cola=None)
    assert pedir() == ("sin_instalar", "") and "de_la_cola" not in act.leer_estado()


def test_en_publicadas_no_esta_en_produccion_hasta_que_se_instala(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Está en `main` y la versión puesta es anterior: darlo por publicado cerraba tareas antes
    de que nadie tuviera el cambio."""
    from bandeja import actualizacion as act

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    m = Mundo(tmp_path, origen=True)
    monkeypatch.setattr(act, "repositorio", lambda: str(m.origen))
    m.montar(config(tmp_path, "demo"))
    puesta = act.dir_versiones() / "actual" / act.MARCA_COMMIT
    puesta.parent.mkdir(parents=True)
    puesta.write_text(git(m.repo, "rev-parse", "main"))
    act.guardar_estado(consentimiento="si", canal="publicadas")
    m.store.set("tasks", "T-1", {"scope": "demo", "status": "running"}, None)
    m.cola.pedir("demo", m.agente("a", {"a.txt": "a"}), "autor", tarea="T-1")
    m.cola.revisar("demo", m.cola.estado("demo")["cambios"][0]["sha"], "otra", True)
    m.cola.pasada("demo")
    assert m.main() == ["cambio a", "base"]
    assert m.estados() == {"cambio a": cola.SIN_INSTALAR}
    assert not m.cola.turnos()["T-1"].publicado
    puesta.write_text(git(m.origen or m.repo, "rev-parse", "main"))
    assert m.estados() == {"cambio a": cola.DENTRO}
    assert m.cola.turnos()["T-1"].publicado


def test_un_no_no_lo_levanta_un_pr_ni_entra_lo_apilado_encima(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m = Mundo(tmp_path, origen=True)
    monkeypatch.setattr(cola.ci, "repo_de", lambda repo, remoto="origin": "ana/demo")
    sha = m.agente("pr", {"p.txt": "p"})
    visto = git(sha, "rev-parse", "HEAD")
    git(sha, "push", "-q", "origin", f"{visto}:refs/pull/7/head")
    cfg = config(tmp_path, "demo")
    cfg.git.merge = True
    m.montar(cfg, gh=lambda a: json.dumps([pr(visto)] if a[1] == "list" else pr(visto)))
    m.cola.pedir("demo", sha, "autor")
    m.cola.revisar("demo", visto, "otra", False, "no")
    m.cola.pasada("demo")
    commit(sha, {"encima.txt": "x"}, "apilado")
    encima = git(sha, "rev-parse", "HEAD")
    git(sha, "push", "-q", "-f", "origin", f"{encima}:refs/pull/7/head")
    m.cola.gh = lambda a: json.dumps([pr(encima)] if a[1] == "list" else pr(encima))
    m.cola.pasada("demo")
    assert m.main() == ["base"]
    motivos = [c["motivo"] for c in m.cola.estado("demo")["cambios"]]
    assert any("lleva debajo un cambio devuelto" in x for x in motivos)


def test_el_arreglo_apilado_y_revisado_si_entra(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=True)
    m.montar(config(tmp_path, "demo"))
    carpeta = m.agente("a", {"a.txt": "mal"})
    primero = m.cola.pedir("demo", carpeta, "autor")
    m.cola.revisar("demo", primero["sha"], "otra", False, "arréglalo")
    commit(carpeta, {"a.txt": "bien"}, "arreglo")
    arreglo = m.cola.pedir("demo", carpeta, "autor")
    m.cola.revisar("demo", arreglo["sha"], "otra", True)
    m.cola.pasada("demo")
    assert m.main() == ["arreglo", "base"]


def test_pedir_revision_antes_de_guardar_tampoco_publica_lo_no_revisado(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=True)

    def instalar(clon: Path, sha: str, c: Config) -> tuple[str, str]:
        m.cola.poner("demo", revision=True)  # la persona la pide mientras instala
        return "instalada", ""

    m.montar(config(tmp_path, "demo"), instalar=instalar)
    m.cola.poner("demo", revision=False)
    m.entra("a", {"a.txt": "a"}, revisor="")
    m.cola.pasada("demo")
    assert m.main() == ["base"] and m.estados() == {"cambio a": cola.ESPERANDO}


def test_pedir_revision_a_media_tanda_no_publica_lo_no_revisado(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=True)
    cfg = config(tmp_path, "demo")

    def instalar(clon: Path, sha: str, c: Config) -> tuple[str, str]:
        raise cola.Aplazada("ocupada")

    m.montar(cfg, instalar=instalar)
    m.cola.poner("demo", revision=False)
    m.entra("a", {"a.txt": "a"}, revisor="")
    m.cola.pasada("demo")
    m.cola.poner("demo", revision=True)
    m.cola.instalar = lambda clon, sha, c: ("sin_instalar", "")
    m.cola.pasada("demo")
    assert m.main() == ["base"] and m.estados() == {"cambio a": cola.ESPERANDO}


def test_no_pisa_un_fichero_ignorado_de_la_carpeta(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=False)
    m.montar(config(tmp_path, "demo"))
    (m.repo / ".git" / "info" / "exclude").write_text("secreto.txt\n")
    (m.repo / "secreto.txt").write_text("de la persona")
    carpeta = m.agente("a", {"otro.txt": "a"})
    (carpeta / "secreto.txt").write_text("del agente")
    git(carpeta, "add", "-f", "secreto.txt")
    git(carpeta, "commit", "-qm", "cambio a")
    hecho = m.cola.pedir("demo", carpeta, "autor")
    m.cola.revisar("demo", hecho["sha"], "otra", True)
    m.cola.pasada("demo")
    assert (m.repo / "secreto.txt").read_text() == "de la persona" and m.main() == ["base"]


def test_la_config_de_git_no_se_confunde_con_un_choque(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ajustes = tmp_path / "gitconfig"
    ajustes.write_text("[merge]\n\tff = false\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(ajustes))
    m = Mundo(tmp_path, origen=True)
    m.montar(config(tmp_path, "demo"))
    m.entra("a", {"a.txt": "a"})
    m.cola.pasada("demo")
    assert m.main() == ["cambio a", "base"]


def test_publicar_en_otro_proyecto_no_suelta_la_version_de_la_cola(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bandeja import actualizacion as act

    monkeypatch.setenv("BANDEJA_DATA_DIR", str(tmp_path / "datos"))
    act.guardar_estado(de_la_cola="c" * 40)
    m = Mundo(tmp_path, origen=True)
    m.montar(config(tmp_path, "demo"))
    m.entra("a", {"a.txt": "a"})
    m.cola.pasada("demo")
    assert act.leer_estado()["de_la_cola"] == "c" * 40


def test_apagar_la_cola_mientras_instala_no_deja_atascado_al_actualizador(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bandeja import actualizacion as act

    monkeypatch.setenv("BANDEJA_DATA_DIR", str(tmp_path / "datos"))
    m = Mundo(tmp_path, origen=True)

    def instalar(clon: Path, sha: str, c: Config) -> tuple[str, str]:
        m.cola.poner("demo", encendida=False)
        act.guardar_estado(de_la_cola=sha)  # lo que hace el actualizador al cambiar de versión
        return "instalada", ""

    m.montar(config(tmp_path, "demo"), instalar=instalar)
    m.entra("a", {"a.txt": "a"})
    m.cola.pasada("demo")
    assert m.main() == ["base"] and "de_la_cola" not in act.leer_estado()


@pytest.mark.parametrize("revision", [True, False])
def test_un_no_abajo_anula_el_si_que_ya_tenia_lo_de_encima(tmp_path: Path, revision: bool) -> None:
    m = Mundo(tmp_path, origen=True)
    m.montar(config(tmp_path, "demo"))
    m.cola.poner("demo", revision=revision)
    carpeta = m.agente("a", {"a.txt": "mal"})
    abajo = m.cola.pedir("demo", carpeta, "autor")
    commit(carpeta, {"b.txt": "b"}, "encima")
    encima = m.cola.pedir("demo", carpeta, "otro-autor")
    m.cola.revisar("demo", encima["sha"], "rev1", True)
    m.cola.revisar("demo", abajo["sha"], "rev2", False, "no")
    m.cola.pasada("demo")
    assert m.main() == ["base"]


def test_quien_escribio_lo_devuelto_no_lo_cuela_aprobando_lo_de_encima(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=False)
    m.montar(config(tmp_path, "demo"))
    carpeta = m.agente("a", {"a.txt": "mal"})
    abajo = m.cola.pedir("demo", carpeta, "autor-a")
    m.cola.revisar("demo", abajo["sha"], "rev", False, "no")
    commit(carpeta, {"b.txt": "b"}, "encima")
    encima = m.cola.pedir("demo", carpeta, "autor-b")
    with pytest.raises(cola.ErrorCola, match="algo tuyo"):
        m.cola.revisar("demo", encima["sha"], "autor-a", True)
    m.cola.pasada("demo")
    assert m.main() == ["base"]


def test_volver_a_probar_no_cuela_lo_apartado_que_lleva_debajo_un_no(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=True)
    falla = [True]
    m.montar(
        config(tmp_path, "demo"),
        instalar=lambda clon, sha, c: ("fallo", "una vez") if falla else ("sin_instalar", ""),
    )
    carpeta = m.agente("a", {"a.txt": "mal"})
    abajo = m.cola.pedir("demo", carpeta, "autor")
    commit(carpeta, {"b.txt": "b"}, "encima")
    encima = m.cola.pedir("demo", carpeta, "autor")
    m.cola.revisar("demo", encima["sha"], "rev1", True)
    m.cola.pasada("demo")
    assert m.estados()["encima"] == cola.PARADO
    falla.clear()
    m.cola.revisar("demo", abajo["sha"], "rev2", False, "no")
    m.cola.reintentar("demo")
    m.cola.pasada("demo")
    assert m.main() == ["base"]


def cartas(m: Mundo) -> list[tuple[str, str]]:
    return [(d["data"]["title"], d["data"]["desc"]) for d in m.store.list("tasks")]


def mirar(m: Mundo, desde_min: int, hasta_min: int) -> int:
    """La app mira cada minuto, como el planificador."""
    cero = datetime(2026, 1, 1, tzinfo=UTC)
    return sum(m.cola.vigilar(cero + timedelta(minutes=i)) for i in range(desde_min, hasta_min + 1))


def test_avisa_una_sola_vez_de_lo_aprobado_que_nadie_recoge(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=False)
    m.montar(config(tmp_path, "demo"))
    m.entra("a", {"a.txt": "a"})
    m.entra("sin-revisar", {"b.txt": "b"}, revisor="")
    assert mirar(m, 0, 15) == 0
    assert mirar(m, 16, 60) == 1
    assert cartas(m) == [
        (
            "Está tardando en publicarse: cambio a",
            "Lleva 16 min aprobado y no ha empezado a publicarse.",
        )
    ]
    m.cola.pasada("demo")
    assert mirar(m, 61, 90) == 0


def test_avisa_de_lo_que_tarda_publicandose_sin_contar_el_equipo_apagado(tmp_path: Path) -> None:
    def ocupada(clon: Path, sha: str, cfg: Config) -> tuple[str, str]:
        raise cola.Aplazada("hay algo abierto")

    m = Mundo(tmp_path, origen=False)
    m.montar(config(tmp_path, "demo"), instalar=ocupada)
    m.entra("a", {"a.txt": "a"})
    m.cola.pasada("demo")
    assert mirar(m, 0, 30) == 0
    assert mirar(m, 600, 645) == 0  # apagado entre medias: la cuenta empieza de nuevo
    assert mirar(m, 646, 700) == 1
    assert cartas(m) == [("Está tardando en publicarse: cambio a", "Lleva 46 min instalándose.")]


def test_con_avisos_apagados_no_avisa_de_lo_que_tarda(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=False)
    m.montar(config(tmp_path, "demo"))
    m.cola.poner("demo", avisos=False)
    m.entra("a", {"a.txt": "a"})
    assert mirar(m, 0, 60) == 0
    assert cartas(m) == []
    m.cola.poner("demo", avisos=True)
    assert mirar(m, 61, 76) == 0  # la cuenta empieza al encenderlos
    assert mirar(m, 77, 90) == 1


def test_varios_que_esperan_por_lo_mismo_dan_una_sola_carta(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=False)
    m.montar(config(tmp_path, "demo"))
    m.entra("a", {"a.txt": "a"})
    m.entra("b", {"b.txt": "b"})
    assert mirar(m, 0, 30) == 1
    m.entra("c", {"c.txt": "c"})
    assert mirar(m, 31, 90) == 0
    assert len(cartas(m)) == 1


def test_uno_atascado_por_su_cuenta_no_calla_a_los_demas(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=False)
    m.montar(config(tmp_path, "demo"))
    m.entra("a", {"a.txt": "a"})
    m.cola._hacer("UPDATE cambios SET motivo='lleva debajo un cambio devuelto'")
    assert mirar(m, 0, 30) == 1
    m.entra("b", {"b.txt": "b"})
    assert mirar(m, 31, 90) == 1


def test_guardado_sin_instalar_no_calla_lo_que_nadie_recoge(tmp_path: Path) -> None:
    m = Mundo(tmp_path, origen=False)
    m.montar(config(tmp_path, "demo"))
    m.cola.poner("demo", aviso="guardado sin instalar")
    m.entra("a", {"a.txt": "a"})
    assert mirar(m, 0, 30) == 1


def test_el_numero_de_pr_no_llega_al_feed() -> None:
    assert cola._sin_numero("Ordenar el tablero (#12)") == "Ordenar el tablero"
    assert cola._sin_numero("Ordenar (#12) el tablero") == "Ordenar (#12) el tablero"


@pytest.mark.parametrize(
    "clonado",
    [
        "https://github.com/Ana/Demo-App.git",
        "git@GitHub.com:ana/DEMO-APP",
        "ssh://git@github.com/Ana/demo-app.git/",
    ],
)
def test_la_app_se_reconoce_con_otras_mayusculas(
    clonado: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bandeja import actualizacion as act
    from bandeja import actualizador

    monkeypatch.setattr(act, "repositorio", lambda: "https://github.com/ana/demo-app")
    assert actualizador.es_la_app(clonado)
    assert not actualizador.es_la_app("https://github.com/ana/otra")
    assert not actualizador.es_la_app("")
    monkeypatch.setattr(act, "repositorio", lambda: "/srv/Repo")
    assert not actualizador.es_la_app("/srv/repo")  # una carpeta sí las distingue


def test_con_la_app_ocupada_entra_en_main_y_no_dice_en_produccion_hasta_instalarla(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bandeja import actualizacion as act
    from bandeja import actualizador

    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    m = Mundo(tmp_path, origen=True)
    monkeypatch.setattr(act, "repositorio", lambda: str(m.origen))
    puesta = act.dir_versiones() / "actual"
    puesta.mkdir(parents=True)
    vieja = git(m.repo, "rev-parse", "HEAD")
    (puesta / act.MARCA_COMMIT).write_text(vieja)
    act.guardar_estado(consentimiento="si", canal="main")
    monkeypatch.setattr(actualizador, "construir", lambda *a: tmp_path / "nueva")
    monkeypatch.setattr(actualizador, "probar", lambda *a: None)
    monkeypatch.setattr(actualizador, "salud", lambda puerto: {"ocupada": True})

    def instalar(clon: Path, sha: str, c: Config) -> tuple[str, str]:
        return actualizador.instalar_probada(clon, sha, c, ruta=lambda: None)

    m.montar(config(tmp_path, "demo"), instalar=instalar)
    m.entra("a", {"a.txt": "a"})
    assert m.cola.pasada("demo") == "hecho"
    assert m.main() == ["cambio a", "base"] and m.cola.estado("demo")["aviso"] == ""
    [c] = m.cola.estado("demo")["cambios"]
    assert c["estado"] == cola.SIN_INSTALAR and "nada abierto" in c["motivo"]
    act.guardar_estado(consentimiento="no")
    assert "apagada" in m.cola.estado("demo")["cambios"][0]["motivo"]

    # El actualizador pone una versión posterior que lo contiene.
    otra = tmp_path / "otra"
    subprocess.run(["git", "clone", "-q", str(m.origen), str(otra)], check=True)
    nueva = commit(otra, {"mas.txt": "x"}, "posterior")
    git(otra, "push", "-q", "origin", "main")
    (puesta / act.MARCA_COMMIT).write_text(nueva)
    assert m.estados() == {"cambio a": cola.DENTRO}
    (puesta / act.MARCA_COMMIT).write_text(vieja)  # vuelta atrás
    assert m.estados() == {"cambio a": cola.SIN_INSTALAR}


@pytest.mark.parametrize("sale", [0, 1])
def test_tras_subir_corre_el_guion_del_proyecto_y_su_fallo_no_deshace_nada(
    tmp_path: Path, sale: int
) -> None:
    m = Mundo(tmp_path, origen=True)
    m.montar(config(tmp_path, m.pid))
    m.cola.poner(m.pid, avisos=False)
    huella = tmp_path / "huella"
    carpeta = m.agente("a", {"a.txt": "a"})  # el guion llega con un cambio suyo
    (carpeta / "tras-publicar.sh").write_text(
        f"#!/bin/sh\ngit rev-parse HEAD > '{huella}'\nexit {sale}\n"
    )
    (carpeta / "tras-publicar.sh").chmod(0o755)
    sha = commit(carpeta, {}, "guion")
    m.cola.pedir(m.pid, carpeta, "autor")
    m.cola.revisar(m.pid, sha, "otra", True)

    assert m.cola.pasada("demo") == "hecho"

    assert m.origen
    assert huella.read_text().strip() == git(m.origen, "rev-parse", "main")
    assert m.estados() == {"guion": cola.DENTRO}
    assert bool(m.cola.ajustes(m.pid)["aviso"]) is bool(sale)
    avisos = [d["data"]["title"] for d in m.store.list("tasks")]
    assert bool(avisos) is bool(sale)
    if sale:
        assert avisos == ["Publicado, pero falló tras-publicar.sh"]


# --- pruebas que fallan a ratos ------------------------------------------------------------------

# Lo que escribe `./ci-local.sh` con una sola prueba roja de las 41.
CI_ROJO = (
    "mypy                               pasa (9s)\n"
    "pytest (todo)                      FALLA (930s)\n"
    "FAILED test_web.py::test_boton[1280] - Timeout\n"
    "1 failed, 40 passed, 2 skipped in 928.43s (0:15:28)\n"
)


class Bateria:
    """`ejecutar_pruebas` de mentira: las baterías salen como diga `rojas`; lo suelto, `suelta`."""

    def __init__(self, mp: pytest.MonkeyPatch, salida: str = CI_ROJO) -> None:
        self.salida, self.suelta, self.enteras, self.rojas = salida, True, 0, 1
        mp.setattr(cola, "ejecutar_pruebas", self)

    def __call__(self, orden: str, clon: Path, registros: Path) -> tuple[bool, str]:
        if orden != cola.CI_LOCAL:
            return self.suelta, "" if self.suelta else "FAILED test_web.py::test_boton[1280] - x\n"
        self.enteras += 1
        roja = self.enteras <= self.rojas
        return not roja, self.salida if roja else ""


def a_ratos(tmp: Path) -> Mundo:
    m = Mundo(tmp, origen=False)
    commit(m.repo, {"test_web.py": ""}, "pruebas")
    m.montar(config(tmp, "demo"))
    m.cola.poner("demo", pruebas=cola.CI_LOCAL)
    m.store.set(automaticas.COLECCION, automaticas.DOC, {"proyectos": ["demo"]}, None)
    return m


def test_una_prueba_que_falla_a_ratos_no_para_la_tanda_y_se_manda_arreglar(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Costaba hasta cinco baterías de 16 minutos y apartaba a quien no tenía la culpa."""
    m, b = a_ratos(tmp_path), Bateria(monkeypatch)
    m.entra("a", {"a.txt": "a"})
    m.entra("b", {"b.txt": "b"})
    m.cola.pasada("demo")
    assert set(m.estados().values()) == {cola.DENTRO}
    assert b.enteras == 1
    [t] = [d["data"] for d in m.store.list("tasks")]
    assert t["title"] == "Arreglar la prueba que falla a ratos: test_boton"
    assert (t["status"], t["arregla"]) == ("frontier", "a-ratos:test_web.py::test_boton")
    assert "test_web.py::test_boton[1280]" in t["desc"]
    # Otra vez, más tarde: con su tarea abierta no se crea otra.
    b.rojas = 2
    m.entra("c", {"c.txt": "c"})
    m.cola.pasada("demo")
    assert len(m.store.list("tasks")) == 1


@pytest.mark.parametrize(
    "salida",
    [
        CI_ROJO.replace("pasa (9s)", "FALLA (9s)"),  # además falla otro paso
        CI_ROJO.replace("1 failed", "2 failed"),  # falla otra que no se sabe cuál es
        CI_ROJO.replace("2 skipped", "1 error"),
    ],
)
def test_si_falla_algo_mas_no_se_toma_por_una_prueba_a_ratos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, salida: str
) -> None:
    m, b = a_ratos(tmp_path), Bateria(monkeypatch, salida)
    m.entra("a", {"a.txt": "a"})
    m.cola.pasada("demo")
    assert b.enteras > 1
    assert not [d for d in m.store.list("tasks") if "a ratos" in d["data"]["title"]]


def test_si_suelta_tambien_falla_se_aparta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    m, b = a_ratos(tmp_path), Bateria(monkeypatch)
    b.suelta = False
    m.entra("a", {"a.txt": "a"})
    m.cola.pasada("demo")
    assert m.estados() == {"cambio a": cola.PARADO}


def test_la_que_falla_en_todas_las_baterias_no_es_a_ratos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Suelta pasa y con las demás falla siempre: está rota, y lo publicado también."""
    m, b = a_ratos(tmp_path), Bateria(monkeypatch)
    b.rojas = 99
    for n in range(cola.SEGUIDAS_MAX):
        m.entra(f"c{n}", {f"c{n}.txt": "x"})
        m.cola.pasada("demo")
    assert set(m.estados().values()) == {cola.DENTRO}
    m.entra("otro", {"otro.txt": "x"})
    m.cola.pasada("demo")
    assert m.estados()["cambio otro"] == cola.ESPERANDO
    assert m.cola.estado("demo")["aviso"] == "main ya falla: test_web.py::test_boton[1280]"
    # Lo ya probado vale: cada pasada, una por minuto, no repite la batería sobre lo mismo.
    hechas = b.enteras
    for _ in range(3):
        m.cola.pasada("demo")
    assert b.enteras == hechas


def test_una_bateria_sin_ese_fallo_empieza_la_cuenta_de_nuevo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    m, b = a_ratos(tmp_path), Bateria(monkeypatch)
    for n in range(cola.SEGUIDAS_MAX * 2):
        b.rojas = 99 if n != cola.SEGUIDAS_MAX - 1 else 0
        m.entra(f"c{n}", {f"c{n}.txt": "x"})
        m.cola.pasada("demo")
    assert set(m.estados().values()) == {cola.DENTRO}


@pytest.mark.parametrize(
    ("dice", "estado"),
    [("PASSED test_web.py::test_boton", cola.DENTRO), ("SKIPPED [1] test_web.py", cola.PARADO)],
)
def test_una_prueba_que_se_salta_suelta_no_cuenta_como_verde(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, dice: str, estado: str
) -> None:
    """Sin Playwright a mano, las de navegador se saltaban: «verde» en un segundo."""
    uv = tmp_path / "bin" / "uv"
    uv.parent.mkdir()
    uv.write_text(f"#!/bin/sh\n[ $1 = sync ] || echo '{dice}'\n")
    uv.chmod(0o755)
    monkeypatch.setenv("PATH", f"{uv.parent}:{os.environ['PATH']}")
    m = a_ratos(tmp_path)
    guion = f"#!/bin/sh\n[ ! -f a.txt ] || {{ cat <<'X'\n{CI_ROJO}X\nexit 1; }}\n"
    (m.repo / "ci-local.sh").write_text(guion)
    (m.repo / "ci-local.sh").chmod(0o755)
    commit(m.repo, {}, "batería")
    carpeta = m.agente("a", {"a.txt": "a"})
    hecho = m.cola.pedir("demo", carpeta, "autor", "cambio a")
    m.cola.revisar("demo", hecho["sha"], "otra", True)
    m.cola.pasada("demo")
    assert m.estados() == {"cambio a": estado}


def test_los_nombres_raros_se_leen_enteros_y_la_suelta_los_encuentra(tmp_path: Path) -> None:
    """Cortado en el primer espacio, «a ratos» no encontraba la prueba y volvía a las baterías."""
    raros = ["Espera sitio: van 1", "año, más", "it's $HOME `x`", "a - b", "[x] y", "u@h"]
    (tmp_path / "conftest.py").write_text(
        "def pytest_collection_modifyitems(items):\n"
        "    import os\n"
        "    if os.environ.get('GRUPO'):\n"
        "        for i in items:\n"
        "            i._nodeid = i.nodeid + '@test_x:web:0'\n"
    )
    (tmp_path / "test_x.py").write_text(
        "import pytest\n"
        f"@pytest.mark.parametrize('v', range({len(raros)}), ids={raros!r})\n"
        "def test_raro(v):\n"
        "    assert False, 'rojo - [1]'\n"
    )
    orden = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]

    def corre(*args: str, **env: str) -> str:
        return subprocess.run(
            [*orden, *args], cwd=tmp_path, env={**os.environ, **env}, capture_output=True, text=True
        ).stdout

    for grupo in ("", "1"):
        leidas = cola._FALLIDA.findall(corre(GRUPO=grupo))
        assert len(leidas) == len(raros)
        for prueba in leidas:
            assert "1 failed" in corre(prueba), prueba
            shell = subprocess.run(
                f"printf %s {shlex.quote(prueba)}", shell=True, capture_output=True, text=True
            )
            assert shell.stdout == prueba


def test_la_orden_suelta_lleva_el_nombre_bien_entrecomillado(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    prueba = "test_web.py::test_boton[it's $HOME]"
    m, b = (
        a_ratos(tmp_path),
        Bateria(monkeypatch, CI_ROJO.replace("test_web.py::test_boton[1280]", prueba)),
    )
    ordenes: list[str] = []

    def anota(orden: str, clon: Path, registros: Path) -> tuple[bool, str]:
        ordenes.append(orden)
        return b(orden, clon, registros)

    monkeypatch.setattr(cola, "ejecutar_pruebas", anota)
    m.entra("a", {"a.txt": "a"})
    m.cola.pasada("demo")
    assert m.estados() == {"cambio a": cola.DENTRO}
    [suelta] = [o for o in ordenes if o != cola.CI_LOCAL]
    assert shlex.quote(prueba) in suelta
    assert b.enteras == 1


def test_las_pruebas_sueltas_encuentran_playwright(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("PLAYWRIGHT_NODE", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert "PLAYWRIGHT_NODE" not in cola.entorno_pruebas(tmp_path)
    pw = tmp_path / "playwright-node" / "node_modules" / "playwright"
    pw.mkdir(parents=True)
    assert cola.entorno_pruebas(tmp_path)["PLAYWRIGHT_NODE"] == str(pw)
    monkeypatch.setenv("PLAYWRIGHT_NODE", "/otro")
    assert cola.entorno_pruebas(tmp_path)["PLAYWRIGHT_NODE"] == "/otro"


def test_una_pasada_larga_acaba_entre_tandas_y_la_siguiente_sigue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """systemd la mataba a las 6 h a media batería, y corría con la versión vieja hasta entonces."""
    monkeypatch.setattr(cola, "PASADA_S", -1)
    monkeypatch.setattr(cola, "MAX_TANDA", 1)
    m = Mundo(tmp_path, origen=False)
    m.montar(config(tmp_path, "demo"))
    m.entra("a", {"a.txt": "a"})
    m.entra("b", {"b.txt": "b"})
    m.cola.pasada("demo")
    assert m.estados() == {"cambio a": cola.DENTRO, "cambio b": cola.ESPERANDO}
    m.cola.pasada("demo")
    assert set(m.estados().values()) == {cola.DENTRO}
