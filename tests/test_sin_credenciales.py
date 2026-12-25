"""La bandeja nunca lee, guarda ni intermedia credenciales de Claude.

Por qué: las condiciones de Anthropic (https://code.claude.com/docs/en/legal-and-compliance) no
permiten a terceros «route requests through Free, Pro, Max, or Ultra plan credentials on behalf
of their users» ni «collect, store, or intermediate Claude.ai credentials or session tokens».
Sí permiten que cada persona entre «with their own Claude subscription» en el binario sin
modificar. La bandeja se queda en ese segundo caso: lanza `claude -p` y cada usuario trae su
sesión. Este test hace que el CI falle si el código del paquete empieza a tocar lo que guarda
la sesión (`~/.claude`, `~/.claude.json`, `.credentials.json`, el llavero) o a leer un token
OAuth (`CLAUDE_CODE_OAUTH_TOKEN`, `setup-token`).

Qué no vigila: que el entorno del proceso se herede tal cual por `claude -p` (`entorno.py`); eso
es pasar al binario oficial lo que el propio usuario ya tiene, no leerlo.

Si añades una lectura legítima, no relajes la regla: añade su entrada a `PERMITIDO` con el motivo
y que lo revise el CLO.
"""

import ast
import re
from collections.abc import Iterator
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1] / "src" / "bandeja"

# Cadenas que no pueden aparecer en el código (Python, JS, shell, TOML) salvo en `PERMITIDO`.
PROHIBIDO = [
    (r"\.claude\.json", "el fichero de sesión de Claude Code (`~/.claude.json`)"),
    (r"\.credentials\.json", "el fichero de credenciales de Claude Code"),
    (r"CLAUDE_CODE_OAUTH", "el token OAuth de Claude Code (`CLAUDE_CODE_OAUTH_TOKEN`)"),
    (r"setup-token", "generar o guardar un token de larga duración (`claude setup-token`)"),
    (r"claudeAiOauth|accessToken|refreshToken|refresh_token", "campos de un token OAuth"),
    (r"find-generic-password|secret-tool|keyring", "leer el llavero del sistema"),
    # `~/.claude`, `$HOME/.claude`, `.claude/` o `/.claude` como carpeta (no `.claude-plugin`).
    (r"(?:~|\$HOME|\$\{HOME\}|/)\.claude(?![\w.-])", "la carpeta `~/.claude`"),
    (r"^\.claude(?:/.*)?$", "la carpeta `.claude` colgando de otra ruta (`home / '.claude'`)"),
]

# Variables de entorno con nombre de secreto: no se leen (se heredan, sin mirarlas).
ENV_SECRETO = re.compile(r"OAUTH|SESSION_TOKEN|CREDENTIAL|ACCESS_TOKEN|REFRESH_TOKEN", re.I)

# (fichero relativo a `src/bandeja`, cadena exacta) -> (apariciones permitidas, motivo). Solo reglas
# de denegación y rutas protegidas: son listas de cosas que las sesiones de Claude NO pueden editar.
# Un uso más de la misma cadena en ese fichero hace fallar el test (no se acumulan).
PERMITIDO: dict[tuple[str, str], tuple[int, str]] = {
    ("config.py", "~/.claude.json"): (1, "ruta protegida: las sesiones no pueden editarla"),
    ("permisos.py", "~/.claude"): (
        1,
        "ruta que `git` y las herramientas no deben tocar (denegación)",
    ),
    ("permisos.py", "(~/.claude/"): (1, "regla `Edit(~/.claude/…)` de denegación"),
    # `pedir_permiso.py` nombra `.claude` dos veces (`_HOME_PROTEGIDO` y `_TRAMOS_PROTEGIDOS`) solo
    # para DENEGAR: comprueba si la ruta que pide una sesión cae en `~/.claude` y, si cae, no concede
    # el permiso nunca. No abre, lee ni guarda ningún fichero ni variable de entorno de credenciales.
    ("pedir_permiso.py", ".claude"): (
        2,
        "listas de rutas protegidas que el permiso nunca concede (denegación, no lee nada)",
    ),
    # `bienvenida_proyectos.py` recorre `projects/` del historial de Claude Code, solo cuando la
    # persona pulsa «Buscar mis proyectos», y de cada sesión saca la carpeta de trabajo y la fecha.
    # No abre la sesión de Claude ni ningún fichero de credenciales, no guarda lo hablado y nada
    # sale del equipo (revisado por el CLO el 2026-12-24).
    ("bienvenida_proyectos.py", ".claude"): (
        1,
        "historial de sesiones: solo carpeta y fecha, al pedirlo la persona",
    ),
    # `coste.py` mide tokens: lee los `.jsonl` de `~/.claude/projects` (el registro de las
    # conversaciones de la propia persona, en su equipo). `transcripts.py` lee lo mismo a través de
    # `PROYECTOS_CLAUDE`. Ninguno abre nada más de `~/.claude` ni conserva el texto. Revisado (CLO).
    ("coste.py", ".claude"): (1, "carpeta de transcripts, solo lectura, para contar tokens"),
    # `redes.py` publica en X y LinkedIn con la app y la cuenta que conecta la propia persona (OAuth 2.0
    # de cada red). Nombra campos de esos tokens, nunca los de Claude ni los de Anthropic.
    ("redes.py", "https://www.linkedin.com/oauth/v2/accessToken"): (
        1,
        "dirección pública de LinkedIn donde se canjea el código (no es una credencial)",
    ),
    ("redes.py", "refresh_token"): (
        4,
        "campo estándar de OAuth 2.0 al pedir y leer la renovación del token de X o LinkedIn",
    ),
}


