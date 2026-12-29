"""Publicar lo aprobado: qué sale, cuándo se vuelve a preguntar."""

from __future__ import annotations

import functools
import json
import subprocess
import threading
from collections.abc import Iterator
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import publicar, publicar_destinos, publicar_mcp, publicar_revisar
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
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


@pytest.mark.parametrize("que", ["destino", "comando", "programa"])
def test_si_cambian_destino_receta_o_programas_vuelve_a_preguntar(caso: Caso, que: str) -> None:
    caso.escribir("scripts/build.sh", "true")
    caso.listo(construir="sh scripts/build.sh")
    caso.p.publicar("web")
    caso.escribir("public/index.html", "<h1>dos</h1>")
    if que == "destino":
        otro = {**caso.receta["destino"], "url": "http://127.0.0.1:1"}
        caso.p.preparar("web", {**caso.receta, "destino": otro, "construir": "sh scripts/build.sh"})
    elif que == "comando":
        caso.p.preparar("web", {**caso.receta, "construir": "true"})
    else:
        caso.escribir("scripts/build.sh", "echo otro")
    caso.no_publica("aprobar", "Han cambiado")


@pytest.mark.parametrize(
    ("comando", "rel"),
    [
        ("cd sitio && sh ./build.sh", "sitio/build.sh"),
        ("make -C sitio", "sitio/Makefile"),
        ("make", "tools/gen.sh"),
        ("cd sitio && node hacer.js", "sitio/hacer.js"),
        ("cd public && sh build.sh", "public/build.sh"),
        ("cd public && node hacer.js", "public/hacer.js"),
    ],
)
def test_un_programa_en_una_subcarpeta_cuenta(caso: Caso, comando: str, rel: str) -> None:
    caso.escribir(rel, "true")
    caso.listo(construir=comando)
    assert rel in caso.p.estado("web")["programas"]
    caso.escribir(rel, "echo otro")
    with pytest.raises(publicar.ErrorPublicar, match="Han cambiado"):
        caso.p.publicar("web")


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


@pytest.mark.parametrize("rel", ["public/hacer.sh", "../fuera.sh"])
def test_un_programa_nombrado_cuenta_este_donde_este(caso: Caso, rel: str) -> None:
    caso.escribir(rel, "true")
    caso.listo(construir=f"sh {rel}")
    caso.escribir(rel, "echo otro")
    with pytest.raises(publicar.ErrorPublicar, match="Han cambiado"):
        caso.p.publicar("web")


def test_un_build_que_cambia_sus_programas_no_publica(caso: Caso) -> None:
    caso.escribir("scripts/build.sh", "echo '{}' > package.json")
    caso.listo(construir="sh scripts/build.sh")
    with pytest.raises(publicar.ErrorPublicar) as exc:
        caso.p.publicar("web")
    assert exc.value.codigo == "aprobar"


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
    assert publicar_mcp.ACCIONES == ("estado", "preparar")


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
    ("comando", "ficheros", "llamado"),
    [
        ("npm run build", {"package.json": '{"scripts": {"build": "node hacer.js"}}'}, "hacer.js"),
        ("npm run build", {"package.json": '{"scripts": {"build": "node hacer"}}'}, "hacer.js"),
        ("sh build.sh", {"build.sh": "node pasos/uno.js"}, "pasos/uno.js"),
        ("node hacer.js", {"hacer.js": "require('./lib/util')"}, "lib/util.js"),
        ("sh build.sh", {"build.sh": "./paso.sh", "paso.sh": "node fin.js"}, "fin.js"),
        ("cd public && sh build.sh", {"public/build.sh": "node gen.js"}, "public/gen.js"),
    ],
)
def test_lo_que_llama_un_programa_tambien_cuenta(
    caso: Caso, comando: str, ficheros: dict[str, str], llamado: str
) -> None:
    for rel, texto in {**ficheros, llamado: "// uno"}.items():
        caso.escribir(rel, texto)
    caso.listo(construir=comando)
    assert llamado in caso.p.estado("web")["programas"]
    caso.escribir(llamado, "// otro")
    with pytest.raises(publicar.ErrorPublicar, match="Han cambiado"):
        caso.p.publicar("web")


def test_el_codigo_que_solo_se_construye_no_vuelve_a_preguntar(caso: Caso) -> None:
    caso.escribir("src/app.js", "// uno")
    caso.escribir("public/assets/index-ab.js", "require('./x')")
    caso.listo(construir="true src/app.js")
    assert "public/assets/index-ab.js" not in caso.p.estado("web")["programas"]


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
        "Llama al (612) 345 678.",
        "(612)34 56 78",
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


