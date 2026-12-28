"""La web de Integraciones: lo que no se ve sin navegador y no puede romperse."""

import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).parents[1] / "src" / "bandeja" / "integraciones_web"


@pytest.mark.skipif(shutil.which("node") is None, reason="sin node")
def test_el_js_parsea() -> None:
    r = subprocess.run(
        ["node", "--check", str(WEB / "integraciones.js")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode == 0, r.stderr


def test_integraciones_en_el_menu_sin_ensenar_la_clave() -> None:
    """La vista monta su nodo persistente, la clave va en un campo de contraseña que se vacía al
    guardar y el pulso del estilo sale solo en «Guardar»."""
    js = (WEB / "integraciones.js").read_text(encoding="utf-8")
    assert 'BandejaExt.vista("integraciones"' in js  # la vista de la extensión
    assert 'type: "password"' in js and 'autocomplete: "off"' in js
    assert "delete S.borradores[f.id]" in js  # lo pegado no se queda en la página
    # la definición y las llamadas de «Guardar»: la del alta de Gmail y la del alta general
    assert js.count("pulso(") == 3
    for texto in ("Probar", "Desconectar", "Usar para imágenes", "Tope al mes", "Este mes"):
        assert texto in js, texto
    bloque = (WEB / "integraciones.css").read_text(encoding="utf-8")  # el CSS entero de la vista
    assert "gradient" not in bloque and "backdrop-filter" not in bloque  # nada de eso
    assert "box-shadow" not in bloque  # nada flota: sin sombras
    assert "prefers-reduced-motion" in bloque


def test_integraciones_en_tarjetas_con_logo_y_detalle() -> None:
    """Tarjetas pequeñas por categoría con su logo local y la barra de gasto en el suelo; al
    tocarlas, una hoja (inferior en el móvil) con el alta guiada, que atrás cierra."""
    js = (WEB / "integraciones.js").read_text(encoding="utf-8")
    bloque = (WEB / "integraciones.css").read_text(encoding="utf-8")  # el CSS entero de la vista
    assert "f.categoria" in js and "f.logo" in js and "f.alta" in js  # lo dice el catálogo
    # el logo sale de la URL que da el servidor, y solo si es un .svg de una carpeta `logos` de
    # una extensión (nunca una URL de fuera)
    assert "f.logoUrl" in js and "^\\/ext\\/[a-z0-9_-]+\\/logos\\/" in js
    assert "^[a-z0-9-]+\\.svg$" in js
    assert ".in-rejilla{" in bloque and "minmax(160px,1fr)" in bloque
    assert "repeat(2,minmax(0,1fr))" in bloque  # 2 columnas en el móvil
    assert "mask:var(--logo" in bloque  # toma el color de la marca, o el gris si está apagada
    assert ".in-card .in-barra{position:absolute" in bloque  # la barra, en el suelo de la tarjeta
    assert '"aria-modal": "true"' in js and "popstate" in js and "pushState" in js
    assert "Escape" in js
    assert "probarAhora()" in js  # tras guardar una clave nueva, se prueba sola
    assert "credito" in js and "limiteUsd" in js
    assert "i < 3" in js  # como mucho 3 tarjetas emergen escalonadas
    assert "innerHTML" not in js  # todo texto con textContent (CSP)
    assert "c.inert = true" in js  # con la hoja abierta, el foco no sale de ella
    assert "S.pendiente = true" in js  # una carga pedida durante otra se repite al acabar
    assert 'hoja.querySelector(".in-res")' in js  # tras repintar, el foco vuelve a la hoja


def test_cada_logo_cita_su_origen_y_es_inofensivo() -> None:
    logos = WEB / "logos"
    fuentes = (logos / "FUENTES.md").read_text(encoding="utf-8")
    svgs = sorted(logos.glob("*.svg"))
    assert [s.name for s in svgs] == [
        "atomic.svg",
        "claude-c.svg",
        "codex.svg",
        "deepseek.svg",
        "fal.svg",
        "gemini.svg",
        "gmail.svg",
        "kimi.svg",
        "linkedin.svg",
        "local.svg",
        "meta.svg",
        "minimax.svg",
        "mistral.svg",
        "ollama.svg",
        "openai.svg",
        "opencode.svg",
        "openrouter.svg",
        "qwen.svg",
        "tencent.svg",
        "x.svg",
        "xiaomi.svg",
        "zai.svg",
    ]
    for svg in svgs:
        assert f"`{svg.name}`" in fuentes, svg.name  # cada logo cita su origen y licencia
        texto = svg.read_text(encoding="utf-8")
        assert "<script" not in texto and 'href="http' not in texto, svg.name
