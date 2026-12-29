"""La barra de proyectos con algo en marcha: ni cambia a quién va lo enviado, ni se pierde un borrador.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

import threading
import time
from pathlib import Path
from typing import Any

from navegador import (
    RunnerFalso,
    carpeta_capturas,
    config,
    dar_de_alta,
    guion,
    requiere_playwright,
    servidor,
)

from bandeja.config import Config
from bandeja.store import Store

pytestmark = requiere_playwright

# Sin nada más reciente, la barra enseña los tres primeros y marca el primero.
NOMBRES = ["Tienda", "Blog", "App", "Proyecto 4", "Proyecto 5"]


class OidoLento:
    """Tarda en transcribir: cerrar el dictado al enviar deja tiempo para tocar otro proyecto."""

    en_vivo = False
    refina = ()

    def preparar(self) -> None:
        pass

    def soltar(self) -> None:
        pass

    def transcribir(self, audio: bytes, desde: float = 0.0) -> dict[str, Any]:
        time.sleep(2)
        return {"texto": "y esto dictado", "idioma": "es", "segundos": 1.0, "modelo": "falso"}


def conversacion(store: Store, i: int, proyecto: int, cuando: str) -> None:
    datos = {"scope": f"p{proyecto}", "title": f"Charla {i}"}
    store.set("sessions", f"c{i}", {**datos, "createdAt": cuando, "lastMessageAt": cuando}, None)


def correr(tmp_path: Path, caso: str) -> dict[str, Any]:
    datos = config(tmp_path).model_dump()
    datos["scopes"] = {f"p{i}": {"repo": str(tmp_path), "name": n} for i, n in enumerate(NOMBRES)}
    ruta = tmp_path / "config.toml"
    ruta.write_text("")
    store = Store(tmp_path / "t.db")
    dar_de_alta(store, list(datos["scopes"]), "2025-01-01T00:00:00Z")
    conversacion(store, 0, 0, "2026-01-03T00:00:00Z")
    conversacion(store, 1, 1, "2026-01-02T00:00:00Z")
    carpeta = carpeta_capturas(tmp_path)
    senal = carpeta / "llega"
    senal.unlink(missing_ok=True)
    fin = threading.Event()

    def llega() -> None:
        while not fin.wait(0.1):
            if senal.exists():
                conversacion(store, 2, 3, "2026-02-01T00:00:00Z")
                return

    hilo = threading.Thread(target=llega)
    hilo.start()
    try:
        with servidor(
            tmp_path,
            store,
            RunnerFalso(store),
            cfg=Config.model_validate(datos),
            config_ruta=ruta,
            transcriptor=OidoLento(),
        ) as url:
            res = guion("barra_carreras_navegador.js", url, carpeta, timeout=120, extra=[caso])
    finally:
        fin.set()
        hilo.join(5)
    assert res["errores"] == []
    return res


def test_tocar_otro_proyecto_tras_enviar_no_cambia_el_destino(tmp_path: Path) -> None:
    res = correr(tmp_path, "cuotas")
    assert [e["scope"] for e in res["envios"]] == ["p0"]


def test_ni_mientras_se_cierra_el_dictado(tmp_path: Path) -> None:
    res = correr(tmp_path, "dictado")
    assert [e["scope"] for e in res["envios"]] == ["p0"]
    assert "dictado" in res["envios"][0]["texto"]  # el envío esperó al dictado


def test_con_un_envio_en_vuelo_los_borradores_se_quedan_donde_estaban(tmp_path: Path) -> None:
    res = correr(tmp_path, "vuelo")
    assert res["quedan"] == ["borrador de Charla 0", "borrador de Charla 1"]
    assert res["nueva"] == ""
    assert [e["texto"] for e in res["envios"]] == ["esto ya va enviado"]


def test_al_llegar_conversaciones_la_barra_se_repinta_sin_quitar_el_foco(tmp_path: Path) -> None:
    res = correr(tmp_path, "repinta")
    assert res["antes"] == ["Tienda", "Blog", "App"]
    assert res["despues"] == ["Proyecto 4", "Tienda", "Blog"]
    assert res["abierto"] and res["foco"] == "Proyecto 5" and res["cerrado"]
