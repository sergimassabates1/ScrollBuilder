"""Añadir proyectos desde la web: qué carpetas valen, cuáles se proponen y cómo se guardan."""

import os
import threading
import tomllib
from pathlib import Path

import pytest
from navegador import CLAVE, USUARIO, WEB, RunnerFalso
from starlette.testclient import TestClient

from bandeja import proyectos
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.config import Config, cargar_config
from bandeja.runner import Runner
from bandeja.store import Store


@pytest.fixture
def casa(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Una carpeta personal de mentira, con la config y los datos de la bandeja dentro."""
    casa = tmp_path / "casa"
    casa.mkdir()
    monkeypatch.setenv("HOME", str(casa))
    for var in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "BANDEJA_CONFIG"):
        monkeypatch.delenv(var, raising=False)
    return casa


def _config(casa: Path, texto: str = "") -> tuple[Config, Path]:
    ruta = casa / ".config" / "bandeja" / "config.toml"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8")
    return cargar_config(ruta), ruta


def _carpeta(casa: Path, rel: str, git: bool = False) -> Path:
    carpeta = casa / rel
    carpeta.mkdir(parents=True, exist_ok=True)
    if git:
        (carpeta / ".git").mkdir(exist_ok=True)
    return carpeta


ESCRIBE = "Escribe la ruta"
CASA = "abarca toda tu carpeta"
OCULTA = "ocultas o de configuración"
PROTEGIDA = "protegida"
BANDEJA = "guarda Scroll Builder"
PLUGIN = "plugin que usan"
RARA = "caracteres raros"


@pytest.mark.parametrize(
    ("ruta", "motivo"),
    [
        ("", ESCRIBE),
        ("proyectos/web", "ruta completa"),
        ("/", CASA),
        ("~", CASA),
        ("~/..", CASA),
        ("~/enlace-a-casa", CASA),
        ("~/no-existe", "no existe"),
        ("~/fichero.txt", "es un fichero"),
        ("~/.ssh", OCULTA),
        ("~/.config/otra", OCULTA),
        ("~/.oculta/dentro", OCULTA),
        ("~/enlace-a-oculta", OCULTA),
        ("~/Library/cosas", OCULTA),
        ("/etc", "del sistema"),
        ("~/con*comodin", "no puede llevar"),
        ("~/a\nb", RARA),
        ("~/al\u202ereves", RARA),
        ("~/secreto", PROTEGIDA),
        ("~/secreto/dentro", PROTEGIDA),
        ("~/abarca", PROTEGIDA),
        ("~/a-medias/uno/llaves", PROTEGIDA),
        ("~/a-medias/uno/llaves/dentro", PROTEGIDA),
        ("~/cualquiera/privado/x", PROTEGIDA),
        ("~/datos-bandeja", BANDEJA),
        ("~/datos-bandeja/adjuntos", BANDEJA),
        ("~/con-login", BANDEJA),
        ("~/plug", PLUGIN),
        ("~/plug/skills", PLUGIN),
        ("~/con-plugin", PLUGIN),
    ],
)
def test_carpetas_que_no_se_pueden_anadir(casa: Path, ruta: str, motivo: str) -> None:
    for rel in (
        ".ssh",
        ".config/otra",
        ".oculta/dentro",
        "Library/cosas",
        "con*comodin",
        "a\nb",
        "al\u202ereves",
        "secreto/dentro",
        "abarca/llaves",
        "a-medias/uno/llaves/dentro",
        "cualquiera/privado/x",
        "datos-bandeja/adjuntos",
        "con-login",
        "plug/skills",
        "con-plugin/plug",
    ):
        _carpeta(casa, rel)
    (casa / "fichero.txt").write_text("x")
    (casa / "enlace-a-oculta").symlink_to(casa / ".oculta")
    (casa / "enlace-a-casa").symlink_to(casa)
    plugin = "con-plugin/plug" if ruta == "~/con-plugin" else "plug"
    cfg, config_ruta = _config(
        casa,
        'data_dir = "~/datos-bandeja"\nauth_path = "~/con-login/auth.json"\n'
        f'plugin_dir = "~/{plugin}"\n'
        'rutas_protegidas = ["~/secreto/**", "~/abarca/llaves/*", "~/a-medias/*/llaves/**",\n'
        '                    "**/privado/**"]\n',
    )
    antes = config_ruta.read_bytes()
    with pytest.raises(ValueError, match=motivo):
        proyectos.anadir(cfg, config_ruta, ruta)
    assert config_ruta.read_bytes() == antes and cfg.scopes == {}


@pytest.mark.parametrize(
    "patron",
    [
        "~/**/.env",
        "/{casa}/**/.env",
        "~/proyectos/*/secretos/**",
        "~/proyectos/web/.env",
        "**/.env",
        "relativa/**",
    ],
)
def test_un_patron_de_ficheros_no_cierra_las_carpetas_de_encima(casa: Path, patron: str) -> None:
    web = _carpeta(casa, "proyectos/web", git=True)
    (web / ".env").write_text("x")
    patron = patron.replace("{casa}", str(casa))
    cfg, ruta = _config(casa, f'rutas_protegidas = ["{patron}"]\n')
    assert [c["nombre"] for c in proyectos.candidatos(cfg, ruta)[0]] == ["web"]
    assert proyectos.anadir(cfg, ruta, str(web))[0] == "web"


def test_en_mac_no_cuentan_las_mayusculas(casa: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(proyectos, "_SIN_MAYUSCULAS", True)
    cfg, ruta = _config(casa, 'rutas_protegidas = ["~/Secreto/**"]\n')
    for rel, motivo in (("library/x", OCULTA), ("secreto/x", PROTEGIDA)):
        with pytest.raises(ValueError, match=motivo):
            proyectos.anadir(cfg, ruta, str(_carpeta(casa, rel)))
    proyectos.anadir(cfg, ruta, str(_carpeta(casa, "web")))
    with pytest.raises(ValueError, match="ya está añadida"):
        proyectos.anadir(cfg, ruta, str(_carpeta(casa, "WEB")))


def test_nombres_con_emoji_compuesto(casa: Path) -> None:
    cfg, ruta = _config(casa)
    familia = "casa \U0001f468\u200d\U0001f469\u200d\U0001f467"
    _, nombre = proyectos.anadir(cfg, ruta, str(_carpeta(casa, familia)), familia + "\u202e")
    assert nombre == familia


def test_guarda_conservando_el_fichero_y_los_permisos(casa: Path) -> None:
    original = (
        "# mi configuración\n"
        "port = 9001   # otro puerto\n\n"
        "[proyectos.mi-web]\n"
        'repo = "~/proyectos/uno"\n'
        'name = "Uno"  # comentario\n\n'
        "[ext.algo]\n"
        "x = 1"  # sin salto al final
    )
    _carpeta(casa, "proyectos/uno")
    rara = _carpeta(casa, 'proyectos/Mi Web "ñ" \\ 2')
    cfg, ruta = _config(casa, original)
    ruta.chmod(0o640)
    nombre = 'Mi web: "la\tbuena" \\ [x]'
    sid, puesto = proyectos.anadir(cfg, ruta, "~/proyectos/uno/../" + rara.name, nombre)
    assert sid == "mi-web-la-buena-x" and puesto == 'Mi web: "la buena" \\ [x]'
    texto = ruta.read_text(encoding="utf-8")
    assert texto.startswith(original + "\n")
    assert ruta.stat().st_mode & 0o777 == 0o640
    leida = cargar_config(ruta)
    assert leida.scopes[sid].repo == rara and leida.scopes[sid].name == puesto
    assert leida.port == 9001 and leida.ext == {"algo": {"x": 1}}
    assert cfg.scopes[sid].repo == rara  # en memoria, sin reiniciar
    assert [p.name for p in ruta.parent.iterdir()] == ["config.toml"]


def test_slug_unico_reservado_y_repetido(casa: Path) -> None:
    cfg, ruta = _config(casa)
    ids = [
        proyectos.anadir(cfg, ruta, str(_carpeta(casa, rel)))[0]
        for rel in ("a/web", "b/web", "casa", "日本")
    ]
    assert ids == ["web", "web-2", "casa-2", "proyecto"]
    with pytest.raises(ValueError, match="ya está añadida"):
        proyectos.anadir(cfg, ruta, "~/a/web")
    assert list(cargar_config(ruta).scopes) == ids


def test_sin_fichero_se_crea_privado(casa: Path) -> None:
    ruta = casa / ".config" / "bandeja" / "config.toml"
    cfg = Config()
    sid, _ = proyectos.anadir(cfg, ruta, str(_carpeta(casa, "web")))
    assert ruta.stat().st_mode & 0o777 == 0o600
    assert list(cargar_config(ruta).scopes) == [sid]


def test_sin_toml_editable_lo_dice_y_no_toca_nada(casa: Path) -> None:
    web = str(_carpeta(casa, "web"))
    with pytest.raises(ValueError, match="sin fichero de configuración"):
        proyectos.anadir(Config(), None, web)
    with pytest.raises(ValueError, match="no es un TOML"):
        proyectos.anadir(Config(), casa / "config.json", web)
    for texto, aviso in (("port = \n", "tiene un error"),):
        ruta = casa / "c.toml"
        ruta.write_text(texto)
        with pytest.raises(ValueError, match=aviso):
            proyectos.anadir(Config(), ruta, web)
        assert ruta.read_text() == texto
    assert list(casa.glob(".config-*")) == []


def test_respeta_lo_que_ya_hay_en_el_fichero(casa: Path) -> None:
    """La tabla `[scopes.*]`, los saltos CRLF, lo escrito a mano sin reiniciar y el diccionario
    que alguien esté recorriendo."""
    cfg, ruta = _config(casa)
    uno = _carpeta(casa, "uno")
    original = f'[scopes.web]\r\nrepo = "{uno}"\r\nname = "A mano"\r\n'
    ruta.write_bytes(original.encode())  # escrito después de arrancar: `cfg` no lo sabe
    with pytest.raises(ValueError, match="reinicia"):
        proyectos.anadir(cfg, ruta, str(uno))
    antes = cfg.scopes
    sid, _ = proyectos.anadir(cfg, ruta, str(_carpeta(casa, "otra/web")))
    assert sid == "web-2" and antes == {} and list(cfg.scopes) == ["web-2"]
    nuevo = ruta.read_bytes().decode()
    assert nuevo.startswith(original + "\r\n[scopes.web-2]\r\n")
    assert nuevo.count("\n") == nuevo.count("\r\n")
    assert list(cargar_config(ruta).scopes) == ["web", "web-2"]


def test_no_reemplaza_si_el_resultado_no_es_el_esperado(
    casa: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cfg, ruta = _config(casa, "# cabecera\n")
    monkeypatch.setattr(proyectos, "_cadena_toml", lambda _: '"/otra"')
    with pytest.raises(ValueError, match="a mano"):
        proyectos.anadir(cfg, ruta, str(_carpeta(casa, "web")))
    assert ruta.read_text() == "# cabecera\n" and cfg.scopes == {}


def test_dos_a_la_vez_no_se_pisan(casa: Path) -> None:
    cfg, ruta = _config(casa, "# cabecera\n")
    carpetas = [str(_carpeta(casa, f"p{i}/web")) for i in range(8)]
    hilos = [threading.Thread(target=proyectos.anadir, args=(cfg, ruta, c)) for c in carpetas]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert len(cfg.scopes) == 8
    assert len(tomllib.loads(ruta.read_text())["proyectos"]) == 8


def test_candidatos(casa: Path) -> None:
    viejo = _carpeta(casa, "proyectos/viejo", git=True)
    nuevo = _carpeta(casa, "nuevo", git=True)
    ya = _carpeta(casa, "ya", git=True)
    for rel in (
        "nuevo/dentro-de-otro",
        ".oculta/repo",
        "node_modules/paquete",
        "venv/repo",
        "a/b/c/d/hondo",
        "secreto/repo",
    ):
        _carpeta(casa, rel, git=True)
    fuera = _carpeta(casa.parent, "fuera/repo", git=True)
    (casa / "enlace").symlink_to(fuera.parent)
    os.utime(viejo / ".git", (1000, 1000))
    cfg, ruta = _config(
        casa,
        'rutas_protegidas = ["~/secreto/**"]\n[proyectos.ya]\nrepo = "~/ya"\nname = "Ya"\n',
    )
    assert ya.is_dir()
    lista, incompleto = proyectos.candidatos(cfg, ruta)
    assert not incompleto
    assert [(c["ruta"], c["corta"], c["logo"]) for c in lista] == [
        (str(nuevo), "~/nuevo", False),
        (str(viejo), "~/proyectos/viejo", False),
    ]
    assert lista[0]["cambiado"] >= lista[1]["cambiado"] > 0
    assert proyectos.candidatos(cfg, ruta, tiempo_s=0) == ([], True)


def test_ruta_protegida_con_login_y_csrf_y_disponible_al_momento(casa: Path) -> None:
    cfg, ruta = _config(casa, 'hosts = ["testserver"]\n')
    web = str(_carpeta(casa, "web", git=True))
    crear_usuario(cfg.auth_path, USUARIO, CLAVE)
    store = Store(casa / "t.db")
    app = crear_app(
        store, RunnerFalso(store), Auth(cfg.auth_path), cfg, static_dir=WEB, config_ruta=ruta
    )
    c = TestClient(app, base_url="https://testserver")
    assert c.get("/api/proyectos/candidatos").status_code == 401
    assert c.post("/api/proyectos", json={"ruta": web}).status_code == 401
    csrf = c.post("/login", json={"usuario": USUARIO, "password": CLAVE}).json()["csrf"]
    assert c.post("/api/proyectos", json={"ruta": web}).status_code == 403
    assert c.get("/api/yo").json()["puedeAnadirProyectos"] is True
    sin = crear_app(store, RunnerFalso(store), Auth(cfg.auth_path), cfg, static_dir=WEB)
    otro = TestClient(sin, base_url="https://testserver")
    otro.cookies = c.cookies
    assert otro.get("/api/yo").json()["puedeAnadirProyectos"] is False
    cab = {"x-csrf": csrf}
    assert [x["ruta"] for x in c.get("/api/proyectos/candidatos").json()["candidatos"]] == [web]
    mal = c.post("/api/proyectos", json={"ruta": "~"}, headers=cab)
    assert mal.status_code == 400 and "Elige" in mal.json()["detalle"]
    r = c.post("/api/proyectos", json={"ruta": "~/web"}, headers=cab)
    assert r.json() == {"id": "web", "name": "web"}
    assert [s["id"] for s in c.get("/api/scopes").json()] == ["web"]
    repe = c.post("/api/proyectos", json={"ruta": "~/web"}, headers=cab)
    assert repe.status_code == 400 and repe.json()["scope"] == "web"
    nueva = c.post("/api/sesiones", json={"texto": "hola", "scope": "web"}, headers=cab)
    assert nueva.json()["session"]["data"]["scope"] == "web"


def test_la_config_de_los_runs_se_reescribe(casa: Path) -> None:
    cfg, ruta = _config(casa)
    cfg.runs_dir = casa / "estado" / "runs"
    runner = Runner(Store(casa / "t.db"), cfg)
    efectiva = runner._config_efectiva()
    assert efectiva is not None and cargar_config(efectiva).scopes == {}
    proyectos.anadir(cfg, ruta, str(_carpeta(casa, "web")))
    runner.config_cambiada()
    assert list(cargar_config(efectiva).scopes) == ["web"]


def test_sin_proyectos_los_plugins_van_a_su_carpeta(casa: Path) -> None:
    cfg, ruta = _config(casa)
    assert proyectos.anadir_plugins(cfg, ruta) == "plugins"
    assert proyectos.anadir_plugins(cfg, ruta) == "plugins"  # pulsar otra vez no duplica
    assert [s.repo for s in cargar_config(ruta).scopes.values()] == [casa / "scrollbuilder-plugins"]


def test_con_proyectos_no_se_anade_la_carpeta_de_plugins(casa: Path) -> None:
    cfg, ruta = _config(casa)
    proyectos.anadir(cfg, ruta, str(_carpeta(casa, "web")))
    assert proyectos.anadir_plugins(cfg, ruta) is None
    assert proyectos.anadir_plugins(Config(), None) is None
    assert not (casa / "scrollbuilder-plugins").exists()


def test_una_carpeta_sin_permiso_de_lectura_no_se_anade(casa: Path) -> None:
    cfg, ruta = _config(casa)
    cerrada = _carpeta(casa, "cerrada")
    cerrada.chmod(0o000)
    try:
        with pytest.raises(ValueError, match="permisos"):
            proyectos.anadir(cfg, ruta, str(cerrada))
    finally:
        cerrada.chmod(0o700)
    assert cfg.scopes == {}


def test_las_carpetas_que_se_enseñan_respetan_las_protegidas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si al elegir pulsando se ve, se abre, se elige o se crea dentro de una carpeta protegida,
    oculta, de fuera de la personal o de la bandeja, las guardas de las sesiones no valen."""
    casa = tmp_path / "casa"
    for rel in ("web", "docs/privado", "docs/notas", "secreto/dentro", ".oculta", "Library"):
        (casa / rel).mkdir(parents=True)
    (tmp_path / "fuera").mkdir()
    (casa / "atajo").symlink_to(tmp_path / "fuera")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: casa))
    cfg = Config(rutas_protegidas=[f"/{casa}/secreto/**", f"/{casa}/docs/privado/**"])
    cfg.data_dir = casa / "datos"
    cfg.data_dir.mkdir()

    lista = proyectos.listar(cfg, None)
    assert {c["nombre"]: c["elegible"] for c in lista["carpetas"]} == {"docs": False, "web": True}
    assert lista["arriba"] is None and not lista["elegible"]
    # «Vacía» quita el aviso de lo que se envía: solo si no hay nada dentro, ni oculto.
    (casa / "web" / ".env").write_text("x")
    assert not proyectos.ficha(cfg, casa / "web")["vacia"]
    assert proyectos.ficha(cfg, casa / "Library")["vacia"]
    dentro = proyectos.listar(cfg, str(casa / "docs"))
    assert [c["nombre"] for c in dentro["carpetas"]] == ["notas"]
    for mala in ("secreto", "secreto/dentro", "docs/privado", ".oculta", "datos", "atajo", ".."):
        with pytest.raises(ValueError):
            proyectos.listar(cfg, str(casa / mala))
        with pytest.raises(ValueError):
            proyectos.crear_carpeta(cfg, str(casa / mala), "nueva")
    for nombre in ("secreto2/../x", "../x", ".x", "a*", "", "x" * 61, "web"):
        with pytest.raises(ValueError):
            proyectos.crear_carpeta(cfg, None, nombre)
    nueva = proyectos.crear_carpeta(cfg, str(casa / "docs"), "  sock   shop ")
    assert nueva == casa / "docs" / "sock shop" and nueva.is_dir()
    assert not (casa / "docs" / "privado" / "nueva").exists()
    cfg.rutas_protegidas.append(f"/{casa}/reservada/**")
    with pytest.raises(ValueError):
        proyectos.crear_carpeta(cfg, None, "reservada")
    assert not (casa / "reservada").exists()


