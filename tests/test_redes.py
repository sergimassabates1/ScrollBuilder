"""Conectar X y LinkedIn y publicar: una sola vez, con lo que se vio y sin enseñar claves."""

import json
import os
import stat
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from redes_falsas import RedesFalsas

from bandeja import redes as m
from bandeja.redes import ErrorRed, Medio, Redes, Respuesta

SECRETO = "secreto-de-la-app-1234"
VIDEO = Medio("v.mp4", "video/mp4", b"v" * (m.TROZO + 10))
FOTO = Medio("f.png", "image/png", b"foto")


class Banco:
    def __init__(self, tmp_path: Path) -> None:
        self.red = RedesFalsas()
        self.ahora = 1_800_000_000.0
        self.carpeta = tmp_path / "secretos"
        self.r = self.otro()

    def otro(self) -> Redes:
        return Redes(self.carpeta, self.red, lambda: self.ahora, lambda s: None)

    def conecta(self, id_: str = "x") -> str:
        self.r.guardar_app(id_, "cliente-1", SECRETO)
        q = parse_qs(urlsplit(self.r.empezar(id_, "https://casa")).query)
        self.r.volver(q["state"][0], "codigo")
        return str(self.r.fila(id_)["cuentas"][0]["id"])

    def publica(
        self,
        red: str,
        cuenta: str,
        texto: str = "hola",
        medio: Medio | None = None,
        ref: str = "a/1",
        **k: Any,
    ) -> dict[str, Any]:
        p = self.r.preparar("plug", red, cuenta, texto, medio, ref)
        e = self.r.publicar("plug", red, cuenta, texto, medio, ref, p["huella"], **k)
        return self.espera(e["id"])

    def espera(self, id_: str) -> dict[str, Any]:
        for _ in range(500):
            e = self.r.envio(id_)
            if e["estado"] not in ("subiendo", "enviando"):
                return e
            time.sleep(0.01)
        raise AssertionError(e)


@pytest.fixture
def b(tmp_path: Path) -> Banco:
    return Banco(tmp_path)


def _error(fn: Any, *a: Any, **k: Any) -> ErrorRed:
    with pytest.raises(ErrorRed) as e:
        fn(*a, **k)
    return e.value


def test_conectar_x_con_pkce_y_sin_ensenar_nada_secreto(b: Banco) -> None:
    b.r.guardar_app("x", " cliente-1 ", SECRETO)
    url = b.r.empezar("x", "https://casa")
    q = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert url.startswith("https://x.com/i/oauth2/authorize?") and SECRETO not in url
    assert q["redirect_uri"] == "https://casa/api/redes/vuelta"
    assert q["code_challenge_method"] == "S256" and "offline.access" in q["scope"].split()
    _, cuentas = b.r.volver(q["state"], "codigo")
    assert cuentas == ["@marca"]
    _, _, cab, cuerpo = b.red.llamadas[0]
    enviado = parse_qs(cuerpo.decode())
    assert enviado["code_verifier"] and cab["Authorization"].startswith("Basic ")
    visto = json.dumps([b.r.filas(set()), b.r.para_plugin("plug", ("x",))])
    assert not any(s in visto for s in (SECRETO, "TOKEN", "REFRESCO"))
    assert b.r.fila("x")["estado"] == "conectado"
    assert stat.S_IMODE(os.stat(b.r.ruta).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(b.carpeta).st_mode) == 0o700


def test_el_estado_vale_una_vez_y_diez_minutos(b: Banco) -> None:
    b.r.guardar_app("x", "cliente-1", SECRETO)

    def estado() -> str:
        return parse_qs(urlsplit(b.r.empezar("x", "https://casa")).query)["state"][0]

    uno, viejo, sin = estado(), estado(), estado()
    b.r.volver(uno, "codigo")
    assert _error(b.r.volver, uno, "codigo").error == "caducado"
    assert _error(b.r.volver, "inventado", "codigo").error == "caducado"
    assert _error(b.r.volver, sin, "").error == "sin_permiso"
    b.ahora += m.ESTADO_S + 1
    assert _error(b.r.volver, viejo, "codigo").error == "caducado"


def test_otra_app_suelta_las_cuentas_y_la_misma_no(b: Banco) -> None:
    b.conecta()
    b.r.guardar_app("x", "cliente-1", "")
    b.r.guardar_app("x", "cliente-1", "otro-secreto-9999")
    assert len(b.r.fila("x")["cuentas"]) == 1
    b.r.guardar_app("x", "cliente-2", SECRETO)
    assert b.r.fila("x")["cuentas"] == []


