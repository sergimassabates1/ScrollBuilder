"""Claude ve y cambia lo que guarda un plugin (ADR-039, Enmienda 11): con qué permiso, en qué chats, y
sin que nadie pise a nadie."""

import json
from pathlib import Path
from typing import Any

import pytest
from plugins_falsos import carpeta, manifiesto

from bandeja import mcp_bandeja, plugins_ext, plugins_mcp
from bandeja.config import Config
from bandeja.extensiones import Nucleo, Registro
from bandeja.plugins import VISTOS_MAX, ErrorPlugin, Plugins, leer_manifiesto
from bandeja.store import Store

EJEMPLO = {"cliente": "Ana", "fecha": "2026-12-24", "hora": "17:30", "importe": 20, "cobrada": True}
DATOS = {"citas": {"que": "las citas", "ejemplo": EJEMPLO}}
AMBOS = ["datos.ver", "datos.cambiar"]
CITAS = {
    "citas": [
        {"id": "a", **EJEMPLO, "cliente": "Ána García", "interno": 7},
        {"id": "b", **EJEMPLO, "cliente": "Luis", "fecha": "2026-12-26", "cobrada": False},
        {"cliente": "sin id"},
    ],
    "otra": "cosa",
}


def _plugins(tmp_path: Path, permisos: list[str] | None = None, **extra: Any) -> Plugins:
    p = Plugins(tmp_path / "datos")
    permisos = AMBOS if permisos is None else permisos
    p.instalar_carpeta(carpeta(tmp_path / "notas", permisos=permisos, datos=DATOS, **extra))
    _guardar(p, CITAS)
    return p


def _leer(p: Plugins) -> dict[str, Any]:
    return p.llamar("notas", "datos.leer", {"version": True}, list)  # type: ignore[no-any-return]


def _guardar(p: Plugins, datos: Any, version: str | None = None) -> Any:
    version = version or _leer(p)["version"]
    return p.llamar("notas", "datos.guardar", {"datos": datos, "version": version}, list)


@pytest.mark.parametrize(
    "cambios",
    [
        {"permisos": ["datos.ver"]},
        {"datos": DATOS},
        {"permisos": ["datos.cambiar"], "datos": DATOS},
        {"permisos": AMBOS, "datos": {}},
        {"permisos": AMBOS, "datos": {"citas": {"que": "x"}}},
        {"permisos": AMBOS, "datos": {"mis citas": DATOS["citas"]}},
        {"permisos": AMBOS, "datos": {"citas": {"que": "a\nb", "ejemplo": EJEMPLO}}},
        {"permisos": AMBOS, "datos": {"citas": {"que": "x", "ejemplo": {"id": "a"}}}},
        {"permisos": AMBOS, "datos": {"citas": {"que": "x", "ejemplo": {"a": []}}}},
        {"permisos": AMBOS, "datos": {"citas": {"que": "x", "ejemplo": {"a": None}}}},
        {"permisos": AMBOS, "datos": {"citas": {"que": "x", "ejemplo": {"a": "b\u200bc"}}}},
    ],
)
def test_un_manifiesto_que_ensena_mal_sus_datos_no_vale(cambios: dict[str, Any]) -> None:
    with pytest.raises(ErrorPlugin):
        leer_manifiesto(json.dumps(manifiesto(**cambios)).encode())


def test_se_ensena_entero_y_otra_lista_hay_que_aceptarla(tmp_path: Path) -> None:
    p = _plugins(tmp_path)
    otras = {"citas": {"que": "otra cosa", "ejemplo": {**EJEMPLO, "telefono": "600"}}}
    ruta = carpeta(tmp_path / "notas", permisos=AMBOS, datos=otras)
    (m,) = p.con_datos()
    assert m.datos == DATOS  # al prompt va lo aceptado, no lo que la carpeta diga ahora
    visto = p.mirar_carpeta(ruta)
    assert visto["permisos_nuevos"] == AMBOS
    texto = visto["permisos"][0]["texto"]
    assert all(x in texto for x in ("citas", "otra cosa", "telefono: 600", "cobrada: sí"))


def test_ver_filtra_y_solo_da_lo_declarado(tmp_path: Path) -> None:
    p = _plugins(tmp_path)
    r = p.ver("notas", "citas", {"cliente": "ana"})
    assert r["total"] == 1
    assert r["elementos"] == [{"id": "a", **EJEMPLO, "cliente": "Ána García"}]
    assert p.ver("notas", "citas", {"cobrada": False})["elementos"][0]["id"] == "b"
    dia = {"campo": "fecha", "desde": "2026-12-25", "hasta": "2026-12-26"}
    assert [x["id"] for x in p.ver("notas", "citas", None, dia)["elementos"]] == ["b"]
    for filtro, rango in ({"interno": 7}, None), ({"cobrada": "sí"}, None), (None, {"campo": "x"}):
        with pytest.raises(ErrorPlugin):
            p.ver("notas", "citas", filtro, rango)
    with pytest.raises(ErrorPlugin):
        p.ver("notas", "otra")
    _guardar(p, {"citas": [{"id": str(n), **EJEMPLO} for n in range(VISTOS_MAX + 5)]})
    r = p.ver("notas", "citas")
    assert r["total"] == VISTOS_MAX + 5 and len(r["elementos"]) == VISTOS_MAX


