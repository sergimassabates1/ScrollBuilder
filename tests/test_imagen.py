"""Generador de imágenes concepto: interfaz, proveedores, registro y tope.

Sin red: los adaptadores de fal y OpenAI hablan con un transporte falso que guarda cada solicitud
y devuelve lo que diría la API.
"""

import base64
import json
import os
import stat
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import imagen
from bandeja.imagen import proveedores as pv
from bandeja.imagen import registro
from bandeja.imagen.catalogo import integraciones as _integraciones
from bandeja.integraciones import Integraciones

AHORA = datetime(2026, 11, 24, 10, 30, tzinfo=UTC)
PNG_MAGIA = b"\x89PNG\r\n\x1a\n"


def _png() -> bytes:
    return pv.png_bandas(16, 16, [(10, 20, 30), (200, 100, 50)])


class Transporte:
    """Guarda cada solicitud y responde en orden con lo que se le dio."""

    def __init__(self, *respuestas: pv.Respuesta) -> None:
        self.respuestas = list(respuestas)
        self.vistas: list[pv.Solicitud] = []

    def __call__(self, s: pv.Solicitud) -> pv.Respuesta:
        self.vistas.append(s)
        return self.respuestas.pop(0)


def _json(estado: int, cuerpo: Any) -> pv.Respuesta:
    return pv.Respuesta(estado, json.dumps(cuerpo).encode())