def _cadenas(arbol: ast.AST) -> Iterator[tuple[int, str]]:
    """Las cadenas del código, sin docstrings (la documentación puede nombrar lo prohibido)."""
    docstrings: set[int] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            cuerpo = nodo.body
            if cuerpo and isinstance(cuerpo[0], ast.Expr):
                valor = cuerpo[0].value
                if isinstance(valor, ast.Constant) and isinstance(valor.value, str):
                    docstrings.add(id(valor))
    for nodo in ast.walk(arbol):
        es_cadena = isinstance(nodo, ast.Constant) and isinstance(nodo.value, str)
        if es_cadena and id(nodo) not in docstrings:
            yield nodo.lineno, nodo.value


def _nombres_env(arbol: ast.AST) -> Iterator[tuple[int, str]]:
    """Variables de entorno que el código lee por nombre: `os.environ[..]`, `.get(..)`, `getenv`."""
    for nodo in ast.walk(arbol):
        clave: ast.expr | None = None
        if isinstance(nodo, ast.Subscript) and "environ" in ast.unparse(nodo.value):
            clave = nodo.slice
        elif isinstance(nodo, ast.Call) and nodo.args:
            destino = ast.unparse(nodo.func)
            if destino.endswith("environ.get") or destino.endswith("getenv"):
                clave = nodo.args[0]
        if isinstance(clave, ast.Constant) and isinstance(clave.value, str):
            yield nodo.lineno, clave.value


def revisar_python(fuente: str, nombre: str = "x.py") -> list[str]:
    """Violaciones de un fichero Python (lista de frases, vacía si está limpio)."""
    arbol = ast.parse(fuente)
    fallos: list[str] = []
    for linea, texto in _cadenas(arbol):
        if (nombre, texto) in PERMITIDO:
            continue
        for patron, que in PROHIBIDO:
            if re.search(patron, texto):
                fallos.append(f"{nombre}:{linea}: {que}: {texto!r}")
    for linea, var in _nombres_env(arbol):
        if ENV_SECRETO.search(var):
            fallos.append(f"{nombre}:{linea}: lee la variable de entorno {var!r}")
    return fallos


# En ficheros que no son Python, `~/.claude` también puede ir como trozo de ruta entre comillas
# (`join(homedir(), '.claude', 'settings.json')`).
TROZO_CARPETA = re.compile(r"""['"`]\.claude(?:/[^'"`]*)?['"`]""")


def revisar_texto(fuente: str, nombre: str) -> list[str]:
    """Violaciones en ficheros que no son Python (JS, shell, TOML): búsqueda por línea."""
    fallos: list[str] = []
    for n, linea in enumerate(fuente.splitlines(), 1):
        for patron, que in PROHIBIDO[:-1]:
            if re.search(patron, linea):
                fallos.append(f"{nombre}:{n}: {que}: {linea.strip()[:100]!r}")
        if TROZO_CARPETA.search(linea):
            fallos.append(
                f"{nombre}:{n}: la carpeta `.claude` como trozo de ruta: {linea.strip()[:100]!r}"
            )
        if ENV_SECRETO.search(linea) and re.search(r"environ|getenv|process\.env", linea):
            fallos.append(f"{nombre}:{n}: lee una variable de entorno con nombre de secreto")
    return fallos


EXTENSIONES_TEXTO = {".js", ".mjs", ".cjs", ".ts", ".sh", ".toml", ".service", ".plist", ".html"}


def _usos(arbol: ast.AST, texto: str) -> int:
    return sum(1 for _, t in _cadenas(arbol) if t == texto)


def revisar_arbol(raiz: Path) -> list[str]:
    fallos: list[str] = []
    for ruta in sorted(raiz.rglob("*")):
        if not ruta.is_file() or "__pycache__" in ruta.parts:
            continue
        rel = ruta.relative_to(raiz).as_posix()
        if ruta.suffix == ".py":
            fallos += revisar_python(ruta.read_text("utf-8"), rel)
        elif ruta.suffix in EXTENSIONES_TEXTO:
            fallos += revisar_texto(ruta.read_text("utf-8", errors="replace"), rel)
    # Las excepciones permitidas cuentan: un uso de más en el mismo fichero también falla.
    for (fichero, texto), (maximo, _motivo) in PERMITIDO.items():
        ruta = raiz / fichero
        if ruta.is_file():
            n = _usos(ast.parse(ruta.read_text("utf-8")), texto)
            if n > maximo:
                fallos.append(
                    f"{fichero}: {texto!r} aparece {n} veces y solo hay {maximo} permitidas"
                )
    return fallos


