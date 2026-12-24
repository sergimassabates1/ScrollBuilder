"""De dónde sale cada imagen que ve el usuario: generada, captura o dibujo."""

import json
from pathlib import Path
from typing import Any

import pytest

from bandeja import hilo, mcp_bandeja, preguntas, visuales
from bandeja.visuales import Visuales, VisualInvalido, escribir_origen_generada, validar

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


@pytest.fixture
def almacen(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "trabajo").mkdir()
    monkeypatch.setenv(visuales.ENV_DIR, str(tmp_path / "vis"))
    monkeypatch.setenv(visuales.ENV_RAICES, json.dumps([str(tmp_path / "trabajo")]))
    # el registro de lo generado es de este test: no se mezcla con el de otros ni con el real
    monkeypatch.setenv(visuales.ENV_SALIDA_IMAGEN, str(tmp_path / "salida"))
    return tmp_path


def _png(almacen: Path, nombre: str = "a.png") -> Path:
    ruta = almacen / "trabajo" / nombre
    ruta.write_bytes(PNG)
    return ruta


def _llamar(nombre: str, args: Any) -> tuple[str, bool]:
    r = mcp_bandeja.responder(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": nombre, "arguments": args},
        }
    )
    assert r is not None
    return str(r["result"]["content"][0]["text"]), bool(r["result"]["isError"])


def test_validar_acepta_captura_y_dibujo_pero_no_generada() -> None:
    assert (
        validar({"ruta": "/tmp/x.png", "titulo": "T", "origen": "captura"})["origen"] == "captura"
    )
    with pytest.raises(VisualInvalido, match="generada"):
        validar({"ruta": "/tmp/x.png", "titulo": "T", "origen": "generada"})


def test_mostrar_una_imagen_sin_origen_se_rechaza_y_dice_que_poner(almacen: Path) -> None:
    texto, error = _llamar("mostrar", {"ruta": str(_png(almacen)), "titulo": "x", "para": "mirar"})
    assert error and "falta `origen`" in texto and "captura" in texto


def test_mostrar_con_origen_declarado_lo_guarda_y_lo_dice(almacen: Path) -> None:
    texto, error = _llamar(
        "mostrar", {"ruta": str(_png(almacen)), "titulo": "x", "para": "mirar", "origen": "dibujo"}
    )
    assert not error
    vid = visuales.ID_EN_RESPUESTA.search(texto).group(1)  # type: ignore[union-attr]
    assert visuales.origenes_de(texto) == {vid: ("dibujo", None)}
    assert json.loads((almacen / "vis" / f"{vid}.meta.json").read_text())["origen"] == "dibujo"


def test_una_imagen_de_imaginar_es_generada_diga_lo_que_diga_quien_la_enseña(
    almacen: Path,
) -> None:
    ruta = _png(almacen, "gen.png")
    escribir_origen_generada(ruta, "openai/gpt-image-2.5-flare")
    for extra in ({}, {"origen": "captura"}):  # sin declarar vale; declarar otra cosa no la cambia
        texto, error = _llamar(
            "mostrar", {"ruta": str(ruta), "titulo": "g", "para": "mirar", **extra}
        )
        assert not error, texto
        ((vid, (origen, modelo)),) = visuales.origenes_de(texto).items()
        assert (origen, modelo) == ("generada", "openai/gpt-image-2.5-flare"), vid


def test_el_html_y_las_url_no_piden_origen(almacen: Path) -> None:
    (almacen / "trabajo" / "d.html").write_text("<p>hola</p>")
    _, error = _llamar(
        "mostrar", {"ruta": str(almacen / "trabajo" / "d.html"), "titulo": "d", "para": "mirar"}
    )
    assert not error
    _, error = _llamar("mostrar", {"url": "https://a.example.com", "titulo": "u", "para": "mirar"})
    assert not error


def _opcion(ruta: Path, **extra: Any) -> dict[str, Any]:
    return {"label": "A", "description": "", "image": str(ruta), **extra}


def _pregunta(*opciones: dict[str, Any]) -> dict[str, Any]:
    return {
        "question": "¿Qué dirección?",
        "header": "Dirección",
        "por_que": {"tipo": "gusto", "texto": "Es de gusto."},
        "desbloquea": "Arranca el brief.",
        "si_no": "Nada se rompe: se espera.",
        "multiSelect": False,
        "options": [*opciones, {"label": "B", "description": ""}],
    }


