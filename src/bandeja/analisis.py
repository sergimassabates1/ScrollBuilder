"""Lo que se sabe de un proyecto sin preguntar a ningún modelo: manifiesto, README, últimos
commits, logo, colores y letras.

Solo lee. En un repo git mira lo que git conoce o podría conocer (nunca lo ignorado); no sigue
enlaces, no abre ficheros con pinta de guardar secretos y tacha claves y correos de lo que recoge.
"""

from __future__ import annotations

import colorsys
import json
import math
import os
import re
import subprocess
import time
import tomllib
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from bandeja.plugins_publicar import CLAVES

FICHEROS_MAX = 4000
LECTURA_MAX = 200 * 1024
LOGO_MAX = 512 * 1024
ESTILOS_MAX = 60
LISTADO_MAX = 150
README_MAX = 5000
EXTRACTOS_MAX = 5
EXTRACTO_MAX = 2000
MATERIAL_MAX = 26_000
COLORES_MAX = 5
FUENTES_MAX = 3

_SALTAR = frozenset(
    {"node_modules", "venv", "env", "__pycache__", "site-packages", "vendor", "dist", "build"}
    | {"target", "coverage", "out"}
)
# Ficheros que no se abren ni se listan.
_SECRETO = re.compile(
    r"(^\.env)|(\.env$)|(\.(pem|key|p12|pfx|keystore|jks|kdbx|ovpn)$)|(^id_(rsa|ed25519|ecdsa))"
    r"|(secret|credential|password|passwd|apikey|api_key|service.?account|adminsdk)"
    r"|(^(auth\.json|\.npmrc|\.netrc|\.pypirc|\.htpasswd)$)",
    re.IGNORECASE,
)
# «token» también, salvo en las hojas de estilo: en `tokens.css` están los colores.
_TOKEN = re.compile("token", re.IGNORECASE)
_DE_COLORES = (".css", ".scss", ".sass", ".less", "design-tokens.json")
_HEX = re.compile(r"#(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{3})(?![0-9a-zA-Z_-])")
_RGB = re.compile(r"rgba?\(\s*(\d{1,3})[\s,]+(\d{1,3})[\s,]+(\d{1,3})")
_HSL = re.compile(r"hsla?\(\s*(\d{1,3}(?:\.\d+)?)(?:deg)?[\s,]+(\d{1,3})%[\s,]+(\d{1,3})%")
_FAMILIA = re.compile(r"(?:font-family|--font[\w-]*)\s*:\s*([^;{}\n]+)", re.IGNORECASE)
_GOOGLE = re.compile(r"fonts\.googleapis\.com/css2?\?[^\"')\s]+")
_TAILWIND = re.compile(r"(?:sans|serif|mono|display|body|heading)\s*:\s*\[\s*[\"']([^\"']+)")
_GENERICAS = frozenset(
    {"sans-serif", "serif", "monospace", "cursive", "fantasy", "system-ui", "inherit", "initial"}
    | {"unset", "revert", "ui-sans-serif", "ui-serif", "ui-monospace", "ui-rounded", "math"}
    | {"-apple-system", "blinkmacsystemfont", "segoe ui", "roboto", "helvetica", "arial"}
    | {"helvetica neue", "noto sans", "liberation sans", "apple color emoji", "segoe ui emoji"}
    | {"segoe ui symbol", "noto color emoji", "emoji", "menlo", "monaco", "consolas", "courier"}
    | {"courier new", "liberation mono", "sfmono-regular", "times", "times new roman", "georgia"}
    | {"verdana", "tahoma", "ubuntu", "cantarell", "oxygen", "fira sans", "droid sans"}
)
_ESTILOS = (".css", ".scss", ".sass", ".less", ".html", ".vue", ".svelte", ".astro")
_CODIGO = (".py", ".js", ".ts", ".tsx", ".jsx", ".go", ".rs", ".rb", ".php", ".java", ".sh")
_ENTRADAS = ("index.html", "cli.py", "__main__.py", "main.py", "app.py", "main.ts", "index.js")
_ENTRADAS_MAS = (*_ENTRADAS, "index.ts", "main.js", "main.go", "main.rs", "app.js", "page.tsx")
_MANIFIESTOS = ("package.json", "pyproject.toml", "Cargo.toml", "composer.json", "go.mod")
_AUTORES = frozenset(
    {"author", "authors", "maintainer", "maintainers", "contributors", "publisher", "funding"}
)
_LOGO = re.compile(r"(logo|logotipo|isotipo|brand|marca|apple-touch-icon|favicon|icon)", re.I)
_RASTER = {
    ".png": (b"\x89PNG",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".webp": (b"RIFF",),
    ".ico": (b"\x00\x00\x01\x00",),
}


@dataclass
class Logo:
    crudo: bytes
    extension: str
    ruta: str  # relativa al proyecto


@dataclass
class Marca:
    nombre: str
    colores: list[str] = field(default_factory=list)
    fuentes: list[str] = field(default_factory=list)
    logo: Logo | None = None
    vistos: list[str] = field(default_factory=list)  # ficheros de donde salen

    @property
    def detectada(self) -> bool:
        return bool(self.colores or self.fuentes or self.logo)


@dataclass
class Proyecto:
    nombre: str
    descripcion: str
    marca: Marca
    material: str


# --- tachar -------------------------------------------------------------------------------------
# Ante la duda, se tacha: el modelo pierde poco sin un valor y una clave enviada no se recupera.

_PEM = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY[A-Z ]*-----.*?(?:-----END [^-\n]*-----|\Z)", re.S
)
# Prefijos conocidos: los que frenan publicar un plugin, y algunos más.
_PREFIJOS = re.compile(
    "|".join(
        (
            *CLAVES,
            r"(?<![A-Za-z0-9])(?:sk|rk|pk|whsec)[_-](?:live|test|ant|proj)?[_-]?[A-Za-z0-9_-]{12,}",
            r"(?<![A-Za-z0-9])(?:shpat_|shpss_|dop_v1_|lin_api_|ntn_|ya29\.|SG\.)[A-Za-z0-9._-]{16,}",
            r"(?<![A-Za-z0-9])AC[0-9a-f]{32}",
            r"(?<![A-Za-z0-9])[0-9]{8,10}:[A-Za-z0-9_-]{35}",
            r"(?:hooks\.slack\.com/services|discord(?:app)?\.com/api/webhooks)/[^\s\"'<>]+",
            r"(?i:\b(?:bearer|basic))[ \t]+(?=[A-Za-z._~+/=-]*[0-9])[A-Za-z0-9._~+/=-]{8,}",
        )
    )
)
# Lo que va delante de la arroba en una dirección (`postgres://ana:clave@host`).
# Con tope: sin él, una línea llena de `://` se recorre una vez por cada una.
_EN_URL = re.compile(r"(?<=://)(?:[^\s/\"'`<>]{0,500}|[\w.%+-]{0,200}:[^\s\"'`<>]{0,500})@")
_CORREO = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+\.[\w.-]+")
# Un nombre y lo que le asigna. El nombre se mira después: así es lineal en ficheros minificados.
# `||` y `??` solo delante de un literal: `!token || !user` no asigna nada.
_ASIGNA = re.compile(
    r"(?<![\w.-])([\w.-]+)[\"'`]?\]?[ \t]*(?::=|=>|[:=]|(?:\|\||\?\?)(?=[ \t]*[\"'`]))[ \t]*"
)
_VALOR = re.compile(r"\"(?:\\.|[^\"\\\n])*\"?|'(?:\\.|[^'\\\n])*'?|`[^`\n]*`?|[^\n]+")
_SENSIBLE = re.compile(
    r"passw|passphrase|secret|token|api_?key|access_?key|private_?key|credential|authorization"
    r"|connection_?string|contrase[ñn]a|clave|secreto|webhook",
    re.IGNORECASE,
)
_SENSIBLE_SUELTA = frozenset(
    {"key", "keys", "pass", "pwd", "pw", "auth", "cred", "creds", "salt", "pin", "otp", "dsn"}
    | {"cookie", "session", "signature", "firma", "llave", "bearer", "private"}
)
_OTRAS = (
    # `set("api_key", "…")`, `--password …`, `<token>…</token>` y «la contraseña es …».
    re.compile(
        r"(?i)([\"'][\w.-]*(?:passw|secret|token|key|clave|contrase[ñn]a|auth)[\w.-]*[\"']"
        r"[ \t]*,[ \t]*)(?:\"[^\"\n]*\"|'[^'\n]*')"
    ),
    re.compile(r"(?i)(--(?:password|passwd|token|secret|api-?key|key)[ =])[^\s]+"),
    re.compile(r"(?i)(<[\w:-]*(?:passw|secret|token|key|clave)[\w:-]*>)[^<\n]+"),
    re.compile(r"(?i)(\b(?:contrase[ñn]a|password|clave|pin)[ \t]+(?:es|is)[ \t]+)(?=\S*[0-9])\S+"),
    re.compile(r"(?i)(\b(?:contrase[ñn]a|password)[ \t]+)(?=[a-z]\S{5})(?=[^\s0-9]*[0-9])\S+"),
    # `'…' === password`, `IDENTIFIED BY '…'`, `ana:…@tcp(`, `curl -u ana:…` y `mysql -p…`.
    re.compile(
        r"(?i)()(?:\"[^\"\n]+\"|'[^'\n]+')"
        r"(?=[ \t]*[!=]==?[ \t]*[\w.]{0,60}(?:passw|secret|token|clave|contrase[ñn]a))"
    ),
    re.compile(r"(?i)(\bidentified[ \t]+by[ \t]+)(?:\"[^\"\n]*\"|'[^'\n]*')"),
    re.compile(r"(?<![\w.-])([\w.-]{1,64}:)[^\s\"'@]{1,200}(?=@(?:tcp|unix)\()"),
    re.compile(r"(?<!\S)((?:-u|--user)[ =][\"']?[\w.@-]{1,64}:)[^\s\"']+"),
    re.compile(r"(\bmysql(?:dump|admin)?\b[^\n]{0,200}?[ \t]-p)[^\s]+"),
    re.compile(r"(?i)()\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"),
)
_LARGA = re.compile(r"[A-Za-z0-9+/_=-]{20,}")
_TACHADO = "[tachado]"


