"""Las pantallas de los plugins incluidos, abiertas y usadas: cada una en su idioma, y lo que
guardan es igual en los dos (ADR-045).

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import json
import re
from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import i18n, mazo_ext, plugins_ext
from bandeja.extensiones import Registro
from bandeja.plugins import Plugins
from bandeja.store import Store

pytestmark = requiere_playwright

INCLUIDOS = (
    "competidores",
    "lanza-tu-marca",
    "legal-espana",
    "mi-negocio",
    "planifica-tu-semana",
)
ESPANOL = re.compile(
    r"[áéíóúñ¿¡]|\b(de|del|el|la|los|las|que|para|con|sin|por|tu|tus|hoy|nada|ver|cerrar|guardar|"
    r"semana|mes|nueva|cita|citas|cliente|clientes|marca|todos|subir|editar|quitar)\b",
    re.IGNORECASE,
)
INGLES = re.compile(
    r"\b(the|your|with|today|nothing|close|save|week|month|new|client|clients|brand|upload|edit|"
    r"remove)\b",
    re.IGNORECASE,
)
# El último segundo de un domingo (UTC). Las dos pasadas guardan el foco de «esta semana»: con el reloj
# de verdad, si la medianoche caía entre una y otra guardaban semanas distintas.
RELOJ = "2026-12-27T23:59:59Z"


def _recorrer(tmp_path: Path, idioma: str) -> tuple[dict[str, list[str]], dict[str, Any]]:
    tmp_path.mkdir()
    cfg = config(tmp_path)
    cfg.idioma = idioma
    i18n.fijar(idioma)
    p = Plugins(cfg.data_dir)
    for id_ in INCLUIDOS:
        visto = p.mirar_incluido(f"incluido:{id_}")
        p.instalar(f"incluido:{id_}", None, [x["id"] for x in visto["permisos"]])
    ext = Registro([mazo_ext.extension(cfg), plugins_ext.extension(cfg)])
    store = Store(tmp_path / "t.db")
    with servidor(tmp_path, store, RunnerFalso(store), ext, cfg=cfg) as url:
        res = guion(
            "plugins_idioma_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=150,
            extra=[idioma, RELOJ],
        )
    assert res["errores"] == []
    return res["vistas"], p.datos("lanza-tu-marca")


def _sin_momentos(x: Any) -> Any:
    """Sin lo que cambia de una pasada a otra: las horas y los ids hechos con el reloj."""
    texto = json.dumps(x, sort_keys=True, ensure_ascii=False)
    texto = re.sub(r"\d{4}-\d\d-\d\dT[\d:.]+Z", "<cuando>", texto)
    return json.loads(re.sub(r'"p-[a-z0-9]{6,}"', '"<id>"', texto))


def test_pantallas_de_los_incluidos(tmp_path: Path) -> None:
    antes = i18n.idioma()
    try:
        en, guardado_en = _recorrer(tmp_path / "en", "en")
        es, guardado_es = _recorrer(tmp_path / "es", "es")
    finally:
        i18n.fijar(antes)
    for otro, vistas in ((ESPANOL, en), (INGLES, es)):
        sobran = {v: sorted(t for t in ts if otro.search(t)) for v, ts in vistas.items()}
        assert {v: t for v, t in sobran.items() if t} == {}
    assert _sin_momentos(guardado_en) == _sin_momentos(guardado_es)
    guardado = json.dumps(guardado_en, ensure_ascii=False)
    # Se llegó a guardar lo que se quería comprobar: la voz como lista y el foco de cada periodo.
    assert '["uno", "dos"]' in guardado
    assert '"semana-2026-12-21"' in guardado and '"mes-2026-12"' in guardado
