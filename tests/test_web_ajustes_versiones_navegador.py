"""Ajustes, «Volver atrás», en un navegador real: lo que dice el título es lo que hay en la carpeta.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import datetime, timedelta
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

from bandeja import versiones
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize("ancho,alto", [(390, 844), (375, 667), (1280, 800)])
def test_volver_a_ayer_y_a_hoy_desde_la_pantalla(
    tmp_path: Path, ancho: int, alto: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    casa, carpeta, datos = tmp_path / "casa", tmp_path / "casa/tienda", tmp_path / "datos"
    for d in (carpeta, casa / "nube", datos):
        d.mkdir(parents=True)
    monkeypatch.setenv("HOME", str(casa))
    cfg = config(datos)
    cfg.scopes["demo"] = cfg.scopes["demo"].model_copy(update={"repo": carpeta})
    v = versiones.de_proyecto(cfg, "demo")
    assert v
    for texto, dias in (("antigua", 5), ("de ayer", 1), ("de hoy", 0)):
        (carpeta / "index.html").write_text(texto, "utf-8")
        v.foto(ahora=datetime.now() - timedelta(days=dias))
    store = Store(datos / "t.db")
    with servidor(datos, store, RunnerFalso(store), cfg=cfg) as url:
        r = guion(
            "ajustes_versiones_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho), str(alto)],
        )
    assert r["errores"] == []
    assert "Volver a la versión de ayer" in r["normal"]
    assert "Lo de hoy se guarda antes." in r["normal"] and "Demo" in r["normal"]
    assert "Estás viendo la versión de ayer" in r["vuelto"] and "Volver a la de hoy" in r["vuelto"]
    assert "Listo: has recuperado lo de hoy." in r["recuperado"]
    assert "Volver a la de hoy" in r["otraVez"]
    assert "Primera versión" in r["lista"] and "Volver a la de hoy" in r["vieja"]
    assert "la copia sale de este equipo" in r["confirma"] and r["antesDelSi"]
    assert "Dejar de copiar" in r["copiada"] and "Hoy, " in r["trasCopia"]
    assert (casa / "nube/scroll-builder-demo.bundle").exists()
    assert (carpeta / "index.html").read_text("utf-8") == "de hoy"
    assert r["desdeMas"]
    for nombre, m in r["medidas"].items():
        assert m["alto"] <= 360 and not m["desborda"], (nombre, m)
        assert min(m["toques"]) >= 44, (nombre, m)
    for texto in r.values():
        if isinstance(texto, str):
            assert not any(p in texto.lower() for p in ("git", "commit", "fichero", ".bundle"))


@pytest.mark.parametrize("ancho,alto", [(390, 844), (375, 667)])
def test_cada_estado_dice_la_verdad_y_cabe(tmp_path: Path, ancho: int, alto: int) -> None:
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), cfg=config(tmp_path)) as url:
        r = guion(
            "ajustes_versiones_estados_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho), str(alto)],
        )
    assert r["errores"] == []
    e = r["estados"]
    dice = {
        "antigua": "Volver a como estaba el ",
        "vueltohoy": "Estás viendo la versión de hoy a las 09:15",
        "alDiaSiguiente": "Estás viendo la versión de ayer a las 09:15",
        "vueltaDeOtroDia": "Tu web publicada no cambia.",
        "cortada": "La vuelta se quedó a medias",
        "quieto": "Sin cambios desde ayer, 09:15",
        "quietoviejo": "Ya está como entonces.",
        "soloHoy": "Todavía no hay versión de ayer",
        "vacio": "Todavía no hay versiones",
        "grande": "Este proyecto es demasiado grande",
        "copiamal": "Ha fallado",
        "saltados": "4 archivos no se han tocado: fotos/logo.png, notas.txt, a y 1 más",
        "ocupado": "Hay una conversación trabajando",
        "noadmite": "Aquí no se pueden guardar versiones",
        "sinred": "Tu ordenador no contesta",
    }
    for nombre, texto in dice.items():
        assert texto in e[nombre]["texto"], (nombre, e[nombre]["texto"])
        assert e[nombre]["alto"] <= 360 and not e[nombre]["desborda"], (nombre, e[nombre])
        assert all(t >= 44 for t in e[nombre]["toques"]), (nombre, e[nombre])
    assert "Volver a como estaba antes" in e["alDiaSiguiente"]["botones"]
    assert "Volver a la de ayer" not in e["alDiaSiguiente"]["texto"]


@pytest.mark.parametrize("ancho,alto", [(390, 844), (1280, 800)])
def test_deshacer_una_vuelta_cortada_deja_la_pantalla_normal(
    tmp_path: Path, ancho: int, alto: int
) -> None:
    carpeta, datos = tmp_path / "tienda", tmp_path / "datos"
    carpeta.mkdir()
    datos.mkdir()
    cfg = config(datos)
    cfg.scopes["demo"] = cfg.scopes["demo"].model_copy(update={"repo": carpeta})
    v = versiones.de_proyecto(cfg, "demo")
    assert v
    for texto, dias in (("de ayer", 1), ("de hoy", 0)):
        (carpeta / "index.html").write_text(texto, "utf-8")
        v.foto(ahora=datetime.now() - timedelta(days=dias))
    # Como queda si se apaga el equipo a media vuelta: lo de antes guardado y la carpeta a medias.
    v.foto(versiones.ANTES_DE_VOLVER, forzar=True)
    (carpeta / "index.html").write_text("a medias", "utf-8")
    store = Store(datos / "t.db")
    with servidor(datos, store, RunnerFalso(store), cfg=cfg) as url:
        r = guion(
            "ajustes_versiones_cortada_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho), str(alto)],
        )
    assert r["errores"] == []
    assert "La vuelta se quedó a medias" in r["cortada"]
    for nombre in ("deshecha", "alVolverAEntrar"):
        assert "Tu proyecto, como está hoy" in r[nombre], r[nombre]
        assert "Volver a como estaba antes" not in r[nombre]
    assert "Listo: has recuperado lo de antes." in r["deshecha"]
    assert (carpeta / "index.html").read_text("utf-8") == "de hoy"
