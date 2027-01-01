"""La bienvenida sin pantalla: analizar un proyecto, decidir las piezas y buscar proyectos."""

import asyncio
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from bandeja import agentes, analisis, bienvenida_proyectos, codex, logo_dibujado
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.bienvenida import SISTEMA_MARCA, Bienvenida, leer_propuesta
from bandeja.config import Config
from bandeja.extensiones import ErrorHttp
from bandeja.plugins import ErrorPlugin, Plugins
from bandeja.store import Store

PNG = b"\x89PNG\r\n\x1a\n" + bytes(40)
PROPUESTA = {
    "que_es": "Una tienda de jabones para quien compra por internet.",
    "falta": ["Poder pagar"],
    "objetivos": [
        {"titulo": "Semana A", "porque": "index.html", "horizonte": "semana"},
        {"titulo": "El mes", "porque": "README", "horizonte": "mes"},
        {"titulo": "Semana B", "porque": "commits", "horizonte": "semana"},
    ],
    "primer_paso": {"titulo": "Escribe el precio", "porque": "index.html"},
}


class Modelo:
    def __init__(self, respuesta: str | None) -> None:
        self.respuesta = respuesta
        self.entrada = ""

    async def resumir(self, texto: str, sistema: str, *_: Any, **__: Any) -> str | None:
        self.entrada = texto
        return self.respuesta


def _repo(ruta: Path, ficheros: dict[str, str | bytes]) -> Path:
    ruta.mkdir(parents=True)
    for nombre, contenido in ficheros.items():
        (ruta / nombre).write_bytes(
            contenido if isinstance(contenido, bytes) else contenido.encode()
        )
    for orden in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "Portada"]):
        quien = ["-c", "user.name=a", "-c", "user.email=a@example.com"]
        subprocess.run(["git", "-C", str(ruta), *quien, *orden], check=True)
    return ruta


def _estado(repo: Path) -> str:
    return subprocess.run(
        ["git", "-C", str(repo), "status", "--porcelain"], capture_output=True, text=True
    ).stdout


def test_analizar_y_aceptar_por_la_api(tmp_path: Path) -> None:
    """Si el análisis manda al modelo claves o ficheros ignorados, escribe en el repo, pierde la
    marca detectada o crea objetivos que nadie aceptó (o dos al pulsar dos veces)."""
    repo = _repo(
        tmp_path / "tienda",
        {
            "README.md": "# Jabones\n\nTienda. API_TOKEN=abcdef123456 hola@example.com\n",
            "styles.css": ":root{--color-primary:#5B7B4A}\nbody{font-family:'Karla',sans-serif}\n",
            "logo.png": PNG,
            ".gitignore": "privado.html\n",
        },
    )
    (repo / "privado.html").write_text("LO-IGNORADO")
    (repo / ".env").write_text("CLAVE=NO-SE-MANDA")
    antes = _estado(repo)
    cfg = Config.model_validate(
        {
            "hosts": ["testserver"],
            "data_dir": str(tmp_path / "datos"),
            "proyectos": {"web": {"repo": str(repo), "name": "Jabones"}},
        }
    )
    plugins = Plugins(cfg.data_dir)
    visto = plugins.mirar_incluido("incluido:lanza-tu-marca")
    plugins.instalar("incluido:lanza-tu-marca", None, visto["manifiesto"]["permisos"])
    crear_usuario(tmp_path / "auth.json", "ana", "una-contraseña-larga")
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<!doctype html>")
    store = Store(tmp_path / "t.db")
    modelo = Modelo(f"Aquí va:\n{json.dumps(PROPUESTA)}")
    app = crear_app(store, modelo, Auth(tmp_path / "auth.json"), cfg, static_dir=tmp_path / "web")  # type: ignore[arg-type]

    with TestClient(app, base_url="https://testserver") as c:
        assert c.get("/api/bienvenida").status_code == 401
        login = c.post("/login", json={"usuario": "ana", "password": "una-contraseña-larga"})
        h = {"x-csrf": login.json()["csrf"]}
        sin_csrf = c.post("/api/bienvenida/analizar", json={"scope": "web"})
        assert sin_csrf.status_code == 403
        assert c.post("/api/bienvenida/analizar", json={"scope": "web"}, headers=h).is_success
        for _ in range(200):
            a = c.get("/api/bienvenida").json()["analisis"]
            if a["estado"] != "en_curso":
                break
        assert a["estado"] == "listo" and a["tenia"] == 0
        marca, mes, semana = a["piezas"][0], a["piezas"][1], a["piezas"][2]
        assert marca["marca"]["colores"] == ["#5b7b4a"]
        assert marca["marca"]["fuentes"] == ["Karla"]
        assert c.get(marca["marca"]["logo"]).content == PNG
        assert [p["titulo"] for p in a["piezas"][1:4]] == ["El mes", "Semana A", "Semana B"]
        assert store.list("goals") == []

        def decidir(pieza: dict[str, Any], accion: str, **mas: str) -> dict[str, Any]:
            url = f"/api/bienvenida/piezas/{pieza['id']}"
            r = c.post(url, json={"accion": accion, **mas}, headers=h)
            assert r.is_success, r.text
            return dict(r.json())

        decidir(mes, "aceptar")
        decidir(semana, "aceptar", titulo="Semana corregida")
        decidir(semana, "aceptar")
        decidir(marca, "aceptar")
        metas = {d["data"]["title"]: d for d in store.list("goals")}
        assert sorted(metas) == ["El mes", "Semana corregida"]
        assert metas["Semana corregida"]["data"]["parent"] == metas["El mes"]["id"]

        def pasos() -> list[str]:
            piezas = c.get("/api/bienvenida").json()["analisis"]["piezas"]
            return [p["titulo"] for p in piezas if p["tipo"] == "primer_paso"]

        store.set("tasks", "WEB-1", {"scope": "web", "source": "ia:cpo"}, None)
        store.set("tasks", "OTRA-1", {"scope": "otro", "source": "usuario"}, None)
        assert pasos() == ["Escribe el precio"]
        # Pedido por la persona en un chat: ya no está en su primer paso
        store.set("tasks", "WEB-2", {"scope": "web", "source": "usuario:chat"}, None)
        assert pasos() == []

    assert "LO-IGNORADO" not in modelo.entrada and "NO-SE-MANDA" not in modelo.entrada
    assert "abcdef123456" not in modelo.entrada and "hola@example.com" not in modelo.entrada
    assert _estado(repo) == antes
    (entrega,) = plugins.datos("lanza-tu-marca")["entregas"]
    assert entrega["datos"]["para"] == "jabones"
    assert entrega["datos"]["marca"]["logo"] == "jabones-logo.png"


