"""Lo preparado en el móvil llega a la instalación, y un código fabricado no hace nada raro."""

import base64
import json
from pathlib import Path
from typing import Any

import pytest
from test_instalar import Sistema, _init, equipo, equipo_sin_web

from bandeja import desde_movil, instalar
from bandeja.config import cargar_config

__all__ = ["equipo", "equipo_sin_web"]


def _codigo(**datos: Any) -> str:
    crudo = json.dumps({"v": 1, **datos}, ensure_ascii=False).encode()
    return base64.urlsafe_b64encode(crudo).decode().rstrip("=")


def test_lo_del_movil_llega_a_la_config(equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    prep = desde_movil.leer(
        _codigo(u="lola", l="es", p=["Calcetines Ñandú", "Blog"], i="Tienda de calcetines")
    )
    salida: list[str] = []
    assert _init(Sistema(), salida, usuario=None, movil=prep) == 0, salida
    cfg = cargar_config(equipo / ".config/bandeja/config.toml")
    assert cfg.idioma == "es"
    assert json.loads(cfg.auth_path.read_text(encoding="utf-8"))["usuario"] == "lola"
    assert {s.name for s in cfg.scopes.values()} == {"Calcetines Ñandú", "Blog"}
    readme = equipo / "scrollbuilder/calcetines-nandu/README.md"
    assert "Tienda de calcetines" in readme.read_text(encoding="utf-8")


def test_una_carpeta_con_cosas_no_se_toca(equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    mia = equipo / "scrollbuilder/blog"
    mia.mkdir(parents=True)
    (mia / "README.md").write_text("lo mío", encoding="utf-8")
    prep = desde_movil.leer(_codigo(p=["Blog"], i="otra cosa"))
    assert _init(Sistema(), [], movil=prep) == 0
    assert (mia / "README.md").read_text(encoding="utf-8") == "lo mío"
    assert not cargar_config(equipo / ".config/bandeja/config.toml").scopes


def test_si_dice_que_no_no_crea_carpetas(equipo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    prep = desde_movil.leer(_codigo(p=["Blog"]))
    assert _init(Sistema(), [], movil=prep, confirmar=lambda: False) == 0
    assert not (equipo / "scrollbuilder").exists()


@pytest.mark.parametrize("malo", ["", "$(id)", "e30", "bm8", "a" * 2001, "W10"])
def test_un_codigo_que_no_vale_se_rechaza(malo: str) -> None:
    with pytest.raises(ValueError, match="no vale"):
        desde_movil.leer(malo)


def test_un_codigo_fabricado_no_cuela_rutas_ni_controles() -> None:
    p = desde_movil.leer(
        _codigo(u="../root", l="fr", p=["../../etc\x1b[2J", 7, "a", "b", "c"], i=["x"])
    )
    assert (p.usuario, p.idioma, p.idea) == (None, None, "")
    assert len(p.proyectos) == 3
    assert "\x1b" not in p.proyectos[0]


def test_cancelar_en_los_proyectos_no_deja_nada_a_medias(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si se corta con Ctrl+C, repetir la orden tiene que volver a ofrecer lo del móvil."""
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    prep = desde_movil.leer(_codigo(p=["Blog"]))

    def cortar() -> bool:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        _init(Sistema(), [], movil=prep, confirmar=cortar)
    assert not (equipo / ".config/bandeja/auth.json").exists()
    assert _init(Sistema(), [], movil=prep, confirmar=lambda: True) == 0
    assert (equipo / "scrollbuilder/blog").is_dir()


def test_el_codigo_nuevo_sin_proyectos_no_crea_carpetas_aunque_traiga_ia(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    prep = desde_movil.leer(_codigo(u="lola", l="es", p=[], m="codex"))
    assert prep.proyectos == ()
    preguntas: list[str] = []
    confirmar = lambda: preguntas.append("proyectos") or True  # noqa: E731
    assert _init(Sistema(), [], usuario=None, movil=prep, confirmar=confirmar) == 0
    assert preguntas == []
    cfg = cargar_config(equipo / ".config/bandeja/config.toml")
    assert cfg.idioma == "es"
    assert not cfg.scopes
    assert json.loads(cfg.auth_path.read_text(encoding="utf-8"))["usuario"] == "lola"
    assert not (equipo / "scrollbuilder").exists()

    # La CLI `--desde-movil` tampoco pasa confirmación de proyectos cuando `p` viene vacío.
    from bandeja import cli

    capturado: dict[str, Any] = {}

    def init_falso(*_a: Any, **kw: Any) -> int:
        capturado.update(kw)
        return 0

    monkeypatch.setattr(instalar, "init", init_falso)
    monkeypatch.setattr(instalar, "fijar_idioma", lambda *_a: None)
    codigo = _codigo(u="lola", l="es", p=[], m="codex")
    assert cli.main(["init", "--no-interactivo", "--desde-movil", codigo]) == 0
    assert capturado["usuario"] == "lola" and capturado["movil"].proyectos == ()
    assert capturado["confirmar"] is None


def test_nombres_que_dan_la_misma_carpeta_no_se_pisan(
    equipo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(instalar, "detectar_sistema", lambda: "linux")
    prep = desde_movil.leer(_codigo(p=["日本語", "한국어"], i="idea 👨‍👩‍👧"))
    assert prep.idea == "idea 👨‍👩‍👧"
    assert _init(Sistema(), [], movil=prep) == 0
    cfg = cargar_config(equipo / ".config/bandeja/config.toml")
    assert {s.name for s in cfg.scopes.values()} == {"日本語", "한국어"}
