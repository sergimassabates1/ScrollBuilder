"""Almacén de integraciones: claves fuera de los repos, 0600, enmascaradas en la web, y los
proveedores que aportan las extensiones (`Integracion`)."""

import json
import os
import stat
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import integraciones as mod
from bandeja.integraciones import Integracion, Integraciones

AHORA = datetime(2026, 11, 24, 10, 0, tzinfo=UTC)
TOPE = 30.0

MODELOS = {"pro/m1": "Modelo uno", "pro/m2": "Modelo dos"}
FICHA = {
    "categoria": "Imágenes",
    "logo": "uno.svg",
    "color": None,
    "descripcion": "Imágenes de prueba",
    "alta": [{"texto": "Pega la clave.", "enlace": None}],
}


def imagen(id_: str, gasto: float = 0.0) -> Integracion:
    return Integracion(
        id=id_,
        nombre=id_.upper(),
        tipo="imagen",
        ficha=FICHA,
        logos="/ext/otra/logos",
        modelos=MODELOS,
        modelo_defecto="pro/m1",
        tope_defecto_eur=TOPE,
        activable=True,
        gasto=lambda ahora: {"eur": gasto, "llamadas": 2},
    )


VOZ = Integracion(
    id="voz",
    nombre="Voz",
    ficha={**FICHA, "categoria": "Modelos de IA"},
    tope_defecto_eur=20.0,
    estimado=True,
    gasto_url="https://ejemplo.org/gasto",
    gasto=lambda ahora: {"eur": 1.23456789, "llamadas": 3},
)


@pytest.fixture
def integ(tmp_path: Path) -> Integraciones:
    return Integraciones(
        tmp_path / "cfg" / "integraciones.json", catalogo=[imagen("uno", 4.5), imagen("dos"), VOZ]
    )


def test_vacio_sin_fichero(integ: Integraciones) -> None:
    assert integ.imagen_activa() is None
    assert integ.proveedor("uno") == {}
    assert not integ.ruta.exists()  # leer no crea nada


def test_guardar_crea_el_fichero_0600_en_carpeta_0700(integ: Integraciones) -> None:
    integ.guardar("uno", {"clave": "  clave-uno-1234 "}, AHORA)
    assert stat.S_IMODE(os.stat(integ.ruta).st_mode) == 0o600
    assert stat.S_IMODE(os.stat(integ.ruta.parent).st_mode) == 0o700
    uno = json.loads(integ.ruta.read_text("utf-8"))["proveedores"]["uno"]
    assert uno["clave"] == "clave-uno-1234"
    assert uno["modelo"] == "pro/m1" and uno["topeEur"] == TOPE
    assert uno["actualizadoAt"] == "2026-11-24T10:00:00Z"


def test_solo_un_proveedor_de_imagen_activo(integ: Integraciones) -> None:
    integ.guardar("uno", {"clave": "a" * 20, "activo": True}, AHORA)
    assert integ.imagen_activa() == "uno"
    integ.guardar("dos", {"clave": "b" * 20, "activo": True}, AHORA)
    assert integ.imagen_activa() == "dos"
    assert integ.proveedor("uno")["activo"] is False


def test_activar_sin_clave_no_se_puede(integ: Integraciones) -> None:
    with pytest.raises(ValueError, match="clave"):
        integ.guardar("uno", {"activo": True}, AHORA)


def test_la_primera_clave_queda_activa_si_no_hay_otra(integ: Integraciones) -> None:
    integ.guardar("uno", {"clave": "a" * 20}, AHORA)
    assert integ.proveedor("uno")["activo"] is True
    integ.guardar("dos", {"clave": "b" * 20}, AHORA)  # ya hay uno activo
    assert integ.proveedor("dos")["activo"] is False
    integ.guardar("uno", {"activo": False}, AHORA)
    integ.guardar("uno", {"clave": "c" * 20}, AHORA)  # lo apagó a mano: no se enciende
    assert integ.proveedor("uno")["activo"] is False


