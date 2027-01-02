"""Publicar lo aprobado: qué sale, cuándo se vuelve a preguntar."""

from __future__ import annotations

import functools
import json
import subprocess
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import bandeja, publicar, publicar_destinos, publicar_mcp, publicar_revisar
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.cli import main
from bandeja.config import Config, ScopeCfg
from bandeja.extensiones import Registro
from bandeja.publicar_ext import extension
from bandeja.store import Store

CLAVE = "clave-de-ejemplo-larga-123"


class Callado(SimpleHTTPRequestHandler):
    def log_message(self, *a: Any) -> None:
        pass


@pytest.fixture
def web_de_prueba(tmp_path: Path) -> Iterator[tuple[Path, str]]:
    """El destino de prueba: una carpeta que un servidor de verdad ya sirve."""
    ruta = tmp_path / "servido" / "web"
    ruta.parent.mkdir()
    manejar = functools.partial(Callado, directory=str(ruta))
    servidor = ThreadingHTTPServer(("127.0.0.1", 0), manejar)
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    yield ruta, f"http://127.0.0.1:{servidor.server_address[1]}"
    servidor.shutdown()


class Caso:
    def __init__(self, tmp_path: Path, destino: Path, url: str) -> None:
        self.repo = tmp_path / "repo"
        (self.repo / "public").mkdir(parents=True)
        self.escribir("public/index.html", "<h1>uno</h1>")
        self.cfg = Config(
            hosts=["testserver"],
            data_dir=tmp_path / "datos",
            claves_path=tmp_path / "secretos" / "claves.json",
            proyectos={"web": ScopeCfg(name="Web", repo=self.repo)},
        )
        self.store = Store(tmp_path / "s.db")
        self.p = publicar.Publicaciones(
            self.store, self.cfg, responde=lambda u, v: publicar.responde_con(u, v, 2)
        )
        self.url = url
        self.receta: dict[str, Any] = {
            "destino": {"tipo": "carpeta", "ruta": str(destino), "url": url},
            "carpeta": "public",
        }

    def escribir(self, rel: str, texto: str) -> None:
        ruta = self.repo / rel
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(texto, encoding="utf-8")

    def aprobar(self) -> None:
        self.p.aprobar("web", self.p.estado("web")["firma"])

    def listo(self, **receta: Any) -> None:
        self.p.preparar("web", {**self.receta, **receta})
        self.aprobar()

    def servido(self) -> str:
        import urllib.request

        with urllib.request.urlopen(f"{self.url}/index.html", timeout=5) as r:
            return r.read().decode()

    def no_publica(self, codigo: str, dice: str) -> None:
        antes = self.servido()
        with pytest.raises(publicar.ErrorPublicar, match=dice) as exc:
            self.p.publicar("web")
        assert exc.value.codigo == codigo
        assert self.servido() == antes
        assert dice.split()[0] in str(self.p.estado("web")["fallo"])

    def no_publica_sin_servir(self, codigo: str, dice: str) -> None:
        with pytest.raises(publicar.ErrorPublicar, match=dice) as exc:
            self.p.publicar("web")
        assert exc.value.codigo == codigo and dice in self.p.estado("web")["fallo"]


@pytest.fixture
def caso(tmp_path: Path, web_de_prueba: tuple[Path, str]) -> Caso:
    return Caso(tmp_path, *web_de_prueba)


def test_se_aprueba_una_vez_se_publica_dos_y_volver_deja_la_anterior(caso: Caso) -> None:
    caso.listo()
    assert caso.p.publicar("web")["publicada"]
    assert caso.servido() == "<h1>uno</h1>"
    caso.escribir("public/index.html", "<h1>dos</h1>")
    fila = caso.p.publicar("web")
    assert caso.servido() == "<h1>dos</h1>"
    assert fila["puedeVolver"] and len(fila["versiones"]) == 2
    fila = caso.p.volver("web")
    assert caso.servido() == "<h1>uno</h1>"
    assert fila["publicada"] and not fila["puedeVolver"]


