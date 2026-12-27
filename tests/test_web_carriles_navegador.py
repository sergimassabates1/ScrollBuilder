"""Los carriles de subagentes en el Chat, en un navegador real con el directo simulado."""

from pathlib import Path

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store


@requiere_playwright
def test_carriles_en_directo_al_reconectar_y_al_volver(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    at = "2026-12-24T08:00:00Z"
    sesion = {"scope": "demo", "title": "s", "createdAt": at, "owner": "ana", "started": True}
    store.set("sessions", "s", sesion, None)
    run = {"session": "s", "status": "running", "prompt": "hola", "createdAt": at, "steps": []}
    store.set("runs", "viva", run, None)
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        r = guion("web_carriles.js", url, carpeta_capturas(tmp_path))
    assert r["errores"] == []
    assert (r["uno"]["tarjetas"], r["uno"]["sueltas"]) == (0, ["a1"])  # uno solo: la de siempre
    for paso in ("varios", "reconexion"):
        assert (r[paso]["tarjetas"], r[paso]["sueltas"]) == (1, []), paso
        assert r[paso]["filas"] == ["a1", "a2", "a3"], paso
        assert r[paso]["abierta"] and r[paso]["inyectado"] == 0, paso
    assert r["reconexion"]["sel"] == "a1"  # la fila abierta sigue abierta
    assert "INFORME UNO" in r["reconexion"]["informe"]
    assert r["desdePanel"]["sel"] == "a2"
    # Tras salir del Chat y volver, el reloj sigue corriendo para quien trabaja.
    assert r["vuelta"]["duraciones"][1:] != r["despues"]["duraciones"][1:]
    assert r["vuelta"]["duraciones"][0] == r["despues"]["duraciones"][0]
    assert "0:00" not in r["parado"]["duraciones"]
    assert r["parado"]["cuenta"] == "2\xa0parados · 1\xa0terminado"
