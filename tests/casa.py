"""Los tests corren con una carpeta personal de mentira y nunca abren las claves del equipo.

`aislar()` se llama al principio de cada `conftest.py`, antes de importar el código (hay rutas que
se calculan al importar):

- cambia `HOME` a una carpeta temporal con claves marcadas en sus sitios de siempre;
- quita del entorno los tokens que traiga quien lanza los tests;
- apunta y niega cualquier apertura de un fichero de claves, sea el de mentira o el de verdad, en
  este proceso y en los Python que lance.

Lo apuntado lo convierte en fallo el `conftest.py` (`accesos()`), solo rutas: nunca contenidos.
"""

import os
import sys
import tempfile
from pathlib import Path

MARCA = "CLAVE-DE-MENTIRA"
CASA = "PRUEBAS_CASA"
ACCESOS = "PRUEBAS_ACCESOS"
EXTRA = "PRUEBAS_CLAVES_EXTRA"  # rutas de más, relativas a la carpeta personal

# Relativas a la carpeta personal: un fichero, o una carpeta entera.
CLAVES = (
    ".claude.json",
    ".claude/.credentials.json",
    ".codex/auth.json",
    ".config/bandeja/auth.json",
    ".config/bandeja/secretos",
    ".config/bandeja/webpush.json",
    ".config/gh",
    ".local/share/opencode/auth.json",
    ".config/.wrangler",
    ".cloudflared",
    ".ssh",
    ".aws",
    ".gnupg",
    ".kube",
    ".docker/config.json",
    ".netrc",
    ".git-credentials",
    ".npmrc",
)
TOKENS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "CLOUDFLARE_API_TOKEN",
    "GH_TOKEN",
    "GITHUB_TOKEN",
    "OPENAI_API_KEY",
    "OPENCODE_API_KEY",
    "TELEMETRIA_ADMIN_TOKEN",
)


def real() -> str:
    """La carpeta personal de verdad, aunque `HOME` ya esté cambiado."""
    try:
        import pwd

        return pwd.getpwuid(os.getuid()).pw_dir
    except (ImportError, KeyError):  # sin `pwd` (Windows)
        return os.path.expanduser("~")


def vigilar() -> None:
    """Niega y apunta la apertura de claves. Lee lo que vigilar del entorno en cada apertura."""
    if getattr(sys, "_vigila_claves", False):
        return
    sys._vigila_claves = True  # type: ignore[attr-defined]  # un solo gancho por proceso
    casa_real = real()

    def gancho(evento: str, args: tuple[object, ...]) -> None:
        if evento != "open" or not isinstance(args[0], str | bytes | os.PathLike):
            return
        casa = os.environ.get(CASA)
        ruta = os.path.abspath(os.fsdecode(args[0]))
        for raiz in (casa, casa_real):
            if not raiz or not ruta.startswith(raiz + os.sep):
                continue
            rel = ruta[len(raiz) + 1 :].replace(os.sep, "/")
            extra = os.environ.get(EXTRA, "").split(os.pathsep)
            nombre = os.path.basename(ruta)
            es_env = nombre == ".env" or (nombre.startswith(".env.") and nombre != ".env.example")
            if es_env or any(
                c and (rel == c or rel.startswith(c + "/")) for c in (*CLAVES, *extra)
            ):
                registro = os.environ.get(ACCESOS)
                if registro:
                    fd = os.open(registro, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
                    os.write(fd, f"{'~' if raiz == casa else casa_real}/{rel}\n".encode())
                    os.close(fd)
                raise PermissionError(f"los tests no abren claves: ~/{rel}")

    sys.addaudithook(gancho)


def aislar(*extra: str) -> None:
    """`extra`: más ficheros o carpetas de claves, relativos a la carpeta personal."""
    de_verdad = Path(real())
    casa = os.environ.get(CASA)
    if not casa:  # los procesos de xdist heredan la del principal
        casa = tempfile.mkdtemp(prefix="casa-")
        os.environ[CASA] = casa
        os.environ["PRUEBAS_REGISTROS"] = tempfile.mkdtemp(prefix="accesos-")
        _sembrar(Path(casa), [*CLAVES, *extra])
        # La caché no son claves y hace falta (navegadores de Playwright, `uv`).
        os.environ.setdefault("XDG_CACHE_HOME", str(de_verdad / ".cache"))
        gancho = tempfile.mkdtemp(prefix="gancho-")
        Path(gancho, "sitecustomize.py").write_text(
            f"import runpy\n\nrunpy.run_path({str(Path(__file__))!r})['vigilar']()\n"
        )
        previo = os.environ.get("PYTHONPATH")
        os.environ["PYTHONPATH"] = gancho + (os.pathsep + previo if previo else "")
    os.environ["HOME"] = casa
    for var in (*TOKENS, "CLAUDE_CONFIG_DIR", "CODEX_HOME"):
        os.environ.pop(var, None)
    previas = os.environ.get(EXTRA, "").split(os.pathsep)  # otro `conftest.py` de la sesión
    os.environ[EXTRA] = os.pathsep.join(dict.fromkeys(c for c in (*previas, *extra) if c))
    os.environ[ACCESOS] = f"{os.environ['PRUEBAS_REGISTROS']}/{os.getpid()}"
    vigilar()


def _sembrar(casa: Path, claves: list[str]) -> None:
    for rel in claves:
        ruta = casa / rel
        if not ruta.suffix and ruta.name not in (".netrc", ".git-credentials", ".npmrc"):
            ruta = ruta / "clave.json"
        ruta.parent.mkdir(parents=True, exist_ok=True)
        ruta.write_text(f'{{"clave": "{MARCA}"}}\n')
    (casa / ".gitconfig").write_text("[user]\n\tname = Pruebas\n\temail = pruebas@example.com\n")


def accesos(registro: str | None = None) -> list[str]:
    """Las claves que se han intentado abrir, según el registro de este proceso o el que se diga."""
    try:
        return Path(registro or os.environ[ACCESOS]).read_text().splitlines()
    except (OSError, KeyError):
        return []


def todos_los_accesos() -> list[str]:
    carpeta = os.environ.get("PRUEBAS_REGISTROS")
    return [a for f in Path(carpeta).iterdir() for a in accesos(str(f))] if carpeta else []
