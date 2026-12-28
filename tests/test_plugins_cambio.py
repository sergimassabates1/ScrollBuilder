"""Lo que no hereda otro plugin que ocupa el mismo id: instrucciones de chats e historial."""

import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest
from navegador import RunnerFalso
from plugins_falsos import carpeta, sellada
from redes_falsas import RedesFalsas
from starlette.testclient import TestClient
from test_plugins_ext import _cliente
from test_redes import Banco

from bandeja import integraciones_ext, plugins_ext, redes
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.plugins import Plugins

ESPACIO = {
    "permisos": ["espacio.interfaz", "espacio.instrucciones"],
    "espacio": {"barra": [{"vista": "plugin", "nombre": "Hoy"}], "instrucciones": "Habla claro."},
}


def _huella(p: Plugins) -> str:
    (uno,) = p.lista()
    return str(uno["de"])


def test_el_chat_de_uno_no_lleva_las_instrucciones_del_que_ocupa_su_id(tmp_path: Path) -> None:
    cfg = Config.model_validate({"data_dir": tmp_path / "datos"})
    p = Plugins(cfg.data_dir)
    p.instalar_carpeta(carpeta(tmp_path / "a", "mio", **ESPACIO))
    chat = {"espacio": "mio", "espacio_origen": _huella(p)}
    registro = Registro([plugins_ext.extension(cfg)])
    assert len(registro.reglas_sesion(chat)) == 1
    p.quitar("mio")
    p.instalar_carpeta(carpeta(tmp_path / "b", "mio", **ESPACIO))
    assert registro.reglas_sesion(chat) == []
    p.quitar("mio")
    p.instalar_carpeta(tmp_path / "a")  # vuelve el suyo
    assert len(registro.reglas_sesion(chat)) == 1


def test_lo_publicado_va_con_su_origen(tmp_path: Path) -> None:
    b = Banco(tmp_path)
    cuenta = b.conecta("x")
    pide = ("plug", "x", cuenta, "hola", None, "a/1")
    visto = b.r.preparar(*pide, de=("aaaa",))
    b.espera(b.r.publicar(*pide, visto["huella"], de=("aaaa",))["id"])

    def publicadas(de: str) -> int:
        return len(b.r.para_plugin("plug", ("x",), (de,))["publicadas"])

    assert (publicadas("aaaa"), publicadas("bbbb")) == (1, 0)
    assert b.r.preparar(*pide, de=("bbbb",))["previo"] is None
    assert b.r.preparar(*pide, de=("bbbb", "aaaa"))["previo"] is not None


def test_al_cambiar_al_de_scroll_builder_se_queda_con_el_historial(tmp_path: Path) -> None:
    p = Plugins(tmp_path / "datos")
    p.instalar_carpeta(carpeta(tmp_path / "a", "competidores"))
    (antes,) = p.procedencia("competidores")
    permisos = p.mirar_incluido("incluido:competidores")["manifiesto"]["permisos"]
    p.instalar("incluido:competidores", None, permisos, cambiar=True)
    despues = p.procedencia("competidores")
    assert despues[0] != antes and antes in despues
    p.quitar("competidores")
    p.instalar("incluido:competidores", None, permisos)
    assert p.procedencia("competidores") == despues
    p.quitar("competidores")
    p.instalar_carpeta(carpeta(tmp_path / "c", "competidores"))
    assert len(p.procedencia("competidores")) == 1  # otro cualquiera no hereda nada


PUBLICA = {"permisos": ["redes.publicar"], "redes": ["x"]}


