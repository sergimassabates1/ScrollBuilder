"""Primer uso: «Empieza por aquí» → añadir un proyecto → empezar una conversación en él.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from pathlib import Path
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.config import Config, ScopeCfg, cargar_config
from bandeja.extensiones import registro_de
from bandeja.instalar import crear_config
from bandeja.store import Store
from bandeja.telemetria import Telemetria

pytestmark = requiere_playwright


class RunnerQueResponde(RunnerFalso):
    """Como el falso, y la conversación queda con su respuesta recibida."""

    async def start(self, session_id: str, prompt: str, *a: Any, **kw: Any) -> str:
        rid = await super().start(session_id, prompt, *a, **kw)
        doc = self.store.get("sessions", session_id)
        assert doc is not None
        fin = {"status": "done", "endedAt": "2026-01-01T00:00:00Z"}
        self.store.update("sessions", session_id, {"lastRun": fin}, doc["version"])
        return rid


def instalacion_nueva(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Config, Path, Store, Path]:
    """Una instalación recién hecha, con dos carpetas con git que ofrecer como proyecto."""
    casa = tmp_path / "casa"
    for rel in ("proyectos/mi-tienda", "proyectos/blog"):
        (casa / rel / ".git").mkdir(parents=True)
    (casa / "notas").mkdir()
    # Solo `Path.home`: cambiar `HOME` dejaría a Playwright sin sus navegadores.
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: casa))
    # Una instalación nueva: la config de `bandeja init`, con lo que trae encendido.
    ruta = tmp_path / "config" / "config.toml"
    crear_config(ruta)
    cfg: Config = cargar_config(ruta)
    cfg.idioma = "es"  # este recorrido busca los textos en español
    cfg.data_dir = tmp_path / "datos"
    cfg.auth_path = tmp_path / "auth.json"
    cfg.adjuntos_dir = cfg.data_dir / "adjuntos"
    cfg.visuales_dir = cfg.data_dir / "visuales"
    cfg.claves_path = tmp_path / "claves" / "claves.json"
    cfg.opencode_claves = tmp_path / "claves" / "opencode.json"
    cfg.push_path = tmp_path / "claves" / "webpush.json"
    store = Store(tmp_path / "t.db")
    return cfg, ruta, store, casa


@pytest.mark.parametrize("ancho", [390, 1280])
def test_primer_uso(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int) -> None:
    cfg, ruta, store, casa = instalacion_nueva(tmp_path, monkeypatch)
    registro = registro_de(cfg)
    with servidor(
        tmp_path,
        store,
        RunnerQueResponde(store),
        registro,
        cfg=cfg,
        config_ruta=ruta,
        telemetria=Telemetria(cfg.data_dir),  # sin decidir: la tarjeta está pendiente
    ) as url:
        res: dict[str, Any] = guion(
            "primer_uso_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=90,
            extra=[str(ancho), str(casa / "notas")],
        )
    assert res["tarjeta"] == [False, False, True]  # guía, antes de conversar, con respuesta
    assert res["foco"] == "tlink pu-enlace"
    assert res["enPanel"] == (1 if ancho > 1000 else 0)
    assert res["cabe"] and res["abiertos"] == 1  # la guía entera, sin bajar, con un paso abierto
    assert res["barra"] and res["abiertaNoTapa"]  # los datos de uso no tapan el campo de escribir
    assert res["fuera"] == []
    assert ancho < 1001 or "Pregunta algo" in res["buscando"]
    assert res["pasos"] == ["1", "2", "3", "4", "5", "6"] and res["trasSaltar"] == 5
    assert res["github"].startswith("1 de 5")  # solo el requisito que toca
    assert sorted(res["candidatos"]) == ["Elegir Blog", "Elegir Mi tienda"]
    assert "no existe" in res["error"]
    assert res["cuerpo"]["scope"] == "mi-tienda" and res["elegido"] == ["Mi tienda"]
    # El recién añadido, el primero.
    assert res["enNueva"] == ["notas", "Mi tienda"] and res["elegidoTras"] == ["notas"]
    assert res["borrador"] == "no me borres"
    assert res["guia"] == 0  # con conversaciones y proyectos, ya no sale
    assert res["acceso"] is True
    assert "No queda nada" in res["mazo"]
    assert res["errores"] == []
    assert sorted(s.name for s in cargar_config(ruta).scopes.values()) == ["Mi tienda", "notas"]


@pytest.mark.parametrize("barra", ["clasica", "sencilla"])
def test_la_guia_cabe_en_el_movil_con_cualquier_paso(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, barra: str
) -> None:
    cfg, ruta, store, casa = instalacion_nueva(tmp_path, monkeypatch)
    (casa / "proyectos/web/.git").mkdir(parents=True)  # tres: el máximo que ofrece la guía
    with servidor(
        tmp_path,
        store,
        RunnerFalso(store),
        registro_de(cfg),
        cfg=cfg,
        config_ruta=ruta,
        barra=barra,
    ) as url:
        res = guion("primer_uso_alto.js", url, carpeta_capturas(tmp_path), timeout=120)
    assert set(res["sencillas"]) == {barra == "sencilla"}
    assert len(res["pasos"]) == 20  # 2 tamaños: 6 pasos, y GitHub con sus otros 4 requisitos
    assert [p for p in res["pasos"] if p["sobra"] > 0] == []
    assert res["errores"] == []


@pytest.mark.parametrize("ancho", [390, 1280])
def test_elegir_las_herramientas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    """Cada elección se ve en la guía, lleva a donde se cambia y el idioma se queda en la config."""
    cfg, ruta, store, _ = instalacion_nueva(tmp_path, monkeypatch)
    with servidor(
        tmp_path, store, RunnerFalso(store), registro_de(cfg), cfg=cfg, config_ruta=ruta
    ) as url:
        res = guion(
            "primer_uso_herramientas.js",
            url,
            carpeta_capturas(tmp_path),
            timeout=90,
            extra=[str(ancho)],
        )
    assert res["filas"] == ["agente", "idioma", "voz", "imagenes", "gmail"]
    assert res["destinos"] == {"agente": True, "voz": True, "imagenes": True, "gmail": True}
    assert res["comparativa"]  # «Imágenes» lleva al gráfico de calidad y precio
    assert res["alVolver"]  # al volver de Ajustes se ve lo elegido, sin esperar
    assert res["fallo"] == "No se pudo cambiar el idioma."
    assert res["foco"] == "true" and res["sigueAbierto"]
    assert res["idioma"] == "en" and res["abierto"] == "Pick your tools"
    assert cargar_config(ruta).idioma == "es"  # se cambió a inglés y se volvió
    assert res["hecho"] and res["errores"] == []


def test_sin_config_editable_no_se_ofrece_anadir(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    cfg = Config(data_dir=tmp_path / "datos", auth_path=tmp_path / "auth.json")
    cfg.push_path = tmp_path / "webpush.json"
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg) as url:
        res = guion("primer_uso_sin_anadir.js", url, carpeta_capturas(tmp_path), timeout=60)
    assert res == {"pasos": ["1", "2", "3", "4"], "anadir": 0, "pedidos": 0, "errores": []}


def test_crear_un_plugin_sin_proyectos(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    cfg, ruta, store, casa = instalacion_nueva(tmp_path, monkeypatch)
    with servidor(
        tmp_path, store, RunnerFalso(store), registro_de(cfg), cfg=cfg, config_ruta=ruta
    ) as url:
        res = guion("crear_plugin_sin_proyecto.js", url, carpeta_capturas(tmp_path), timeout=60)
    assert res["marcado"] == ["Plugins"] and res["cuerpo"]["scope"] == "plugins"
    assert res["errores"] == []
    assert (casa / "scrollbuilder-plugins").is_dir()


@pytest.mark.parametrize("ancho", [390, 1280])
def test_la_guia_se_puede_volver_a_ver(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, ancho: int
) -> None:
    cfg, ruta, store, casa = instalacion_nueva(tmp_path, monkeypatch)
    cfg.scopes["tienda"] = ScopeCfg(name="Tienda", repo=casa / "proyectos/mi-tienda")
    for i in range(30):  # una lista larga: la guía no puede quedar al final
        store.set(
            "sessions",
            f"s{i}",
            {"title": f"Conversación {i}", "createdAt": "2026-01-01T00:00:00Z"},
            None,
        )
    with servidor(
        tmp_path, store, RunnerFalso(store), registro_de(cfg), cfg=cfg, config_ruta=ruta
    ) as url:
        res = guion("primer_uso_volver.js", url, carpeta_capturas(tmp_path), extra=[str(ancho)])
    assert res == {"sin": 0, "con": 1, "aLaVista": True, "trasRecargar": 0, "errores": []}