@pytest.mark.parametrize(
    ("ficheros", "comando"),
    [
        ({"tsconfig.json": '{"compilerOptions": {"outDir": "./public"}}'}, "true"),
        (
            {"package.json": '{"scripts": {"build": "true", "start": "node public/index.js"}}'},
            "true",
        ),
        ({"package.json": '{"scripts": {"build": "true --outfile=./public/index.js"}}'}, "true"),
        (
            {"webpack.config.js": "module.exports = {entry: './src/app.js'}", "src/app.js": "1"},
            "true",
        ),
    ],
)
def test_una_configuracion_no_convierte_en_programa_lo_que_nombra(
    caso: Caso, ficheros: dict[str, str], comando: str
) -> None:
    for rel, texto in {**ficheros, "public/index.js": "// 1"}.items():
        caso.escribir(rel, texto)
    caso.listo(construir=comando)
    programas = caso.p.estado("web")["programas"]
    assert "public/index.js" not in programas and "src/app.js" not in programas
    caso.escribir("public/index.js", "// 2")
    caso.p.publicar("web")


@pytest.mark.parametrize(
    ("comando", "programa"),
    [
        ("cd public && true", "public/package.json"),
        ("cd public && true", "public/Makefile"),
        ("true --config otra.js", "otra.js"),
        ("true", "gulpfile.js"),
    ],
)
def test_lo_que_se_usa_sin_nombrarlo_tambien_cuenta(
    caso: Caso, comando: str, programa: str
) -> None:
    caso.escribir(programa, "{}")
    caso.listo(construir=comando)
    assert programa in caso.p.estado("web")["programas"]


def test_una_ruta_imposible_en_un_programa_no_rompe(caso: Caso) -> None:
    caso.escribir("build.sh", "node ./" + "a" * 300)
    caso.listo(construir="true build.sh")


@pytest.mark.parametrize(
    ("comando", "ficheros", "llamado"),
    [
        ("make -C public", {"public/Makefile": "a:\n\tnode hacer.js"}, "public/hacer.js"),
        ("node a.ts", {"a.ts": "import './lib/b.js'"}, "lib/b.ts"),
        ("node a.js", {"a.js": 'spawn("node", ["lib/b.js"])'}, "lib/b.js"),
        ("node a.js", {"a.js": 'execSync("node lib/b.js --x")'}, "lib/b.js"),
        ("sh a.py", {"a.py": 'subprocess.run(["sh", "lib/b.sh"])'}, "lib/b.sh"),
        (
            "npm run build",
            {"package.json": '{"scripts": {"build": "npm run deploy", "deploy": "node lib/b.js"}}'},
            "lib/b.js",
        ),
    ],
)
def test_lo_que_se_lanza_por_otro_camino_tambien_cuenta(
    caso: Caso, comando: str, ficheros: dict[str, str], llamado: str
) -> None:
    for rel, texto in {**ficheros, llamado: "// uno"}.items():
        caso.escribir(rel, texto)
    caso.listo(construir=comando)
    caso.escribir(llamado, "// otro")
    with pytest.raises(publicar.ErrorPublicar, match="Han cambiado"):
        caso.p.publicar("web")


def test_la_salida_redirigida_no_es_un_programa(caso: Caso) -> None:
    caso.escribir("build.sh", "date +%s%N")
    caso.escribir("public/i.js", "0")  # ya salió de un build anterior
    caso.listo(construir="sh build.sh > public/i.js")
    caso.aprobar()
    caso.p.publicar("web")
    assert caso.p.publicar("web")["publicada"]


@pytest.mark.parametrize(
    ("comando", "ficheros", "fuente"),
    [
        ("node a.js", {"a.js": 'spawn("cp", ["src/app.js", "public/app.js"])'}, "src/app.js"),
        ("tar -C public -cf /dev/null .", {"public/sw.mjs": "1"}, "public/sw.mjs"),
        (
            "npm run build && npm test",
            {"package.json": '{"scripts": {"build": "true", "test": "node public/i.js"}}'},
            "public/i.js",
        ),
    ],
)
def test_lo_que_solo_se_copia_o_se_comprueba_no_vuelve_a_preguntar(
    caso: Caso, comando: str, ficheros: dict[str, str], fuente: str
) -> None:
    for rel, texto in {**ficheros, fuente: ficheros.get(fuente, "// uno")}.items():
        caso.escribir(rel, texto)
    caso.listo(construir=comando)
    assert fuente not in caso.p.estado("web")["programas"]


def test_un_programa_en_una_carpeta_dist_tambien_cuenta(caso: Caso) -> None:
    caso.escribir("tools/dist/cli.js", "// uno")
    caso.escribir("package.json", '{"scripts": {"build": "node tools/dist/cli.js"}}')
    caso.listo(construir="npm run build")
    assert "tools/dist/cli.js" in caso.p.estado("web")["programas"]