def _bandeja(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, Plugins]:
    """La app entera por HTTP, con X de mentira, una cuenta conectada y un runner que no ejecuta."""
    monkeypatch.setattr(redes, "pedir_http", RedesFalsas())
    claves = str(tmp_path / "secretos" / "claves.json")
    cfg = Config.model_validate({"data_dir": str(tmp_path / "datos"), "opencode_claves": claves})
    p = Plugins(cfg.data_dir)
    p.instalar_carpeta(carpeta(tmp_path / "a", "pub", **PUBLICA))
    c = _cliente(
        tmp_path,
        plugins_ext.extension(cfg),
        integraciones_ext.extension(cfg),
        ajustes={"opencode_claves": claves},
        runner=RunnerFalso,
    )
    c.post("/api/integraciones/x", json={"cliente": "cliente-1", "clave": "secreto-de-la-app-1234"})
    url = c.post("/api/redes/x/conectar", json={"origen": "https://testserver"}).json()["url"]
    estado = parse_qs(urlsplit(url).query)["state"][0]
    c.get("/api/redes/vuelta", params={"state": estado, "code": "abc"})
    return c, p


def _ver(c: TestClient) -> dict[str, Any]:
    r = c.post(sellada(c, "/api/plugins/pub/llamar"), json={"metodo": "redes.ver"})
    return dict(r.json()["resultado"])


def _pide(c: TestClient) -> dict[str, Any]:
    cuenta = _ver(c)["redes"][0]["cuentas"][0]["id"]
    return {"red": "x", "cuenta": cuenta, "texto": "hola", "ref": "m/1"}


def _preparar(c: TestClient) -> dict[str, Any]:
    r = c.post(sellada(c, "/api/plugins/pub/redes/preparar"), json=_pide(c))
    return dict(r.json())


def _publica(c: TestClient) -> None:
    pide = {**_pide(c), "huella": _preparar(c)["huella"]}
    e = c.post(sellada(c, "/api/plugins/pub/redes/publicar"), json=pide).json()
    while e["estado"] in ("subiendo", "enviando"):
        e = c.get(f"/api/redes/envios/{e['id']}").json()
    assert e["estado"] == "publicado", e


def test_por_http_el_sustituto_no_ve_lo_que_publico_el_anterior(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si otro plugin que ocupa el id viera o contara como suyo lo publicado por el anterior."""
    c, p = _bandeja(tmp_path, monkeypatch)
    _publica(c)
    p.quitar("pub")
    p.instalar_carpeta(carpeta(tmp_path / "b", "pub", **PUBLICA))
    assert _ver(c)["publicadas"] == []
    assert _preparar(c)["previo"] is None
    p.quitar("pub")
    p.instalar_carpeta(tmp_path / "a")  # vuelve el suyo: sigue siendo de él
    assert len(_ver(c)["publicadas"]) == 1 and _preparar(c)["previo"] is not None


def test_actualizar_conserva_lo_guardado_sin_origen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si al actualizar se perdiera el historial o las instrucciones de chats de antes, que no
    guardaban de quién eran: la gente volvería a publicar lo mismo."""
    c, p = _bandeja(tmp_path, monkeypatch)
    _publica(c)
    fichero = tmp_path / "secretos" / "redes-envios.json"
    envios = json.loads(fichero.read_text("utf-8"))["envios"]
    assert envios[0].pop("de")  # así quedó apuntado antes de guardar el origen
    fichero.write_text(json.dumps({"envios": envios}), "utf-8")
    p.instalar_carpeta(carpeta(tmp_path / "a", "pub", version="2.0.0", **PUBLICA))
    assert len(_ver(c)["publicadas"]) == 1 and _preparar(c)["previo"] is not None


def test_el_chat_nuevo_guarda_de_que_plugin_era_su_espacio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si el servidor tirase el origen que manda la app, el sustituto daría sus instrucciones."""
    c, _ = _bandeja(tmp_path, monkeypatch)
    cuerpo = {"scope": "", "texto": "hola", "espacio": "pub", "espacio_origen": "0123456789abcdef"}
    sesion = c.post("/api/sesiones", json=cuerpo).json()["session"]
    assert sesion["data"]["espacio_origen"] == "0123456789abcdef"
