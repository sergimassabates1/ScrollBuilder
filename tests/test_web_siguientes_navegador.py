"""Los siguientes objetivos en un navegador real: móvil en español y ordenador en inglés.
Playwright para Node; sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import siguientes
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.linea import iso
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright

OPCIONES = {
    "es": [
        ("Vender a las primeras 10 empresas", "La web ya cobra; falta quien compre"),
        ("Que repitan quienes ya compraron", "Hay pedidos, pero casi nadie vuelve"),
        ("Abrir en Portugal", "El envío es el mismo y no hace falta otra web"),
    ],
    "en": [
        ("Sell to the first 10 companies", "The site takes payments; it needs buyers"),
        ("Get past customers to buy again", "There are orders, but few come back"),
        ("Open in Portugal", "Same shipping, no second site needed"),
    ],
}


@pytest.mark.parametrize(("idioma", "ancho"), [("es", "390"), ("en", "1280")])
def test_se_elige_se_deshace_se_dice_otro_y_se_apaga(
    tmp_path: Path, idioma: str, ancho: str
) -> None:
    """Si la carta no se pinta o sus botones no llegan al servidor, no hay siguiente objetivo."""
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path,
            "auth_path": tmp_path / "auth.json",
            "idioma": idioma,
            "proyectos": {"web": {"repo": str(tmp_path), "name": "Tienda online"}},
        }
    )
    store.set("goals", "M1", {"scope": "web", "title": "Abrir", "horizon": "mes"}, None)
    for i in range(25):
        estado = "done" if i else "pending"
        tarea = {"scope": "web", "title": f"T{i}", "goal": "M1", "status": estado}
        store.set("tasks", f"T-{i}", tarea, None)
    ops = [{"titulo": t, "porque": q, "primer_paso": t} for t, q in OPCIONES[idioma]]
    propuesta = {"id": "p1", "scope": "web", "at": iso(datetime.now(UTC)), "opciones": ops}
    store.set("config", siguientes.DOC_ESTADO, {"propuestas": {"web": propuesta}}, None)
    registro = Registro([extension(cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), registro=registro, cfg=cfg) as url:
        res: dict[str, Any] = guion(
            "siguientes_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[idioma, ancho],
        )
    texto = res.pop("texto")
    assert "96 %" in texto or "96%" in texto
    assert all(t in texto and q in texto for t, q in OPCIONES[idioma])
    assert res == {
        "errores": [],
        "desbordaba": False,
        "elegir": 200,
        "deshacer": 200,
        "otro": 200,
    }
    nuevos = [d["data"]["title"] for d in store.list("goals") if d["id"] != "M1"]
    assert nuevos == ["Abrir en Italia"] and not siguientes.activo(store)
