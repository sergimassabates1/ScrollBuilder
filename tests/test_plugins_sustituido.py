"""Sustituido A por B con el mismo id, nada de lo que pide la pantalla de A se hace como B."""

import hashlib
from pathlib import Path
from typing import Any

import pytest
from plugins_falsos import OTRO_SHA, SHA, GhFalso, GitHubFalso, carpeta, ficheros, png, sellada
from starlette.testclient import TestClient
from test_plugins_ext import _cliente, _ext

from bandeja.plugins import ErrorPlugin, Plugins

# Lo que B tiene y A no: con esto, cada ruta tendría algo que darle a una pantalla de A.
DE_B = ["tareas.leer", "avisos.programar", "medios.subir", "redes.publicar"]


@pytest.fixture
def cambiado(tmp_path: Path) -> tuple[TestClient, str]:
    """Un cliente con B puesto donde estaba A, y el sello que sigue mandando la pantalla de A."""
    github = GitHubFalso()
    github.repos["eva/notas"] = (SHA, ficheros(permisos=DE_B, redes=["x"]))
    c = _cliente(tmp_path, _ext(tmp_path, github, GhFalso()))
    propios = Plugins(tmp_path / "datos", github)
    propios.instalar_carpeta(carpeta(tmp_path / "a", "notas"))
    viejo = c.get("/api/plugins").json()["plugins"][0].get("sello", "de-A")
    propios.quitar("notas")
    propios.instalar("eva/notas", SHA, DE_B)
    foto = tmp_path / "de_b.png"
    foto.write_bytes(png())
    propios.poner_medio("notas", foto)
    return c, viejo


PETICIONES: list[tuple[str, str, Any]] = [
    ("get", "marco?tema=claro", None),
    ("get", "medios/de_b.png", None),
    ("post", "medios/nuevo.png", png()),
    ("post", "llamar", {"metodo": "tareas.leer"}),
    ("post", "llamar", {"metodo": "datos.guardar", "args": {"datos": {"de": "a"}}}),
    ("post", "llamar", {"metodo": "datos.medios"}),
    ("post", "redes/preparar", {"red": "x", "ref": "a", "medio": "de_b.png"}),
    ("post", "redes/publicar", {"red": "x", "ref": "a", "medio": "de_b.png"}),
    ("post", "redes/cifras", {"red": "x", "cuenta": "1", "ids": []}),
]


@pytest.mark.parametrize("sello", ["viejo", "sin", "vacio", "inventado", "en_el_cuerpo"])
def test_la_pantalla_de_antes_no_usa_al_nuevo(
    cambiado: tuple[TestClient, str], tmp_path: Path, sello: str
) -> None:
    c, viejo = cambiado
    nuevo = c.get("/api/plugins").json()["plugins"][0].get("sello", "de-B")
    assert viejo != nuevo
    for verbo, resto, cuerpo in PETICIONES:
        consulta = {"viejo": viejo, "vacio": "", "inventado": "0" * 16}.get(sello)
        ruta = f"/api/plugins/notas/{resto}"
        if consulta is not None:
            ruta += f"{'&' if '?' in ruta else '?'}sello={consulta}"
        extra: dict[str, Any] = {}
        if isinstance(cuerpo, bytes):
            extra["content"] = cuerpo
        elif cuerpo is not None:
            # Lo que escribe el plugin va en el cuerpo: ahí el sello bueno no cuenta.
            falso = {"sello": nuevo} if sello == "en_el_cuerpo" else {}
            extra["json"] = {**cuerpo, **falso, "args": {**cuerpo.get("args", {}), **falso}}
        r = c.request(verbo, ruta, **extra)
        assert (r.status_code, r.json()["error"]) == (409, "sustituido"), (resto, r.text)
    propios = Plugins(tmp_path / "datos")
    assert propios.datos("notas")["guardado"] is None
    assert not list((tmp_path / "datos" / "plugins" / "notas").glob("medios-*/nuevo.png"))


def test_la_pantalla_nueva_si_puede(cambiado: tuple[TestClient, str]) -> None:
    c, _ = cambiado
    llamar = sellada(c, "/api/plugins/notas/llamar")
    assert c.post(llamar, json={"metodo": "tareas.leer"}).status_code == 200
    assert c.get(sellada(c, "/api/plugins/notas/medios/de_b.png")).content == png()
    assert c.get(sellada(c, "/api/plugins/notas/marco?tema=claro")).status_code == 200