def _data_uri(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode()


# --- el falso y el PNG -------------------------------------------------------------------------


def test_png_bandas_es_un_png_valido_del_tamano_pedido() -> None:
    png = pv.png_bandas(32, 24, [(1, 2, 3)])
    assert png.startswith(PNG_MAGIA)
    assert int.from_bytes(png[16:20]) == 32 and int.from_bytes(png[20:24]) == 24


def test_el_falso_genera_n_imagenes_distintas_y_no_cuesta() -> None:
    p = pv.Falso()
    pet = pv.Peticion(prompt="una casa", n=3, calidad="media", ancho=64, alto=64)
    imgs = p.generar(pet)
    assert len(imgs) == 3 and all(i.startswith(PNG_MAGIA) for i in imgs)
    assert len(set(imgs)) == 3
    assert p.estimar_usd(pet) == 0.0
    p.probar()  # no falla


# --- fal ---------------------------------------------------------------------------------------


def test_fal_gpt_texto_a_imagen() -> None:
    t = Transporte(_json(200, {"images": [{"url": _data_uri(_png())}, {"url": _data_uri(_png())}]}))
    p = pv.crear("fal", "fal-key-1234", "openai/gpt-image-2.5/flare", enviar=t)
    imgs = p.generar(pv.Peticion(prompt="hola", n=2, calidad="alta", ancho=1024, alto=1536))
    assert len(imgs) == 2 and imgs[0] == _png()
    (s,) = t.vistas
    assert s.metodo == "POST"
    assert s.url == "https://fal.run/openai/gpt-image-2.5/flare/text-to-image"
    assert s.cabeceras["Authorization"] == "Key fal-key-1234"
    cuerpo = json.loads(s.cuerpo or b"")
    assert cuerpo["prompt"] == "hola" and cuerpo["num_images"] == 2
    assert cuerpo["image_size"] == {"width": 1024, "height": 1536}
    assert cuerpo["quality"] == "high" and cuerpo["output_format"] == "png"
    assert "image_urls" not in cuerpo


def test_fal_gpt_con_referencias_usa_edit(tmp_path: Path) -> None:
    ref = tmp_path / "ref.png"
    ref.write_bytes(_png())
    t = Transporte(_json(200, {"images": [{"url": _data_uri(_png())}]}))
    p = pv.crear("fal", "k", "openai/gpt-image-2.5/flare", enviar=t)
    p.generar(pv.Peticion(prompt="más rojo", referencias=(ref,), calidad="media"))
    (s,) = t.vistas
    assert s.url == "https://fal.run/openai/gpt-image-2.5/flare/edit"
    cuerpo = json.loads(s.cuerpo or b"")
    assert cuerpo["image_urls"] == [_data_uri(_png())]
    assert cuerpo["quality"] == "medium"


def test_fal_nano_banana_usa_aspect_ratio_y_resolucion(tmp_path: Path) -> None:
    ref = tmp_path / "r.jpg"
    ref.write_bytes(b"\xff\xd8\xff\xe0jpeg")
    t = Transporte(
        _json(200, {"images": [{"url": _data_uri(_png())}], "description": ""}),
        _json(200, {"images": [{"url": _data_uri(_png())}], "description": ""}),
    )
    p = pv.crear("fal", "k", "google/nano-banana-2.1", enviar=t)
    p.generar(pv.Peticion(prompt="x", calidad="alta", ancho=1536, alto=1024))
    p.generar(pv.Peticion(prompt="x", referencias=(ref,), ancho=1024, alto=1024))
    a, b = t.vistas
    assert a.url == "https://fal.run/google/nano-banana-2.1"
    assert b.url == "https://fal.run/google/nano-banana-2.1/edit"
    ca, cb = json.loads(a.cuerpo or b""), json.loads(b.cuerpo or b"")
    assert ca["aspect_ratio"] == "3:2" and ca["resolution"] == "2K"
    assert cb["aspect_ratio"] == "1:1" and cb["resolution"] == "1K"
    assert cb["image_urls"][0].startswith("data:image/jpeg;base64,")


def test_fal_descarga_una_url_https_sin_mandar_la_clave() -> None:
    t = Transporte(
        _json(200, {"images": [{"url": "https://v3.fal.media/files/x.png"}]}),
        pv.Respuesta(200, _png()),
    )
    p = pv.crear("fal", "secreta", "openai/gpt-image-2.5/flare", enviar=t)
    assert p.generar(pv.Peticion(prompt="x")) == [_png()]
    descarga = t.vistas[1]
    assert descarga.metodo == "GET" and descarga.url == "https://v3.fal.media/files/x.png"
    assert "Authorization" not in descarga.cabeceras


def test_fal_no_descarga_lo_que_no_es_https() -> None:
    t = Transporte(_json(200, {"images": [{"url": "http://169.254.169.254/x.png"}]}))
    p = pv.crear("fal", "k", "openai/gpt-image-2.5/flare", enviar=t)
    with pytest.raises(pv.ErrorProveedor, match="https"):
        p.generar(pv.Peticion(prompt="x"))


def test_fal_error_http_legible_y_sin_la_clave() -> None:
    t = Transporte(_json(401, {"detail": "Invalid key secreta-xyz"}))
    p = pv.crear("fal", "secreta-xyz", "openai/gpt-image-2.5/flare", enviar=t)
    with pytest.raises(pv.ErrorProveedor) as exc:
        p.generar(pv.Peticion(prompt="x"))
    assert "401" in str(exc.value) and "secreta-xyz" not in str(exc.value)


def test_fal_respuesta_que_no_es_png_es_un_error() -> None:
    t = Transporte(_json(200, {"images": [{"url": "data:image/png;base64," + "aGk="}]}))
    p = pv.crear("fal", "k", "openai/gpt-image-2.5/flare", enviar=t)
    with pytest.raises(pv.ErrorProveedor, match="PNG"):
        p.generar(pv.Peticion(prompt="x"))


def test_fal_probar_consulta_el_precio_sin_generar() -> None:
    t = Transporte(_json(200, {"prices": [], "next_cursor": None, "has_more": False}))
    pv.crear("fal", "k", "google/nano-banana-2.1", enviar=t).probar()
    (s,) = t.vistas
    assert s.metodo == "GET"
    assert s.url == "https://api.fal.ai/v1/models/pricing?endpoint_id=google/nano-banana-2.1"
    assert s.cabeceras["Authorization"] == "Key k"
    with pytest.raises(pv.ErrorProveedor, match="401"):
        pv.crear("fal", "k", None, enviar=Transporte(_json(401, {}))).probar()


# --- OpenAI ------------------------------------------------------------------------------------


def test_openai_generations_en_json() -> None:
    b64 = base64.b64encode(_png()).decode()
    t = Transporte(_json(200, {"data": [{"b64_json": b64}]}))
    p = pv.crear("openai", "sk-abc", None, enviar=t)
    assert p.modelo == "gpt-image-2.5-flare"
    assert p.generar(pv.Peticion(prompt="hola", ancho=1536, alto=1024)) == [_png()]
    (s,) = t.vistas
    assert s.url == "https://api.openai.com/v1/images/generations"
    assert s.cabeceras["Authorization"] == "Bearer sk-abc"
    cuerpo = json.loads(s.cuerpo or b"")
    assert cuerpo == {
        "model": "gpt-image-2.5-flare",
        "prompt": "hola",
        "n": 1,
        "size": "1536x1024",
        "quality": "medium",
        "output_format": "png",
    }


def test_openai_edits_en_multipart_con_image_corchetes(tmp_path: Path) -> None:
    ref1, ref2 = tmp_path / "a.png", tmp_path / "b.webp"
    ref1.write_bytes(_png())
    ref2.write_bytes(b"RIFFxxxxWEBP")
    b64 = base64.b64encode(_png()).decode()
    t = Transporte(_json(200, {"data": [{"b64_json": b64}, {"b64_json": b64}]}))
    p = pv.crear("openai", "sk", "gpt-image-2.5-sunburst", enviar=t)
    assert len(p.generar(pv.Peticion(prompt="edita", referencias=(ref1, ref2), n=2))) == 2
    (s,) = t.vistas
    assert s.url == "https://api.openai.com/v1/images/edits"
    tipo = s.cabeceras["Content-Type"]
    assert tipo.startswith("multipart/form-data; boundary=")
    cuerpo = s.cuerpo or b""
    assert cuerpo.count(b'name="image[]"') == 2
    assert b'filename="b.webp"' in cuerpo and b"Content-Type: image/webp" in cuerpo
    assert b'name="model"\r\n\r\ngpt-image-2.5-sunburst' in cuerpo
    assert b'name="n"\r\n\r\n2' in cuerpo
    assert _png() in cuerpo


def test_openai_error_con_su_mensaje() -> None:
    t = Transporte(_json(400, {"error": {"message": "Your prompt was rejected"}}))
    with pytest.raises(pv.ErrorProveedor, match="rejected"):
        pv.crear("openai", "sk", None, enviar=t).generar(pv.Peticion(prompt="x"))


def test_openai_probar_lee_el_modelo() -> None:
    t = Transporte(_json(200, {"id": "gpt-image-2.5-flare"}))
    pv.crear("openai", "sk", None, enviar=t).probar()
    assert t.vistas[0].url == "https://api.openai.com/v1/models/gpt-image-2.5-flare"
    assert t.vistas[0].metodo == "GET"


def test_crear_rechaza_proveedor_o_modelo_desconocido() -> None:
    with pytest.raises(KeyError):
        pv.crear("midjourney", "k", None)
    with pytest.raises(ValueError, match="modelo"):
        pv.crear("fal", "k", "fal-ai/flux/dev")
    with pytest.raises(ValueError, match="clave"):
        pv.crear("openai", "", None)


def test_estimaciones_crecen_con_n_calidad_tamano_y_referencias(tmp_path: Path) -> None:
    ref = tmp_path / "r.png"
    ref.write_bytes(_png())
    for nombre in ("openrouter", "fal", "openai"):
        # Muse (el defecto de openrouter) es de precio fijo: aquí se mide el GPT, que escala.
        p = pv.crear(nombre, "k", "openai/gpt-image-2.5" if nombre == "openrouter" else None)
        base = p.estimar_usd(pv.Peticion(prompt="x"))
        assert base > 0
        assert p.estimar_usd(pv.Peticion(prompt="x", n=2)) > base
        assert p.estimar_usd(pv.Peticion(prompt="x", calidad="alta")) > base
        assert p.estimar_usd(pv.Peticion(prompt="x", ancho=1536, alto=1536)) > base
        assert p.estimar_usd(pv.Peticion(prompt="x", referencias=(ref,))) > base


# --- generar: ficheros, metadatos, registro y tope ---------------------------------------------


@pytest.fixture
def integ(tmp_path: Path) -> Integraciones:
    return _integraciones(tmp_path / "cfg" / "integraciones.json")


def test_generar_escribe_pngs_con_metadatos_y_registra(tmp_path: Path) -> None:
    salida, data = tmp_path / "salida", tmp_path / "datos"
    res = imagen.generar(
        "una casa junto al lago",
        n=2,
        calidad="alta",
        tamano="512x512",
        empresa="mi-proyecto",
        salida=salida,
        proveedor=pv.Falso(),
        registro_dir=data,
        ahora=AHORA,
    )
    assert len(res) == 2
    for r in res:
        assert r.ruta.parent == salida and r.ruta.suffix == ".png"
        assert r.ruta.read_bytes().startswith(PNG_MAGIA)
        assert r.proveedor == "falso" and r.modelo == "bandas"
        assert r.prompt == "una casa junto al lago" and r.referencias == ()
        assert r.segundos >= 0 and r.coste_usd == 0.0
        meta = json.loads(r.ruta.with_suffix(".json").read_text("utf-8"))
        assert meta["prompt"] == r.prompt and meta["empresa"] == "mi-proyecto"
        assert meta["calidad"] == "alta" and meta["tamano"] == "512x512"
    lineas = registro.leer_mes(data, AHORA)
    assert len(lineas) == 1
    (linea,) = lineas
    assert linea["proveedor"] == "falso" and linea["ok"] is True and linea["n"] == 2
    assert linea["empresa"] == "mi-proyecto" and linea["costeUsd"] == 0.0
    assert (data / "2026-11.jsonl").is_file()


@pytest.mark.parametrize(
    ("kw", "fragmento"),
    [
        ({"prompt": "  "}, "prompt"),
        ({"n": 0}, "n"),
        ({"n": 5}, "n"),
        ({"calidad": "ultra"}, "calidad"),
        ({"tamano": "grande"}, "tamano"),
        ({"tamano": "1000x1000"}, "16"),
        ({"tamano": "4096x4096"}, "3840"),
        ({"referencias": [Path("/no/existe.png")]}, "no existe"),
    ],
)
def test_generar_valida_la_peticion(tmp_path: Path, kw: dict[str, Any], fragmento: str) -> None:
    args: dict[str, Any] = {"prompt": "x", **kw}
    with pytest.raises(imagen.PeticionInvalida, match=fragmento):
        imagen.generar(
            args.pop("prompt"), proveedor=pv.Falso(), registro_dir=tmp_path, salida=tmp_path, **args
        )
    assert not registro.ruta(tmp_path, datetime.now(UTC)).exists()


def test_generar_rechaza_referencias_que_no_son_imagen(tmp_path: Path) -> None:
    txt = tmp_path / "notas.txt"
    txt.write_text("x")
    with pytest.raises(imagen.PeticionInvalida, match="imagen"):
        imagen.generar("x", [txt], proveedor=pv.Falso(), registro_dir=tmp_path, salida=tmp_path)


def test_sin_proveedor_activo_error_claro(tmp_path: Path, integ: Integraciones) -> None:
    with pytest.raises(imagen.SinProveedor, match="Integraciones"):
        imagen.generar("x", integraciones=integ, registro_dir=tmp_path, salida=tmp_path)


class Contado(pv.Falso):
    """Un falso que dice costar 1 USD por imagen y cuenta las llamadas."""

    nombre = "fal"
    modelo = "openai/gpt-image-2.5/flare"

    def __init__(self) -> None:
        self.llamadas = 0

    def estimar_usd(self, pet: pv.Peticion) -> float:
        return 1.0 * pet.n

    def generar(self, pet: pv.Peticion) -> list[bytes]:
        self.llamadas += 1
        return super().generar(pet)


def test_tope_mensual_duro_no_llama(tmp_path: Path, integ: Integraciones) -> None:
    integ.guardar("fal", {"clave": "k", "activo": True, "topeEur": 2}, AHORA)
    p = Contado()
    kw: dict[str, Any] = {"proveedor": p, "integraciones": integ, "registro_dir": tmp_path}
    kw |= {"salida": tmp_path / "s", "ahora": AHORA}
    imagen.generar("x", **kw)  # 0,95 €: cabe
    with pytest.raises(imagen.TopeAlcanzado) as exc:
        imagen.generar("x", n=2, **kw)  # 0,95 + 1,90 > 2
    assert p.llamadas == 1
    assert "2,00 €" in str(exc.value) and "Integraciones" in str(exc.value)
    # Otro mes, el contador vuelve a cero.
    diciembre = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    imagen.generar("x", n=2, **{**kw, "ahora": diciembre})
    assert p.llamadas == 2


def test_tope_lee_el_gasto_de_ese_proveedor_solo(tmp_path: Path, integ: Integraciones) -> None:
    integ.guardar("fal", {"clave": "k", "activo": True, "topeEur": 1}, AHORA)
    registro.anotar(tmp_path, {"proveedor": "openai", "costeUsd": 50.0, "ok": True}, AHORA)
    imagen.generar(
        "x",
        proveedor=Contado(),
        integraciones=integ,
        registro_dir=tmp_path,
        salida=tmp_path,
        ahora=AHORA,
    )


class Roto(pv.Falso):
    nombre = "openai"
    modelo = "gpt-image-2.5-flare"

    def generar(self, pet: pv.Peticion) -> list[bytes]:
        raise pv.ErrorProveedor("openai respondió 500: caído")


def test_error_del_proveedor_se_registra_sin_coste(tmp_path: Path) -> None:
    with pytest.raises(pv.ErrorProveedor, match="caído"):
        imagen.generar("x", proveedor=Roto(), registro_dir=tmp_path, salida=tmp_path, ahora=AHORA)
    (linea,) = registro.leer_mes(tmp_path, AHORA)
    assert linea["ok"] is False and linea["costeUsd"] == 0.0 and "caído" in linea["error"]


def test_generar_con_el_activo_de_integraciones(
    tmp_path: Path, integ: Integraciones, monkeypatch: pytest.MonkeyPatch
) -> None:
    integ.guardar("openai", {"clave": "sk-secreta", "activo": True}, AHORA)
    vistos: list[tuple[str, str, str | None]] = []

    def crear(nombre: str, clave: str, modelo: str | None, **_: Any) -> pv.Proveedor:
        vistos.append((nombre, clave, modelo))
        return pv.Falso()

    monkeypatch.setattr(pv, "crear", crear)
    imagen.generar("x", integraciones=integ, registro_dir=tmp_path, salida=tmp_path, ahora=AHORA)
    assert vistos == [("openai", "sk-secreta", "gpt-image-2.5-flare")]
    texto = registro.ruta(tmp_path, AHORA).read_text("utf-8")
    assert "sk-secreta" not in texto


def test_registro_suma_el_gasto_del_mes_por_proveedor(tmp_path: Path) -> None:
    registro.anotar(tmp_path, {"proveedor": "fal", "costeUsd": 0.5, "ok": True}, AHORA)
    registro.anotar(tmp_path, {"proveedor": "fal", "costeUsd": 0.25, "ok": True}, AHORA)
    registro.anotar(tmp_path, {"proveedor": "openai", "costeUsd": 1.0, "ok": True}, AHORA)
    registro.ruta(tmp_path, AHORA).open("a").write("no es json\n")  # una línea rota no tumba nada
    gasto = registro.gasto_mes(tmp_path, AHORA)
    assert gasto["fal"] == {"usd": 0.75, "llamadas": 2}
    assert gasto["openai"] == {"usd": 1.0, "llamadas": 1}


def test_la_salida_por_defecto_va_a_tmp() -> None:
    assert str(imagen.SALIDA_POR_DEFECTO).startswith("/tmp/")


def test_los_ficheros_de_salida_son_solo_del_usuario(tmp_path: Path) -> None:
    (r,) = imagen.generar("x", proveedor=pv.Falso(), registro_dir=tmp_path, salida=tmp_path / "s")
    assert stat.S_IMODE(os.stat(r.ruta).st_mode) == 0o600


# --- OpenRouter (proveedor por defecto) ---------------------------------------------------------


def _or(*imgs: bytes, coste: float | None = 0.013) -> pv.Respuesta:
    usage: dict[str, Any] = {"prompt_tokens": 0, "completion_tokens": 10, "total_tokens": 10}
    usage["cost"] = coste
    data = [{"b64_json": base64.b64encode(i).decode(), "media_type": "image/png"} for i in imgs]
    return _json(200, {"created": 1, "data": data, "usage": usage})


def test_openrouter_es_el_primero_y_su_defecto_es_muse_image_2() -> None:
    assert next(iter(pv.MODELOS)) == "openrouter"
    assert pv.modelo_por_defecto("openrouter") == "meta/muse-image-2"
    assert pv.MODELOS["openrouter"]["meta/muse-image-2"].respaldo == "openai/gpt-image-2.5"


def test_openrouter_borrador_en_media_con_flare() -> None:
    t = Transporte(_or(_png(), _png()))
    p = pv.crear("openrouter", "sk-or-1", "openai/gpt-image-2.5", enviar=t)
    pet = pv.Peticion(prompt="hola", n=2, ancho=1536, alto=1024)
    assert p.generar(pet) == [_png(), _png()]
    assert p.modelo_para(pet) == "openai/gpt-image-2.5-flare"
    (s,) = t.vistas
    assert s.metodo == "POST" and s.url == "https://openrouter.ai/api/v1/images"
    assert s.cabeceras["Authorization"] == "Bearer sk-or-1"
    cuerpo = json.loads(s.cuerpo or b"")
    assert cuerpo == {
        "model": "openai/gpt-image-2.5-flare",
        "prompt": "hola",
        "n": 2,
        "quality": "low",
        "size": "1536x1024",
        "output_format": "png",
        "response_format": "b64_json",
    }
    assert p.ultimo_coste_usd == 0.013  # el coste real que da OpenRouter


def test_openrouter_final_en_alta_con_sunburst_y_referencias(tmp_path: Path) -> None:
    ref = tmp_path / "r.png"
    ref.write_bytes(_png())
    t = Transporte(_or(_png(), coste=None))
    p = pv.crear("openrouter", "sk", "openai/gpt-image-2.5", enviar=t)
    pet = pv.Peticion(prompt="edita", referencias=(ref,), calidad="alta")
    p.generar(pet)
    assert p.modelo_para(pet) == "openai/gpt-image-2.5-sunburst"
    cuerpo = json.loads(t.vistas[0].cuerpo or b"")
    assert cuerpo["model"] == "openai/gpt-image-2.5-sunburst" and cuerpo["quality"] == "high"
    assert cuerpo["input_references"] == [
        {"type": "image_url", "image_url": {"url": _data_uri(_png())}}
    ]
    assert p.ultimo_coste_usd is None  # sin coste en la respuesta: se usa la estimación


def test_openrouter_nano_banana_una_por_llamada_y_suma_el_coste() -> None:
    t = Transporte(_or(_png(), coste=0.034), _or(_png(), coste=0.034))
    p = pv.crear("openrouter", "sk", "google/gemini-nano-banana-2.1", enviar=t)
    assert len(p.generar(pv.Peticion(prompt="figura", n=2, calidad="alta"))) == 2
    assert len(t.vistas) == 2  # el modelo solo admite n=1
    cuerpo = json.loads(t.vistas[0].cuerpo or b"")
    assert cuerpo["model"] == "google/gemini-nano-banana-2.1" and cuerpo["n"] == 1
    assert cuerpo["aspect_ratio"] == "1:1" and cuerpo["resolution"] == "2K"
    assert "size" not in cuerpo and "quality" not in cuerpo
    assert p.ultimo_coste_usd == pytest.approx(0.068)


def test_openrouter_muse_una_llamada_con_n_y_solo_proporcion() -> None:
    t = Transporte(_or(_png(), _png(), coste=0.02))
    p = pv.crear("openrouter", "sk", "meta/muse-image-2", enviar=t)
    pet = pv.Peticion(prompt="casa", n=2, calidad="alta", ancho=1536, alto=1024)
    assert len(p.generar(pet)) == 2
    assert len(t.vistas) == 1  # admite n hasta 10
    cuerpo = json.loads(t.vistas[0].cuerpo or b"")
    assert cuerpo["model"] == "meta/muse-image-2" and cuerpo["n"] == 2
    assert cuerpo["aspect_ratio"] == "3:2"
    assert not {"size", "quality", "resolution"} & set(cuerpo)
    assert p.estimar_usd(pet) == pytest.approx(0.02)  # precio fijo, sin escalar por megapíxeles


def test_openrouter_gpt_26_usa_su_propio_borrador_y_final() -> None:
    p = pv.crear("openrouter", "sk", "openai/gpt-image-2.6", enviar=Transporte())
    assert p.modelo_para(pv.Peticion(prompt="x")) == "openai/gpt-image-2.6-flare"
    assert p.modelo_para(pv.Peticion(prompt="x", calidad="alta")) == "openai/gpt-image-2.6-sunburst"


def test_openrouter_muse_edita_con_referencias_y_no_las_cobra(tmp_path: Path) -> None:
    ref = tmp_path / "r.png"
    ref.write_bytes(_png())
    t = Transporte(_or(_png()))
    p = pv.crear("openrouter", "sk", "meta/muse-image-2", enviar=t)
    pet = pv.Peticion(prompt="cambia el botón", referencias=(ref,))
    p.generar(pet)
    cuerpo = json.loads(t.vistas[0].cuerpo or b"")
    assert cuerpo["input_references"] == [
        {"type": "image_url", "image_url": {"url": _data_uri(_png())}}
    ]
    assert p.estimar_usd(pet) == pytest.approx(0.01)


def test_openrouter_gpt_26_estima_por_encima_del_coste_real() -> None:
    p = pv.crear("openrouter", "sk", "openai/gpt-image-2.6", enviar=Transporte())
    grande = {"ancho": 1536, "alto": 1024}
    # Precios a 1536x1024: 0,0203 (borrador) y 0,0416 (final).
    assert p.estimar_usd(pv.Peticion(prompt="x", **grande)) > 0.0203
    assert p.estimar_usd(pv.Peticion(prompt="x", calidad="alta", **grande)) > 0.0416


def test_openrouter_probar_lee_la_clave() -> None:
    t = Transporte(_json(200, {"data": {"label": "x"}}))
    credito = pv.crear("openrouter", "sk", None, enviar=t).probar()
    assert t.vistas[0].metodo == "GET" and t.vistas[0].url == "https://openrouter.ai/api/v1/key"
    assert credito == {"limiteUsd": None, "restanteUsd": None, "usadoUsd": None}  # sin límite
    with pytest.raises(pv.ErrorProveedor, match="401"):
        pv.crear("openrouter", "sk", None, enviar=Transporte(_json(401, {}))).probar()


def test_openrouter_probar_da_el_credito_de_la_clave() -> None:
    """El límite de la clave, lo que le queda y lo usado (lo que dé la API, en dólares)."""
    ficha = {"limit": 30, "limit_remaining": 29.83, "usage": 0.17, "label": "sk-or-v1-…"}
    t = Transporte(_json(200, {"data": ficha}))
    credito = pv.crear("openrouter", "sk", None, enviar=t).probar()
    assert credito == {"limiteUsd": 30.0, "restanteUsd": 29.83, "usadoUsd": 0.17}
    raro = Transporte(_json(200, {"data": {"limit": "30", "limit_remaining": True}}))
    assert pv.crear("openrouter", "sk", None, enviar=raro).probar() == {
        "limiteUsd": None,
        "restanteUsd": None,
        "usadoUsd": None,
    }
    assert pv.crear("openrouter", "sk", None, enviar=Transporte(_json(200, [1]))).probar() is None


def test_el_registro_usa_el_coste_real_y_el_modelo_usado(tmp_path: Path) -> None:
    t = Transporte(_or(_png(), coste=0.02))
    p = pv.crear("openrouter", "sk", "openai/gpt-image-2.5", enviar=t)
    (r,) = imagen.generar(
        "x", calidad="alta", proveedor=p, registro_dir=tmp_path, salida=tmp_path / "s"
    )
    assert r.modelo == "openai/gpt-image-2.5-sunburst" and r.coste_usd == 0.02
    (linea,) = registro.leer_mes(tmp_path, datetime.now(UTC))
    assert linea["costeUsd"] == 0.02 and linea["modelo"] == "openai/gpt-image-2.5-sunburst"
    assert linea["costeEstimadoUsd"] > 0


# --- fallos después de cobrar -------------------------------------------


def _fallo(tmp_path: Path, p: pv.Proveedor, **kw: Any) -> dict[str, Any]:
    with pytest.raises(pv.ErrorProveedor):
        imagen.generar(
            "x", proveedor=p, registro_dir=tmp_path, salida=tmp_path / "s", ahora=AHORA, **kw
        )
    (linea,) = registro.leer_mes(tmp_path, AHORA)
    assert linea["ok"] is False
    return linea


def test_un_4xx_no_cobra_y_cuenta_cero(tmp_path: Path) -> None:
    t = Transporte(_json(400, {"error": {"message": "prompt rechazado"}}))
    linea = _fallo(tmp_path, pv.crear("openrouter", "sk", None, enviar=t))
    assert linea["costeUsd"] == 0.0


def test_la_segunda_tanda_de_nano_banana_falla_y_cuenta_la_primera(tmp_path: Path) -> None:
    t = Transporte(_or(_png(), coste=0.034), _json(429, {"error": {"message": "rate"}}))
    p = pv.crear("openrouter", "sk", "google/gemini-nano-banana-2.1", enviar=t)
    linea = _fallo(tmp_path, p, n=2)
    assert linea["costeUsd"] == pytest.approx(0.034)


def test_un_png_roto_tras_cobrar_cuenta_el_coste_real(tmp_path: Path) -> None:
    t = Transporte(_or(b"no es un png", coste=0.013))
    linea = _fallo(tmp_path, pv.crear("openrouter", "sk", None, enviar=t))
    assert linea["costeUsd"] == pytest.approx(0.013)


def test_un_base64_roto_sin_coste_conocido_cuenta_la_estimacion(tmp_path: Path) -> None:
    roto = _json(200, {"data": [{"b64_json": "@@no-es-base64@@"}]})
    p = pv.crear("openai", "sk", None, enviar=Transporte(roto))
    linea = _fallo(tmp_path, p)
    assert linea["costeUsd"] == linea["costeEstimadoUsd"] > 0


def test_fal_sin_poder_bajar_la_imagen_cuenta_la_estimacion(tmp_path: Path) -> None:
    t = Transporte(
        _json(200, {"images": [{"url": "https://cdn.fal.media/x.png"}]}), pv.Respuesta(500, b"")
    )
    linea = _fallo(tmp_path, pv.crear("fal", "k", None, enviar=t))
    assert linea["costeUsd"] == linea["costeEstimadoUsd"] > 0


def test_un_timeout_puede_haber_cobrado_y_cuenta_la_estimacion(tmp_path: Path) -> None:
    import socket

    with socket.socket() as srv:  # acepta la conexión (backlog) y nunca contesta
        srv.bind(("127.0.0.1", 0))
        srv.listen(1)
        url = f"http://127.0.0.1:{srv.getsockname()[1]}/v1/images"
        with pytest.raises(pv.ErrorProveedor) as exc:
            pv.enviar_urllib(pv.Solicitud("POST", url, {}, b"{}", timeout=0.3))
    assert exc.value.cobrado is True and exc.value.coste_usd is None

    def caido(s: pv.Solicitud) -> pv.Respuesta:
        raise exc.value

    linea = _fallo(tmp_path, pv.crear("openrouter", "sk", None, enviar=caido))
    assert linea["costeUsd"] == linea["costeEstimadoUsd"] > 0


def test_sin_conexion_no_llega_a_cobrar() -> None:
    import socket

    with socket.socket() as s:  # un puerto libre y cerrado: conexión rechazada
        s.bind(("127.0.0.1", 0))
        puerto = s.getsockname()[1]
    with pytest.raises(pv.ErrorProveedor) as exc:
        pv.enviar_urllib(pv.Solicitud("GET", f"http://127.0.0.1:{puerto}/", timeout=2))
    assert exc.value.cobrado is False


# --- redirecciones sin la clave -----------------------------------------


def _servidor(rutas: dict[str, tuple[int, str | None]]) -> tuple[Any, str, list[dict[str, str]]]:
    """Un HTTP local: ruta → (estado, Location). Guarda las cabeceras de cada petición."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    vistas: list[dict[str, str]] = []

    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            vistas.append({"ruta": self.path, **{k.lower(): v for k, v in self.headers.items()}})
            estado, destino = rutas.get(self.path, (404, None))
            self.send_response(estado)
            if destino:
                self.send_header("Location", destino)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a: Any) -> None:
            return None

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}", vistas


def test_una_redireccion_a_otro_origen_no_lleva_la_clave() -> None:
    otro, url_otro, vistas_otro = _servidor({"/x": (200, None)})
    srv, url, vistas = _servidor({"/a": (302, "/b"), "/b": (302, f"{url_otro}/x")})
    try:
        cab = {"Authorization": "Bearer sk-secreta", "X-Api-Key": "sk-secreta"}
        r = pv.enviar_urllib(pv.Solicitud("GET", f"{url}/a", cab, timeout=5))
    finally:
        srv.shutdown()
        otro.shutdown()
    assert r.estado == 200
    # en el mismo origen sigue (la API la necesita); en otro, ni la clave ni la de la API
    assert [v["ruta"] for v in vistas] == ["/a", "/b"]
    assert all(v.get("authorization") == "Bearer sk-secreta" for v in vistas)
    (fuera,) = vistas_otro
    assert "authorization" not in fuera and "x-api-key" not in fuera


# --- tandas en paralelo ---------------------------------------------------------------


def test_el_falso_admite_un_retardo_inyectado() -> None:
    import time

    p = pv.Falso(retardo_s=0.2)
    t0 = time.monotonic()
    p.generar(pv.Peticion(prompt="x", ancho=64, alto=64))
    assert time.monotonic() - t0 >= 0.2


def test_tanda_de_tres_prompts_va_en_paralelo_y_en_orden(tmp_path: Path) -> None:
    import time

    prompts = ["piedra", "pergamino", "terminal"]
    t0 = time.monotonic()
    tanda = imagen.generar_tanda(
        prompts,
        tamano="256x256",
        proveedor=pv.Falso(retardo_s=1.0),
        registro_dir=tmp_path / "datos",
        salida=tmp_path / "s",
        ahora=AHORA,
    )
    pared = time.monotonic() - t0
    assert pared < 2.0, f"3 prompts de 1 s tardaron {pared:.2f} s: no van en paralelo"
    assert [rs[0].prompt for rs in tanda.resultados] == prompts
    assert tanda.errores == [None, None, None]
    assert 1.0 <= tanda.segundos < 2.0
    assert all(rs[0].segundos >= 1.0 for rs in tanda.resultados)
    assert len(registro.leer_mes(tmp_path / "datos", AHORA)) == 3  # una línea por llamada


def test_tanda_comprueba_el_tope_con_toda_la_tanda_antes_de_lanzar(
    tmp_path: Path, integ: Integraciones
) -> None:
    integ.guardar("fal", {"clave": "k", "activo": True, "topeEur": 2}, AHORA)
    llamadas: list[str] = []

    class Caro(pv.Falso):
        nombre = "fal"

        def estimar_usd(self, pet: pv.Peticion) -> float:
            return 1.0  # 0,95 € cada una: 2 caben, 3 no

        def generar(self, pet: pv.Peticion) -> list[bytes]:
            llamadas.append(pet.prompt)
            return super().generar(pet)

    kw: dict[str, Any] = {"proveedor": Caro(), "integraciones": integ, "registro_dir": tmp_path}
    with pytest.raises(imagen.TopeAlcanzado):
        imagen.generar_tanda(["a", "b", "c"], salida=tmp_path / "s", ahora=AHORA, **kw)
    assert llamadas == []  # ni una: se juzga la tanda entera
    imagen.generar_tanda(["a", "b"], salida=tmp_path / "s", ahora=AHORA, **kw)
    assert sorted(llamadas) == ["a", "b"]


def test_tanda_con_un_prompt_caido_devuelve_las_demas(tmp_path: Path) -> None:
    class MedioCaido(pv.Falso):
        def generar(self, pet: pv.Peticion) -> list[bytes]:
            if pet.prompt == "roto":
                raise pv.ErrorProveedor("contenido rechazado")
            return super().generar(pet)

    tanda = imagen.generar_tanda(
        ["bien", "roto", "también"],
        tamano="256x256",
        proveedor=MedioCaido(),
        registro_dir=tmp_path,
        salida=tmp_path / "s",
        ahora=AHORA,
    )
    assert [len(rs) for rs in tanda.resultados] == [1, 0, 1]
    assert tanda.errores[0] is None and tanda.errores[2] is None
    assert "rechazado" in str(tanda.errores[1])


def test_tanda_toda_caida_es_un_error(tmp_path: Path) -> None:
    with pytest.raises(pv.ErrorProveedor, match="caído"):
        imagen.generar_tanda(["a", "b"], proveedor=Roto(), registro_dir=tmp_path, salida=tmp_path)


@pytest.mark.parametrize(
    ("prompts", "n", "fragmento"),
    [([], 1, "prompts"), (["a"] * 5, 1, "prompts"), (["a", "b", "c"], 2, "4")],
)
def test_tanda_valida_cuantas(tmp_path: Path, prompts: list[str], n: int, fragmento: str) -> None:
    with pytest.raises(imagen.PeticionInvalida, match=fragmento):
        imagen.generar_tanda(
            prompts, n=n, proveedor=pv.Falso(), registro_dir=tmp_path, salida=tmp_path
        )


def test_la_calidad_por_defecto_es_el_borrador() -> None:
    import inspect

    for fn in (imagen.generar, imagen.generar_tanda):
        assert inspect.signature(fn).parameters["calidad"].default == "media"


# --- respaldo del GPT: FLUX 3.1 ---------------------------------------


def test_openrouter_cae_a_flux_si_gpt_falla_sin_cobrar() -> None:
    t = Transporte(_json(503, {"error": {"message": "sin capacidad"}}), _or(_png(), coste=0.0075))
    p = pv.crear("openrouter", "sk", "openai/gpt-image-2.5", enviar=t)
    assert p.generar(pv.Peticion(prompt="hola", ancho=1536, alto=1024)) == [_png()]
    primero, segundo = (json.loads(s.cuerpo or b"") for s in t.vistas)
    assert primero["model"] == "openai/gpt-image-2.5-flare" and primero["quality"] == "low"
    assert segundo["model"] == "black-forest-labs/flux-3-1-image"
    assert segundo["quality"] == "low" and segundo["resolution"] == "1K"
    assert segundo["aspect_ratio"] == "3:2" and segundo["n"] == 1
    assert getattr(p, "ultimo_modelo", None) == "black-forest-labs/flux-3-1-image"
    assert p.ultimo_coste_usd == 0.0075


@pytest.mark.parametrize("estado", [400, 401, 402, 403])
def test_openrouter_sin_respaldo_si_rechaza_el_prompt_o_falla_la_clave(estado: int) -> None:
    t = Transporte(_json(estado, {"error": {"message": "no"}}))
    p = pv.crear("openrouter", "sk", "openai/gpt-image-2.5", enviar=t)
    with pytest.raises(pv.ErrorProveedor, match=str(estado)):
        p.generar(pv.Peticion(prompt="hola"))
    assert len(t.vistas) == 1 and getattr(p, "ultimo_modelo", None) is None


def test_muse_cae_a_gpt_25_si_falla_sin_cobrar() -> None:
    t = Transporte(_json(503, {"error": {"message": "sin capacidad"}}), _or(_png(), coste=0.005))
    p = pv.crear("openrouter", "sk", None, enviar=t)  # el defecto es Muse
    assert p.generar(pv.Peticion(prompt="hola", ancho=1536, alto=1024)) == [_png()]
    primero, segundo = (json.loads(s.cuerpo or b"") for s in t.vistas)
    assert primero["model"] == "meta/muse-image-2" and "quality" not in primero
    assert segundo["model"] == "openai/gpt-image-2.5-flare" and segundo["quality"] == "low"
    assert getattr(p, "ultimo_modelo", None) == "openai/gpt-image-2.5-flare"


def test_cadena_muse_gpt_flux_registra_el_modelo_que_genero() -> None:
    caido = _json(503, {"error": {"message": "sin capacidad"}})
    t = Transporte(caido, caido, _or(_png(), coste=0.0075))
    p = pv.crear("openrouter", "sk", None, enviar=t)
    assert p.generar(pv.Peticion(prompt="hola")) == [_png()]
    modelos = [json.loads(s.cuerpo or b"")["model"] for s in t.vistas]
    assert modelos == [
        "meta/muse-image-2",
        "openai/gpt-image-2.5-flare",
        "black-forest-labs/flux-3-1-image",
    ]
    assert getattr(p, "ultimo_modelo", None) == "black-forest-labs/flux-3-1-image"


def test_openrouter_si_tambien_falla_el_respaldo_sube_el_primer_error() -> None:
    t = Transporte(_json(503, {"error": {"message": "gpt caído"}}), _json(500, {"error": "flux"}))
    p = pv.crear("openrouter", "sk", "openai/gpt-image-2.5", enviar=t)
    with pytest.raises(pv.ErrorProveedor, match="gpt caído"):
        p.generar(pv.Peticion(prompt="hola"))
    assert len(t.vistas) == 2


def test_el_registro_anota_el_modelo_del_respaldo(tmp_path: Path) -> None:
    t = Transporte(_json(500, {"error": "x"}), _or(_png(), coste=0.0075))
    p = pv.crear("openrouter", "sk", "openai/gpt-image-2.5", enviar=t)
    (r,) = imagen.generar("x", proveedor=p, registro_dir=tmp_path, salida=tmp_path / "s")
    assert r.modelo == "black-forest-labs/flux-3-1-image" and r.coste_usd == 0.0075
    (linea,) = registro.leer_mes(tmp_path, datetime.now(UTC))
    assert linea["modelo"] == "black-forest-labs/flux-3-1-image" and linea["ok"] is True