def test_solo_salen_las_declaradas_o_dadas_de_alta(b: Banco) -> None:
    assert b.r.filas(set()) == []
    assert [f["id"] for f in b.r.filas({"linkedin"})] == ["linkedin"]
    b.conecta("x")
    filas = b.r.filas({"linkedin"})
    assert [f["id"] for f in filas] == ["linkedin", "x"]  # la gratis, primero
    assert {f["categoria"] for f in filas} == {"Marketing"}
    assert filas[0]["revocar"].startswith("https://www.linkedin.com/") and not filas[1]["revocar"]


def test_publicar_en_x_con_video_por_trozos(b: Banco) -> None:
    e = b.publica("x", b.conecta(), "Mira https://a.es", VIDEO)
    assert (e["estado"], e["url"]) == ("publicado", "https://x.com/marca/status/99")
    assert b.red.publicados == [{"text": "Mira https://a.es", "media": {"media_ids": ["22"]}}]
    assert b.red.rutas().count("POST /2/media/upload/22/append") == 2
    assert b.r.fila("x")["usdMes"] == 0.2
    assert b.r.para_plugin("plug", ("x",))["publicadas"][0]["ref"] == "a/1"
    assert b.r.para_plugin("otro", ("x",))["publicadas"] == []


def test_las_cifras_de_x_solo_lo_que_x_dice_y_sin_pagar_dos_veces(b: Banco) -> None:
    cuenta = b.conecta()
    r = b.r.cifras("x", cuenta, ["1234567", "7654321", "9999999"])
    entera = {"visitas": 120, "reacciones": 9, "comentarios": 2, "compartidos": 4}
    # Lo que X no da (aquí, visitas de la segunda) no sale como cero.
    assert r["cifras"] == {"1234567": entera, "7654321": {"reacciones": 4}}
    b.r.cifras("x", cuenta, ["1234567"])
    assert b.red.rutas().count("GET /2/users/7/tweets") == 1
    # Una que falta se vuelve a pedir antes, pero no en bucle.
    b.r.cifras("x", cuenta, ["9999999"])
    assert b.red.rutas().count("GET /2/users/7/tweets") == 1
    b.ahora += 61
    b.r.cifras("x", cuenta, ["9999999"])
    assert b.red.rutas().count("GET /2/users/7/tweets") == 2
    b.ahora += 601
    b.r.cifras("x", cuenta, ["1234567"])
    assert b.red.rutas().count("GET /2/users/7/tweets") == 3
    assert _error(b.r.cifras, "linkedin", "abc", ["1234567"]).error == "sin_cifras"
    assert _error(b.r.cifras, "x", "otra", ["1234567"]).error == "sin_cuenta"
    assert _error(b.r.cifras, "x", cuenta, ["1; drop"]).error == "invalido"
    b.ahora += 601
    b.red.lectura = Respuesta(402, {}, b"{}")
    assert _error(b.r.cifras, "x", cuenta, ["1234567"]).error == "sin_credito"


def test_publicar_en_linkedin_perfil_y_pagina(b: Banco) -> None:
    e = b.publica("linkedin", b.conecta("linkedin"), "Uno (dos) #tres a_b", VIDEO)
    assert e["url"] == "https://www.linkedin.com/feed/update/urn:li:share:88/"
    post = b.red.publicados[0]
    assert post["author"] == "urn:li:person:abc"
    assert post["commentary"] == r"Uno \(dos\) #tres a\_b"
    assert post["content"] == {"media": {"id": "urn:li:video:4"}}
    fin = next(json.loads(c) for _, u, _, c in b.red.llamadas if "finalizeUpload" in u)
    assert fin["finalizeUploadRequest"]["uploadedPartIds"] == ["e1", "e2"]
    trozos = b"".join(c for x, _, _, c in b.red.llamadas if x == "PUT")
    assert trozos == VIDEO.crudo
    b.publica("linkedin-pagina", b.conecta("linkedin-pagina"), medio=FOTO, ref="a/2")
    assert b.red.publicados[1]["author"] == "urn:li:organization:5"


