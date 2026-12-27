import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest

from bandeja import adjuntos as mod
from bandeja.adjuntos import Adjuntos, Demasiado, bloque
from bandeja.store import Store


async def _trozos(*partes: bytes) -> AsyncIterator[bytes]:
    for p in partes:
        yield p


def _guardar(a: Adjuntos, nombre: str, tipo: str, *partes: bytes) -> dict[str, Any]:
    return asyncio.run(a.guardar(nombre, tipo, _trozos(*partes)))


def test_guardar_y_leer(tmp_path: Path) -> None:
    a = Adjuntos(tmp_path / "adj")
    meta = _guardar(a, "captura.PNG", "image/png", b"\x89PNG", b"resto")
    assert set(meta) == {"id", "nombre", "tipo", "tamano"}
    assert meta["nombre"] == "captura.PNG" and meta["tipo"] == "image/png" and meta["tamano"] == 9
    leido = a.meta(meta["id"])
    ruta = Path(leido["ruta"])
    assert ruta.parent == tmp_path / "adj" and ruta.suffix == ".png"
    assert ruta.read_bytes() == b"\x89PNGresto"
    assert (tmp_path / "adj").stat().st_mode & 0o777 == 0o700


def test_el_nombre_nunca_es_una_ruta(tmp_path: Path) -> None:
    a = Adjuntos(tmp_path / "adj")
    meta = _guardar(a, "../../etc/pass\x00wd.sh", "text/x-sh; charset=utf-8", b"x")
    assert meta["nombre"] == "passwd.sh"
    assert meta["tipo"] == "text/x-sh"
    assert Path(a.meta(meta["id"])["ruta"]).parent == tmp_path / "adj"
    raro = _guardar(a, "sin-extension", "<script>", b"x")
    assert raro["tipo"] == "application/octet-stream"
    assert a.meta(raro["id"])["ruta"].endswith(".bin")


def test_demasiado_grande_no_deja_nada(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod, "TAMANO_MAX", 4)
    a = Adjuntos(tmp_path / "adj")
    with pytest.raises(Demasiado):
        _guardar(a, "x.txt", "text/plain", b"abc", b"de")
    assert list((tmp_path / "adj").iterdir()) == []


def test_vacio_invalido(tmp_path: Path) -> None:
    a = Adjuntos(tmp_path / "adj")
    with pytest.raises(ValueError, match="vacío"):
        _guardar(a, "x.txt", "text/plain")
    assert list((tmp_path / "adj").iterdir()) == []


def test_meta_de_id_malo_o_inexistente(tmp_path: Path) -> None:
    a = Adjuntos(tmp_path / "adj")
    for malo in ("../x", "0" * 32, "", None):
        with pytest.raises(KeyError):
            a.meta(malo)  # type: ignore[arg-type]


def test_resolver(tmp_path: Path) -> None:
    a = Adjuntos(tmp_path / "adj")
    uno = _guardar(a, "a.txt", "text/plain", b"a")
    assert a.resolver(None) == []
    res = a.resolver([uno["id"], uno["id"]])
    assert [r["id"] for r in res] == [uno["id"]] and "ruta" in res[0]
    with pytest.raises(ValueError):
        a.resolver("no-lista")
    with pytest.raises(ValueError):
        a.resolver([uno["id"]] * 11)
    with pytest.raises(KeyError):
        a.resolver(["f" * 32])


def test_bloque() -> None:
    assert bloque([]) == ""
    adj = {
        "id": "x",
        "nombre": "plano.pdf",
        "tipo": "application/pdf",
        "tamano": 3 * 1024 * 1024,
        "ruta": "/a/x.pdf",
    }
    texto = bloque([adj])
    assert "léelos con Read" in texto
    assert "- plano.pdf (application/pdf, 3.0 MB): /a/x.pdf" in texto


def test_un_adjunto_json_no_lo_pisan_sus_datos(tmp_path: Path) -> None:
    a = Adjuntos(tmp_path / "adj")
    meta = _guardar(a, "datos.JSON", "application/json", b'{"de": "Ana"}')
    assert Path(a.meta(meta["id"])["ruta"]).read_bytes() == b'{"de": "Ana"}'


def test_cuota_de_la_carpeta(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod, "CUOTA_MAX", 10)
    a = Adjuntos(tmp_path / "adj")
    _guardar(a, "a.txt", "text/plain", b"x" * 20)
    with pytest.raises(mod.Lleno):
        _guardar(a, "b.txt", "text/plain", b"y")


def test_limpiar_respeta_el_citado_solo_en_los_pasos(tmp_path: Path) -> None:
    a = Adjuntos(tmp_path / "adj")
    citado, suelto = (_guardar(a, n, "text/plain", b"x")["id"] for n in ("a.txt", "b.txt"))
    store = Store(tmp_path / "t.db")
    store.set("runs", "r0", {"steps": []}, None)
    paso = {"type": "tool", "input": {"file_path": f"/x/{citado}.txt"}}
    store.set("runs", "r1", {"steps": [{"type": "text"}, paso]}, None)
    assert a.limpiar(store, ahora=time.time() + mod.SIN_USAR_S + 60) == 1
    assert Path(a.meta(citado)["ruta"]).is_file()
    with pytest.raises(KeyError):
        a.meta(suelto)


@pytest.mark.parametrize(
    "antes",
    ["é", "\N{GRINNING FACE}", "%20", "f", "7", "0" * 40],
    ids=["tilde", "emoji", "porcentaje", "letra-hex", "cifra", "tramo-largo"],
)
def test_limpiar_respeta_un_id_pegado_a_otra_cosa(tmp_path: Path, antes: str) -> None:
    a = Adjuntos(tmp_path / "adj")
    citado, suelto = (_guardar(a, n, "text/plain", b"x")["id"] for n in ("a.txt", "b.txt"))
    store = Store(tmp_path / "t.db")
    store.set("runs", "r1", {"prompt": f"mira {antes}{citado}a9", "steps": []}, None)
    assert a.limpiar(store, ahora=time.time() + mod.SIN_USAR_S + 60) == 1
    assert Path(a.meta(citado)["ruta"]).is_file()
    with pytest.raises(KeyError):
        a.meta(suelto)