def test_cambiar_modelo_y_tope_sin_tocar_la_clave(integ: Integraciones) -> None:
    integ.guardar("uno", {"clave": "k" * 20}, AHORA)
    integ.guardar("uno", {"modelo": "pro/m2", "topeEur": 25.5}, AHORA)
    uno = integ.proveedor("uno")
    assert uno["clave"] == "k" * 20 and uno["modelo"] == "pro/m2"
    assert integ.tope_eur("uno") == 25.5


def test_cambiar_la_clave_borra_el_error_de_la_prueba(integ: Integraciones) -> None:
    integ.guardar("uno", {"clave": "k" * 20}, AHORA)
    integ.marcar_prueba("uno", "clave rechazada", AHORA)
    assert integ.proveedor("uno")["error"] == "clave rechazada"
    integ.guardar("uno", {"clave": "z" * 20}, AHORA)
    assert "error" not in integ.proveedor("uno")
    integ.marcar_prueba("uno", None, AHORA, "Conectado.")
    assert integ.proveedor("uno")["probadoAt"] == "2026-11-24T10:00:00Z"
    assert integ.proveedor("uno")["detalle"] == "Conectado."


@pytest.mark.parametrize(
    ("cambios", "fragmento"),
    [
        ({"clave": "con espacio dentro"}, "clave"),
        ({"clave": "x\ny"}, "clave"),
        ({"clave": "k" * 600}, "clave"),
        ({"clave": 3}, "clave"),
        ({"modelo": "otro/modelo"}, "modelo"),
        ({"topeEur": 0}, "tope"),
        ({"topeEur": -3}, "tope"),
        ({"topeEur": 5000}, "tope"),
        ({"topeEur": True}, "tope"),
        ({"topeEur": "3"}, "tope"),
        ({"activo": "si"}, "activo"),
        ({"inventado": 1}, "campo desconocido"),
    ],
)
def test_guardar_valida(integ: Integraciones, cambios: dict[str, object], fragmento: str) -> None:
    integ.guardar("uno", {"clave": "k" * 20}, AHORA)
    with pytest.raises(ValueError, match=fragmento):
        integ.guardar("uno", cambios, AHORA)


def test_cada_proveedor_solo_acepta_sus_campos(integ: Integraciones) -> None:
    with pytest.raises(ValueError, match="campo desconocido"):
        integ.guardar("voz", {"clave": "k" * 20, "modelo": "x"}, AHORA)  # la voz no lleva modelo
    with pytest.raises(ValueError, match="campo desconocido"):
        integ.guardar("opencode", {"clave": "k" * 20, "topeEur": 5}, AHORA)  # solo clave
    integ.guardar("voz", {"clave": "k" * 20, "topeEur": 7}, AHORA)
    assert integ.tope_eur("voz") == 7 and "activo" not in integ.proveedor("voz")


def test_proveedor_desconocido_o_claude(integ: Integraciones) -> None:
    with pytest.raises(KeyError):
        integ.guardar("nadie", {"clave": "k" * 20}, AHORA)
    with pytest.raises(ValueError, match="solo lectura"):
        integ.guardar("claude", {"clave": "k" * 20}, AHORA)


def test_borrar_quita_la_clave(integ: Integraciones) -> None:
    integ.guardar("uno", {"clave": "k" * 20}, AHORA)
    integ.borrar("uno")
    assert integ.proveedor("uno") == {}
    integ.borrar("uno")  # borrar lo que no está no falla


def test_enmascarar() -> None:
    assert mod.enmascarar("sk-secreto-1234") == "…1234"
    assert mod.enmascarar("corta") == "…"
    assert mod.enmascarar(None) is None


