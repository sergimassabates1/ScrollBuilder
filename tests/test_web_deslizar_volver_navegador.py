"""En el móvil, deslizar a la derecha dentro de una conversación vuelve a la lista de conversaciones."""

from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def test_deslizar_a_la_derecha_vuelve_a_la_lista(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    store.set(
        "sessions",
        "sa",
        {
            "scope": "demo",
            "title": "Conversación A",
            "task": None,
            "owner": "ana",
            "started": True,
        },
        None,
    )
    with servidor(tmp_path, store, RunnerFalso(store)) as url:
        res: dict[str, Any] = guion(
            "deslizar_volver_navegador.js", url, carpeta_capturas(tmp_path), timeout=120
        )
    assert res.pop("errores") == []
    assert [k for k, bien in res.items() if not bien] == []