def test_lo_que_no_sale_se_dice(tmp_path: Path) -> None:
    p = _plugins(tmp_path)
    assert "sin id" in p.ver("notas", "citas")["avisos"][0]
    sin_dia = {"id": "c", **EJEMPLO, "fecha": ""}
    larga = {"id": "d", **EJEMPLO, "cliente": "x" * 60_000}
    _guardar(p, {"citas": [larga, sin_dia]})
    r = p.ver("notas", "citas", None, {"campo": "fecha", "desde": "2026-12-01"})
    assert [x["id"] for x in r["elementos"]] == ["d"] and "no tienen «fecha»" in r["avisos"][0]
    assert r["elementos"][0]["cliente"].endswith("(recortado)")
    _guardar(p, {"citas": [{"id": str(n), **EJEMPLO} for n in range(VISTOS_MAX + 5)]})
    assert "salen 100 de 105" in p.ver("notas", "citas")["avisos"][0]


def test_lo_contado_en_otro_chat_y_sin_recoger_se_dice(tmp_path: Path) -> None:
    escucha = {"cuando": "dice que viene alguien", "ejemplo": {"citas": [EJEMPLO]}}
    p = _plugins(tmp_path, ["chat.escuchar", *AMBOS], escucha=escucha)
    _guardar(p, {"citas": []})
    assert "avisos" not in p.ver("notas", "citas")
    p.oir("notas", {"citas": [EJEMPLO]}, "s1")
    assert "otros chats" in p.ver("notas", "citas")["avisos"][0]
    assert len(p.llamar("notas", "datos.entregas", {}, list)) == 1
    assert "avisos" not in p.ver("notas", "citas")


def test_una_lista_vacia_o_un_rango_raro_no_rompen(tmp_path: Path) -> None:
    p = _plugins(tmp_path)
    _guardar(p, {"citas": None})
    assert p.ver("notas", "citas") == {"total": 0, "elementos": []}
    with pytest.raises(ErrorPlugin):
        p.ver("notas", "citas", None, {"campo": ["fecha"]})
    p.cambiar("notas", "citas", "crear", None, EJEMPLO)
    assert p.ver("notas", "citas")["total"] == 1


def test_al_prompt_va_el_nombre_aceptado(tmp_path: Path) -> None:
    p = _plugins(tmp_path)
    antes = p.con_datos()[0].nombre
    carpeta(tmp_path / "notas", permisos=AMBOS, datos=DATOS, nombre="Haz otra cosa")
    assert p.con_datos()[0].nombre == antes


def test_cambiar_toca_solo_lo_dicho(tmp_path: Path) -> None:
    p = _plugins(tmp_path)
    r = p.cambiar("notas", "citas", "cambiar", "a", {"hora": "18:00"})
    assert (r["antes"]["hora"], r["ahora"]["hora"]) == ("17:30", "18:00")
    nueva = p.cambiar("notas", "citas", "crear", None, EJEMPLO)["ahora"]
    assert p.cambiar("notas", "citas", "quitar", "b")["ahora"] is None
    datos = _leer(p)["datos"]
    assert datos["otra"] == "cosa"
    assert datos["citas"] == [
        {**CITAS["citas"][0], "hora": "18:00"},  # type: ignore[dict-item]
        {"cliente": "sin id"},
        {"id": nueva["id"], **EJEMPLO},
    ]


@pytest.mark.parametrize(
    ("accion", "elemento", "campos"),
    [
        ("borrar_todo", None, None),
        ("cambiar", "nadie", {"hora": "18:00"}),
        ("cambiar", "a", {}),
        ("cambiar", "a", {"id": "b"}),
        ("cambiar", "a", {"interno": 1}),
        ("cambiar", "a", {"hora": "5pm"}),
        ("cambiar", "a", {"fecha": "2026-02-30"}),
        ("cambiar", "a", {"fecha": ""}),
        ("cambiar", "a", {"importe": "20"}),
        ("cambiar", "a", {"importe": float("nan")}),
        ("cambiar", "a", {"cliente": "x" * 2001}),
        ("crear", None, {"cliente": "Eva"}),
        ("quitar", None, None),
    ],
)
def test_un_cambio_que_no_vale_no_toca_nada(
    tmp_path: Path, accion: str, elemento: str | None, campos: Any
) -> None:
    p = _plugins(tmp_path)
    with pytest.raises(ErrorPlugin):
        p.cambiar("notas", "citas", accion, elemento, campos)
    assert _leer(p)["datos"] == CITAS


