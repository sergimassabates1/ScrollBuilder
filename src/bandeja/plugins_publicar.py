"""Publicar un plugin de una carpeta en la cuenta de GitHub de la persona.

Público por defecto, así que antes de subir nada: solo salen los ficheros admitidos (sin la guía),
se buscan claves, correos y rutas personales, y lo que se sube es exactamente lo que se enseñó
(la `huella`). Se usa `gh` con la sesión que la persona ya tenga: con lista de argumentos, sin
shell, y **nunca** se le pide que inicie o cambie sesión.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import subprocess
import tempfile
import urllib.parse
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from bandeja.plugins import (
    CONTADOR,
    ICONO_PNG,
    IDS_BLOQUEADOS,
    MANIFIESTO,
    PREFIJO,
    PUBLICABLES,
    ErrorPlugin,
    Manifiesto,
    es_skill,
    leer_origen,
    leer_plugin,
    limpiar_png,
    validar,
)

TEMA = "bandeja-plugin"
_CUENTA = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")
_RAMA = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,100}")

# `(argumentos de gh, entrada)` → el proceso terminado.
Gh = Callable[[Sequence[str], bytes | None], "subprocess.CompletedProcess[bytes]"]


def ejecutar_gh(
    args: Sequence[str], entrada: bytes | None = None
) -> subprocess.CompletedProcess[bytes]:
    argv = ["gh", *args]
    try:
        return subprocess.run(
            argv,
            input=entrada if entrada is not None else b"",
            capture_output=True,
            timeout=60,
            check=False,
            env={**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"},
        )
    except FileNotFoundError:
        return subprocess.CompletedProcess(argv, 127, b"", b"")
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(argv, 124, b"", b"tard\xc3\xb3 demasiado")


# --- lo que no puede salir del equipo ----------------------------------------------------------

_CLAVES = (
    r"(?<![A-Za-z0-9_-])gh[pousr]_[A-Za-z0-9]{20,}",
    r"(?<![A-Za-z0-9_-])github_pat_[A-Za-z0-9_]{20,}",
    r"(?<![A-Za-z0-9_-])sk-(?=[A-Za-z0-9_-]*[0-9])[A-Za-z0-9_-]{20,}",
    r"(?<![A-Za-z0-9_-])(?:sk|rk|pk)_(?:live|test)_[A-Za-z0-9]{10,}",
    r"(?<![A-Za-z0-9_-])(?:gsk|sk|hf|npm|r8|xai)[_-](?=[A-Za-z0-9_-]*[0-9])[A-Za-z0-9]{20,}",
    r"(?<![A-Za-z0-9_-])GOCSPX-[A-Za-z0-9_-]{20,}",
    r"(?<![A-Za-z0-9_-])glpat-[A-Za-z0-9_-]{20,}",
    r"(?i:bearer|authorization[\"']?\s*[:=]\s*[\"']?basic)\s+(?=[A-Za-z0-9._~+/-]*[0-9])[A-Za-z0-9._~+/-]{20,}",
    r"(?<![A-Za-z0-9_-])(?:AKIA|ASIA)[0-9A-Z]{16}",
    r"(?<![A-Za-z0-9_-])AIza[0-9A-Za-z_-]{30,}",
    r"(?<![A-Za-z0-9_-])xox[abprs]-[A-Za-z0-9-]{10,}",
    r"(?<![A-Za-z0-9_-])eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
    r"-----BEGIN [A-Z ]*PRIVATE KEY",
    r"(?i:api[_-]?key|secret|token|passw(?:or)?d|clave)[\"']?\s*[:=]\s*"
    r"[\"'](?=[^\"'\s]*[0-9])(?=[^\"'\s]*[A-Za-z])[^\"'\s]{16,}[\"']",
)
_HALLAZGOS = (
    ("una clave", re.compile("|".join(_CLAVES))),
    (
        "un correo",
        re.compile(
            r"[A-Za-z0-9._%+-]+@(?:[A-Za-z0-9-]+\.)+"
            r"(?!(?:png|jpe?g|gif|svg|webp|css|js)\b)[A-Za-z]{2,}"
        ),
    ),
    (
        "una ruta de tu equipo",
        re.compile(
            r"(?<![A-Za-z0-9_])/(?:home|Users)/[A-Za-z0-9_][A-Za-z0-9_.-]*"
            r"|(?<![A-Za-z])[A-Za-z]:(?:\\|/)+Users(?:\\|/)+[A-Za-z0-9_]"
        ),
    ),
)


def revisar(ficheros: dict[str, bytes]) -> list[str]:
    """Lo que impide publicar. No repite lo hallado: dice qué es y dónde está."""
    problemas = []
    if "LICENSE" not in ficheros:
        problemas.append("falta el fichero LICENSE")
    for nombre, crudo in ficheros.items():
        if nombre == ICONO_PNG:  # binario: se publica sin metadatos (`preparar`)
            continue
        try:
            texto = crudo.decode("utf-8")
        except UnicodeDecodeError:
            texto = "\0"
        if "\0" in texto:  # en otra codificación no se podría buscar dentro
            problemas.append(f"{nombre}: guárdalo como texto UTF-8")
            continue
        for que, patron in _HALLAZGOS:
            lineas = sorted({texto.count("\n", 0, m.start()) + 1 for m in patron.finditer(texto)})
            if lineas:
                donde = ", ".join(map(str, lineas[:5]))
                problemas.append(f"{nombre}: parece que hay {que} (línea {donde})")
    return problemas


# --- preparar y publicar -----------------------------------------------------------------------


@dataclass(frozen=True)
class Preparado:
    cuenta: str
    cuenta_id: int
    repo: str
    privado: bool
    manifiesto: Manifiesto
    ficheros: dict[str, bytes]
    problemas: list[str]
    existe: bool

    @property
    def visibilidad(self) -> str:
        return "privado" if self.privado else "publico"

    @property
    def huella(self) -> str:
        h = hashlib.sha256(f"{self.cuenta}\0{self.repo}\0{self.visibilidad}".encode())
        for nombre, crudo in sorted(self.ficheros.items()):
            h.update(f"\0{nombre}\0{len(crudo)}\0".encode() + crudo)
        return h.hexdigest()

    def dict(self) -> dict[str, Any]:
        return {
            "cuenta": self.cuenta,
            "repo": self.repo,
            "visibilidad": self.visibilidad,
            "ficheros": [{"nombre": n, "bytes": len(c)} for n, c in self.ficheros.items()],
            "problemas": self.problemas,
            "huella": self.huella,
        }


def _fallo(r: subprocess.CompletedProcess[bytes], que: str) -> ErrorPlugin:
    if r.returncode == 127:
        return ErrorPlugin(
            503,
            "sin_gh",
            "para publicar hace falta GitHub CLI (`gh`): https://cli.github.com. Instálalo e "
            "inicia sesión tú en una terminal",
        )
    stderr = r.stderr.decode("utf-8", "replace").strip()
    motivo = stderr.splitlines()[0][:300] if stderr else f"código {r.returncode}"
    if r.returncode == 4:
        return ErrorPlugin(
            503, "sin_gh", f"`gh` no tiene una sesión de GitHub válida: iníciala tú ({motivo})"
        )
    if _sin_permiso(r):
        motivo += " · tu token de GitHub necesita permiso para escribir en ese repo («Contents»)"
    return ErrorPlugin(502, "gh", f"no se pudo {que}: {motivo}")


def _api(
    gh: Gh, args: Sequence[str], que: str, cuerpo: Any = None, nada: tuple[int, ...] = (404,)
) -> Any:
    """`gh api …`; None si GitHub contesta uno de los códigos de `nada`."""
    entrada = None
    if cuerpo is not None:
        entrada = json.dumps(cuerpo).encode()
        args = [*args, "--input", "-"]
    r = gh(["api", *args], entrada)
    if r.returncode != 0:
        if any(f"HTTP {c}".encode() in r.stderr for c in nada):
            return None
        raise _fallo(r, que)
    try:
        return json.loads(r.stdout or b"null")
    except ValueError:
        raise ErrorPlugin(502, "gh", f"no se pudo {que}: `gh` contestó algo raro") from None


def preparar(carpeta: Path, privado: bool, gh: Gh = ejecutar_gh) -> Preparado:
    """Lee la carpeta una vez y mira la cuenta y el repo. No escribe nada en ningún sitio."""
    ficheros = leer_plugin(carpeta.resolve(), PUBLICABLES)
    m = validar(ficheros)
    if ICONO_PNG in ficheros:
        ficheros[ICONO_PNG] = limpiar_png(ficheros[ICONO_PNG])
    if m.id in IDS_BLOQUEADOS:
        raise ErrorPlugin(403, "bloqueado", "este plugin está bloqueado y no se publica")
    yo = _api(gh, ["user"], "saber tu cuenta de GitHub")
    cuenta = str((yo or {}).get("login") or "")
    cuenta_id = (yo or {}).get("id")
    if not _CUENTA.fullmatch(cuenta) or not isinstance(cuenta_id, int):
        raise ErrorPlugin(502, "gh", "`gh` no dice qué cuenta de GitHub es la tuya")
    repo = PREFIJO + m.id
    problemas = revisar(ficheros)
    info = _api(gh, [f"repos/{cuenta}/{repo}"], "mirar el repo")
    if info is not None:
        dueno = str((info.get("owner") or {}).get("login") or "")
        if dueno.lower() != cuenta.lower() or str(info.get("name") or "").lower() != repo:
            problemas.append(f"{cuenta}/{repo} lleva a un repo que no es tuyo o cambió de nombre")
        if bool(info.get("private")) != privado:
            actual = "privado" if info.get("private") else "público"
            problemas.append(
                f"{cuenta}/{repo} ya existe y es {actual}: no cambio su visibilidad. Publica "
                f"como {actual} o cámbiala tú en GitHub"
            )
    return Preparado(
        cuenta, cuenta_id, repo, privado, m, ficheros, problemas, existe=info is not None
    )


# Se sube con la API de Git Data (docs.github.com/en/rest/git): blobs, árbol, commit y mover la
# rama sin forzar. Todo lo de una versión, borrados incluidos, entra en un solo commit: quien
# instala ve la anterior o la nueva, nunca una mezcla.


def _sha_git(crudo: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(crudo) + crudo, usedforsecurity=False).hexdigest()


def _sha(gh: Gh, args: Sequence[str], que: str, cuerpo: Any = None) -> str:
    """El `sha` de lo que se crea (blob, árbol o commit)."""
    doc = _api(gh, args, que, cuerpo, nada=())
    try:
        return str(doc["sha"])
    except (KeyError, TypeError):
        raise ErrorPlugin(502, "gh", f"no se pudo {que}: `gh` contestó algo raro") from None


def _cabeza(gh: Gh, ruta: str, rama: str) -> str | None:
    """El commit de la rama; None si el repo está vacío (GitHub contesta 409 o 404)."""
    ref = _api(gh, [f"{ruta}/git/ref/heads/{rama}"], "leer el repo", nada=(404, 409))
    return None if ref is None else str(ref["object"]["sha"])


def _arbol(gh: Gh, ruta: str, commit: str) -> tuple[str, dict[str, tuple[str, str]]]:
    """El árbol de un commit: su sha y `ruta → (tipo, sha)`, con las carpetas."""
    tree = _api(gh, [f"{ruta}/git/commits/{commit}"], "leer el repo", nada=())["tree"]["sha"]
    doc = _api(gh, [f"{ruta}/git/trees/{tree}?recursive=1"], "leer el repo", nada=())
    if doc.get("truncated"):
        raise _ajeno()
    return str(tree), {str(e["path"]): (str(e["type"]), str(e["sha"])) for e in doc["tree"]}


def _ajeno() -> ErrorPlugin:
    return ErrorPlugin(
        409, "repo_ajeno", "ese repo ya existe y no es de este plugin: no escribo encima"
    )


def _comprobar_suyo(gh: Gh, ruta: str, hay: dict[str, tuple[str, str]], id_: str) -> None:
    """Se escribe en un repo de este plugin, o en uno con solo la licencia (una primera subida
    que se quedó a medias)."""
    if MANIFIESTO not in hay:
        if set(hay) <= {"LICENSE"}:
            return
        raise _ajeno()
    doc = _api(gh, [f"{ruta}/git/blobs/{hay[MANIFIESTO][1]}"], "leer el repo", nada=())
    try:
        remoto = json.loads(base64.b64decode(doc["content"]))["id"]
    except (KeyError, TypeError, ValueError):
        raise _ajeno() from None
    if remoto != id_:
        raise _ajeno()


def _version(gh: Gh, nombre: str, version: str, commit: str) -> None:
    """La versión en GitHub (`v1.0.0`) con el fichero que cuenta las descargas. Si ya está, nada;
    si la hizo la persona a mano, se le añade el fichero."""
    etiqueta = f"v{version}"
    hay = _api(gh, [f"repos/{nombre}/releases/tags/{etiqueta}"], "mirar la versión")
    if hay is not None and any(a.get("name") == CONTADOR for a in hay.get("assets") or []):
        return
    with tempfile.TemporaryDirectory(prefix="bandeja-plugin-") as d:
        contador = Path(d) / CONTADOR
        contador.write_text(
            "Scroll Builder baja este fichero al instalar: así GitHub cuenta las instalaciones.\n",
            encoding="utf-8",
        )
        orden = [etiqueta, str(contador), "--repo", nombre]
        if hay is None:
            nueva = ["--target", commit, "--title", etiqueta, "--notes", ""]
            r = gh(["release", "create", *orden, *nueva], None)
        else:
            gh(["release", "upload", *orden], None)  # si no se puede, se queda sin contador
            return
    if r.returncode != 0:
        raise _fallo(r, "crear la versión que cuenta las instalaciones (lo demás ya está subido)")


# --- favorito: una estrella de GitHub, con la cuenta de la persona -----------------------------


def _fallo_estrella(r: subprocess.CompletedProcess[bytes], que: str) -> ErrorPlugin:
    if b"HTTP 403" in r.stderr or b"HTTP 404" in r.stderr:
        return ErrorPlugin(403, "sin_permiso", "tu sesión de `gh` no puede dar estrellas")
    return _fallo(r, que)


def le_gusta(repo: object, gh: Gh = ejecutar_gh) -> bool:
    dueno, nombre = leer_origen(repo)
    r = gh(["api", f"user/starred/{dueno}/{nombre}"], None)
    if r.returncode == 0:
        return True
    if b"HTTP 404" in r.stderr:
        return False
    raise _fallo_estrella(r, "mirar tu estrella")


def gustar(repo: object, gusta: bool, gh: Gh = ejecutar_gh) -> None:
    dueno, nombre = leer_origen(repo)
    metodo = "PUT" if gusta else "DELETE"
    r = gh(["api", "--method", metodo, f"user/starred/{dueno}/{nombre}"], None)
    if r.returncode != 0:
        raise _fallo_estrella(r, "guardar tu estrella")


def _crealo_tu(p: Preparado) -> ErrorPlugin:
    """La sesión no puede crear el repo: lo crea la persona con el formulario ya relleno."""
    datos = {
        "owner": p.cuenta,
        "name": p.repo,
        "description": p.manifiesto.descripcion,
        "visibility": "private" if p.privado else "public",
    }
    url = "https://github.com/new?" + urllib.parse.urlencode(datos)
    return ErrorPlugin(
        403,
        "crear_repo",
        f"tu sesión de `gh` no puede crear repos: créalo tú, vacío, en {url} y publica otra vez",
        url=url,
    )


def _sin_permiso(r: subprocess.CompletedProcess[bytes]) -> bool:
    """Falta permiso de verdad: un 403 suelto también es un límite de peticiones."""
    return bool(re.search(rb"not accessible by|required scope", r.stderr))


def publicar(p: Preparado, huella: object, gh: Gh = ejecutar_gh, crear: bool = True) -> str:
    """Sube lo preparado si es lo que la persona vio. Devuelve la URL del repo. Con `crear` en
    falso (la web, al volver de GitHub) nunca crea el repo: solo sigue si ya está."""
    if huella != p.huella:
        raise ErrorPlugin(409, "cambio", "lo que se iba a publicar ha cambiado: revísalo otra vez")
    if p.problemas:
        raise ErrorPlugin(422, "problemas", "; ".join(p.problemas), problemas=p.problemas)
    nombre = f"{p.cuenta}/{p.repo}"
    ruta = f"repos/{nombre}"
    if not p.existe and not crear:
        raise _crealo_tu(p)
    if not p.existe:
        r = gh(
            [
                "repo",
                "create",
                nombre,
                "--private" if p.privado else "--public",
                "--description",
                p.manifiesto.descripcion,
            ],
            None,
        )
        if r.returncode != 0:
            raise _crealo_tu(p) if _sin_permiso(r) else _fallo(r, "crear el repo")
    info = _api(gh, [ruta], "mirar el repo", nada=())
    rama = str(info.get("default_branch") or "")
    if not _RAMA.fullmatch(rama) or ".." in rama:
        raise ErrorPlugin(502, "gh", "no entiendo cuál es la rama del repo")
    autor = {"name": p.cuenta, "email": f"{p.cuenta_id}+{p.cuenta}@users.noreply.github.com"}
    mensaje = f"{p.manifiesto.nombre} {p.manifiesto.version}"
    firma = {"message": mensaje, "author": autor, "committer": autor}

    cabeza = _cabeza(gh, ruta, rama)
    if cabeza is None:
        # La API de Git Data no funciona en un repo vacío: el primer commit es solo la licencia
        # (sin manifiesto no se puede instalar), por la API de contenidos.
        cuerpo = {**firma, "content": base64.b64encode(p.ficheros["LICENSE"]).decode()}
        url = f"{ruta}/contents/LICENSE"
        _api(gh, ["--method", "PUT", url], "empezar el repo", cuerpo, nada=())
        cabeza = _cabeza(gh, ruta, rama)
        if cabeza is None:
            raise ErrorPlugin(502, "gh", "no se pudo empezar el repo: sigue vacío")
    base, hay = _arbol(gh, ruta, cabeza)
    _comprobar_suyo(gh, ruta, hay, p.manifiesto.id)

    cambios: list[dict[str, Any]] = []
    entrada = {"mode": "100644", "type": "blob"}
    for fichero, crudo in p.ficheros.items():
        if hay.get(fichero) == ("blob", _sha_git(crudo)):
            continue
        cuerpo = {"content": base64.b64encode(crudo).decode(), "encoding": "base64"}
        sha = _sha(gh, [f"{ruta}/git/blobs"], f"subir {fichero}", cuerpo)
        cambios.append({**entrada, "path": fichero, "sha": sha})
    for fichero in (
        *PUBLICABLES,
        *filter(es_skill, hay),
    ):  # lo que se quitó en esta versión (`sha` nulo lo borra)
        if fichero not in p.ficheros and hay.get(fichero, ("", ""))[0] == "blob":
            cambios.append({**entrada, "path": fichero, "sha": None})
    if cambios:
        arbol = _sha(
            gh, [f"{ruta}/git/trees"], "preparar la versión", {"base_tree": base, "tree": cambios}
        )
        commit = _sha(
            gh,
            [f"{ruta}/git/commits"],
            "preparar la versión",
            {**firma, "tree": arbol, "parents": [cabeza]},
        )
        r = gh(
            ["api", "--method", "PATCH", f"{ruta}/git/refs/heads/{rama}", "--input", "-"],
            json.dumps({"sha": commit, "force": False}).encode(),
        )
        if r.returncode != 0:
            if b"HTTP 422" in r.stderr or b"HTTP 409" in r.stderr:
                raise ErrorPlugin(
                    409,
                    "cambio_remoto",
                    "el repo ha cambiado mientras se publicaba y no se ha tocado: publica otra vez",
                )
            raise _fallo(r, "publicar la versión")
        cabeza = commit
    if not p.privado:
        _version(gh, nombre, p.manifiesto.version, cabeza)
    # El tema lo pone en «Descubrir»: cuando ya está todo subido.
    if not p.privado and TEMA not in (info.get("topics") or []):
        # Si la sesión no puede, da igual: el catálogo también lo encuentra por el nombre.
        gh(["repo", "edit", nombre, "--add-topic", TEMA], None)
    return f"https://github.com/{nombre}"
