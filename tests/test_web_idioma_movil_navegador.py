"""Si el navegador está en otro idioma (español o inglés), la app ofrece cambiarlo (SB-938).

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import i18n
from bandeja.config import Config, cargar_config
from bandeja.extensiones import registro_de
from bandeja.instalar import crear_config
from bandeja.store import Store

pytestmark = requiere_playwright

TEXTOS = {
    "es": ("¿Prefieres Scroll Builder en español?", "Cambiar", "No, gracias"),
    "en": ("Would you rather use Scroll Builder in English?", "Change", "No, thanks"),
}


@pytest.mark.parametrize(
    ("ancho", "alto", "barra", "app"),
    [
        (390, 844, "clasica", "en"),
        (390, 844, "sencilla", "es"),
        (844, 390, "clasica", "es"),  # el móvil tumbado
        (844, 390, "sencilla", "en"),
        (800, 800, "sencilla", "en"),
        (1280, 800, "clasica", "es"),
        (1280, 800, "sencilla", "en"),
    ],
)
def test_ofrece_el_idioma_del_navegador(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int, alto: int, barra: str, app: str
) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    ruta = tmp_path / "config" / "config.toml"
    crear_config(ruta)
    cfg: Config = cargar_config(ruta)
    cfg.idioma = app
    cfg.data_dir = tmp_path / "datos"
    cfg.auth_path = tmp_path / "auth.json"
    cfg.adjuntos_dir = cfg.data_dir / "adjuntos"
    cfg.visuales_dir = cfg.data_dir / "visuales"
    (tmp_path / "demo").mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))  # nada del equipo real
    proyecto = {"repo": str(tmp_path / "demo"), "name": "Demo"}
    cfg.scopes = Config.model_validate({"proyectos": {"demo": proyecto}}).scopes
    store = Store(tmp_path / "t.db")
    store.set("sessions", "s-demo", {"scope": "demo", "title": "Demo"}, None)
    suyo = "es" if app == "en" else "en"
    with servidor(
        tmp_path,
        store,
        RunnerFalso(store),
        registro_de(cfg),
        cfg=cfg,
        config_ruta=ruta,
        barra=barra,
    ) as url:
        res = guion(
            "idioma_movil_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=120,
            extra=[str(ancho), app, str(alto)],
        )
    assert res["errores"] == []
    assert res["lang"] == suyo and all(t in res["texto"] for t in TEXTOS[suyo])
    assert res["antes"] == res["trasNo"] == res["trasRecargar"] == 0
    assert res["frances"] == res["mismo"] == 0
    sitio = res["sitio"]
    mal = (
        "pisaContenido",
        "pisaBarra",
        "pisaLado",
        "pisaMic",
        "fuera",
        "desborda",
        "tapada",
        "intocable",
    )
    assert [k for k in mal if sitio[k]] == []
    assert sitio["sencilla"] == (barra == "sencilla")
    assert sitio["movido"] == 0  # no empuja nada hacia abajo
    assert res["bienvenida"] == [0, 1]
    assert res["fallo"]
    assert res["trasCambiar"] == {"lang": suyo, "lineas": 0}
    assert cargar_config(ruta).idioma == suyo
    i18n.fijar("es")