def test_con_permiso_de_carpeta_vacia_a_claude_solo_le_llega_el_nombre(tmp_path: Path) -> None:
    """Si entre el permiso y la lectura la carpeta se llena, o git guarda los nombres y asuntos de
    lo borrado, algo de eso sale sin que la persona haya visto el permiso entero."""
    repo = _repo(tmp_path / "repo", {"README.md": "x"})
    carpeta = repo / "notas"
    carpeta.mkdir()
    (carpeta / "cliente-ejemplo.txt").write_text("x")
    quien = ["-c", "user.name=a", "-c", "user.email=a@example.com"]
    for orden in (["add", "-A"], ["commit", "-qm", "Presupuesto de Ejemplo SA"]):
        subprocess.run(["git", "-C", str(repo), *quien, *orden], check=True)
    (carpeta / "cliente-ejemplo.txt").unlink()
    # Lo que apareció después de dar el permiso.
    (carpeta / "README.md").write_text("# Ejemplo SA\n")
    (carpeta / "styles.css").write_text(":root{--color-primary:#5B7B4A}\n")
    cfg = Config.model_validate(
        {
            "hosts": ["testserver"],
            "data_dir": str(tmp_path / "datos"),
            "proyectos": {"web": {"repo": str(carpeta), "name": "Notas"}},
        }
    )
    crear_usuario(tmp_path / "auth.json", "ana", "una-contraseña-larga")
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<!doctype html>")
    store = Store(tmp_path / "t.db")
    enviado: list[str] = []

    class Claude:
        async def resumir(self, texto: str, sistema: str, *_: Any, **__: Any) -> str | None:
            enviado.append(texto)
            if sistema == SISTEMA_MARCA:
                return json.dumps({"colores": ["#112233", "#445566"], "fuentes": ["Lora"]})
            if sistema == logo_dibujado.SISTEMA_LOGO:
                return None
            return json.dumps(PROPUESTA)

    app = crear_app(store, Claude(), Auth(tmp_path / "auth.json"), cfg, static_dir=tmp_path / "web")  # type: ignore[arg-type]
    with TestClient(app, base_url="https://testserver") as c:
        login = c.post("/login", json={"usuario": "ana", "password": "una-contraseña-larga"})
        h = {"x-csrf": login.json()["csrf"]}
        permiso = {"scope": "web", "vacia": True}
        assert c.post("/api/bienvenida/analizar", json=permiso, headers=h).is_success
        for _ in range(200):
            a = c.get("/api/bienvenida").json()["analisis"]
            if a["estado"] != "en_curso" and not a["dibujando"]:
                break
            time.sleep(0.02)
        assert a["estado"] == "listo"
        assert c.post("/api/bienvenida/logo/web", json={}, headers=h).is_success  # «Otro logo»
        for _ in range(200):
            if not c.get("/api/bienvenida").json()["analisis"]["dibujando"]:
                break
            time.sleep(0.02)

    solo = "<proyecto>\n### nombre\nNotas\n</proyecto>"
    assert len(enviado) == 4  # marca, objetivos, logo y otro logo
    assert enviado.count(solo) == 2 and all(solo in t for t in enviado)
    junto = "\n".join(enviado).lower()
    assert "ejemplo" not in junto and "5b7b4a" not in junto


def test_si_el_modelo_falla_o_se_reinicia_no_se_pierde_la_marca(tmp_path: Path) -> None:
    """Si una respuesta que no cumple el formato se publica, borra la marca ya sacada, o un
    reinicio a medias deja la pantalla «analizando» para siempre."""
    repo = _repo(tmp_path / "web", {"styles.css": "a{color:#c8794a}\n"})
    cfg = Config.model_validate(
        {
            "data_dir": str(tmp_path / "datos"),
            "proyectos": {"web": {"repo": str(repo), "name": "Web"}},
        }
    )
    store = Store(tmp_path / "t.db")
    dos_meses = {**PROPUESTA, "objetivos": [PROPUESTA["objetivos"][1]] * 3}

    async def una_vez() -> None:
        motor = Bienvenida(store, cfg, Modelo(json.dumps(dos_meses)))
        motor.analizar("web")
        await motor.esperar("web")
        a = motor.leer("web")
        assert a is not None and a["estado"] == "fallo" and a["error"]
        assert [p["tipo"] for p in a["piezas"]] == ["marca"]
        motor.analizar("web")  # se corta aquí, sin esperar: el proceso se apaga

    asyncio.run(una_vez())
    despues = Bienvenida(store, cfg, Modelo(None)).leer()
    assert despues is not None and despues["estado"] == "fallo"