def test_logo_de_una_carpeta(casa: Path) -> None:
    """Si se rompe, el buscador enseña como logo algo que no lo es o de donde no se puede mirar."""
    web = _carpeta(casa, "web", git=True)
    (web / "public").mkdir()
    (web / "public" / "logo.png").write_bytes(b"\x89PNG-ejemplo")
    (web / "secreto-icon.png").write_bytes(b"no es una imagen")
    oculta = _carpeta(casa, ".oculta/repo", git=True)
    (oculta / "logo.svg").write_text("<svg/>")
    cfg, ruta = _config(casa)
    hallado = proyectos.logo_de(cfg, str(web), ruta)
    assert hallado is not None and hallado.ruta == "public/logo.png"
    assert [c["logo"] for c in proyectos.candidatos(cfg, ruta)[0]] == [True]
    with pytest.raises(ValueError):
        proyectos.logo_de(cfg, str(oculta), ruta)


def test_un_servidor_con_otros_datos_no_pisa_la_config_del_real(casa: Path) -> None:
    estado = casa / "estado" / "runs"  # la carpeta de estado, la misma para los dos
    real = Runner(Store(casa / "r.db"), Config(runs_dir=estado))
    prueba = Runner(Store(casa / "p.db"), Config(data_dir=casa / "datos4", runs_dir=estado))
    del_real = real._config_efectiva()
    assert del_real is not None
    antes = del_real.read_text()
    de_prueba = prueba._config_efectiva()
    assert de_prueba is not None and de_prueba != del_real
    assert del_real.read_text() == antes
    assert cargar_config(de_prueba).data_dir == casa / "datos4"
