"""«Tus cambios» en un navegador real (Playwright para Node; sin `PLAYWRIGHT_NODE`, se salta)."""

import subprocess
from pathlib import Path

import pytest
from navegador import (
    USUARIO,
    RunnerFalso,
    carpeta_capturas,
    config,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja import cola
from bandeja.extensiones import Registro, cargar
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize(("ancho", "alto"), [(390, 844), (375, 667), (1280, 800)])
def test_se_ven_los_cuatro_estados_y_se_llega_desde_el_aviso_y_ajustes(
    tmp_path: Path, ancho: int, alto: int
) -> None:
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    store = Store(tmp_path / "t.db")
    cfg = config(tmp_path)
    store.set("scopes", "demo", {"name": "Tienda", "color": "#2a78d6"}, None)
    c = cola.Cola(cfg, store)
    c.poner("demo", encendida=True)
    parado = "No ha pasado las comprobaciones. Lo anterior sigue funcionando."
    for i, (titulo, estado) in enumerate(
        [
            ("Guardar el borrador del chat", cola.DENTRO),
            ("Buscar pedidos por nombre", cola.DENTRO),
            ("El carrito recuerda lo que llevabas", cola.DENTRO),
            ("Avisar cuando llega un pedido", cola.ESPERANDO),
            ("Cambiar el color del botón de pagar", cola.ESPERANDO),
            ("Exportar las facturas del mes", cola.PUBLICANDO),
            ("Ordenar el catálogo por precio", cola.PARADO),
        ]
    ):
        c._hacer(
            "INSERT INTO cambios(pid, sha, autor, titulo, estado, revisor, motivo, at)"
            " VALUES(?,?,?,?,?,?,?,?)",
            *("demo", f"{i:040d}", "a", titulo, estado, "otra" if i != 4 else ""),
            *("falla tests/test_x.py" if estado == cola.PARADO else "", "2026-01-02T10:00:00Z"),
        )
    c._hacer("INSERT INTO tandas(pid, fase, miembros) VALUES('demo', 'probar', '[6]')")
    c._avisar("demo", "No se ha publicado: Ordenar el catálogo por precio", parado)
    registro = Registro([cargar("bandeja.mazo_ext:extension", cfg)])
    with servidor(tmp_path, store, RunnerFalso(store), cfg=cfg, registro=registro) as url:
        r = guion(
            "tus_cambios_navegador.js",
            url,
            carpeta_capturas(tmp_path),
            extra=[USUARIO, str(ancho), str(alto)],
        )
    assert r["errores"] == [] and r["cabe"]
    assert r["grupos"] == ["Parado1", "Publicando1", "Esperando2", "En producción3"]
    assert r["arriba"]
    assert "Probando, paso 1 de 2" in r["texto"] and "Falta revisarlo" in r["texto"]
    assert "test_x" not in r["texto"] and "Volver a probar" in r["abierta"]
    assert (r["antes"], r["despues"]) == (2, 3)