def test_solo_sale_lo_que_se_vio(b: Banco) -> None:
    c = b.conecta()
    h = b.r.preparar("plug", "x", c, "hola", FOTO, "a/1")["huella"]
    otra = Medio("f.png", "image/png", b"otra")
    for texto, medio in (("otro", FOTO), ("hola", otra), ("hola", None)):
        assert _error(b.r.publicar, "plug", "x", c, texto, medio, "a/1", h).error == "cambiado"
    assert _error(b.r.publicar, "plug", "x", c, "hola", FOTO, "a/1", None).error == "cambiado"
    assert b.red.publicados == []


def test_una_publicacion_sale_una_sola_vez(b: Banco) -> None:
    c = b.conecta()
    h = b.r.preparar("plug", "x", c, "hola", None, "a/1")["huella"]
    salen: list[str] = []

    def pulsa() -> None:
        try:
            salen.append(b.r.publicar("plug", "x", c, "hola", None, "a/1", h)["id"])
        except ErrorRed as e:
            assert e.error == "ya"

    hilos = [threading.Thread(target=pulsa) for _ in range(8)]
    for t in hilos:
        t.start()
    for t in hilos:
        t.join()
    assert len(salen) == 1
    b.espera(salen[0])
    e = _error(b.publica, "x", c, "otro texto")
    assert e.extra["previo"]["url"].endswith("/99") and len(b.red.publicados) == 1


@pytest.mark.parametrize("fallo", [TimeoutError(), Respuesta(503, {}), Respuesta(201, {}, b"{}")])
def test_si_la_red_no_contesta_no_se_repite_sola(b: Banco, fallo: Any) -> None:
    c = b.conecta()
    b.red.fallo = fallo
    assert b.publica("x", c)["estado"] == "incierto"
    b.red.fallo = None
    assert _error(b.publica, "x", c).error == "ya"
    assert b.publica("x", c, otra_vez=True)["estado"] == "publicado"
    assert _error(b.publica, "x", c, otra_vez=True).error == "ya"


def test_un_no_de_la_red_se_dice_y_se_puede_repetir(b: Banco) -> None:
    c = b.conecta()
    b.red.fallo = Respuesta(403, {}, b'{"title":"Forbidden","detail":"Texto repetido"}')
    e = b.publica("x", c)
    assert e["estado"] == "fallido" and "Texto repetido" in e["motivo"]
    b.red.fallo = Respuesta(402, {}, b'{"title":"CreditsDepleted"}')
    assert b.publica("x", c)["error"] == "sin_credito"
    b.red.fallo, b.red.subida = None, OSError()
    assert b.publica("x", c, medio=FOTO)["estado"] == "fallido"
    b.red.subida = None
    assert b.publica("x", c)["estado"] == "publicado"


def test_lo_cortado_por_un_reinicio(b: Banco) -> None:
    b.r._escribir(
        b.r.ruta_envios,
        {
            "envios": [
                {
                    "id": str(i),
                    "plugin": "p",
                    "ref": "a",
                    "red": "x",
                    "cuenta": "7",
                    "cuando": "2026-12-23T10:00:00Z",
                    "estado": s,
                }
                for i, s in enumerate(("subiendo", "enviando", "publicado"))
            ]
        },
    )
    r = b.otro()
    assert [r.envio(str(i))["estado"] for i in range(3)] == ["fallido", "incierto", "publicado"]


def test_el_permiso_se_renueva_solo_y_si_no_pide_reconectar(b: Banco) -> None:
    c = b.conecta()
    b.ahora += 7000
    b.publica("x", c)
    publicar = next(h for _, u, h, _ in b.red.llamadas if u.endswith("/tweets"))
    assert publicar["Authorization"] == "Bearer TOKEN-2"
    b.ahora += 8000
    b.red.renovar = Respuesta(400, {}, b'{"error":"invalid_grant"}')
    assert b.publica("x", c, ref="a/2")["error"] == "reconectar"
    assert b.r.fila("x")["estado"] == "error"
    li = b.conecta("linkedin")
    assert b.r.fila("linkedin")["cuentas"][0]["pronto"] is False
    b.ahora += 5184001
    assert b.r.fila("linkedin")["cuentas"][0]["reconectar"] is True
    assert _error(b.publica, "linkedin", li).error == "reconectar"


def test_quitar_anula_el_permiso_en_x(b: Banco) -> None:
    b.conecta()
    b.r.borrar("x")
    assert b.red.llamadas[-1][1].endswith("/oauth2/revoke")
    assert "REFRESCO-1" in b.red.llamadas[-1][3].decode()
    assert "x" not in json.loads(b.r.ruta.read_text())


