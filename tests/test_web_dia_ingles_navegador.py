"""En inglés, un día de la lista de conversaciones se lee «Thursday 31», no «31 Thursday» (SB-936-FECHA).

`en-US` con solo el día de la semana y el número los pone al revés. Playwright para Node
(`PLAYWRIGHT_NODE`); sin él, esa parte se salta."""

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

import bandeja
from bandeja.store import Store

INGLES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
ESPANOL = ("Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo")


@requiere_playwright
@pytest.mark.parametrize(("idioma", "nombres"), [("en", INGLES), ("es", ESPANOL)])
def test_dia_de_la_lista_en_el_orden_del_idioma(
    tmp_path: Path, idioma: str, nombres: tuple[str, ...]
) -> None:
    # A mediodía UTC: el día es el mismo en casi cualquier zona horaria.
    dia = datetime.now(UTC).replace(hour=12, minute=0, second=0) - timedelta(days=3)
    store = Store(tmp_path / "t.db")
    sesion = {"scope": "demo", "title": "Demo", "owner": "ana", "started": True}
    sello = dia.strftime("%Y-%m-%dT%H:%M:%SZ")
    store.set("sessions", "s1", {**sesion, "createdAt": sello, "lastMessageAt": sello}, None)
    cfg = config(tmp_path).model_copy(update={"idioma": idioma})
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        res = guion("dia_lista_navegador.js", url, carpeta_capturas(tmp_path), extra=[idioma])
    assert res["errores"] == []
    assert res["dias"] == [f"{nombres[dia.weekday()]} {dia.day}"]


def test_ninguna_pantalla_pide_dia_de_la_semana_y_numero_juntos() -> None:
    """Esa pareja sola es la que `en-US` invierte: cada parte se pide por su lado."""
    raiz = Path(bandeja.__file__).resolve().parent
    junta = re.compile(
        r"toLocale(?:Date)?String\([^)]*\{\s*weekday:[^,}]*,\s*day:[^,}]*(?:\}|,\s*hour)"
        r"|dice\([^{}]*\{\s*weekday:[^,}]*,\s*day:[^,}]*\}"
    )
    malas = [
        str(f.relative_to(raiz))
        for f in sorted(raiz.rglob("*"))
        if f.suffix in (".js", ".html") and junta.search(f.read_text(encoding="utf-8"))
    ]
    assert malas == []
