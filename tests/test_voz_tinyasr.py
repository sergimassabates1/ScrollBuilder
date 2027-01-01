"""El dictado ligero con TinyASR (`voz_tinyasr.py`), con una biblioteca falsa."""

import gzip
import hashlib
from pathlib import Path
from typing import Any

import pytest

np = pytest.importorskip("numpy")

from bandeja import voz, voz_parakeet, voz_tinyasr  # noqa: E402


class Falso:
    def __init__(self, carpeta: Path, hilos: int) -> None:
        self.pedidos: list[tuple[str, list[str]]] = []

    def oir(self, pcm: Any, idioma: str, terminos: list[str]) -> list[dict[str, Any]]:
        self.pedidos.append((idioma, terminos))
        return [
            {"ini": 0.1, "fin": 0.4, "texto": "hola"},
            {"ini": 0.5, "fin": 0.9, "texto": "Ana."},
        ]


class Lista(voz_parakeet.Descarga):
    def lista(self) -> bool:
        return True


def _publicar(tmp_path: Path, ficheros: dict[str, bytes]) -> str:
    sale = tmp_path / "publicado"
    sale.mkdir()
    for nombre, datos in ficheros.items():
        (sale / f"{nombre}.gz").write_bytes(gzip.compress(datos))
    return sale.as_uri() + "/"


@pytest.mark.parametrize(
    "pedido,biblioteca,sale", [("", True, False), ("on", False, False), ("on", True, True)]
)
def test_apagado_salvo_que_se_pida_y_este_la_biblioteca(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pedido: str, biblioteca: bool, sale: bool
) -> None:
    monkeypatch.setenv("BANDEJA_TINYASR", pedido)
    monkeypatch.setenv("BANDEJA_TINYASR_DIR", str(tmp_path))
    if biblioteca:
        (tmp_path / voz_tinyasr.BIBLIOTECA).write_bytes(b"x")
    assert voz_tinyasr.disponible() is sale
    monkeypatch.setattr(voz_parakeet, "disponible", lambda: True)
    assert isinstance(voz_parakeet.crear(), voz_tinyasr.OidoTiny) is sale


def test_baja_los_modelos_comprobados(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ficheros = {"m.tzf": b"modelo", "v.onnx": b"vad"}
    huellas = {n: hashlib.sha256(d).hexdigest() for n, d in ficheros.items()}
    monkeypatch.setattr(voz_tinyasr, "FICHEROS", huellas)
    d = voz_tinyasr.DescargaTiny(tmp_path / "ok", _publicar(tmp_path, ficheros))
    d.lanzar()
    assert d.esperar(10), d.error
    assert {p.name for p in d.carpeta.iterdir()} == set(ficheros)

    monkeypatch.setattr(voz_tinyasr, "FICHEROS", {**huellas, "v.onnx": "0" * 64})
    mal = voz_tinyasr.DescargaTiny(tmp_path / "mal", d.url)
    mal.lanzar()
    assert not mal.esperar(10) and not list(mal.carpeta.iterdir())
    assert "v.onnx no es el esperado" in (mal.error or "")


def test_da_palabras_con_tiempos_idioma_y_vocabulario(tmp_path: Path) -> None:
    o = voz_tinyasr.OidoTiny(Lista(tmp_path), crear=Falso)
    o.poner_vocabulario(["Ana"])
    pcm = np.random.default_rng(1).uniform(-0.3, 0.3, voz.MUESTREO).astype(np.float32)
    palabras, idioma, firme, _ = o._oir_idioma(pcm, "en")
    assert [w["texto"] for w in palabras] == ["hola", "Ana."] and idioma == "en" and firme
    assert o._r.pedidos == [("en", ["Ana"])]
    assert o._oir(pcm).text == "hola Ana."
    o.soltar()
    assert o._r is None


@pytest.mark.parametrize("camino", ["transcribir", "pasada final"])
def test_cada_llamada_dicta_en_su_idioma(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, camino: str
) -> None:
    """Con «en» elegido y la app en español, el inglés salía como si fuera español, o en el
    idioma del dictado anterior."""
    pcm = np.random.default_rng(1).uniform(-0.3, 0.3, voz.MUESTREO).astype(np.float32)
    monkeypatch.setattr(voz_tinyasr, "preferido", lambda: "es")
    monkeypatch.setattr(voz, "preferido", lambda: "es")
    monkeypatch.setattr(voz, "decodificar", lambda audio: pcm)
    monkeypatch.setattr(voz_parakeet, "pausas", lambda pcm, desde: [])
    o = voz_tinyasr.OidoTiny(Lista(tmp_path), crear=Falso)
    t = voz.Transcriptor("whisper-falso", ligero=o)

    def dictar(idioma: str | None) -> None:
        if camino == "transcribir":
            t.idioma = idioma  # el elegido en Ajustes; None = automático
            t.transcribir(b"x")
        else:
            t._texto_final(pcm, idioma or "es")

    dictar("en")
    dictar(None)
    o._oir_idioma(pcm, "en")
    dictar(None)
    assert [i for i, _ in o._r.pedidos] == ["en", "es", "en", "es"]