def test_cambiar_mientras_sube_un_fichero(cambiado: tuple[TestClient, str], tmp_path: Path) -> None:
    """El permiso se miró antes de recibirlo; al guardarlo se vuelve a mirar el sello."""
    _, viejo = cambiado
    propios = Plugins(tmp_path / "datos")
    with pytest.raises(ErrorPlugin) as e:
        propios.subir_medio("notas", "tarde.png", png(), viejo)
    assert e.value.error == "sustituido"


def _sello(c: TestClient) -> str:
    return str(c.get("/api/plugins").json()["plugins"][0]["sello"])


def _pide_tareas(c: TestClient, sello: str) -> int:
    ruta = f"/api/plugins/notas/llamar?sello={sello}"
    return c.post(ruta, json={"metodo": "tareas.leer"}).status_code


def _datos(tmp_path: Path, origen: str) -> Path:
    """Donde están los datos desde antes de que hubiera sello: su nombre sale solo del origen."""
    huella = hashlib.sha256(origen.encode()).hexdigest()[:16]
    return tmp_path / "datos" / "plugins" / "notas" / f"datos-{huella}.json"


def test_otro_en_la_misma_carpeta_no_hereda_la_pantalla(tmp_path: Path) -> None:
    c = _cliente(tmp_path, _ext(tmp_path, GitHubFalso(), GhFalso()))
    propios = Plugins(tmp_path / "datos")
    donde = carpeta(tmp_path / "a", "notas")
    propios.instalar_carpeta(donde)
    viejo = _sello(c)
    propios.llamar("notas", "datos.guardar", {"datos": {"de": "antes"}}, list)
    propios.quitar("notas")
    carpeta(donde, "notas", permisos=["tareas.leer"])
    propios.instalar_carpeta(donde)
    assert _pide_tareas(c, viejo) == 409
    assert _pide_tareas(c, _sello(c)) == 200
    # Lo guardado no se mueve ni se pierde.
    assert propios.datos("notas")["guardado"] == {"de": "antes"}
    assert _datos(tmp_path, f"carpeta:{donde}").is_file()


def test_una_version_con_mas_permisos_no_los_da_a_la_pantalla_vieja(tmp_path: Path) -> None:
    github = GitHubFalso()
    github.repos["ana/notas"] = (SHA, ficheros())
    c = _cliente(tmp_path, _ext(tmp_path, github, GhFalso()))
    propios = Plugins(tmp_path / "datos", github)
    propios.instalar("ana/notas", SHA, [])
    viejo = _sello(c)
    propios.llamar("notas", "datos.guardar", {"datos": {"de": "v1"}}, list)
    github.repos["ana/notas"] = (OTRO_SHA, ficheros(permisos=["tareas.leer"]))
    propios.instalar("ana/notas", OTRO_SHA, ["tareas.leer"])
    nuevo = _sello(c)
    assert _pide_tareas(c, viejo) == 409
    assert _pide_tareas(c, nuevo) == 200
    assert _sello(c) == nuevo  # solo cambia al instalar: la web recarga una vez, no en bucle
    assert propios.datos("notas")["guardado"] == {"de": "v1"}
    assert _datos(tmp_path, "github:ana/notas").is_file()


def test_uno_instalado_sin_marca_sigue_igual_hasta_que_se_reinstala(tmp_path: Path) -> None:
    c = _cliente(tmp_path, _ext(tmp_path, GitHubFalso(), GhFalso()))
    propios = Plugins(tmp_path / "datos")
    donde = carpeta(tmp_path / "a", "notas", permisos=["tareas.leer"])
    propios.instalar_carpeta(donde)
    propios.llamar("notas", "datos.guardar", {"datos": {"de": "siempre"}}, list)
    registro = propios.registro()
    del registro["notas"]["marca"]
    propios._guardar_registro(registro)
    viejo = _sello(c)
    assert _pide_tareas(c, viejo) == 200 and _sello(c) == viejo
    assert propios.datos("notas")["guardado"] == {"de": "siempre"}
    propios.instalar_carpeta(donde)
    assert _pide_tareas(c, viejo) == 409
    assert propios.datos("notas")["guardado"] == {"de": "siempre"}