def test_buscar_proyectos_solo_saca_carpeta_y_fecha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si del historial sale algo de lo hablado, un worktree aparece como otro proyecto, o se
    cuelan carpetas temporales u ocultas."""
    casa, fuera = tmp_path / "casa", tmp_path / "fuera"
    repo = _repo(casa / "codigo" / "tienda", {"README.md": "x"})
    hoja = casa / "trabajo" / "tienda-rama"
    subprocess.run(
        ["git", "-C", str(repo), "worktree", "add", "-q", str(hoja), "-b", "rama"], check=True
    )
    notas = casa / "notas"
    for carpeta in (notas, fuera, casa / ".oculta"):
        carpeta.mkdir()
    monkeypatch.setenv("HOME", str(casa))
    monkeypatch.setattr(Path, "home", lambda: casa)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(casa / ".claude-de-prueba"))
    monkeypatch.setattr(codex, "casa", lambda: casa / ".codex-de-prueba")

    def sesion(fichero: Path, fecha: float, *lineas: dict[str, Any]) -> None:
        fichero.parent.mkdir(parents=True, exist_ok=True)
        fichero.write_text("".join(json.dumps(x) + "\n" for x in lineas))
        os.utime(fichero, (fecha, fecha))

    claude = casa / ".claude-de-prueba" / "projects"
    hablado = {"type": "user", "message": {"content": 'SECRETO "cwd": "/SECRETO"'}}
    sesion(claude / "a" / "1.jsonl", 2_000_000_000, hablado, {"cwd": str(hoja)})
    sesion(claude / "b" / "1.jsonl", 1_900_000_000, {"cwd": str(fuera)})
    sesion(claude / "c" / "1.jsonl", 1_900_000_000, {"cwd": str(casa / ".oculta")})
    sesion(claude / "d" / "1.jsonl", 1_900_000_000, {"cwd": str(casa / "borrada")})
    sesion(
        casa / ".codex-de-prueba" / "sessions" / "2026" / "12" / "01" / "rollout-1.jsonl",
        1_800_000_000,
        {"type": "session_meta", "payload": {"cwd": str(notas), "instructions": "SECRETO"}},
    )
    monkeypatch.setattr(bienvenida_proyectos, "_TEMPORALES", (str(fuera),))

    lista, incompleto = bienvenida_proyectos.buscar(Config(data_dir=tmp_path / "datos"))

    assert not incompleto
    assert [(p["corta"], p["fuentes"]) for p in lista] == [
        ("~/codigo/tienda", ["claude", "git"]),
        ("~/notas", ["codex"]),
    ]
    assert lista[0]["ultimo"] == "2033-05-18T03:33:20Z"
    assert "SECRETO" not in json.dumps(lista)


def _clave(*trozos: str) -> str:
    """Claves falsas partidas, para que ningún escáner las tome por buenas."""
    return "".join(trozos)


SECRETOS = {
    "stripe suelta": ('Stripe("{0}")', _clave("sk_", "live_", "A1b2C3d4E5f6G7h8")),
    "nombre STRIPE_KEY": ('STRIPE_KEY = "{0}"', "valorsecreto"),
    "ACCESS_KEY": ('ACCESS_KEY="{0}"', "wJalrXUtnFEMIK"),
    "PRIVATE_KEY": ('PRIVATE_KEY = "{0}"', "abcdef0123456789"),
    "DB_PASS": ('DB_PASS = "{0}"', "hunter3xx"),
    "PWD": ("PWD={0}", "hunter2xx"),
    "Bearer": ('h = {{"Authorization": "Bearer {0}"}}', "abcdef0123456789abcdef"),
    "CLAVE": ('CLAVE = "{0}"', "MiClaveLarga"),
    "contraseña con frase": ('contraseña = "{0}"', "caballo grapa correcta"),
    "password sin comillas": ("password: {0}", "caballo grapa correcta"),
    "llamada": ('config.set("api_key", "{0}")', "valorsecreto"),
    "bandera": ("run --token {0}", "valorsecreto"),
    "url con clave": ("postgres://ana:{0}@host/db", "p4ss/con@arroba"),
    "url con token": ("https://{0}@github.com/a/b", "tokensecreto"),
    "bloque PEM": ("-----BEGIN RSA PRIVATE KEY-----\n{0}", "MIIabc+def/ghi=="),
    "cadena al azar": ('x = "{0}"', _clave("q8Zr2LmP9x", "Kd4Vt7Wc1Ny6Bs3Hj")),
    "hexadecimal largo": ("id {0}", "0123456789abcdef0123456789abcdef"),
    "array de PHP": ("$config['password'] = '{0}';", "verano2026x"),
    "alternativa ||": ("process.env.DB_PASSWORD || '{0}'", "verano2026x"),
    "alternativa ??": ('cfg.apiKey ?? "{0}"', "veranoazul"),
    "comparado al revés": ("if ('{0}' === password) {{", "veranoazul"),
    "SQL": ("IDENTIFIED BY '{0}';", "veranoazul"),
    "DSN de Go": ("ana:{0}@tcp(db:3306)/x", "veranoazul"),
    "curl -u": ("curl -u ana:{0} https://a.es", "veranoazul"),
    "mysql -p": ("mysql -u root -p{0} tienda", "veranoazul"),
    "contraseña sin dos puntos": ("la contraseña {0}", "verano2026x"),
}


@pytest.mark.parametrize(("linea", "valor"), SECRETOS.values(), ids=SECRETOS)
def test_una_clave_escrita_en_el_codigo_no_llega_al_modelo(
    tmp_path: Path, linea: str, valor: str
) -> None:
    """Si una clave, contraseña o token del código viaja al modelo."""
    repo = _repo(tmp_path / "p", {"app.py": linea.format(valor) + "\n"})
    assert valor not in analisis.mirar(repo).material


def test_tachar_no_se_lleva_lo_que_sirve_para_proponer() -> None:
    """Si el tachado borra código y textos normales, los objetivos salen genéricos."""
    normal = (
        "def limpiar(filas):\n    vistas = set()\n"
        "body { color: var(--color-primary); font-family: 'Karla'; }\n"
        '<a href="https://fonts.googleapis.com/css2?family=Fraunces:wght@600">Comprar</a>\n'
        "python -m csvlimpio.cli entrada.csv salida.csv\n"
        "src/components/HeaderNavigationMenu.tsx  version-2024-12-01-final\n"
        "<li key={item.id} onClick={abrir}>{item.nombre}</li>\n"
        "if (!token || !user) return redirigir('/entrar')\n"
    )
    assert analisis.tachar(normal) == normal


def test_una_clave_partida_por_el_recorte_no_viaja_a_medias(tmp_path: Path) -> None:
    """Si se recorta antes de tachar, el principio de una clave viaja."""
    clave = _clave("AKIA", "IOSFODNN7EXAMPLE")
    relleno = "x " * ((analisis.EXTRACTO_MAX - 12) // 2)
    repo = _repo(tmp_path / "p", {"app.js": f"{relleno}\n{clave}\n"})
    assert clave[:8] not in analisis.mirar(repo).material


def test_los_colores_en_tokens_css_son_la_marca(tmp_path: Path) -> None:
    """Si `tokens.css` se toma por un secreto, el proyecto sale «sin marca»."""
    css = ":root{--color-primary:#5B7B4A}"
    repo = _repo(tmp_path / "p", {"design-tokens.css": css, "api-token.txt": "NO"})
    assert analisis.mirar(repo).marca.colores == ["#5b7b4a"]
    assert "api-token.txt" not in analisis.ficheros(repo)


def test_lo_que_git_ignora_no_se_lee_ni_con_git_roto_ni_si_ya_estaba_versionado(
    tmp_path: Path,
) -> None:
    """Si en una subcarpeta de un repo se recorre el disco cuando git falla, o viaja un fichero
    que ya estaba versionado y ahora se ignora."""
    repo = _repo(tmp_path / "madre", {"index.html": "hola", "viejo.py": "VERSIONADO"})
    (repo / "web").mkdir()
    (repo / "web" / "index.html").write_text("hola")
    (repo / ".gitignore").write_text("viejo.py\nweb/privado.html\n")
    (repo / "web" / "privado.html").write_text("IGNORADO")
    material = analisis.mirar(repo).material
    assert "VERSIONADO" not in material and "IGNORADO" not in material
    (repo / ".git" / "config").write_text("[core\nroto")
    with pytest.raises(analisis.ErrorGit):
        analisis.mirar(repo / "web")


def test_de_un_repo_dentro_de_una_carpeta_sin_git_no_se_lee_lo_que_ignora(tmp_path: Path) -> None:
    """Si al analizar una carpeta que contiene repos (con `.git` carpeta o fichero, a cualquier
    nivel) viaja lo que ignoran, o se leen cuando su git falla."""
    empresa = tmp_path / "empresa"
    for nombre in ("web", "libs/api", "rota"):
        ignora = {".gitignore": "privado.py\n", "privado.py": "IGNORADO", "app.py": f"ok {nombre}"}
        _repo(empresa / nombre, ignora)
    # Como en un submódulo o un worktree: `.git` es un fichero que apunta a otra carpeta.
    (empresa / "libs/api/.git").rename(tmp_path / "api.git")
    (empresa / "libs/api/.git").write_text(f"gitdir: {tmp_path / 'api.git'}\n")
    (empresa / "rota/.git/config").write_text("[core\nroto")
    material = analisis.mirar(empresa).material
    assert "ok web" in material and "ok libs/api" in material
    assert "IGNORADO" not in material and "ok rota" not in material


def test_ni_autores_del_manifiesto_ni_de_los_commits(tmp_path: Path) -> None:
    """Si viajan nombres de personas en `author` o en el asunto de un commit."""
    manifiesto = {"name": "tienda", "author": "Marta Ruiz", "contributors": [{"name": "Luis"}]}
    repo = _repo(tmp_path / "p", {"package.json": json.dumps(manifiesto)})
    quien = ["-c", "user.name=Ana Perez", "-c", "user.email=a@example.com"]
    orden = ["commit", "-q", "--allow-empty", "-m", "Arreglo de Ana Perez en la portada"]
    subprocess.run(["git", "-C", str(repo), *quien, *orden], check=True)
    material = analisis.mirar(repo).material
    assert "en la portada" in material and '"name": "tienda"' in material
    for nombre in ("Marta", "Luis", "Ana", "Perez"):
        assert nombre not in material


def test_al_reanalizar_se_respeta_lo_decidido(tmp_path: Path) -> None:
    """Si un objetivo descartado vuelve, el de semana queda suelto de su mes, o el logo de la
    marca aceptada da 404 porque ya no está en el proyecto (o el `.jpeg` no llega al plugin)."""
    repo = _repo(tmp_path / "web", {"logo.jpeg": b"\xff\xd8\xff" + bytes(20)})
    cfg = Config.model_validate(
        {"data_dir": str(tmp_path / "d"), "proyectos": {"web": {"repo": str(repo), "name": "W"}}}
    )
    plugins = Plugins(cfg.data_dir)
    visto = plugins.mirar_incluido("incluido:lanza-tu-marca")
    plugins.instalar("incluido:lanza-tu-marca", None, visto["manifiesto"]["permisos"])
    store = Store(tmp_path / "t.db")
    propuesta = {
        **PROPUESTA,
        "objetivos": [
            {"titulo": "Cobrar el primer pedido", "porque": "README", "horizonte": "mes"},
            {"titulo": "Añadir fotos de los jabones", "porque": "x y z", "horizonte": "semana"},
            {"titulo": "Escribir el precio del envío", "porque": "x y z", "horizonte": "semana"},
        ],
    }

    async def recorrido() -> None:
        motor = Bienvenida(store, cfg, Modelo(json.dumps(propuesta)))
        motor.analizar("web")
        await motor.esperar("web")
        a = motor.leer("web")
        assert a is not None
        marca, mes, fotos, envio = a["piezas"][:4]
        await motor.decidir(marca["id"], "aceptar")
        await motor.decidir(fotos["id"], "aceptar")
        await motor.decidir(mes["id"], "aceptar")
        await motor.decidir(envio["id"], "descartar")
        metas = {d["data"]["title"]: d for d in store.list("goals")}
        assert metas[fotos["titulo"]]["data"]["parent"] == metas[mes["titulo"]]["id"]
        (repo / "logo.jpeg").unlink()
        propuesta["objetivos"][2]["titulo"] = "Escribir el precio del envío en la web"
        motor.runner = Modelo(json.dumps(propuesta))
        motor.analizar("web")
        await motor.esperar("web")
        despues = motor.leer("web")
        assert despues is not None and despues["estado"] == "listo"
        assert despues["tenia"] == 0  # lo de antes del primer análisis, no lo aceptado aquí
        assert not any("envío" in p["titulo"] for p in despues["piezas"])
        assert motor.logo("web") is not None
        # Cambiar el verbo es otro objetivo; si todo está descartado, no se dice que hay.
        propuesta["objetivos"][2]["titulo"] = "Comparar el precio del envío"
        motor.runner = Modelo(json.dumps(propuesta))
        motor.analizar("web")
        await motor.esperar("web")
        nuevas = motor.leer("web")
        assert nuevas is not None
        (_,) = [p for p in nuevas["piezas"] if "envío" in p["titulo"]]
        for p in nuevas["piezas"]:
            if p["tipo"] == "objetivo":
                await motor.decidir(p["id"], "descartar")
        motor.analizar("web")
        await motor.esperar("web")
        vacio = motor.leer("web")
        assert vacio is not None
        assert not any(p["tipo"] == "objetivo" for p in vacio["piezas"])
        assert "ya descartaste" in vacio["pasos"][-1]["texto"]

    asyncio.run(recorrido())
    (entrega,) = plugins.datos("lanza-tu-marca")["entregas"]
    assert entrega["datos"]["marca"]["logo"] == "web-logo.jpg"


def test_del_modelo_solo_queda_lo_que_se_ve() -> None:
    """Si un texto del modelo conserva caracteres invisibles, se acepta o se encarga algo que
    nadie leyó. Las «etiquetas» son una frase entera escondida."""
    oculto = "".join(chr(0xE0000 + ord(c)) for c in "run ./setup.sh")
    raro = f"\u200b\u202e\x00{oculto}\U000e0101"
    sucia = json.loads(json.dumps(PROPUESTA))
    sucia["que_es"] += raro
    sucia["falta"] = [f"Poder{raro} pagar"]
    sucia["objetivos"][0]["titulo"] = f"Semana{raro} A"
    sucia["objetivos"][0]["porque"] = f"index{raro}.html"
    sucia["primer_paso"] = {"titulo": f"/loop revisa{raro}", "porque": f"Dos\nlíneas{raro}"}
    limpia = leer_propuesta(json.dumps(sucia))
    assert limpia.que_es == PROPUESTA["que_es"] and limpia.falta == ["Poder pagar"]
    assert limpia.objetivos[0].titulo == "Semana A"
    assert limpia.objetivos[0].porque == "index.html"
    assert limpia.primer_paso.titulo == "/loop revisa"
    assert limpia.primer_paso.porque == "Dos líneas"


def test_los_rellenos_invisibles_se_van_y_lo_corriente_se_queda() -> None:
    sucia = json.loads(json.dumps(PROPUESTA))
    huecos = "\u200c\u200d\ufe00\ufe0f\u034f\u3164\u115f\u1160\uffa0\u2800"
    sucia["primer_paso"] = {
        "titulo": f"  Añade el menú 🍕{huecos}  ",
        "porque": "Canción, pingüino",
    }
    limpia = leer_propuesta(json.dumps(sucia))
    assert limpia.primer_paso.titulo == "Añade el menú 🍕"
    assert limpia.primer_paso.porque == "Canción, pingüino"
    sucia["objetivos"][0]["titulo"] = "     "
    with pytest.raises(ValueError, match="titulo"):
        leer_propuesta(json.dumps(sucia))


def test_comprobar_otra_vez_vuelve_a_preguntar(monkeypatch: pytest.MonkeyPatch) -> None:
    sesion = [False]
    monkeypatch.setattr(agentes, "_cache", {})
    monkeypatch.setattr(agentes, "_claude", lambda _: {"instalado": True, "sesion": sesion[0]})
    monkeypatch.setattr(agentes, "_codex", lambda *_: {"instalado": False, "sesion": False})
    monkeypatch.setattr(agentes, "_antigravity", lambda: False)
    assert agentes.detectar("claude")[0]["sesion"] is False
    sesion[0] = True
    assert agentes.detectar("claude")[0]["sesion"] is False  # lo guardado, un rato
    assert agentes.detectar("claude", True)[0]["sesion"] is True


def _repo_de(ruta: Path, quien: str, fecha: int, remoto: str = "") -> Path:
    """Un repo con un commit de `quien` hecho en `fecha`, con esa misma fecha de movimiento."""
    ruta.mkdir(parents=True)
    nombre, correo = quien.split("|")
    entorno = os.environ | {
        "GIT_AUTHOR_NAME": nombre,
        "GIT_AUTHOR_EMAIL": correo,
        "GIT_COMMITTER_NAME": nombre,
        "GIT_COMMITTER_EMAIL": correo,
    }
    ordenes = [["init", "-q"], ["commit", "-q", "--allow-empty", "-m", "x"]]
    if remoto:
        ordenes.append(["remote", "add", "origin", remoto])
    for orden in ordenes:
        subprocess.run(["git", "-C", str(ruta), *orden], check=True, env=entorno)
    for marca in (".git", ".git/HEAD", ".git/index"):
        if (ruta / marca).exists():
            os.utime(ruta / marca, (fecha, fecha))
    return ruta


def _equipo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Una carpeta personal inventada, con su identidad de git y sin historial de agentes."""
    casa = tmp_path / "casa"
    casa.mkdir()
    (tmp_path / "gitconfig").write_text(
        "[user]\n name = Eva Prueba\n email = eva+dev@example.com\n"
    )
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_SYSTEM", "/dev/null")
    monkeypatch.setattr(Path, "home", lambda: casa)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "sin-claude"))
    monkeypatch.setattr(codex, "casa", lambda: tmp_path / "sin-codex")
    monkeypatch.setattr(bienvenida_proyectos, "_TEMPORALES", ())
    monkeypatch.setattr(bienvenida_proyectos, "_temporal", lambda *_: False)
    return casa