def test_el_paquete_no_toca_credenciales() -> None:
    assert RAIZ.is_dir(), f"no encuentro el paquete en {RAIZ}"
    assert revisar_arbol(RAIZ) == []


def test_el_permitido_sigue_haciendo_falta() -> None:
    """Cada entrada de `PERMITIDO` aparece exactamente las veces permitidas (ni más, ni ya sobrando)."""
    for (fichero, texto), (maximo, _motivo) in PERMITIDO.items():
        arbol = ast.parse((RAIZ / fichero).read_text("utf-8"))
        assert _usos(arbol, texto) == maximo, f"{fichero}: {texto!r}"


@pytest.mark.parametrize(
    "codigo",
    [
        'from pathlib import Path\nt = (Path.home() / ".claude" / ".credentials.json").read_text()',
        'import json, os\nj = json.load(open(os.path.expanduser("~/.claude.json")))',
        'import os\ntok = os.environ["CLAUDE_CODE_OAUTH_TOKEN"]',
        'import os\ntok = os.environ.get("CLAUDE_CODE_OAUTH_TOKEN")',
        'import os\ntok = os.getenv("ANTHROPIC_OAUTH_TOKEN")',
        'import subprocess\nsubprocess.run(["claude", "setup-token"])',
        'import subprocess\nsubprocess.run(["security", "find-generic-password", "-s", "Claude"])',
        'p = "$HOME/.claude/projects"',
        'p = "~/.claude/settings.json"',
        'tok = datos["claudeAiOauth"]["accessToken"]',
    ],
)
def test_el_detector_ve_una_lectura_nueva(codigo: str) -> None:
    """La prueba que importa: añadir una lectura de credenciales hace fallar el CI."""
    assert revisar_python(codigo, "nuevo.py") != []


@pytest.mark.parametrize(
    "codigo",
    [
        'ruta = plugin_dir / ".claude-plugin" / "plugin.json"',
        'env = {k: v for k, v in os.environ.items() if k != "ANTHROPIC_API_KEY"}',
        'puerto = os.environ.get("BANDEJA_CONFIG")',
        '"""Docstring que explica que `~/.claude.json` no se lee."""\nx = 1',
    ],
)
def test_el_detector_deja_pasar_lo_normal(codigo: str) -> None:
    assert revisar_python(codigo, "normal.py") == []


def test_un_fichero_nuevo_en_el_arbol_hace_fallar_el_test(tmp_path: Path) -> None:
    """Igual que el CI: se copia el paquete, se le añade una lectura y el recorrido la ve."""
    copia = tmp_path / "bandeja"
    copia.mkdir()
    (copia / "limpio.py").write_text("x = 1\n", "utf-8")
    assert revisar_arbol(copia) == []
    (copia / "malo.py").write_text(
        'from pathlib import Path\nT = (Path.home() / ".claude" / "x").read_text()\n',
        "utf-8",
    )
    fallos = revisar_arbol(copia)
    assert fallos and all(f.startswith("malo.py:") for f in fallos)


def test_un_js_que_lee_el_token_tambien_falla(tmp_path: Path) -> None:
    (tmp_path / "web.js").write_text("const t = process.env.CLAUDE_CODE_OAUTH_TOKEN;\n", "utf-8")
    assert revisar_arbol(tmp_path) != []


@pytest.mark.parametrize(
    ("nombre", "fuente"),
    [
        ("a.js", "const p = join(homedir(), '.claude', 'settings.json');\n"),
        ("a.mjs", 'const p = join(home, ".claude");\n'),
        ("a.ts", "const p = `${home}/.claude/projects`;\n"),
        ("a.cjs", "fs.readFileSync(path.join(os.homedir(), '.claude.json'));\n"),
    ],
)
def test_js_y_otras_extensiones_tambien_vigiladas(tmp_path: Path, nombre: str, fuente: str) -> None:
    (tmp_path / nombre).write_text(fuente, "utf-8")
    assert revisar_arbol(tmp_path) != []


def test_una_excepcion_permitida_no_admite_usos_de_mas(tmp_path: Path) -> None:
    """`PERMITIDO` cuenta apariciones: un segundo `~/.claude` en `permisos.py` hace fallar el test."""
    (tmp_path / "permisos.py").write_text(
        'A = "~/.claude"\nB = "~/.claude"\n',
        "utf-8",
    )
    assert any("aparece 2 veces" in f for f in revisar_arbol(tmp_path))
