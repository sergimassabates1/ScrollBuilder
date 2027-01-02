"""«Tus webs» en un navegador: quitar la clave, retirar la web privada, «Cambiar la clave» cuando no
sale, y la lista y las horas bien dichas en los dos idiomas.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from navegador import carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import i18n, publicar
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.publicar_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright


@pytest.mark.parametrize(("ancho", "idioma"), [(390, "es"), (1280, "en"), (390, "en")])
def test_remates(tmp_path: Path, ancho: int, idioma: str) -> None:
    repo = tmp_path / "taller"
    (repo / "web").mkdir(parents=True)
    (repo / "web" / "index.html").write_text("<h1>Taller</h1>")
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path / "datos",
            "auth_path": tmp_path / "auth.json",
            "claves_path": tmp_path / "claves.json",
            "idioma": idioma,
            "proyectos": {
                "web": {"repo": str(repo), "name": "Taller"},
                "nube": {"repo": str(repo), "name": "Nube"},
            },
        }
    )
    store = Store(tmp_path / "t.db")
    p = publicar.Publicaciones(store, cfg, responde=lambda _u, _v: True)
    p.preparar("web", {"destino": {"tipo": "privada"}, "carpeta": "web"})
    mediodia = datetime.now(UTC).astimezone().replace(hour=12, minute=40)
    for segundo in (10, 43):
        p.reloj = lambda s=segundo: mediodia.replace(second=s).astimezone(UTC)
        p.publicar("web")
    destino = {
        "tipo": "cloudflare",
        "proyecto": "taller",
        "cuenta": "a" * 32,
        "url": "https://taller.example",
    }
    p.preparar("nube", {"destino": destino, "carpeta": "web"})
    p.poner_clave("nube", "cf-de-ejemplo-9a2c")
    previo = i18n.idioma()
    i18n.fijar(idioma)
    try:
        with servidor(tmp_path, store, registro=Registro([extension(cfg)]), cfg=cfg) as url:
            res = guion(
                "publicar_remates_navegador.js",
                url,
                carpeta_capturas(tmp_path),
                timeout=90,
                extra=[str(ancho), idioma],
            )
    finally:
        i18n.fijar(previo)
    es = idioma == "es"
    assert res["todas"] == ("‹ Todas" if es else "‹ All")  # noqa: RUF001
    # Dos versiones del mismo minuto: los segundos van dentro de la hora, no detrás de «PM».
    assert len(set(res["horas"])) == 2
    for hora, segundo in zip(res["horas"], ("43", "10"), strict=True):
        assert (f"12:40:{segundo}" in hora) and (es or hora.split("\n")[0].endswith("PM"))
    assert res["retirada"] == "listo" and res["enlaceCerrado"] == 404
    assert ("retirado" if es else "taken") in res["textoRetirada"]
    assert res["vuelta"] == 200
    assert res["nosalio"] == [True] * 2  # «Cambiar la clave» y el detalle, los dos
    assert res["confirma"] and res["claveAntes"] and res["claveDespues"] is None
    assert res["sinClave"] == "clave" and res["abrirSinClave"]
    assert res["pequenos"] == [] and res["fuera"] == [] and res["errores"] == []
    assert p.claves.obtener(publicar.clave_id("nube")) is None