def _nombre_sensible(nombre: str) -> bool:
    if _SENSIBLE.search(nombre):
        return True
    trozos = re.split(r"[_.-]|(?<=[a-z0-9])(?=[A-Z])", nombre)
    return any(t.lower() in _SENSIBLE_SUELTA for t in trozos)


def _asignaciones(texto: str) -> str:
    out: list[str] = []
    hasta = 0
    for m in _ASIGNA.finditer(texto):
        if m.start() < hasta or not _nombre_sensible(m.group(1)):
            continue
        # `key={item.id}` de React no guarda nada.
        if m.group(0) == "key=" and texto.startswith("{", m.end()):
            continue
        valor = _VALOR.match(texto, m.end())
        if valor:
            out += [texto[hasta : m.end()], _TACHADO]
            hasta = valor.end()
    return "".join(out) + texto[hasta:]


def _al_azar(cadena: str) -> bool:
    """¿Parece una clave y no palabras? Hexadecimal largo, un trozo largo que mezcla letras y
    cifras, o mayúsculas, minúsculas y cifras muy repartidas."""
    if re.fullmatch(r"[0-9a-fA-F]{32,}", cadena):
        return True
    for t in re.split(r"[-_/+=]", cadena):
        # Una palabra con un número detrás (`usuario2024`) es un nombre, no una clave.
        mezclado = re.search(r"[0-9]", t) and not re.fullmatch(r"[A-Za-z]*[0-9]*", t)
        if len(t) >= 16 and mezclado and re.search(r"[A-Za-z]", t):
            return True
    total = len(cadena)
    entropia = -sum(n / total * math.log2(n / total) for n in Counter(cadena).values())
    mezcla = bool(re.search(r"[a-z]", cadena) and re.search(r"[A-Z]", cadena))
    if mezcla and re.search(r"[0-9]", cadena):
        return entropia >= 4.0
    return mezcla and total >= 32 and entropia >= 4.5