def test_sin_aprobar_no_sale_nada(caso: Caso) -> None:
    caso.p.preparar("web", caso.receta)
    with pytest.raises(publicar.ErrorPublicar) as exc:
        caso.p.publicar("web")
    assert exc.value.codigo == "aprobar"
    assert not Path(caso.receta["destino"]["ruta"]).exists()


def test_se_aprueba_lo_que_se_vio(caso: Caso) -> None:
    caso.p.preparar("web", caso.receta)
    firma = caso.p.estado("web")["firma"]
    caso.escribir("public/datos.csv", "a,b")
    with pytest.raises(publicar.ErrorPublicar) as exc:
        caso.p.aprobar("web", firma)
    assert exc.value.codigo == "cambio"


@pytest.mark.parametrize(
    ("rel", "texto", "codigo", "dice"),
    [
        ("public/.env", "A=1", "bloqueo", "fichero privado"),
        ("public/app.js", "const k='sk-" + "a" * 30 + "'", "bloqueo", "lleva dentro una clave"),
        ("public/_worker.js", "x", "bloqueo", "código de servidor"),
        ("public/prod.env", "A=1", "bloqueo", "fichero privado"),
        (
            "public/b.js",
            "eyJhbGciOiJI.eyJyb2xlIjogInNlcnZpY2Vfcm9sZSJ9.x",
            "bloqueo",
            "lleva dentro",
        ),
        (
            "public/i.html",
            "ES91 2100 0418 4502 0005 1332 CAIXESBBXXX",
            "aprobar",
            "pinta de personales",
        ),
        ("public/t.html", "llama al 612 345 678", "aprobar", "pinta de personales"),
        ("public/clientes.csv", "nombre", "aprobar", "tipo de fichero nuevo"),
        ("public/eq.html", "ana@empresa.test", "aprobar", "pinta de personales"),
        ("public/dni.html", "12345678Z", "aprobar", "pinta de personales"),
    ],
)
def test_para_y_dice_por_que(caso: Caso, rel: str, texto: str, codigo: str, dice: str) -> None:
    caso.listo()
    caso.p.publicar("web")
    caso.escribir(rel, texto)
    caso.no_publica(codigo, dice)


def test_lo_visto_y_aprobado_ya_no_para_y_lo_prohibido_si(caso: Caso) -> None:
    caso.listo()
    caso.p.publicar("web")
    caso.escribir("public/contacto.html", "hola@empresa.test")
    caso.no_publica("aprobar", "Hay datos")
    caso.aprobar()
    caso.p.publicar("web")
    caso.escribir("public/.env", "A=1")
    with pytest.raises(publicar.ErrorPublicar) as exc:
        caso.aprobar()
    assert exc.value.codigo == "bloqueo"


def test_volver_no_saca_lo_aprobado_para_otro_destino(caso: Caso, tmp_path: Path) -> None:
    caso.escribir("interno/index.html", "INTERNO")
    otro = {"tipo": "carpeta", "ruta": str(tmp_path / "privado"), "url": caso.url}
    caso.p.responde = lambda _u, _v: True
    caso.listo(destino=otro, carpeta="interno")
    caso.p.publicar("web")
    caso.listo()
    assert caso.p.publicar("web")["puedeVolver"] is False
    with pytest.raises(publicar.ErrorPublicar, match="anterior"):
        caso.p.volver("web")


def test_volver_va_a_la_que_estaba_puesta(caso: Caso) -> None:
    caso.listo()
    for texto in ("uno", "mala"):
        caso.escribir("public/index.html", texto)
        caso.p.publicar("web")
    caso.p.volver("web")
    caso.escribir("public/index.html", "tres")
    caso.p.publicar("web")
    caso.p.volver("web")
    assert caso.servido() == "uno"