def test_preguntar_con_imagen_sin_origen_se_rechaza(almacen: Path) -> None:
    texto, error = _llamar("preguntar", {"questions": [_pregunta(_opcion(_png(almacen)))]})
    assert error and "falta `image_origen`" in texto and "options[0]" in texto


def test_preguntar_con_imagen_generada_no_pide_origen_y_el_origen_llega_a_la_tarjeta(
    almacen: Path,
) -> None:
    ruta = _png(almacen, "g.png")
    escribir_origen_generada(ruta, "modelo-x")
    p = _pregunta(_opcion(ruta))
    texto, error = _llamar("preguntar", {"questions": [p]})
    assert not error, texto
    tarjeta = preguntas.para_web(preguntas.validar({"questions": [p]}, exigir_contexto=True))
    assert preguntas.poner_imagenes(tarjeta, texto) is True
    opcion = tarjeta[0]["options"][0]
    assert (opcion["origen"], opcion["modelo"]) == ("generada", "modelo-x")
    assert "image_origen" not in opcion


def test_preguntar_con_captura_declarada_llega_a_la_tarjeta(almacen: Path) -> None:
    p = _pregunta(_opcion(_png(almacen), image_origen="captura"))
    texto, error = _llamar("preguntar", {"questions": [p]})
    assert not error, texto
    tarjeta = preguntas.para_web(preguntas.validar({"questions": [p]}, exigir_contexto=True))
    preguntas.poner_imagenes(tarjeta, texto)
    assert tarjeta[0]["options"][0]["origen"] == "captura"


def test_origen_invalido_en_una_opcion_es_pregunta_invalida() -> None:
    p = _pregunta(_opcion(Path("/tmp/x.png"), image_origen="generada"))
    with pytest.raises(preguntas.PreguntaInvalida, match="image_origen"):
        preguntas.validar({"questions": [p]}, exigir_contexto=True)


def test_el_hilo_pone_el_origen_en_la_tarjeta_de_mostrar_y_de_imaginar() -> None:
    vid = "a" * 32
    ficha = {"clase": "imagen", "titulo": "t", "nota": ""}
    texto = f"Mostrado al usuario en la bandeja (visual {vid}): …\norigen {vid}: generada m/x"
    hilo._poner_origen(ficha, vid, texto)
    assert ficha["origen"] == "generada" and ficha["modelo"] == "m/x"
    otra = {"clase": "imagen"}
    hilo._poner_origen(otra, "b" * 32, texto)  # el origen de otra imagen no se le pega
    assert "origen" not in otra


def test_sin_origen_las_guardadas_antes_se_siguen_sirviendo(tmp_path: Path) -> None:
    trabajo = tmp_path / "trabajo"
    trabajo.mkdir()
    (trabajo / "v.png").write_bytes(PNG)
    alm = Visuales(tmp_path / "vis", [trabajo])
    meta = alm.guardar({"ruta": str(trabajo / "v.png"), "titulo": "viejo"})  # sin exigir_origen
    assert "origen" not in meta and alm.meta(meta["id"])["titulo"] == "viejo"


def test_una_copia_de_una_generada_sigue_saliendo_generada_por_su_contenido(almacen: Path) -> None:
    """Copiar, renombrar o generar con la CLI no esconde que es generada."""
    original = almacen / "trabajo" / "gen.png"
    contenido = PNG + b"unico"
    original.write_bytes(contenido)
    escribir_origen_generada(original, "openai/gpt-image-2.5-flare")
    copia = almacen / "trabajo" / "copia-sin-fichero-al-lado.png"
    copia.write_bytes(contenido)
    texto, error = _llamar(
        "mostrar", {"ruta": str(copia), "titulo": "c", "para": "mirar", "origen": "captura"}
    )
    assert not error, texto
    assert list(visuales.origenes_de(texto).values()) == [
        ("generada", "openai/gpt-image-2.5-flare")
    ]
    otra = almacen / "trabajo" / "otra.png"
    otra.write_bytes(PNG + b"distinta")  # un contenido que nadie generó
    texto, _ = _llamar(
        "mostrar", {"ruta": str(otra), "titulo": "o", "para": "mirar", "origen": "captura"}
    )
    assert list(visuales.origenes_de(texto).values()) == [("captura", None)]