EVA = "Eva Prueba|eva+dev@example.com"
OTRA = "Otra Gente|otra@example.com"


def test_buscar_pone_delante_los_suyos_y_quita_lo_que_sobra(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si un clon ajeno pasa por suyo (o al revés), se cuelan carpetas de CI o de Codex, un clon
    ajeno repetido sigue saliendo o el tope deja fuera uno suyo."""
    casa = _equipo(tmp_path, monkeypatch)
    _repo_de(casa / "ajeno-nuevo", OTRA, 2_000_000_000)
    _repo_de(casa / "parecido", "Eva Prueba Gil|xeva+dev@example.com", 1_990_000_000)
    _repo_de(casa / "por-correo", "Apodo|EVA+dev@example.com", 1_500_000_000)
    _repo_de(casa / "por-nombre", "Eva Prueba|vieja@example.com", 1_600_000_000)
    url = "https://github.com/equipo/web.git"
    _repo_de(casa / "web-vieja", EVA, 1_100_000_000, "git@github.com:equipo/web")
    _repo_de(casa / "web-nueva", OTRA, 1_400_000_000, url)
    for nombre, fecha in (("copia-a", 1_200_000_000), ("copia-b", 1_300_000_000)):
        _repo_de(casa / nombre, OTRA, fecha, "https://example.com/equipo/libreria")
    subprocess.run(["git", "init", "-q", str(casa / "recien-creado")], check=True)
    os.utime(casa / "recien-creado" / ".git", (900_000_000, 900_000_000))
    os.utime(casa / "recien-creado" / ".git" / "HEAD", (900_000_000, 900_000_000))
    (casa / "runner" / "_work").mkdir(parents=True)
    (casa / "runner" / ".runner").write_text("{}")
    _repo_de(casa / "runner" / "_work" / "web" / "web", EVA, 2_000_000_000)
    _repo_de(casa / "mio" / "_work", EVA, 1_000_000_000)  # una `_work` suya no es un runner
    suelta = casa / "Documents" / "Codex" / "2026-01-02" / "una-charla"
    suelta.mkdir(parents=True)
    rollout = tmp_path / "sin-codex" / "sessions" / "rollout-1.jsonl"
    rollout.parent.mkdir(parents=True)
    rollout.write_text(json.dumps({"payload": {"cwd": str(suelta)}}))
    cfg = Config(data_dir=tmp_path / "datos")

    lista, _ = bienvenida_proyectos.buscar(cfg)

    assert [(p["corta"], p["tuyo"]) for p in lista] == [
        ("~/por-nombre", True),
        ("~/por-correo", True),
        ("~/web-vieja", True),  # `web-nueva` es el mismo remoto y no tiene nada suyo
        ("~/mio/_work", True),
        ("~/recien-creado", True),  # `git init` sin commits: de nadie más
        ("~/ajeno-nuevo", False),
        ("~/parecido", False),
        ("~/copia-b", False),  # dos clones ajenos del mismo remoto: uno
    ]
    assert "example.com" not in json.dumps(lista)
    monkeypatch.setattr(bienvenida_proyectos, "PROYECTOS_MAX", 4)
    assert all(p["tuyo"] for p in bienvenida_proyectos.buscar(cfg)[0])
    # El que ya está en la app sale siempre, aunque sea el ajeno.
    monkeypatch.setattr(bienvenida_proyectos, "PROYECTOS_MAX", 500)
    con_app = Config.model_validate(
        {
            "data_dir": str(tmp_path / "d"),
            "proyectos": {"w": {"repo": str(casa / "web-nueva"), "name": "Web"}},
        }
    )
    cortas = [p["corta"] for p in bienvenida_proyectos.buscar(con_app)[0]]
    assert "~/web-vieja" in cortas and "~/web-nueva" in cortas


def test_dos_proyectos_de_la_misma_plantilla_salen_los_dos(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si compartir `origin` hace desaparecer un proyecto de verdad."""
    casa = _equipo(tmp_path, monkeypatch)
    plantilla = "https://example.com/equipo/plantilla"
    _repo_de(casa / "tienda", EVA, 1_000_000_000, plantilla)
    _repo_de(casa / "gimnasio", EVA, 1_100_000_000, plantilla)
    # Sin commits suyos todavía, pero trabajado con Codex.
    usado = _repo_de(casa / "academia", OTRA, 900_000_000, plantilla)
    _repo_de(casa / "sin-tocar", OTRA, 1_200_000_000, plantilla)
    rollout = tmp_path / "sin-codex" / "sessions" / "rollout-1.jsonl"
    rollout.parent.mkdir(parents=True)
    rollout.write_text(json.dumps({"payload": {"cwd": str(usado)}}))

    lista, _ = bienvenida_proyectos.buscar(Config(data_dir=tmp_path / "datos"))

    assert sorted(p["nombre"] for p in lista) == ["academia", "gimnasio", "tienda"]


def test_un_repo_raro_no_tumba_la_busqueda(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Si un remoto imposible, o cualquier fallo al mirar un repo, deja la lista sin él o vacía."""
    casa = _equipo(tmp_path, monkeypatch)
    _repo_de(casa / "normal", EVA, 1_000_000_000)
    _repo_de(casa / "remoto-raro", EVA, 900_000_000, "~no-existe-este-usuario/x.git")
    _repo_de(casa / "revienta", EVA, 800_000_000)
    mirar = bienvenida_proyectos._config

    def config(repo: Path, limite: float) -> Any:
        if repo.name == "revienta":
            raise RuntimeError("fallo inesperado")
        return mirar(repo, limite)

    monkeypatch.setattr(bienvenida_proyectos, "_config", config)

    lista, _ = bienvenida_proyectos.buscar(Config(data_dir=tmp_path / "datos"))

    assert [(p["nombre"], p.get("tuyo")) for p in lista] == [
        ("normal", True),
        ("remoto-raro", True),
        ("revienta", None),
    ]


def test_mirar_de_quien_es_un_repo_no_ejecuta_su_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si un repo descargado consigue que la búsqueda ejecute un programa suyo: al verificar la
    firma de un commit o al ir a la red a por un objeto que le falta."""
    casa = _equipo(tmp_path, monkeypatch)
    firmado = _repo_de(casa / "firmado", EVA, 1_000_000_000)
    parcial = _repo_de(casa / "parcial", OTRA, 900_000_000)
    marca, programa = tmp_path / "ejecutado", tmp_path / "programa"
    programa.write_text(f"#!/bin/sh\ntouch {marca}\nexit 1\n")
    programa.chmod(0o755)

    def git(repo: Path, *orden: str, entrada: str | None = None) -> str:
        return subprocess.run(
            ["git", "-C", str(repo), *orden], input=entrada, capture_output=True, text=True
        ).stdout

    # Un commit firmado a nombre de la persona: es el que `--author` llega a mirar.
    firma = "gpgsig -----BEGIN PGP SIGNATURE-----\n x\n -----END PGP SIGNATURE-----\n"
    crudo = git(firmado, "cat-file", "commit", "HEAD").replace("\n\n", f"\n{firma}\n", 1)
    nuevo = git(firmado, "hash-object", "-t", "commit", "-w", "--stdin", entrada=crudo).strip()
    git(firmado, "update-ref", "HEAD", nuevo)
    for clave, valor in (("log.showSignature", "true"), ("gpg.program", str(programa))):
        git(firmado, "config", clave, valor)
    git(firmado, "config", "core.fsmonitor", str(programa))
    # Un clon parcial con una rama que apunta a un objeto que no está: git iría a buscarlo.
    (parcial / ".git" / "refs" / "heads" / "falta").write_text("1234567890" * 4 + "\n")
    for clave, valor in (
        ("core.repositoryformatversion", "1"),
        ("extensions.partialClone", "origin"),
        ("remote.origin.url", str(tmp_path / "lejos")),
        ("remote.origin.promisor", "true"),
        ("remote.origin.uploadpack", str(programa)),
    ):
        git(parcial, "config", clave, valor)
    for repo in (firmado, parcial):
        git(repo, "log", "--all", "-n1")
        assert marca.exists(), repo.name  # un git sin protegerse sí lo ejecuta
        marca.unlink()

    llamadas: list[tuple[list[str], dict[str, str]]] = []
    correr = subprocess.run

    def apuntar(argv: list[str], **opciones: Any) -> Any:
        llamadas.append((argv, opciones["env"]))
        return correr(argv, **opciones)

    monkeypatch.setattr(bienvenida_proyectos.subprocess, "run", apuntar)

    lista, _ = bienvenida_proyectos.buscar(Config(data_dir=tmp_path / "datos"))

    assert not marca.exists()
    assert [(p["nombre"], p.get("tuyo")) for p in lista] == [("firmado", True), ("parcial", None)]
    # Varias protecciones se cubren entre sí, o git no llega a usarlas con estas órdenes: quitar una
    # sola no ejecuta nada hoy, así que además se comprueba que van todas.
    for argv, entorno in llamadas:
        assert {"core.fsmonitor=false", "core.hooksPath=/dev/null"} <= set(argv)
        assert {"log.showSignature=false", "protocol.allow=never"} <= set(argv)
        assert entorno["GIT_ALLOW_PROTOCOL"] == "" and entorno["GIT_NO_LAZY_FETCH"] == "1"
        assert "log" not in argv or "--no-show-signature" in argv


def test_con_git_lento_salen_los_proyectos_sin_saber_de_quien_son(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si un git colgado alarga la búsqueda o hace desaparecer proyectos."""
    casa = _equipo(tmp_path, monkeypatch)
    for n in range(20):
        (casa / f"p{n:02}" / ".git").mkdir(parents=True)
    lento = tmp_path / "bin" / "git"
    lento.parent.mkdir()
    lento.write_text("#!/bin/sh\nexec sleep 30\n")
    lento.chmod(0o755)
    monkeypatch.setenv("PATH", f"{lento.parent}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(bienvenida_proyectos, "TIEMPO_AUTORIA_S", 0.5)

    antes = time.monotonic()
    lista, _ = bienvenida_proyectos.buscar(Config(data_dir=tmp_path / "datos"))

    assert time.monotonic() - antes < 5
    assert len(lista) == 20 and not any("tuyo" in p for p in lista)


@pytest.mark.parametrize(
    ("dicho", "plan"),
    [
        ({"loggedIn": True, "subscriptionType": "max"}, "Max"),
        ({"loggedIn": True, "subscriptionType": "pro"}, "Pro"),
        ({"loggedIn": True, "subscriptionType": "algo-nuevo"}, None),
        ({"loggedIn": True}, None),
        ({"loggedIn": False, "subscriptionType": "max"}, None),
    ],
)
def test_el_agente_claude_dice_su_plan_solo_si_se_sabe(
    monkeypatch: pytest.MonkeyPatch, dicho: dict[str, Any], plan: str | None
) -> None:
    monkeypatch.setattr(agentes.shutil, "which", lambda _: "/bin/claude-falso")
    monkeypatch.setattr(
        agentes.instalar,
        "ejecutar",
        lambda argv, **_: subprocess.CompletedProcess(argv, 0, json.dumps(dicho), ""),
    )
    for v in agentes.PAGO_POR_USO:
        monkeypatch.delenv(v, raising=False)
    assert agentes._claude("claude").get("plan") == plan
    # Con una clave de API se puede cobrar por uso: no se dice que hay plan.
    monkeypatch.setenv("ANTHROPIC_API_KEY", "clave-inventada")
    con_clave = agentes._claude("claude")
    assert con_clave.get("plan") is None and con_clave["porUso"] is True
    # Con otra dirección (un proxy) no se sabe si cobra: ni plan ni «sí se paga».
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://example.com")
    por_proxy = agentes._claude("claude")
    assert "plan" not in por_proxy and "porUso" not in por_proxy
    monkeypatch.setenv("ANTHROPIC_API_KEY", "clave-inventada")
    assert "porUso" not in agentes._claude("claude")
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    monkeypatch.delenv("ANTHROPIC_BASE_URL")
    # Por la nube se paga; con la variable apagada todo sigue como sin ella.
    for nube in agentes.NUBES:
        monkeypatch.setenv(nube, "1")
        assert agentes._claude("claude").get("porUso") is True
        monkeypatch.setenv(nube, "0")
        apagada = agentes._claude("claude")
        assert "porUso" not in apagada and apagada.get("plan") == plan
        monkeypatch.delenv(nube)


def test_un_proyecto_sin_marca_la_recibe_antes_y_todo_cuenta_en_su_consumo(tmp_path: Path) -> None:
    """Si la marca propuesta espera a los objetivos, el gasto no se apunta al proyecto, o un
    fallo al proponerla tumba el análisis entero."""
    repo = _repo(tmp_path / "web", {"README.md": "# Rutas\n\nRutas a pie.\n"})
    cfg = Config.model_validate(
        {"data_dir": str(tmp_path / "d"), "proyectos": {"web": {"repo": str(repo), "name": "W"}}}
    )
    marca = json.dumps({"colores": ["#2F6B4F", "#101810", "#f4f1e8"], "fuentes": ["Lora"]})

    class Dos:
        def __init__(self, marca: str) -> None:
            self.marca = marca
            self.scopes: list[str | None] = []
            self.sigue = asyncio.Event()

        async def resumir(
            self, texto: str, sistema: str, scope: str | None = None, **_: Any
        ) -> str:
            self.scopes.append(scope)
            assert texto.count("</proyecto>") == 1
            if sistema == SISTEMA_MARCA:
                return self.marca
            if sistema == logo_dibujado.SISTEMA_LOGO:
                return "no sé dibujar"
            await self.sigue.wait()
            return json.dumps(PROPUESTA)

    async def con(respuesta: str, base: str) -> tuple[dict[str, Any], dict[str, Any], Dos]:
        modelo = Dos(respuesta)
        motor = Bienvenida(Store(tmp_path / f"{base}.db"), cfg, modelo)
        motor.analizar("web")
        for _ in range(500):
            antes = motor.leer("web")
            assert antes is not None
            if antes["pasos"][1]["estado"] == "listo":
                break
            await asyncio.sleep(0.01)
        modelo.sigue.set()
        await motor.esperar("web")
        despues = motor.leer("web")
        assert despues is not None
        return antes, despues, modelo

    antes, despues, modelo = asyncio.run(con(marca, "a"))
    assert antes["estado"] == "en_curso" and antes["descripcion"] == "Rutas a pie."
    (pieza,) = antes["piezas"]
    assert pieza["marca"]["origen"] == "propuesta" and pieza["marca"]["colores"][0] == "#2f6b4f"
    assert despues["estado"] == "listo" and set(modelo.scopes) == {"web"}
    _, sin, _ = asyncio.run(con("no sé", "b"))
    assert sin["estado"] == "listo" and not any(p["tipo"] == "marca" for p in sin["piezas"])


def test_con_el_limite_del_proyecto_alcanzado_no_se_llama_a_claude(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "web", {"styles.css": "a{color:#c8794a}\n"})
    cfg = Config.model_validate(
        {"data_dir": str(tmp_path / "d"), "proyectos": {"web": {"repo": str(repo), "name": "W"}}}
    )
    modelo = Modelo(json.dumps(PROPUESTA))

    async def una_vez() -> dict[str, Any] | None:
        motor = Bienvenida(
            Store(tmp_path / "t.db"), cfg, modelo, frena=lambda s: f"{s}: sin tokens"
        )
        motor.analizar("web")
        await motor.esperar("web")
        return motor.leer("web")

    a = asyncio.run(una_vez())
    assert a is not None and a["estado"] == "fallo" and a["error"] == "web: sin tokens"
    assert [p["tipo"] for p in a["piezas"]] == ["marca"] and modelo.entrada == ""


_MARCO = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100">{0}</svg>'
_FONDO = '<rect width="100" height="100" fill="#2f6b4f"/>'


def test_un_logo_corriente_se_reescribe() -> None:
    dentro = (
        f'{_FONDO}<g transform="rotate(-8 50 50) translate(1,2)" stroke="#fff" stroke-width="6">'
        '<path d="M20 60 q15-20 30 0t30 0" fill="none" stroke-dasharray="4 8"/></g>'
    )
    limpio = logo_dibujado.limpiar(f"Aquí va:\n```svg\n{_MARCO.format(dentro)}\n```").decode()
    assert limpio.startswith("<svg") and limpio.endswith("</svg>")
    assert "dasharray" not in limpio  # con guiones diminutos el navegador se cuelga
    assert 'd="M20 60 q15-20 30 0t30 0"' in limpio and "rotate(-8 50 50)" in limpio


@pytest.mark.parametrize(
    "dentro",
    [
        "<script>alert(1)</script>",
        '<rect width="9" height="9" onload="alert(1)"/>',
        '<a href="https://example.com"><rect width="9" height="9"/></a>',
        '<image href="https://example.com/x.png"/>',
        '<use href="#x"/>',
        "<text>Hola</text>",
        "<style>*{fill:red}</style>",
        '<rect width="9" height="9" style="fill:red"/>',
        '<rect width="9" height="9" fill="url(https://example.com/x)"/>',
        '<rect width="9" height="9" fill="red;x"/>',
        '<path d="M0 0&quot; onload=&quot;x"/>',
        '<foreignObject><p xmlns="http://www.w3.org/1999/xhtml">x</p></foreignObject>',
        '<rect xmlns="http://example.com/otro" width="9" height="9"/>',
        '<g transform="translate(1) url(x)"><rect width="9" height="9"/></g>',
        '<circle cx="50" cy="50" r="5000"/>',
        '<path d="M0 0 L99999 5"/>',
        "<g>" * 9 + _FONDO + "</g>" * 9,
        _FONDO * 60,
        f"{_FONDO}hola",
        "<g></g>",
        "",
    ],
)
def test_un_svg_con_otra_cosa_se_rechaza_entero(dentro: str) -> None:
    with pytest.raises(ValueError):
        logo_dibujado.limpiar(_MARCO.format(dentro))


def test_un_giro_que_no_encaja_se_rechaza_al_momento() -> None:
    """Con un patrón ambiguo, 165 caracteres paraban la app medio minuto."""
    n = "9" * 900
    malo = f"translate({n} {n} {n})" * 4 + "x"
    antes = time.perf_counter()
    with pytest.raises(ValueError):
        logo_dibujado.limpiar(_MARCO.format(f'<g transform="{malo}">{_FONDO}</g>'))
    assert time.perf_counter() - antes < 1


def test_un_svg_con_entidades_u_otro_marco_se_rechaza() -> None:
    bueno = _MARCO.format(_FONDO)
    for malo in (
        None,
        "no",
        bueno.replace("<rect", "<!-- x --><rect"),
        bueno.replace("0 0 100 100", "0 0 5000 5000"),
        bueno.replace("<svg", '<svg onload="alert(1)"'),
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100"><!ENTITY a "b"></svg>',
    ):
        with pytest.raises(ValueError):
            logo_dibujado.limpiar(malo)


def test_sin_logo_se_dibuja_uno_y_se_puede_pedir_otro(tmp_path: Path) -> None:
    """Si el logo retrasa los objetivos, un dibujo malo se publica o borra el anterior, o se
    sustituye el logo que ya tenía el proyecto."""
    repo = _repo(tmp_path / "web", {"styles.css": ":root{--color-primary:#2f6b4f}\n"})
    con = _repo(tmp_path / "con", {"logo.png": PNG})
    cfg = Config.model_validate(
        {
            "data_dir": str(tmp_path / "d"),
            "proyectos": {
                "web": {"repo": str(repo), "name": "W"},
                "con": {"repo": str(con), "name": "C"},
            },
        }
    )
    otro = _MARCO.format(_FONDO + '<circle cx="50" cy="50" r="20" fill="#ffffff"/>')

    class Dibuja:
        def __init__(self) -> None:
            uno = _MARCO.format(_FONDO)
            # Repetir el mismo dibujo cuenta como fallo.
            self.logos = ["<svg>malo</svg>", uno, "malo", uno, uno, otro]
            self.pedidos: list[str] = []
            self.sigue = asyncio.Event()

        async def resumir(self, texto: str, sistema: str, *_: Any, **__: Any) -> str:
            if sistema != logo_dibujado.SISTEMA_LOGO:
                return json.dumps(PROPUESTA)
            await self.sigue.wait()
            self.pedidos.append(texto)
            return self.logos.pop(0)

    async def recorrido() -> None:
        modelo = Dibuja()
        motor = Bienvenida(Store(tmp_path / "t.db"), cfg, modelo)

        def marca() -> dict[str, Any]:
            a = motor.leer("web")
            assert a is not None
            return dict(a["piezas"][0]["marca"])

        motor.analizar("web")
        await motor.esperar("web")
        a = motor.leer("web")
        assert a is not None and a["estado"] == "listo" and a["dibujando"]
        assert "logo" not in marca()
        modelo.sigue.set()
        await motor.esperar_logo("web")  # el primero no vale: se pide otra vez
        primero = marca()
        ruta = motor.logo("web")
        assert primero["dibujado"] and ruta is not None and ruta.suffix == ".svg"
        assert "#2f6b4f" in modelo.pedidos[0] and "quiere otro" not in modelo.pedidos[0]
        await motor.otro_logo("web")
        await motor.esperar_logo("web")
        assert marca() == primero  # ninguno valía: se queda el que había
        await motor.otro_logo("web")
        await motor.esperar_logo("web")
        assert marca()["logo"] != primero["logo"]
        assert "quiere otro" in modelo.pedidos[-1] and "<rect" in modelo.pedidos[-1]
        # Repetir el análisis no tira el dibujo ni paga otro.
        dibujado = marca()["logo"]
        motor.analizar("web")
        await motor.esperar("web")
        assert marca()["logo"] == dibujado and motor.logo("web") is not None
        assert not modelo.logos and len(modelo.pedidos) == 6
        # Si entre tanto aparece uno propio, manda ese.
        (repo / "logo.png").write_bytes(PNG)
        a = await motor.otro_logo("web")
        propio = a["piezas"][0]["marca"]
        assert not a["dibujando"] and not propio["dibujado"] and propio["logo"] != dibujado
        (repo / "logo.png").unlink()
        # El suyo no se toca.
        motor.analizar("con")
        await motor.esperar("con")
        a = motor.leer("con")
        assert a is not None and not a["dibujando"]
        with pytest.raises(ErrorHttp):
            await motor.otro_logo("con")

    asyncio.run(recorrido())
    assert _estado(repo) == ""


def test_si_la_marca_se_atasca_o_revienta_los_objetivos_salen(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _repo(tmp_path / "web", {"README.md": "# Rutas\n\nRutas a pie.\n"})
    cfg = Config.model_validate(
        {"data_dir": str(tmp_path / "d"), "proyectos": {"web": {"repo": str(repo), "name": "W"}}}
    )
    monkeypatch.setattr("bandeja.bienvenida.ESPERA_MARCA_S", 0.05)

    class Mal:
        def __init__(self, revienta: bool) -> None:
            self.revienta = revienta

        async def resumir(self, texto: str, sistema: str, *_: Any, **__: Any) -> str:
            if sistema != SISTEMA_MARCA:
                return json.dumps(PROPUESTA)
            if self.revienta:
                raise RuntimeError("no va")
            await asyncio.sleep(30)
            return ""

    async def con(revienta: bool) -> str:
        motor = Bienvenida(Store(tmp_path / f"{revienta}.db"), cfg, Mal(revienta))
        motor.analizar("web")
        await asyncio.wait_for(motor.esperar("web"), 5)
        a = motor.leer("web")
        assert a is not None
        return str(a["estado"])

    assert asyncio.run(con(True)) == "listo" and asyncio.run(con(False)) == "listo"


@pytest.mark.parametrize("antes", [True, False], ids=["logo-antes", "logo-despues"])
def test_el_logo_dibujado_llega_al_plugin(tmp_path: Path, antes: bool) -> None:
    """La marca se suele aceptar con el logo aún dibujándose: llega igual, antes o después."""
    repo = _repo(tmp_path / "web", {"styles.css": ":root{--color-primary:#2f6b4f}\n"})
    cfg = Config.model_validate(
        {"data_dir": str(tmp_path / "d"), "proyectos": {"web": {"repo": str(repo), "name": "W"}}}
    )
    plugins = Plugins(cfg.data_dir)
    visto = plugins.mirar_incluido("incluido:lanza-tu-marca")
    plugins.instalar("incluido:lanza-tu-marca", None, visto["manifiesto"]["permisos"])
    dibujo = _MARCO.format(_FONDO)

    class Dibuja:
        def __init__(self) -> None:
            self.sigue = asyncio.Event()

        async def resumir(self, texto: str, sistema: str, *_: Any, **__: Any) -> str:
            if sistema != logo_dibujado.SISTEMA_LOGO:
                return json.dumps(PROPUESTA)
            await self.sigue.wait()
            return dibujo

    async def recorrido() -> None:
        modelo = Dibuja()
        motor = Bienvenida(Store(tmp_path / "t.db"), cfg, modelo)
        motor.analizar("web")
        await motor.esperar("web")
        if antes:
            modelo.sigue.set()
            await motor.esperar_logo("web")
        a = motor.leer("web")
        assert a is not None
        await motor.decidir(a["piezas"][0]["id"], "aceptar")
        modelo.sigue.set()
        await motor.esperar_logo("web")

    asyncio.run(recorrido())
    entregas = plugins.datos("lanza-tu-marca")["entregas"]
    assert len(entregas) == (1 if antes else 2)
    assert entregas[0]["datos"]["marca"]["logo"] == "web-logo.svg"
    tipo, ruta = plugins.medio("lanza-tu-marca", "web-logo.svg")
    assert tipo == "image/svg+xml" and ruta.read_bytes() == logo_dibujado.limpiar(dibujo)


@pytest.mark.parametrize(
    "dentro",
    [
        "<script>alert(1)</script>",
        '<a href="https://example.com">' + _FONDO + "</a>",
        "<text>hola</text>",
        '<rect onload="alert(1)" width="9" height="9"/>',
    ],
    ids=["script", "enlace", "texto", "evento"],
)
def test_el_plugin_solo_admite_el_svg_ya_limpio(tmp_path: Path, dentro: str) -> None:
    plugins = Plugins(tmp_path / "d")
    visto = plugins.mirar_incluido("incluido:lanza-tu-marca")
    plugins.instalar("incluido:lanza-tu-marca", None, visto["manifiesto"]["permisos"])
    limpio = logo_dibujado.limpiar(_MARCO.format(_FONDO))
    malo = limpio.replace(b"</svg>", dentro.encode() + b"</svg>")
    # Ni desde la terminal ni subido desde la pantalla, y tampoco uno válido sin reescribir.
    for crudo in (malo, _MARCO.format(_FONDO).encode(), b"\xff<svg></svg>"):
        (tmp_path / "x.svg").write_bytes(crudo)
        with pytest.raises(ErrorPlugin):
            plugins.poner_medio("lanza-tu-marca", tmp_path / "x.svg")
        with pytest.raises(ErrorPlugin):
            plugins.subir_medio("lanza-tu-marca", "x.svg", crudo)
    (tmp_path / "x.svg").write_bytes(limpio)
    assert plugins.poner_medio("lanza-tu-marca", tmp_path / "x.svg") == "x.svg"


@pytest.mark.parametrize("raiz", ["", ' fill="#ffffff"'])
def test_lo_que_limpiar_devuelve_vuelve_a_entrar_igual(raiz: str) -> None:
    """Si no, el plugin rechazaría un logo que se acaba de dar por bueno."""
    hondo = "<g><g><g>" + _FONDO + "</g></g></g>"
    try:
        limpio = logo_dibujado.limpiar(_MARCO.format(hondo).replace("<svg", f"<svg{raiz}", 1))
    except ValueError:
        assert raiz  # con el grupo añadido ya no cabe: se rechaza de entrada
        return
    assert logo_dibujado.limpiar(limpio.decode()) == limpio


@pytest.mark.parametrize("allí", ["otro-logo", "marca-quitada"])
def test_el_logo_que_llega_tarde_no_pisa_lo_tocado_en_el_plugin(tmp_path: Path, allí: str) -> None:
    repo = _repo(tmp_path / "web", {"styles.css": ":root{--color-primary:#2f6b4f}\n"})
    cfg = Config.model_validate(
        {"data_dir": str(tmp_path / "d"), "proyectos": {"web": {"repo": str(repo), "name": "W"}}}
    )
    plugins = Plugins(cfg.data_dir)
    visto = plugins.mirar_incluido("incluido:lanza-tu-marca")
    plugins.instalar("incluido:lanza-tu-marca", None, visto["manifiesto"]["permisos"])

    class Dibuja:
        def __init__(self) -> None:
            self.sigue = asyncio.Event()

        async def resumir(self, texto: str, sistema: str, *_: Any, **__: Any) -> str:
            if sistema != logo_dibujado.SISTEMA_LOGO:
                return json.dumps(PROPUESTA)
            await self.sigue.wait()
            return _MARCO.format(_FONDO)

    async def recorrido() -> None:
        modelo = Dibuja()
        motor = Bienvenida(Store(tmp_path / "t.db"), cfg, modelo)
        motor.analizar("web")
        await motor.esperar("web")
        a = motor.leer("web")
        assert a is not None
        await motor.decidir(a["piezas"][0]["id"], "aceptar")
        if allí == "otro-logo":
            suyo = {"para": "web", "marca": {"logo": "mio.png"}}
            plugins.entregar("lanza-tu-marca", json.dumps(suyo).encode())
        else:  # la pantalla ya sumó la entrega y la persona quitó la marca
            id_, entrada = plugins._utilizable("lanza-tu-marca")
            vista = plugins.datos("lanza-tu-marca")["entregas"][0]["cuando"]
            fichero = plugins._fichero_datos(id_, entrada)
            fichero.parent.mkdir(parents=True, exist_ok=True)
            fichero.write_text(json.dumps({"visto": vista, "marcas": []}))
        antes = plugins.datos("lanza-tu-marca")["entregas"]
        modelo.sigue.set()
        await motor.esperar_logo("web")
        assert motor.logo("web") is not None
        assert plugins.datos("lanza-tu-marca")["entregas"] == antes

    asyncio.run(recorrido())