def test_lo_que_no_cabe_se_dice_antes(b: Banco) -> None:
    x, li = b.conecta(), b.conecta("linkedin")
    webm = Medio("v.webm", "video/webm", b"v")
    assert _error(b.r.preparar, "p", "x", x, "a", webm, "a").error == "formato"
    grande = Medio("f.png", "image/png", b"0" * (m.IMAGEN_MAX + 1))
    assert _error(b.r.preparar, "p", "x", x, "a", grande, "a").error == "pesa"
    assert _error(b.r.preparar, "p", "x", x, "  ", None, "a").error == "vacio"
    assert _error(b.r.preparar, "p", "linkedin", li, "a" * 3001, None, "a").error == "largo"
    assert b.r.preparar("p", "x", x, "a" * 281, None, "a")["avisos"]
    assert not b.r.preparar("p", "x", x, "a" * 256 + " https://a.es/" + "b" * 90, None, "a")[
        "avisos"
    ]


@pytest.mark.parametrize(
    ("texto", "usd"),
    [
        ("Hola. Adiós", 0.015),
        ("en españa.es", 0.2),
        ("en scrollbuilder.dev", 0.2),
        ("ana@example.com", 0.015),
        ("v1.2", 0.015),
    ],
)
def test_el_coste_de_x(texto: str, usd: float) -> None:
    assert m.REDES["x"].coste(texto) == usd


def test_un_fichero_roto_no_se_pisa(b: Banco) -> None:
    b.conecta()
    b.r.ruta_envios.write_text("{")
    assert _error(b.r.preparar, "p", "x", "7", "a", None, "a").error == "roto"
    assert b.r.ruta_envios.read_text() == "{"


def test_un_fichero_solo_va_a_linkedin(b: Banco) -> None:
    r = m.REDES["linkedin"]
    assert isinstance(r, m.RedLinkedIn)
    for url in ("http://www.linkedin.com/x", "https://linkedin.com.malo.es/x"):
        assert _error(r._poner, b.red, url, b"x", {}).error == "red"
    assert b.red.llamadas == []


@pytest.mark.parametrize("texto", ["hola\u202ealoh", "a\u200bb", "\u3164", "a\U000e0041", "\ud800"])
def test_no_sale_texto_que_no_se_ve(b: Banco, texto: str) -> None:
    c = b.conecta()
    assert _error(b.r.preparar, "p", "x", c, texto, None, "a").error == "oculto"
    assert b.r.preparar("p", "x", c, "bien 👨\u200d👩\u200d👧 ❤️\n\nfin", None, "a")["huella"]


def test_una_clave_mal_pegada_se_dice(b: Banco) -> None:
    b.r.guardar_app("x", "cliente-1", SECRETO)
    estado = parse_qs(urlsplit(b.r.empezar("x", "https://casa")).query)["state"][0]
    b.r.pedir = lambda *a: Respuesta(401, {}, b'{"error":"invalid_client"}')
    assert _error(b.r.volver, estado, "codigo").error == "app_mal"


def test_lo_que_ya_salio_nunca_queda_como_fallido(b: Banco) -> None:
    c = b.conecta()
    apunta, falla = b.r._apuntar, [True]

    def roto(id_: str, **k: Any) -> None:
        if k["estado"] == "publicado" and falla.pop():
            raise ErrorRed(500, "roto", "x")
        apunta(id_, **k)

    b.r._apuntar = roto  # type: ignore[method-assign]
    assert b.publica("x", c)["estado"] == "incierto"


def test_un_permiso_retirado_se_ve_y_no_estropea_el_nuevo(b: Banco) -> None:
    c = b.conecta("linkedin")
    b.red.fallo = Respuesta(401, {})
    assert b.publica("linkedin", c)["error"] == "reconectar"
    for _ in range(100):
        if b.r.fila("linkedin")["estado"] == "error":
            break
        time.sleep(0.01)
    assert b.r.fila("linkedin")["estado"] == "error"
    b.conecta("linkedin")
    b.r._romper("linkedin", c, "TOKEN-1")
    assert b.r.fila("linkedin")["estado"] == "conectado"


@pytest.mark.parametrize("crudo", ['{"envios":[{}]}', '{"envios":3}', "[]"])
def test_un_registro_con_otra_forma_no_impide_arrancar(b: Banco, crudo: str) -> None:
    b.conecta()
    b.r.ruta_envios.write_text(crudo)
    r = b.otro()
    assert _error(r.preparar, "p", "x", "7", "a", None, "a").error == "roto"
