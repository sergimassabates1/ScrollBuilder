"""La web privada en un navegador de verdad: el aislamiento y la sesión los decide el navegador.

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from pathlib import Path

from navegador import EN_WEBKIT, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja import publicar
from bandeja.config import Config
from bandeja.extensiones import Registro
from bandeja.publicar_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright

WEB = {
    "index.html": '<title>Mi taller</title><link rel="stylesheet" href="/e.css"><h1>Taller</h1>'
    '<a href="blog/">blog</a><script src="app.js"></script>',
    "e.css": "h1{color:rgb(0, 128, 0)}",
    "app.js": "window.listo = localStorage.getItem('x') === null ? 'si' : 'no';",
    "blog/index.html": "<p>primera entrada</p>",
}


def test_web_privada(tmp_path: Path) -> None:
    repo = tmp_path / "taller"
    for rel, texto in WEB.items():
        (repo / "web" / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / "web" / rel).write_text(texto)
    cfg = Config.model_validate(
        {
            "data_dir": tmp_path / "datos",
            "auth_path": tmp_path / "auth.json",
            "claves_path": tmp_path / "claves.json",
            "proyectos": {
                "web": {"repo": str(repo), "name": "Taller"},
                "otra": {"repo": str(tmp_path), "name": "Otra"},
            },
        }
    )
    store = Store(tmp_path / "t.db")
    p = publicar.Publicaciones(store, cfg)
    p.preparar("web", {"destino": {"tipo": "privada"}, "carpeta": "web"})
    # Dos versiones del mismo minuto: la pantalla no puede distinguirlas solo con la hora.
    # Al mediodía local, que es el día que mira el navegador: con el de UTC, de madrugada diría «Ayer».
    mediodia = datetime.now(UTC).astimezone().replace(hour=12, minute=0)
    for segundo in (10, 40):
        p.reloj = lambda s=segundo: mediodia.replace(second=s).astimezone(UTC)
        p.publicar("web")
    with servidor(tmp_path, store, registro=Registro([extension(cfg)]), cfg=cfg) as url:
        res = guion("publicar_privada_navegador.js", url, carpeta_capturas(tmp_path), timeout=90)
    assert "Entra para verla" in res["sinSesion"] and res["sinMarco"] == 0
    assert res["vuelveA"] == "/w/web/blog/" and res["noSigue"] == [True] * 5
    assert "no contesta" in res["sinRed"] and res["reintentos"] == 2
    assert "Ir al inicio de tu web" in res["falta"] and res["trasFalta"] == "/w/web/"
    assert res["barraSinInstalar"] == 0 and res["volvioALaApp"]
    assert res["color"] == "rgb(0, 128, 0)" and res["script"] == "si"
    assert res["titulo"] == "Mi taller"
    assert res["direccion"] == "/w/web/blog/" and res["atras"] == "/w/web/"
    aislada = res["aislada"]
    assert aislada["origen"] == "null"
    assert aislada["cookie"] == "SecurityError" and aislada["padre"] == "SecurityError"
    assert aislada["api"] == "TypeError"
    # La imagen y la navegación salen sin cookie. WebKit sí la manda al navegar: ahí lo que se comprueba es la
    # respuesta, sin sesión (`app.token_de`).
    assert res["cookiesApi"]
    if not EN_WEBKIT:
        assert len(res["cookiesApi"]) >= 2 and not any(res["cookiesApi"])
    assert "sin ses" in res["navegando"]  # WebKit pinta el JSON sin `charset` como «sesiÃ³n»
    assert res["fuera"] == [] and res["barra"] == "/w/web/"
    assert "evil.invalid" in res["pregunta"] and res["pestanas"] == 1
    assert res["abrirYa"] is None and res["trasEnter"] == 1
    # La sección «Tus webs»: el punto con su palabra, sin la carpeta y sin dos botones iguales.
    app = res["app"]
    assert app["cabecera"].startswith("‹ Todas")  # noqa: RUF001
    assert app["estado"].startswith("Solo para ti · Hoy")
    assert app["punto"] == 8
    assert "Volver a la anterior" in app["botones"] and "public" not in app["texto"]
    assert "La carpeta" not in app["texto"] and "La carpeta «web»" in app["detalle"]
    assert len(set(app["horas"])) == 2 and all(h.count(":") == 2 for h in app["horas"])
    assert app["vuelta"].endswith("la última está guardada")
    assert "Tus webs" in app["lista"] and "Añadir otra web" in app["lista"]