def test_un_corte_a_medias_guarda_la_copia(caso: Caso, monkeypatch: pytest.MonkeyPatch) -> None:
    def cortado(*_a: Any) -> None:
        raise publicar_destinos.ErrorDestino("corte", dudoso=True)

    caso.listo()
    monkeypatch.setattr(publicar_destinos, "publicar", cortado)
    with pytest.raises(publicar.ErrorPublicar):
        caso.p.publicar("web")
    fila = caso.p.estado("web")
    assert fila["actual"] and not fila["publicada"]
    assert (caso.p._copias("web") / fila["actual"]).is_dir()


def test_un_enlace_con_el_nombre_de_la_marca_no_pisa_nada(caso: Caso, tmp_path: Path) -> None:
    ajeno = tmp_path / "importante.txt"
    ajeno.write_text("no tocar")
    caso.listo()
    (caso.repo / "public" / publicar_revisar.VERSION).symlink_to(ajeno)
    with pytest.raises(publicar.ErrorPublicar, match="enlace"):
        caso.p.publicar("web")
    assert ajeno.read_text() == "no tocar"


def test_lo_publicado_lo_puede_leer_otro_usuario(caso: Caso) -> None:
    caso.listo()
    caso.p.publicar("web")
    ruta = Path(caso.receta["destino"]["ruta"])
    assert ruta.stat().st_mode & 0o777 == 0o755
    assert (ruta / "index.html").stat().st_mode & 0o777 == 0o644


def test_no_sustituye_una_carpeta_que_no_puso_ella(caso: Caso) -> None:
    ruta = Path(caso.receta["destino"]["ruta"])
    ruta.mkdir()
    (ruta / "mio.txt").write_text("no tocar")
    caso.listo()
    with pytest.raises(publicar.ErrorPublicar, match="no la sustituye"):
        caso.p.publicar("web")
    assert (ruta / "mio.txt").read_text() == "no tocar"
    assert caso.p.estado("web")["versiones"] == []


def test_publicado_solo_si_la_direccion_responde_con_la_version(caso: Caso) -> None:
    caso.p.responde = lambda _u, _v: False
    caso.listo()
    with pytest.raises(publicar.ErrorPublicar) as exc:
        caso.p.publicar("web")
    assert exc.value.codigo == "sin_respuesta"
    assert caso.p.estado("web")["publicada"] is False


def test_guarda_cinco_copias(caso: Caso) -> None:
    caso.listo()
    for _ in range(7):
        caso.p.publicar("web")
    assert len(list(caso.p._copias("web").iterdir())) == publicar.GUARDADAS


