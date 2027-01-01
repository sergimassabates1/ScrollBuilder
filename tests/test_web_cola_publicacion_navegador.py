"""El bloque «Publicar lo aprobado» de Ajustes, en un navegador real.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

import pytest
from navegador import (
    USUARIO,
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja import cola, cola_lista, cola_servicio
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho", [390, 1280])
def test_la_cola_nace_apagada_y_se_enciende_en_la_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    import subprocess

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    puestas: list[str] = []
    monkeypatch.setattr(cola_servicio, "activar", lambda pid, config: puestas.append(pid) or "")
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    c = cola.Cola(cfg, store)
    for i, (titulo, estado, motivo) in enumerate(
        [
            ("Guardar el borrador del chat", cola.DENTRO, ""),
            (
                "Ordenar el tablero por fecha",
                cola.PARADO,
                "falla tests/test_tablero.py::test_orden",
            ),
            ("Avisar al terminar una tarea", cola.ESPERANDO, ""),
        ]
    ):
        c._hacer(
            "INSERT INTO cambios(pid, sha, autor, titulo, estado, motivo) VALUES(?,?,?,?,?,?)",
            *("demo", f"{i:040d}", "a", titulo, estado, motivo),
        )
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        r = guion(
            "cola_publicacion_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho)],
        )
    assert r["errores"] == [] and r["cabe"]
    assert r["filasApagada"] == 1 and "Pruebas" not in r["apagada"]
    assert r["ayudas"] == 4 and r["anchoPruebas"] > 0.9
    assert r["antes"] == ["true", "true"]  # encendida y pidiendo revisión
    assert r["despues"] == ["true", "true"]
    assert r["avisosAntes"] == "true" and r["avisosDespues"] == "false"
    assert puestas == ["demo"]
    assert c.ajustes("demo")["pruebas"] == "./ci-local.sh"
    assert c.ajustes("demo")["avisos"] is False
    # Los cambios viven en «Tus cambios»: aquí, el enlace y nada técnico.
    assert "Ver tus cambios" in r["texto"] and "test_tablero" not in r["texto"]


def test_si_no_se_puede_encender_dice_por_que(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import subprocess

    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    monkeypatch.setattr(cola_servicio, "motivo_no_disponible", lambda: "Falta systemd")
    monkeypatch.setattr(
        cola_servicio, "activar", lambda pid, config: "Falta systemd en este equipo"
    )
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=config(tmp_path)) as url:
        r = guion(
            "cola_publicacion_fallo_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO],
        )
    assert r["aviso"].startswith("No se ha podido encender") and "systemd" not in r["aviso"]
    assert r["encendida"] == "false"


@pytest.mark.parametrize(
    "tecnico",
    ["main ya falla: tests/test_x.py::test_y", "git fetch: fatal: repositorio", ""],
)
def test_el_aviso_se_ensena_sin_jerga(tecnico: str) -> None:
    llano = cola_lista.aviso_llano(tecnico)
    assert bool(llano) == bool(tecnico)
    assert not any(x in llano for x in ("main", "tests/", "git", "repositorio"))


@pytest.mark.parametrize(
    ("guardado", "empieza"),
    [
        ("main is already failing: tests/test_x.py::test_y", "Lo que ya hay publicado"),
        ("Published, but tras-publicar.sh failed", "Publicado, pero ha fallado"),
    ],
)
def test_un_aviso_guardado_en_ingles_tambien_se_reconoce(guardado: str, empieza: str) -> None:
    assert cola_lista.aviso_llano(guardado).startswith(empieza)
