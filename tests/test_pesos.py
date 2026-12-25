"""Una sola escala de pesos por modelo: Ajustes, gráfico de uso y reparto."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from bandeja import modelos, pesos

SRC = Path(__file__).resolve().parent.parent / "src" / "bandeja"


def test_escala_es_la_calibrada() -> None:
    assert pesos.PESOS == {"haiku": 0.35, "sonnet": 1.0, "opus": 2.0, "fable": 4.0}
    assert pesos.PESO_CACHE_READ == 0.05
    assert pesos.PESOS["haiku"] < pesos.PESOS["sonnet"] < pesos.PESOS["opus"] < pesos.PESOS["fable"]


def test_peso_modelo_por_familia_y_desconocido() -> None:
    assert pesos.peso_modelo("claude-opus-5-5") == 2.0
    assert pesos.peso_modelo("Claude-Haiku-4") == 0.35
    assert pesos.peso_modelo("claude-fable-5-2") == 4.0
    assert pesos.peso_modelo("otro-modelo") == 1.0  # como Sonnet: no se inventa un peso


def test_ponderar_cuenta_cada_tipo_de_token() -> None:
    # Sonnet: input + output + cache write a 1, la caché leída a PESO_CACHE_READ
    assert pesos.ponderar("sonnet", input=10, output=20, cache_write=30, cache_read=1000) == (
        pytest.approx(60 + 1000 * pesos.PESO_CACHE_READ)
    )
    assert pesos.ponderar("opus", input=5, output=5) == pytest.approx(20.0)


def test_los_ajustes_de_modelos_llevan_la_misma_escala() -> None:
    for clave, m in modelos.MODELOS.items():
        assert m["peso"] == pesos.PESOS[clave]


def test_la_web_lleva_la_misma_escala() -> None:
    # `/api/uso` expone `pesos` a la web: lo que pinta es lo mismo que Ajustes
    assert pesos.para_web() == {**pesos.PESOS, "cacheRead": pesos.PESO_CACHE_READ}


def _fuentes_py() -> list[Path]:
    return [p for p in SRC.rglob("*.py") if p.name != "pesos.py"]


def test_ningun_otro_modulo_define_pesos_por_modelo() -> None:
    """Nadie vuelve a escribir su propia escala: ni un dict {opus: n} ni un peso de caché."""
    assert _fuentes_py()
    patrones = [
        re.compile(r"""["'](?:opus|sonnet|haiku|fable)["']\s*:\s*[\d.]+\s*[,}]"""),
        re.compile(r"""["']peso["']\s*:\s*[\d.]+"""),
        re.compile(r"^\s*PESO_CACHE_READ\s*(?::[^=]*)?=", re.MULTILINE),
        re.compile(r"^\s*PESOS\s*(?::[^=]*)?=\s*\{\s*[\"'](?:opus|sonnet|haiku)", re.MULTILINE),
    ]
    culpables = [
        f"{p.relative_to(SRC)}: {pat.pattern}"
        for p in _fuentes_py()
        for pat in patrones
        if pat.search(p.read_text(encoding="utf-8"))
    ]
    assert culpables == []


def test_la_web_no_trae_pesos_fijos() -> None:
    """El JS lee los pesos de la API; no lleva números de modelo escritos."""
    scripts = list((SRC / "web").glob("*.js"))
    assert scripts
    for js in scripts:
        texto = js.read_text(encoding="utf-8")
        assert not re.search(r"\b(?:Haiku|Sonnet|Opus|Fable)\s+\d+(?![\d.]\d)", texto), js.name


def test_ponderado_y_familia() -> None:
    assert pesos.ponderado("claude-opus-5-5", (10, 100, 1000, 0)) == pytest.approx(2 * (110 + 50))
    assert pesos.ponderado("claude-sonnet-5-5", (0, 0, 100, 0)) == pytest.approx(5)
    assert pesos.ponderado("raro", (1, 1, 0, 0)) == 2  # peso 1
    assert [pesos.familia(m) for m in ("claude-opus-5-5", "claude-haiku-5", "gpt")] == [
        "Opus",
        "Haiku",
        "Otros",
    ]