def test_filas_publicas_sin_la_clave_y_con_el_gasto(integ: Integraciones) -> None:
    integ.guardar("uno", {"clave": "clave-secreta-4321"}, AHORA)
    integ.guardar("voz", {"clave": "otra-clave-secreta-9999"}, AHORA)
    filas = integ.filas(AHORA)
    assert "clave-secreta" not in json.dumps(filas) and "otra-clave" not in json.dumps(filas)
    por_id = {f["id"]: f for f in filas}
    assert [f["id"] for f in filas[:2]] == ["uno", "dos"]  # primero las de imágenes
    assert [f["id"] for f in filas if f["tipo"] == "cuenta"] == ["gmail"]
    uno = por_id["uno"]
    assert uno["estado"] == "conectado" and uno["clave"] == "…4321" and uno["activo"] is True
    assert uno["gastoMesEur"] == 4.5 and uno["llamadasMes"] == 2 and uno["topeEur"] == TOPE
    assert uno["modelo"] == "pro/m1" and uno["modelos"][1] == {
        "id": "pro/m2",
        "nombre": "Modelo dos",
    }
    assert uno["logoUrl"] == "/ext/otra/logos/uno.svg" and uno["categoria"] == "Imágenes"
    voz = por_id["voz"]
    assert voz["gastoMesEur"] == 1.2346 and voz["estimado"] is True and voz["topeEur"] == 20.0
    assert voz["gastoUrl"] == "https://ejemplo.org/gasto" and "modelo" not in voz
    oc = por_id["opencode-go"]  # lo propio del paquete, sin tope
    assert oc["estado"] == "sin-clave" and "topeEur" not in oc
    assert oc["logoUrl"] == "/ext/integraciones/logos/opencode.svg"


def test_estado_de_error_tras_una_prueba_fallida(integ: Integraciones) -> None:
    assert next(f for f in integ.filas(AHORA) if f["id"] == "dos")["estado"] == "sin-clave"
    integ.guardar("dos", {"clave": "k" * 20}, AHORA)
    integ.marcar_prueba("dos", "no vale", AHORA)
    fila = next(f for f in integ.filas(AHORA) if f["id"] == "dos")
    assert fila["estado"] == "error" and fila["error"] == "no vale"


