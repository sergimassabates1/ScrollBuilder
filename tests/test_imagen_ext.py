"""La extensión Imágenes: `imaginar` con sus proveedores, sin depender de nada fuera del paquete.

Sin red: el proveedor es el falso (`bandeja.imagen.proveedores.Falso`). Se prueba lo genérico del
paquete: el proveedor de la capacidad `imagen`, los tres proveedores de Integraciones con su
catálogo y sus logos, los permisos y que nada del paquete importa `sb`.
"""

import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import imaginar, integraciones, visuales
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.imagen import proveedores as pv
from bandeja.imagen import registro
from bandeja.imagen.catalogo import CATALOGO, integraciones_imagen
from bandeja.imagen_ext import GeneradorImagen, extension, registro_de
from bandeja.integraciones import Integraciones

WEB = Path(integraciones.__file__).parent / "integraciones_web"


@pytest.fixture
def taller(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Visuales, claves, gasto y salida en tmp; el proveedor activo (fal) genera con el falso."""
    (tmp_path / "trabajo").mkdir()
    monkeypatch.setenv(visuales.ENV_DIR, str(tmp_path / "vis"))
    monkeypatch.setenv(visuales.ENV_RAICES, json.dumps([str(tmp_path / "trabajo")]))
    monkeypatch.setenv(imaginar.ENV_SALIDA, str(tmp_path / "salida"))
    monkeypatch.setenv(registro.ENV_REGISTRO, str(tmp_path / "gasto"))
    monkeypatch.setenv(integraciones.ENV, str(tmp_path / "cfg" / "i.json"))
    monkeypatch.setattr(pv, "crear", lambda *a, **k: pv.Falso())
    Integraciones(
        tmp_path / "cfg" / "i.json", catalogo=integraciones_imagen(tmp_path / "gasto")
    ).guardar("fal", {"clave": "fal-k-12345678", "activo": True}, datetime.now(UTC))
    return tmp_path


def test_el_proveedor_de_imagen_genera_y_deja_cada_imagen_como_tarjeta(taller: Path) -> None:
    """El camino del servidor MCP: `Proveedor.crear(conf)` y `ejecutar(entrada, visuales)`."""
    cfg = Config.model_validate({"data_dir": str(taller / "datos")})
    reg = Registro([extension(cfg)])
    (proveedor,) = reg.proveedores("imagen")
    assert proveedor.disponible()
    texto = proveedor.crear({"cfg": cfg}).ejecutar(
        {"prompt": "casa", "titulo": "Casa", "n": 2}, visuales.desde_entorno()
    )
    ids = visuales.ID_EN_RESPUESTA.findall(texto)
    assert len(ids) == 2 and "2 imágenes" in texto
    for vid in ids:
        meta = json.loads((taller / "vis" / f"{vid}.meta.json").read_text("utf-8"))
        assert meta["clase"] == "imagen" and meta["titulo"].startswith("Casa (")
    origenes = visuales.origenes_de(texto)
    assert all(o == "generada" for o, _m in origenes.values())
    (linea,) = registro.leer_mes(taller / "gasto", datetime.now(UTC))
    assert linea["ok"] is True and linea["proveedor"] == "falso"


def test_sin_proveedor_activo_el_error_manda_a_integraciones(taller: Path) -> None:
    Integraciones(taller / "cfg" / "i.json", catalogo=integraciones_imagen()).guardar(
        "fal", {"activo": False}, datetime.now(UTC)
    )
    with pytest.raises(Exception, match="Integraciones"):
        GeneradorImagen().ejecutar({"prompt": "x", "titulo": "x"}, visuales.desde_entorno())
    assert not (taller / "salida").exists()


def test_el_tope_mensual_corta_antes_de_llamar(
    taller: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Caro(pv.Falso):
        nombre = "fal"

        def estimar_usd(self, pet: pv.Peticion) -> float:
            return 1000.0

    monkeypatch.setattr(pv, "crear", lambda *a, **k: Caro())
    with pytest.raises(Exception, match="Tope"):
        GeneradorImagen().ejecutar({"prompt": "x", "titulo": "x"}, visuales.desde_entorno())
    assert not (taller / "salida").exists()


def test_la_extension_declara_proveedores_permisos_y_registro(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(registro.ENV_REGISTRO, raising=False)
    cfg = Config.model_validate(
        {"data_dir": str(tmp_path / "datos"), "ext": {"imagen": {"registro": str(tmp_path / "g")}}}
    )
    e = extension(cfg)
    assert [p.capacidad for p in e.proveedores] == ["imagen"]
    assert "mcp__bandeja__imaginar" in e.permisos_allow
    # Vaciar el registro saltaría el tope mensual: las sesiones no lo editan ni lo borran.
    assert f"Edit(/{tmp_path / 'g'}/**)" in e.permisos_deny
    for verbo in ("rm", "mv", "cp", "truncate", "sed -i", "tee"):
        assert f"Bash({verbo} *{tmp_path.name}/g*)" in e.permisos_deny, verbo
    assert not any(r.startswith("Read(") for r in e.permisos_deny)


def test_el_registro_de_gasto_sale_de_la_config_o_de_los_datos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(registro.ENV_REGISTRO, raising=False)
    solo = Config.model_validate({"data_dir": str(tmp_path / "datos")})
    assert registro_de(solo) == tmp_path / "datos" / "imagenes"
    propio = Config.model_validate(
        {"data_dir": str(tmp_path / "datos"), "ext": {"imagen": {"registro": str(tmp_path / "g")}}}
    )
    assert registro_de(propio) == tmp_path / "g"
    monkeypatch.setenv(registro.ENV_REGISTRO, str(tmp_path / "env"))
    assert registro_de(propio) == tmp_path / "env"  # el entorno del servidor MCP manda


def test_los_proveedores_de_nube_salen_en_integraciones_con_su_tope_y_su_gasto(
    tmp_path: Path,
) -> None:
    cfg = Config.model_validate({"data_dir": str(tmp_path / "datos")})
    nucleo: Any = type("N", (), {"cfg": cfg})()
    e = extension(cfg)
    assert e.integraciones is not None
    declaradas = e.integraciones(nucleo)
    assert [i.id for i in declaradas] == ["openrouter", "fal", "openai", "local"]
    local, declaradas = declaradas[-1], declaradas[:-1]
    assert local.tope_defecto_eur is None and local.url_defecto and local.activable
    assert all(
        i.tipo == "imagen" and i.activable and i.tope_defecto_eur == 30.0 for i in declaradas
    )
    assert all(i.modelos and i.modelo_defecto in i.modelos for i in declaradas)
    assert all(i.gasto is not None and i.probar is not None for i in declaradas)


def test_el_catalogo_cubre_cada_proveedor_y_sus_logos_van_con_el_paquete() -> None:
    """Cada proveedor que la web pinta tiene su entrada (grupo, logo, qué aporta)."""
    assert set(CATALOGO) == set(pv.MODELOS)
    for nombre, ficha in CATALOGO.items():
        f = integraciones.fila_ficha(ficha, integraciones.LOGOS)
        assert f["logoUrl"] == f"/ext/integraciones/logos/{ficha['logo']}", nombre
        assert ficha["logo"].endswith(".svg") and "/" not in ficha["logo"]
        assert (WEB / "logos" / ficha["logo"]).is_file(), nombre
        assert ficha["alta"] and all("texto" in p for p in ficha["alta"])


def test_la_prueba_de_la_clave_usa_el_adaptador_o_el_que_se_inyecta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    vistos: list[tuple[str, str, str]] = []

    def probar(nombre: str, clave: str, modelo: str) -> dict[str, float | None]:
        vistos.append((nombre, clave, modelo))
        return {"limiteUsd": 30.0, "restanteUsd": 20.0, "usadoUsd": 10.0}

    (fal, *_) = [i for i in integraciones_imagen(None, probar) if i.id == "fal"]
    assert fal.probar is not None
    detalle, credito = fal.probar({"clave": "k", "modelo": "m"})
    assert detalle == "Conectado." and credito and credito["restanteUsd"] == 20.0
    assert vistos == [("fal", "k", "m")]


def test_el_gasto_del_mes_sale_del_registro_en_euros(tmp_path: Path) -> None:
    ahora = datetime.now(UTC)
    registro.anotar(tmp_path, {"proveedor": "fal", "costeUsd": 2.0, "ok": True}, ahora)
    registro.anotar(tmp_path, {"proveedor": "fal", "costeUsd": 0.0, "ok": False}, ahora)
    (fal,) = [i for i in integraciones_imagen(tmp_path) if i.id == "fal"]
    assert fal.gasto is not None
    g = fal.gasto(ahora)
    assert g["llamadas"] == 2 and g["eur"] == pytest.approx(1.9)


def test_nada_del_paquete_de_imagenes_importa_sb() -> None:
    """`imaginar` funciona solo con el paquete."""
    codigo = (
        "import sys, bandeja.imagen_ext, bandeja.imagen.catalogo, bandeja.imagen.generador; "
        "malos = [m for m in sys.modules if m == 'sb' or m.startswith('sb.')]; "
        "assert not malos, malos"
    )
    r = subprocess.run([sys.executable, "-I", "-c", codigo], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
