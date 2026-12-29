"""El «recorrido» de `mostrar`: un proceso entero con sus capturas, guardado como un HTML
autocontenido cuyas capturas de portada no salen sueltas en ningún sitio."""

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
from navegador import png

from bandeja import bandeja, mcp_bandeja, recorrido, visuales
from bandeja.hilo import Pasos
from bandeja.store import Store
from bandeja.visuales import Visuales, VisualInvalido, validar

MALO = '<img src=x onerror=alert(1)>"&'


def _entrada(tmp: Path, pasos: int = 5, **cambios: Any) -> dict[str, Any]:
    carpeta = tmp / "trabajo"
    carpeta.mkdir(exist_ok=True)
    lista = []
    for i in range(pasos):
        png(carpeta / f"p{i}.png", i % 5, 60, 120)
        lista.append({"imagen": str(carpeta / f"p{i}.png"), "titulo": f"Paso {i}"})
    return {
        "titulo": "La primera vez",
        "para": "mirar",
        "recorrido": {"partes": [{"titulo": "En el móvil", "pasos": lista}]},
        **cambios,
    }


def _alm(tmp: Path) -> Visuales:
    return Visuales(tmp / "visuales", (tmp / "trabajo",))


@pytest.mark.parametrize(
    ("cambio", "motivo"),
    [
        ({"partes": []}, "partes"),
        ({"partes": [{"titulo": "A", "pasos": []}]}, "pasos"),
        ({"partes": [{"titulo": "A", "pasos": [{"imagen": "x.png"}]}]}, "titulo"),
        ({"partes": [{"titulo": "A\nB", "pasos": []}]}, "pasos"),
        (
            {"partes": [{"titulo": "A", "pasos": [{"imagen": "a", "titulo": "t"}] * 11}] * 3},
            "máximo es 30",
        ),
        (
            {
                "partes": [{"titulo": "A", "pasos": [{"imagen": "a", "titulo": "t"}]}],
                "resumen": {"columnas": ["a", "b"], "filas": [["solo una"]]},
            },
            "filas",
        ),
    ],
)
def test_lo_que_no_cabe_se_rechaza_diciendo_que(cambio: dict[str, Any], motivo: str) -> None:
    with pytest.raises(VisualInvalido, match=motivo):
        validar({"titulo": "x", "recorrido": cambio})


def test_una_sola_fuente() -> None:
    with pytest.raises(VisualInvalido, match="solo una"):
        validar({"titulo": "x", "ruta": "/tmp/a.png", "recorrido": {}})


def test_el_html_lleva_las_capturas_dentro_y_el_texto_escapado(tmp_path: Path) -> None:
    entrada = _entrada(tmp_path, nota=MALO)
    datos = entrada["recorrido"]
    datos["partes"][0]["titulo"] = MALO
    datos["partes"][0]["pasos"][0].update(titulo=MALO, nota=MALO)
    datos["resumen"] = {"columnas": [MALO, "b"], "filas": [[MALO, "c"]]}
    datos["cierre"] = {"titulo": MALO, "puntos": [MALO]}
    alm = _alm(tmp_path)

    ficha = alm.guardar(entrada)

    meta = alm.meta(ficha["id"])
    html = Path(meta["ruta"]).read_text("utf-8")
    assert meta["clase"] == "html"
    assert "<img src=x" not in html and "&lt;img src=x onerror=alert(1)&gt;&quot;&amp;" in html
    assert html.count('src="data:image/png;base64,') == 5
    assert str(tmp_path) not in html and "<script" not in html and "http" not in html
    assert "<i>5</i><b>Paso 4</b>" in html and html.count("<sb-firma>") == 1
    portada = ficha["recorrido"]["capturas"]
    assert (ficha["recorrido"]["pasos"], ficha["recorrido"]["partes"], len(portada)) == (5, 1, 4)
    assert [alm.meta(v)["clase"] for v in portada] == ["imagen"] * 4


@pytest.mark.parametrize("mala", ["fuera", "enlace", "svg", "texto"])
def test_una_captura_que_no_vale_no_guarda_nada(tmp_path: Path, mala: str) -> None:
    entrada = _entrada(tmp_path, 2)
    fuera = tmp_path / "fuera.png"
    png(fuera, 1, 10, 10)
    trabajo = tmp_path / "trabajo"
    (trabajo / "enlace.png").symlink_to(fuera)
    (trabajo / "d.svg").write_text("<svg/>")
    (trabajo / "t.png").write_text("no soy una imagen")
    ruta = {
        "fuera": fuera,
        "enlace": trabajo / "enlace.png",
        "svg": trabajo / "d.svg",
        "texto": trabajo / "t.png",
    }[mala]
    entrada["recorrido"]["partes"][0]["pasos"][1]["imagen"] = str(ruta)

    with pytest.raises(VisualInvalido):
        _alm(tmp_path).guardar(entrada)

    assert not list((tmp_path / "visuales").glob("*"))