def test_no_se_guarda_dentro_de_un_repo_ni_de_los_datos(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(ValueError, match="fuera de repos"):
        Integraciones(repo / "x" / "integraciones.json", prohibidas=[repo])
    with pytest.raises(ValueError, match="fuera de repos"):
        Integraciones(repo / "integraciones.json", prohibidas=[repo])
    Integraciones(tmp_path / "otro" / "i.json", prohibidas=[repo])  # fuera: bien


def test_fichero_roto_no_tumba_la_lectura(integ: Integraciones) -> None:
    integ.ruta.parent.mkdir(parents=True)
    integ.ruta.write_text("{esto no es json")
    assert integ.proveedor("uno") == {} and integ.imagen_activa() is None
    with pytest.raises(ValueError, match="roto"):  # y escribir no lo pisa a ciegas
        integ.guardar("uno", {"clave": "k" * 20}, AHORA)


def test_la_ruta_sale_del_entorno_o_de_la_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from bandeja.config import Config

    monkeypatch.delenv("BANDEJA_CONFIG", raising=False)
    monkeypatch.setenv(mod.ENV, str(tmp_path / "e.json"))
    assert mod.desde_entorno().ruta == tmp_path / "e.json"
    monkeypatch.delenv(mod.ENV)
    assert mod.desde_entorno().ruta == mod.POR_DEFECTO
    cfg = Config.model_validate({"opencode_claves": str(tmp_path / "claves.json")})
    assert mod.ruta_de(cfg) == tmp_path / "claves.json"  # el JSON de claves de la bandeja
    cfg = Config.model_validate({"ext": {"integraciones": {"ruta": str(tmp_path / "x.json")}}})
    assert mod.ruta_de(cfg) == tmp_path / "x.json"
    fichero = tmp_path / "config.json"
    fichero.write_text(json.dumps({"opencode_claves": str(tmp_path / "de-config.json")}))
    monkeypatch.setenv("BANDEJA_CONFIG", str(fichero))  # lo que recibe el servidor MCP de un run
    assert mod.desde_entorno().ruta == tmp_path / "de-config.json"


def test_la_ruta_antigua_se_mueve_solo_si_se_pide(tmp_path: Path) -> None:
    antigua = tmp_path / "vieja.json"
    antigua.write_text('{"version": 1, "proveedores": {"opencode": {"clave": "k"}}}')
    nueva = tmp_path / "secretos" / "nueva.json"
    Integraciones(nueva)  # sin ruta antigua: no se toca nada
    assert antigua.exists() and not nueva.exists()
    Integraciones(nueva, antigua=antigua)
    assert not antigua.exists() and stat.S_IMODE(os.stat(nueva).st_mode) == 0o600
    antigua.write_text('{"version": 1, "proveedores": {}}')
    Integraciones(nueva, antigua=antigua)  # ya hay fichero nuevo: no lo pisa
    assert antigua.exists() and "opencode" in json.loads(nueva.read_text())["proveedores"]


def test_cada_escritura_usa_un_temporal_unico(
    integ: Integraciones, monkeypatch: pytest.MonkeyPatch
) -> None:
    vistos: list[str] = []
    real = os.open

    def espia(path: Any, *a: Any, **k: Any) -> int:
        vistos.append(str(path))
        return real(path, *a, **k)

    monkeypatch.setattr(mod.os, "open", espia)
    integ.guardar("uno", {"clave": "a" * 20}, AHORA)
    integ.guardar("uno", {"clave": "b" * 20}, AHORA)
    assert len(vistos) == 2 and vistos[0] != vistos[1]
    assert not [p for p in integ.ruta.parent.iterdir() if p.name.endswith(".tmp")]


def test_dos_hilos_a_la_vez_no_pierden_un_cambio(integ: Integraciones) -> None:
    integ.guardar("uno", {"clave": "a" * 20}, AHORA)
    hilos = [
        threading.Thread(target=integ.guardar, args=(n, {"clave": c * 20}, AHORA))
        for n, c in (("dos", "b"), ("voz", "c"))
    ]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert {n for n in ("uno", "dos", "voz") if integ.proveedor(n).get("clave")} == {
        "uno",
        "dos",
        "voz",
    }


def test_el_catalogo_propio_cubre_cada_integracion_del_paquete() -> None:
    propias = {"claude", "opencode-go", "opencode", "gmail"}
    assert set(mod.CATALOGO) == propias | set(mod.opencode.LOCALES)
    for nombre in mod.CATALOGO:
        f = mod.ficha(nombre)
        assert (
            f["categoria"] and f["descripcion"] and f["logoUrl"].startswith("/ext/integraciones/")
        )
        assert (Path(mod.__file__).parent / "integraciones_web" / "logos" / f["logo"]).is_file()
    assert mod.ficha("claude")["alta"] == []
    assert all(p["texto"] for p in mod.ficha("gmail")["alta"])


def test_opencode_solo_lleva_clave_y_se_prueba(
    integ: Integraciones, monkeypatch: pytest.MonkeyPatch
) -> None:
    vistas: list[tuple[str, str]] = []

    def probar(proveedor: str, clave: str) -> str:
        vistas.append((proveedor, clave))
        return "Conectado · bolsa mensual al 12 %."

    monkeypatch.setattr(mod.opencode, "probar", probar)
    integ.guardar("opencode-go", {"clave": "oc-clave-1234"}, AHORA)
    d = integ.catalogo["opencode-go"]
    assert d.campos == ("clave",) and d.probar is not None
    assert d.probar(integ.proveedor("opencode-go"))[0].startswith("Conectado")
    assert vistas == [("opencode-go", "oc-clave-1234")]