def test_cloudflare_recibe_la_clave_por_el_entorno_y_no_la_devuelve(
    caso: Caso, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    visto: dict[str, Any] = {}

    def falso(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        visto.update(argv=argv, env=kw["env"])
        return subprocess.CompletedProcess(argv, 1, b"", f"token {CLAVE} malo".encode())

    destino = {"tipo": "cloudflare", "proyecto": "mi-web", "cuenta": "a" * 32, "url": caso.url}
    caso.listo(destino=destino)
    with pytest.raises(publicar.ErrorPublicar, match="Falta la clave"):
        caso.p.publicar("web")
    caso.p.poner_clave("web", CLAVE)
    monkeypatch.setattr(subprocess, "run", falso)
    with pytest.raises(publicar.ErrorPublicar) as exc:
        caso.p.publicar("web")
    assert CLAVE not in str(exc.value) and CLAVE not in " ".join(visto["argv"])
    assert visto["env"]["CLOUDFLARE_API_TOKEN"] == CLAVE
    assert CLAVE not in json.dumps(caso.p.estado("web"))


def test_la_conversacion_prepara_pero_no_publica_ni_aprueba() -> None:
    # Quitar sí (`retirar_web`, `quitar_clave`); sacar algo fuera, nunca.
    assert publicar_mcp.ACCIONES == ("estado", "preparar", "retirar_web", "quitar_clave")


def test_api_pide_sesion_y_csrf(caso: Caso, tmp_path: Path) -> None:
    crear_usuario(tmp_path / "auth.json", "ana", CLAVE)
    (tmp_path / "estaticos").mkdir()
    app = crear_app(
        caso.store,
        None,
        Auth(tmp_path / "auth.json"),
        caso.cfg,
        static_dir=tmp_path / "estaticos",
        usuario="ana",
        registro=Registro([extension(caso.cfg)]),
    )
    with TestClient(app, base_url="https://testserver") as c:
        assert c.post("/api/publicar/web/publicar").status_code >= 400  # sin sesión
        r = c.post("/login", json={"usuario": "ana", "password": CLAVE})
        csrf = {"x-csrf": r.json()["csrf"]}
        assert c.post("/api/publicar/web/publicar").status_code == 403  # sin CSRF
        c.put("/api/publicar/web/receta", json=caso.receta, headers=csrf)
        firma = c.get("/api/publicar/web").json()["firma"]
        r = c.post("/api/publicar/web/publicar", headers=csrf)
        assert r.status_code == 409 and r.json()["error"] == "aprobar"
        assert c.post("/api/publicar/web/aprobar", json={"firma": firma}, headers=csrf).json()[
            "aprobada"
        ]
        assert c.post("/api/publicar/web/publicar", headers=csrf).status_code == 200


@pytest.mark.parametrize(
    "texto",
    [
        "Llama al 612 345 678.",
        "612 34 56 78",
        "Tel.612345678, mañana",
        "612.345.678",
        '"Juan",612345678',
        "1,612345678",
        "<p>Ana,612345678</p>",
        '["Ana,612345678"]',
        "Ana,612345678.",
        "0034612345678",
        "Llama al (612) 345 678",
        "+34 (612) 345 678",
        "+34(612)345678",
        "(934) 123 456",
        "(612)345678.",
    ],
)
def test_ve_un_telefono_como_se_escriba(caso: Caso, texto: str) -> None:
    caso.escribir("public/a.txt", texto)
    informe = publicar_revisar.revisar(caso.repo / "public")
    assert [h["que"] for h in informe.hallazgos] == ["teléfono"]


@pytest.mark.parametrize(
    "texto",
    [
        "3.612345678",
        "612345678,5",
        "ref-612345678",
        "1612345678",
        "a=.612345678",
        "f(a,17,606105819)",
        "[1,606105819,2]",
        "0.0034612345678",
        "f(612)345678",
        "(612) 345 6789",
    ],
)
def test_una_cifra_larga_no_es_un_telefono(caso: Caso, texto: str) -> None:
    caso.escribir("public/a.txt", texto)
    assert publicar_revisar.revisar(caso.repo / "public").hallazgos == []


def test_ve_los_dos_iban_de_una_linea(caso: Caso) -> None:
    caso.escribir("public/a.txt", "ES91 2100 0418 4502 0005 1332 ES79 2100 0813 6101 2345 6789")
    informe = publicar_revisar.revisar(caso.repo / "public")
    assert [h["que"] for h in informe.hallazgos] == ["IBAN", "IBAN"]


def test_tras_volver_atras_no_borra_la_copia_a_la_que_volveria(caso: Caso) -> None:
    caso.listo()
    for n in range(5):
        caso.escribir("public/index.html", f"v{n}")
        caso.p.publicar("web")
    for _ in range(4):
        caso.p.volver("web")
    assert caso.servido() == "v0"
    caso.escribir("public/index.html", "nueva")
    caso.p.publicar("web")
    caso.p.volver("web")
    assert caso.servido() == "v0"


def test_una_carpeta_con_el_nombre_de_la_marca_no_publica(caso: Caso) -> None:
    caso.listo()
    caso.p.publicar("web")
    caso.escribir("public/version-publicada.txt/a.html", "x")
    caso.no_publica("bloqueo", "No se publica")


@pytest.mark.parametrize("que", ["destino", "carpeta", "tipos", "hallazgos"])
def test_dice_que_ha_cambiado_desde_el_si(caso: Caso, que: str) -> None:
    caso.escribir("otra/index.html", "otra")
    caso.listo()
    caso.p.publicar("web")
    assert caso.p.estado("web")["cambio"] is None
    if que == "destino":
        caso.p.preparar(
            "web",
            {**caso.receta, "destino": {**caso.receta["destino"], "url": "http://127.0.0.1:1"}},
        )
    elif que == "carpeta":
        caso.p.preparar("web", {**caso.receta, "carpeta": "otra"})
    elif que == "tipos":
        caso.escribir("public/menu.pdf", "x")
    else:
        caso.escribir("public/contacto.html", "hola@empresa.test")
    fila = caso.p.estado("web")
    assert fila["aprobada"] is False and fila["cambio"]["que"] == [que]
    assert fila["cambio"]["tipos"] == ([".pdf"] if que == "tipos" else [])
    assert len(fila["cambio"]["hallazgos"]) == (que == "hallazgos")
    with pytest.raises(publicar.ErrorPublicar) as exc:
        caso.p.publicar("web")
    assert exc.value.codigo == "aprobar"
    caso.p.responde = lambda _u, _v: True
    caso.aprobar()
    assert caso.p.estado("web")["cambio"] is None and caso.p.publicar("web")["publicada"]


def test_no_ejecuta_nada_del_proyecto(caso: Caso) -> None:
    for extra in ({"construir": "npm run build"}, {"programas": ["build.sh"]}):
        with pytest.raises(ValueError, match="ya lista"):
            caso.p.preparar("web", {**caso.receta, **extra})


def test_vuelve_a_la_que_se_elige_y_a_la_de_hoy(caso: Caso) -> None:
    caso.listo()
    for n in range(3):
        caso.escribir("public/index.html", f"v{n}")
        caso.p.publicar("web")
    ids = [v["id"] for v in caso.p.estado("web")["versiones"]]
    fila = caso.p.volver("web", ids[0])
    assert caso.servido() == "v0"
    assert [v["puedeVolver"] for v in fila["versiones"]] == [False, True, True]
    caso.p.volver("web", ids[2])  # tras volver atrás, la de hoy se recupera
    assert caso.servido() == "v2"
    with pytest.raises(publicar.ErrorPublicar, match="anterior"):
        caso.p.volver("web", "../../otra")


def test_sin_aprobar_no_ofrece_volver(caso: Caso) -> None:
    caso.listo()
    caso.p.publicar("web")
    caso.p.publicar("web")
    fila = caso.p.retirar("web")
    assert fila["cambio"] is None and fila["aprobada"] is False
    assert not fila["puedeVolver"] and not any(v["puedeVolver"] for v in fila["versiones"])
    with pytest.raises(publicar.ErrorPublicar) as exc:
        caso.p.volver("web")
    assert exc.value.codigo == "aprobar"


def test_dice_por_donde_va(caso: Caso, monkeypatch: pytest.MonkeyPatch) -> None:
    vistas: list[Any] = []

    def mira(nombre: str, fn: Any) -> Any:
        def dentro(*a: Any) -> Any:
            if caso.p._fases:  # sin publicar, `estado` relee la carpeta y volvería aquí
                vistas.append((nombre, caso.p.estado("web")["fase"], caso.p.lista()[0]["estado"]))
            return fn(*a)

        return dentro

    caso.listo()
    monkeypatch.setattr(publicar_revisar, "recorrer", mira("copia", publicar_revisar.recorrer))
    monkeypatch.setattr(publicar_destinos, "publicar", mira("envio", publicar_destinos.publicar))
    caso.p.responde = mira("mira", lambda _u, _v: True)
    caso.p.publicar("web")
    assert ("copia", "copia", "publicando") in vistas
    assert ("envio", "subiendo", "publicando") in vistas
    assert ("mira", "comprobando", "publicando") in vistas
    assert caso.p.estado("web")["fase"] is None


def test_un_fallo_del_disco_se_cuenta_y_suelta_el_turno(
    caso: Caso, monkeypatch: pytest.MonkeyPatch
) -> None:
    def lleno(*_a: Any) -> None:
        raise OSError(28, "No space left on device")

    caso.listo()
    with monkeypatch.context() as m:
        m.setattr(publicar.Publicaciones, "_copiar", lleno)
        caso.no_publica_sin_servir("carpeta", "No se pudo copiar")
    assert caso.p.publicar("web")["publicada"]


def test_lista_dice_como_esta_cada_web(caso: Caso) -> None:
    estado = lambda: caso.p.lista()[0]["estado"]  # noqa: E731
    assert estado() == "sin"
    caso.p.preparar("web", caso.receta)
    assert estado() == "aprobar"
    caso.aprobar()
    assert estado() == "lista"
    caso.p.publicar("web")
    assert estado() == "publicada"
    caso.escribir("public/.env", "A=1")
    caso.no_publica("bloqueo", "No se publica")
    assert estado() == "fallo"


def test_la_carta_sale_hasta_el_si_y_se_puede_apartar(caso: Caso) -> None:
    ahora = datetime.now(UTC)
    cartas = lambda: caso.p.pendientes(None, ahora)  # noqa: E731
    assert cartas() == []
    caso.p.preparar("web", caso.receta)
    (carta,) = cartas()
    assert carta["scope"] == "web" and carta["url"] == caso.url
    assert caso.p.pendientes("otro", ahora) == []
    bandeja.descartar(caso.store, carta["key"], ahora=ahora)
    assert cartas() == []
    caso.p.preparar("web", {**caso.receta, "carpeta": "otra"})  # otra receta, otra carta
    assert len(cartas()) == 1
    caso.p.preparar("web", caso.receta)
    bandeja.restaurar(caso.store, carta["key"])
    caso.aprobar()
    assert cartas() == []


@pytest.mark.parametrize(
    ("salida", "dice"),
    [
        ("\x1b[31mAuthentication error [code: 10000]\x1b[0m", "no ha aceptado la clave"),
        ("Project not found. [code: 8000007]", "no encuentro «mi-web»"),
        ("\x1b[31motra cosa\x1b[0m", "No se pudo publicar: otra cosa"),
    ],
)
def test_lo_que_contesta_cloudflare_en_llano(
    caso: Caso, monkeypatch: pytest.MonkeyPatch, salida: str, dice: str
) -> None:
    destino = {"tipo": "cloudflare", "proyecto": "mi-web", "cuenta": "a" * 32, "url": caso.url}
    caso.listo(destino=destino)
    caso.p.poner_clave("web", CLAVE)
    falla = lambda argv, **_kw: subprocess.CompletedProcess(argv, 1, b"", salida.encode())  # noqa: E731
    monkeypatch.setattr(subprocess, "run", falla)
    with pytest.raises(publicar.ErrorPublicar, match=dice):
        caso.p.publicar("web")
    assert "\x1b" not in caso.p.estado("web")["fallo"]


def test_el_tablero_no_deja_escribir_un_si_con_la_extension_apagada(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "c.toml").write_text(f'data_dir = "{tmp_path}"\nextensiones = []\n')
    monkeypatch.setenv("BANDEJA_CONFIG", str(tmp_path / "c.toml"))
    monkeypatch.setenv("BANDEJA_DB", str(tmp_path / "t.db"))
    falsa = ["--coll", "publicaciones", "--id", "web", "--data", '{"aprobado": {}}']
    assert main(["tablero", "set", *falsa]) == 2
    store = Store(tmp_path / "t.db")
    store.set("sessions", "s1", {"scope": "web"}, None)
    (tmp_path / "dump" / "publicaciones").mkdir(parents=True)
    (tmp_path / "dump" / "publicaciones" / "web.json").write_text('{"aprobado": {}}')
    assert main(["tablero", "importar", str(tmp_path / "dump")]) == 2
    assert store.get("publicaciones", "web") is None