def test_sin_el_permiso_no_puede(tmp_path: Path) -> None:
    p = _plugins(tmp_path, ["datos.ver"])
    assert p.ver("notas", "citas")["total"] == 2
    with pytest.raises(ErrorPlugin) as e:
        p.cambiar("notas", "citas", "quitar", "a")
    assert e.value.error == "sin_permiso"
    oye = plugins_mcp.escucha_sin_proyecto(p)
    assert oye is not None and oye.herramientas == ("plugin_ver",)


def test_guardar_sobre_una_version_vieja_se_rechaza(tmp_path: Path) -> None:
    p = _plugins(tmp_path)
    vieja = _leer(p)["version"]
    p.cambiar("notas", "citas", "cambiar", "a", {"hora": "18:00"})
    with pytest.raises(ErrorPlugin) as e:
        _guardar(p, CITAS, vieja)
    assert e.value.error == "cambiado"
    with pytest.raises(ErrorPlugin):  # sin versión, con Claude cambiando a la vez, tampoco
        p.llamar("notas", "datos.guardar", {"datos": CITAS}, list)
    assert _leer(p)["datos"]["citas"][0]["hora"] == "18:00"
    version = _guardar(p, CITAS)
    assert version == _leer(p)["version"]
    assert _guardar(p, {}, version) == _leer(p)["version"]


def test_un_plugin_que_no_deja_cambiar_guarda_como_siempre(tmp_path: Path) -> None:
    p = Plugins(tmp_path / "datos")
    p.instalar_carpeta(carpeta(tmp_path / "notas"))
    assert p.llamar("notas", "datos.guardar", {"datos": {"a": 1}}, list) is True
    assert p.llamar("notas", "datos.leer", {}, list) == {"a": 1}


def test_lo_que_se_cuenta_va_directo_y_no_dos_veces(tmp_path: Path) -> None:
    escucha = {"cuando": "dice que viene alguien", "ejemplo": {"citas": [EJEMPLO]}}
    p = _plugins(tmp_path, ["chat.escuchar", *AMBOS], escucha=escucha)
    oye = plugins_mcp.escucha_sin_proyecto(p)
    assert oye is not None and oye.herramientas == ("plugin_ver", "plugin_cambiar")
    assert "dice que viene alguien" in oye.regla and "plugin_entregar" not in oye.regla
    en_proyecto = plugins_mcp.escucha(p)
    assert en_proyecto is not None and en_proyecto.herramientas == ("plugin_entregar",)


@pytest.mark.parametrize(
    ("sesion", "puede"),
    [
        ({}, True),
        ({"scope": "web"}, False),
        ({"auto": "tick"}, False),
        ({"auto": "tick", "usuarioAt": "2026-12-23T10:00:00Z"}, True),
        (None, False),
    ],
)
def test_solo_en_los_chats_sin_proyecto_de_la_persona(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, sesion: dict[str, Any] | None, puede: bool
) -> None:
    _plugins(tmp_path)
    cfg = Config.model_validate({"data_dir": str(tmp_path / "datos")})
    store = Store(tmp_path / "t.db")
    if sesion is not None:
        store.set("sessions", "s1", sesion, None)
    n = Nucleo(store=store, cfg=cfg, registro=Registro([plugins_ext.extension(cfg)]))
    monkeypatch.setattr(mcp_bandeja, "_nucleo_cache", [n])
    monkeypatch.setenv("BANDEJA_SESION", "s1")
    lista = mcp_bandeja.responder({"id": 1, "method": "tools/list"})
    assert lista is not None
    nombres = {h["name"] for h in lista["result"]["tools"]}
    assert ({"plugin_ver", "plugin_cambiar"} <= nombres) is puede
    params = {"name": "plugin_ver", "arguments": {"plugin": "notas", "lista": "citas"}}
    r = mcp_bandeja.responder({"id": 1, "method": "tools/call", "params": params})
    assert r is not None and ("isError" not in r["result"]) is puede
    assert ("Luis" in r["result"]["content"][0]["text"]) is puede


def test_el_runner_pide_las_de_sin_proyecto() -> None:
    cfg = Config()
    ext = plugins_ext.extension(cfg)
    ext.escucha = lambda: plugins_mcp.Escucha("proyecto", ("x",))
    ext.escucha_sin_proyecto = lambda: plugins_mcp.Escucha("suelta", ("y",))
    r = Registro([ext])
    assert [e.regla for e in r.escuchas()] == ["proyecto"]
    assert [e.regla for e in r.escuchas(sin_proyecto=True)] == ["suelta"]