def test_demasiado_peso_dice_que_se_reduzcan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(visuales, "TAMANO_MAX", recorrido._MARGEN + 2000)
    with pytest.raises(VisualInvalido, match="redúcelas"):
        _alm(tmp_path).guardar(_entrada(tmp_path))


@pytest.mark.parametrize(
    ("cabecera", "esperado"),
    [
        (b"GIF89a\x2c\x01\x58\x02", (300, 600)),
        (b"\xff\xd8\xff\xe0\x00\x04ab\xff\xc0\x00\x11\x08\x02\x58\x01\x2c\x03", (300, 600)),
        (b"RIFF0000WEBPVP8X\x0a\0\0\0\0\0\0\0\x2b\x01\0\x57\x02\0", (300, 600)),
        (b"RIFF0000WEBPVP8 0000000\x9d\x01\x2a\x2c\x01\x58\x02", (300, 600)),
        (b"RIFF0000WEBPVP8L0000\x2f\x2b\xc1\x95\x00", (300, 600)),
        (b"\xff\xd8\xff", None),
    ],
)
def test_medidas_de_cada_formato(cabecera: bytes, esperado: tuple[int, int] | None) -> None:
    assert recorrido.medidas(cabecera) == esperado


def test_sale_una_sola_carta_y_sus_capturas_no(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    entrada = _entrada(tmp_path)
    monkeypatch.setenv(visuales.ENV_DIR, str(tmp_path / "visuales"))
    monkeypatch.setenv(visuales.ENV_RAICES, json.dumps([str(tmp_path / "trabajo")]))
    respuesta = mcp_bandeja.responder(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "mostrar", "arguments": entrada},
        }
    )
    assert respuesta is not None and respuesta["result"]["isError"] is False

    pasos = Pasos(str(tmp_path))
    pasos.herramienta({"id": "t", "name": visuales.NOMBRE_COMPLETO, "input": entrada})
    pasos.resultado({"tool_use_id": "t", "content": respuesta["result"]["content"]})
    (ficha,) = bandeja.fichas_de_run("r1", {"steps": pasos.lista()})
    assert ficha["clase"] == "html"
    assert ficha["recorrido"]["pasos"] == 5 and len(ficha["recorrido"]["capturas"]) == 4

    store = Store(tmp_path / "t.db")
    at = "2099-01-01T00:00:00Z"
    store.set("runs", "r1", {"session": "s", "endedAt": at, "steps": pasos.lista()}, None)
    store.set("sessions", "s", {"scope": "demo", "lastRun": {"id": "r1", "endedAt": at}}, None)
    (carta,) = bandeja.visuales_por_juzgar(store, None)
    assert carta["recorrido"] == ficha["recorrido"]


def test_la_purga_no_se_lleva_las_capturas_antes_que_su_recorrido(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alm = _alm(tmp_path)
    entrada = _entrada(tmp_path)
    viejo = alm.guardar(entrada)
    capturas = viejo["recorrido"]["capturas"]
    # Las capturas, mucho más viejas que su HTML; y el HTML, de hace poco: ninguna se puede ir.
    ahora = time.time()
    for f in alm.carpeta.iterdir():
        horas = 100 if f.name.split(".")[0] in capturas else 1
        os.utime(f, (ahora - horas * 3600,) * 2)
    ocupado = sum(f.stat().st_size for f in alm.carpeta.iterdir())
    monkeypatch.setattr(visuales, "CUOTA_MAX", ocupado)

    with pytest.raises(VisualInvalido, match="lleno"):
        alm._hacer_sitio(1)

    assert all(alm.meta(v) for v in [viejo["id"], *capturas])


def test_un_recorrido_solo_de_conceptos_no_pasa_por_capturas(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    entrada = _entrada(tmp_path, 2)
    (uno, otro) = (Path(p["imagen"]) for p in entrada["recorrido"]["partes"][0]["pasos"])
    visuales.escribir_origen_generada(uno, "un-modelo")
    assert "origen" not in alm.guardar(entrada)  # con una captura real, no es un concepto
    visuales.escribir_origen_generada(otro, "un-modelo")
    assert alm.guardar(entrada)["origen"] == visuales.ORIGEN_GENERADA