def tachar(texto: str) -> str:
    """Fuera claves, contraseñas y correos. Va antes de recortar: una clave partida no se ve."""
    texto = _PEM.sub(_TACHADO, texto)
    texto = _PREFIJOS.sub(_TACHADO, texto)
    texto = _EN_URL.sub(f"{_TACHADO}@", texto)
    texto = _CORREO.sub(_TACHADO, texto)
    texto = _asignaciones(texto)
    for patron in _OTRAS:
        texto = patron.sub(lambda m: m.group(1) + _TACHADO, texto)
    return _LARGA.sub(lambda m: _TACHADO if _al_azar(m.group(0)) else m.group(0), texto)


# --- leer el proyecto ---------------------------------------------------------------------------


class ErrorGit(RuntimeError):
    """El proyecto está en un repo y git no responde: no se sabe qué está ignorado."""


def _git(repo: Path, *args: str) -> str | None:
    """git sobre un repo ajeno: sin tocar su índice y sin ejecutar nada de su configuración."""
    argv = ["git", "-C", str(repo), "--no-optional-locks", "-c", "core.fsmonitor=false"]
    argv += ["-c", "core.hooksPath=/dev/null", "-c", "log.showSignature=false", *args]
    entorno = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    try:
        r = subprocess.run(
            argv, capture_output=True, timeout=10, env=entorno, stdin=subprocess.DEVNULL
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def _admitido(rel: str) -> bool:
    partes = rel.split("/")
    if any(p in _SALTAR for p in partes[:-1]):
        return False
    if any(p.startswith(".") for p in partes[:-1]):
        return False
    de_colores = partes[-1].lower().endswith(_DE_COLORES)
    return not any(_SECRETO.search(p) or (not de_colores and _TOKEN.search(p)) for p in partes)


def _de_git(repo: Path) -> list[str] | None:
    """Lo que git deja mirar de un repo. `None` si git falla."""
    listas = [
        _git(repo, "ls-files", "-z", "--exclude-standard", *args)
        for args in (("--cached", "--others"), ("--cached", "--ignored"))
    ]
    if listas[0] is None or listas[1] is None:
        return None
    # Lo ignorado que ya estaba versionado tampoco se mira.
    ignorados = set(listas[1].split("\0"))
    return [r for r in listas[0].split("\0") if r and r not in ignorados]


def ficheros(repo: Path) -> list[str]:
    """Las rutas (relativas) que se pueden mirar."""
    # `.git` puede ser una carpeta o un fichero (submódulos y worktrees). Se mira también hacia
    # arriba: el proyecto puede ser una subcarpeta de un repo.
    if any(os.path.lexists(p / ".git") for p in (repo, *repo.parents)):
        # Si git falla no se recorre la carpeta: se leería lo ignorado.
        rutas = _de_git(repo)
        if rutas is None:
            raise ErrorGit(str(repo))
        return [r for r in rutas if _admitido(r)][:FICHEROS_MAX]
    out: list[str] = []
    limite = time.monotonic() + 1.5
    for carpeta, dirs, nombres in os.walk(repo, followlinks=False):
        base = Path(carpeta).relative_to(repo)
        sueltas = []
        for d in sorted(d for d in dirs if d not in _SALTAR and not d.startswith(".")):
            dentro = Path(carpeta, d)
            if dentro.is_symlink() or not os.path.lexists(dentro / ".git"):
                sueltas.append(d)
            elif time.monotonic() <= limite:
                # Un repo dentro se lista con su git; si falla, de él no se lee nada.
                suyas = _de_git(dentro) or []
                out.extend(r for n in suyas if _admitido(r := (base / d / n).as_posix()))
        dirs[:] = sueltas
        out.extend(r for n in sorted(nombres) if _admitido(r := (base / n).as_posix()))
        if len(out) >= FICHEROS_MAX or time.monotonic() > limite:
            break
    return out[:FICHEROS_MAX]


def _crudo(repo: Path, rel: str, tope: int) -> bytes | None:
    """Los primeros `tope` bytes de un fichero normal de dentro del proyecto. Sin enlaces."""
    ruta = repo / rel
    try:
        if ruta.is_symlink() or not ruta.resolve().is_relative_to(repo) or not ruta.is_file():
            return None
        with ruta.open("rb") as f:
            return f.read(tope)
    except (OSError, RuntimeError):
        return None


def _texto(repo: Path, rel: str, tope: int = LECTURA_MAX) -> str:
    return (_crudo(repo, rel, tope) or b"").decode("utf-8", "replace")


def _sin_autores(datos: Any) -> Any:
    """El manifiesto sin las personas: no hacen falta para saber qué es el proyecto."""
    if isinstance(datos, dict):
        return {k: _sin_autores(v) for k, v in datos.items() if k.lower() not in _AUTORES}
    if isinstance(datos, list):
        return [_sin_autores(v) for v in datos]
    return datos


def _manifiesto(repo: Path, rutas: Sequence[str]) -> tuple[str, str, str]:
    """`(nombre, descripción, resumen para el modelo)` de los manifiestos de la raíz."""
    nombre = descripcion = ""
    resumen: list[str] = []
    for f in _MANIFIESTOS:
        if f not in rutas:
            continue
        texto = _texto(repo, f)
        datos: Any = None
        try:
            if f.endswith(".json"):
                datos = json.loads(texto)
            elif f.endswith(".toml"):
                datos = tomllib.loads(texto)
            if datos is not None:
                datos = _sin_autores(datos)
                texto = json.dumps(datos, ensure_ascii=False, default=str)
                if f.endswith(".toml"):
                    datos = datos.get("project") or datos.get("package") or {}
        except (ValueError, RecursionError):
            continue  # sin entenderlo no se le pueden quitar las personas
        if isinstance(datos, dict):
            nombre = nombre or str(datos.get("name") or "")
            descripcion = descripcion or str(datos.get("description") or "")
        resumen.append(f"--- {f} ---\n{tachar(texto)[:1500]}")
    return nombre, descripcion, "\n".join(resumen)


def _readme(repo: Path, rutas: Sequence[str]) -> tuple[str, str, str]:
    """`(título, primer párrafo, texto)` del README de la raíz."""
    nombre = next((r for r in rutas if "/" not in r and r.lower().startswith("readme")), None)
    if nombre is None:
        return "", "", ""
    texto = tachar(_texto(repo, nombre))[:README_MAX]
    titulo = parrafo = ""
    for linea in texto.splitlines():
        limpia = linea.strip()
        if not titulo and limpia.startswith("# "):
            titulo = limpia[2:].strip()
        elif not parrafo and limpia and limpia[0] not in "#![<`|>-=*":
            parrafo = limpia
    return titulo, parrafo, texto


def _commits(repo: Path) -> str:
    """Fecha y asunto de los últimos commits de la carpeta, sin los nombres de quienes los
    firman, aunque salgan en el asunto."""
    # En una subcarpeta de un repo, solo los de esa carpeta.
    solo = () if (repo / ".git").exists() else ("--", ".")
    asuntos = _git(repo, "log", "-n", "30", "--format=%cs %s", *solo) or ""
    firmas = _git(repo, "log", "-n", "500", "--format=%aN%n%cN") or ""
    nombres: set[str] = set()
    for firma in set(firmas.splitlines()):
        nombres |= {firma.strip(), *(t for t in firma.split() if t[:1].isupper())}
    for n in sorted((n for n in nombres if len(n) >= 3), key=len, reverse=True):
        asuntos = re.sub(rf"(?<!\w){re.escape(n)}(?!\w)", _TACHADO, asuntos)
    asuntos = re.sub(r"(?i)(pull request #\d+ from )[\w.-]+/", r"\1", asuntos)
    return tachar(asuntos)


def _hex(r: int, g: int, b: int) -> str:
    return f"#{min(r, 255):02x}{min(g, 255):02x}{min(b, 255):02x}"


def _colores_de(linea: str) -> list[str]:
    out = []
    for m in _HEX.findall(linea):
        h = m[1:].lower()
        out.append("#" + (h if len(h) == 6 else "".join(c * 2 for c in h)))
    out += [_hex(int(r), int(g), int(b)) for r, g, b in _RGB.findall(linea)]
    for tono, sat, luz in _HSL.findall(linea):
        rgb = colorsys.hls_to_rgb(float(tono) / 360 % 1, int(luz) / 100, int(sat) / 100)
        out.append(_hex(*(round(min(max(c, 0), 1) * 255) for c in rgb)))
    return out


def _peso(linea: str) -> int:
    variable = re.search(r"--([\w-]+)\s*:|\$([\w-]+)\s*:", linea)
    nombre = (variable.group(1) or variable.group(2)) if variable else linea.split(":")[0]
    nombre = nombre.lower()
    if re.search(r"primary|brand|accent|marca|principal|acento", nombre):
        return 12
    if variable or "theme-color" in linea or "theme_color" in linea:
        return 4
    return 1


def _neutro(color: str) -> bool:
    r, g, b = (int(color[i : i + 2], 16) / 255 for i in (1, 3, 5))
    _, luz, sat = colorsys.rgb_to_hls(r, g, b)
    return sat < 0.15 or luz > 0.95 or luz < 0.08


def _letras(texto: str) -> list[str]:
    out = []
    for url in _GOOGLE.findall(texto):
        out += [f.split(":")[0].replace("+", " ") for f in re.findall(r"family=([^&]+)", url)]
    for lista in _FAMILIA.findall(texto):
        out.append(lista.split(",")[0])
    out += _TAILWIND.findall(texto)
    limpias = (re.sub(r"\s*!important", "", f).strip().strip("\"'").strip() for f in out)
    return [
        f
        for f in limpias
        if re.fullmatch(r"[A-Za-z][A-Za-z0-9 _-]{1,40}", f) and f.lower() not in _GENERICAS
    ]


def _de_estilo(rel: str) -> bool:
    base = rel.rsplit("/", 1)[-1].lower()
    if ".min." in base:
        return False
    return (
        base.endswith(_ESTILOS)
        or base.startswith(("tailwind.config.", "theme."))
        or base in ("design.md", "design-tokens.json")
        or base in ("manifest.json", "site.webmanifest", "manifest.webmanifest")
    )


def _orden_estilo(rel: str) -> tuple[int, int, str]:
    base = rel.rsplit("/", 1)[-1].lower()
    clase = 0 if base == "design.md" or base.startswith("tailwind") else 2
    if clase and base.endswith((".css", ".scss", ".sass", ".less")):
        clase = 1
    return clase, rel.count("/"), rel


def _logo(repo: Path, rutas: Sequence[str]) -> Logo | None:
    def nota(rel: str) -> tuple[int, int, int, str]:
        base = rel.rsplit("/", 1)[-1].lower()
        clase = 0 if re.search(r"logo|isotipo", base) else 1
        clase = 3 if "favicon" in base else 2 if "icon" in base else clase
        return clase, 0 if base.endswith(".svg") else 1, rel.count("/"), rel

    candidatos = [
        r
        for r in rutas
        if r.lower().endswith((".svg", *_RASTER)) and _LOGO.search(r.rsplit("/", 1)[-1])
    ]
    for rel in sorted(candidatos, key=nota):
        crudo = _crudo(repo, rel, LOGO_MAX + 1)
        if not crudo or len(crudo) > LOGO_MAX:
            continue
        ext = Path(rel).suffix.lower()
        if ext == ".svg":
            if b"<svg" not in crudo[:4096]:
                continue
        elif not crudo.startswith(_RASTER[ext]):
            continue
        return Logo(crudo, ext, rel)
    return None


def puede_ser_logo(rel: str) -> bool:
    base = rel.rsplit("/", 1)[-1]
    return base.lower().endswith((".svg", *_RASTER)) and bool(_LOGO.search(base)) and _admitido(rel)


def logo(repo: Path, rutas: Sequence[str]) -> Logo | None:
    """El mejor logo entre esas rutas (relativas): imagen de verdad y de tamaño contenido."""
    return _logo(repo, rutas)


def marca(repo: Path, rutas: Sequence[str], nombre: str) -> Marca:
    colores: Counter[str] = Counter()
    letras: Counter[str] = Counter()
    vistos: list[str] = []
    for rel in sorted(filter(_de_estilo, rutas), key=_orden_estilo)[:ESTILOS_MAX]:
        texto = _texto(repo, rel)
        # DESIGN.md es la marca escrita a propósito: pesa más.
        veces = 3 if rel.lower().endswith("design.md") else 1
        hallado = False
        for linea in texto.splitlines():
            if len(linea) > 2000 or not ("#" in linea or "rgb" in linea or "hsl" in linea):
                continue
            # `href="#abc"` y compañía no son colores.
            if re.search(r"href=|url\(|id=", linea):
                continue
            for c in _colores_de(linea):
                if rel.lower().endswith(_ESTILOS) and ":" not in linea and "content=" not in linea:
                    continue
                colores[c] += _peso(linea) * veces
                hallado = True
        nuevas = _letras(texto)
        letras.update(nuevas)
        if hallado or nuevas:
            vistos.append(rel)
    orden = [c for c, _ in colores.most_common()]
    vivos = [c for c in orden if not _neutro(c)]
    elegidos = (vivos[:3] + [c for c in orden if _neutro(c)][:2] + vivos[3:])[:COLORES_MAX]
    logo = _logo(repo, rutas)
    if logo:
        vistos.append(logo.ruta)
    return Marca(
        nombre=nombre,
        colores=elegidos,
        fuentes=[f for f, _ in letras.most_common(FUENTES_MAX)],
        logo=logo,
        vistos=vistos[:6],
    )


def _bonito(nombre: str) -> str:
    plano = re.sub(r"[-_]+", " ", nombre.rsplit("/", 1)[-1]).strip()
    return plano[:1].upper() + plano[1:]


def solo_nombre(repo: Path) -> Proyecto:
    """Lo único que se envía con el permiso de carpeta vacía. No abre la carpeta ni pregunta a
    git: aunque ya tenga algo, o su historial, de aquí no sale."""
    nombre = re.sub(r"[*_`\[\]]", "", _bonito(repo.name)).strip() or repo.name
    material = f"<proyecto>\n### nombre\n{tachar(nombre)}\n</proyecto>"
    return Proyecto(nombre=nombre[:40], descripcion="", marca=Marca(nombre[:40]), material=material)


def mirar(repo: Path) -> Proyecto:
    """Todo lo determinista, en una pasada."""
    repo = repo.resolve(strict=True)
    rutas = ficheros(repo)
    nombre_m, descripcion_m, manifiestos = _manifiesto(repo, rutas)
    titulo, parrafo, readme = _readme(repo, rutas)
    nombre = titulo if 0 < len(titulo) <= 40 else _bonito(nombre_m or repo.name)
    nombre = re.sub(r"[*_`\[\]]", "", nombre).strip() or repo.name
    su_marca = marca(repo, rutas, nombre[:40])
    commits = _commits(repo)

    secciones = [("nombre", nombre), ("manifiesto", manifiestos), ("readme", readme)]
    secciones.append(("ultimos_commits", commits[:3000]))
    listado = sorted(rutas, key=lambda r: (r.count("/"), r))
    resto = len(listado) - LISTADO_MAX
    secciones.append(
        (
            "ficheros",
            "\n".join(listado[:LISTADO_MAX]) + (f"\n… y {resto} más" if resto > 0 else ""),
        )
    )
    entradas = sorted(
        (r for r in rutas if r.rsplit("/", 1)[-1] in _ENTRADAS_MAS), key=lambda r: (r.count("/"), r)
    )
    otros = [r for r in listado if r.endswith((".html", *_CODIGO)) and r not in entradas]
    for rel in (entradas + otros)[:EXTRACTOS_MAX]:
        secciones.append((f"extracto {rel}", tachar(_texto(repo, rel))[:EXTRACTO_MAX]))
    material = "\n\n".join(f"### {t}\n{c}" for t, c in secciones if c.strip())
    # Cada trozo ya va tachado entero; otra pasada por el nombre y la lista de ficheros.
    material = tachar(material)[:MATERIAL_MAX]
    # No se sale de su etiqueta, la escriba como la escriba.
    material = re.sub(r"<(?=\s*/\s*proyecto)", "(", material, flags=re.IGNORECASE)
    return Proyecto(
        nombre=su_marca.nombre,
        descripcion=tachar(descripcion_m or parrafo)[:240],
        marca=su_marca,
        material=f"<proyecto>\n{material}\n</proyecto>",
    )
