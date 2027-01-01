"""La versión periódica (SB-904): un guion sin Claude que, si `main` trae cambios desde la última
etiqueta, sube la versión, cierra «Sin publicar» y la mete en la cola.

A ese commit no lo revisa una conversación: la cola comprueba que es, byte a byte, la transformación
de su padre que hace este módulo (`es_solo_version`). Con cualquier otra diferencia no entra.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path

from bandeja.cola import ESPERANDO, PUBLICANDO, Cola, ErrorCola, _t, git

AUTOR = "versión periódica"
REVISOR = "comprobación de versión"
SIN_PUBLICAR = "## Sin publicar"
SIN_NOVEDADES = "- Arreglos internos."
_NUMERO = re.compile(r"\d+\.\d+\.\d+")
_EN_PYPROJECT = re.compile(r'^version = "(\d+\.\d+\.\d+)"$', re.M)


def _tupla(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in version.split("."))


def siguiente(version: str) -> str:
    a, b, c = _tupla(version)
    return f"{a}.{b}.{c + 1}"


def _leer(repo: Path, ref: str, ruta: str) -> str | None:
    """El fichero tal cual en `ref` (sin recortar nada), o None si no está."""
    r = subprocess.run(
        ["git", "show", f"{ref}:{ruta}"], cwd=repo, capture_output=True, check=False, timeout=60
    )
    return r.stdout.decode() if r.returncode == 0 else None


def _bloques(cuerpo: str) -> list[str]:
    """Cada «- …» con sus líneas de continuación."""
    return re.findall(r"^- .*(?:\n[ \t]+\S.*)*", cuerpo, re.M)


def _cerrar(registro: str, publicado: str, vieja: str, nueva: str, fecha: str) -> str:
    """«Sin publicar» pasa a ser la sección de `nueva`. Con `merge=union`, una línea que entró
    después de la versión anterior puede haber caído en su sección: se trae a esta."""
    antes, marca, resto = registro.partition(f"{SIN_PUBLICAR}\n")
    if not marca:
        raise ErrorCola(_t("CHANGELOG.md no tiene «Sin publicar»"))
    corte = re.search(r"^## ", resto, re.M)
    pendiente, viejas = resto, ""
    if corte:
        pendiente, viejas = resto[: corte.start()], resto[corte.start() :]
    lineas = [pendiente.strip()] if pendiente.strip() else []
    seccion = re.search(rf"^## {re.escape(vieja)}\b.*?(?=^## |\Z)", viejas, re.M | re.S)
    if seccion:
        texto = seccion.group()
        for b in _bloques(texto):
            if b not in publicado:
                lineas.append(b)
                texto = texto.replace(f"{b}\n", "", 1)
        viejas = viejas[: seccion.start()] + texto + viejas[seccion.end() :]
    cuerpo = "\n".join(lineas) or SIN_NOVEDADES
    return f"{antes}{marca}\n## {nueva} · {fecha}\n\n{cuerpo}\n\n{viejas}"


def transformar(repo: Path, base: str, etiqueta: str, fecha: str) -> tuple[str, dict[str, str]]:
    """`(versión nueva, {fichero: contenido})` a partir del commit `base`."""
    proyecto = _leer(repo, base, "pyproject.toml") or ""
    puesta = _EN_PYPROJECT.search(proyecto)
    registro = _leer(repo, base, "CHANGELOG.md")
    if not puesta or registro is None:
        raise ErrorCola(_t("hacen falta la versión en pyproject.toml y un CHANGELOG.md"))
    vieja = puesta[1]
    nueva = siguiente(vieja)
    publicado = _leer(repo, etiqueta, "CHANGELOG.md") or ""
    cambios = {
        "pyproject.toml": _EN_PYPROJECT.sub(f'version = "{nueva}"', proyecto, count=1),
        "CHANGELOG.md": _cerrar(registro, publicado, vieja, nueva, fecha),
    }
    nombre = re.search(r'^name = "([\w.-]+)"$', proyecto, re.M)
    if nombre:
        paquete = f"src/{nombre[1].replace('-', '_')}/__init__.py"
        otros = [
            (paquete, f'__version__ = "{vieja}"', f'__version__ = "{nueva}"'),
            (
                "uv.lock",
                f'name = "{nombre[1]}"\nversion = "{vieja}"\n',
                f'name = "{nombre[1]}"\nversion = "{nueva}"\n',
            ),
        ]
        for ruta, de, a in otros:
            texto = _leer(repo, base, ruta)
            if texto and de in texto:
                cambios[ruta] = texto.replace(de, a, 1)
    return nueva, cambios


def es_solo_version(repo: Path, sha: str, etiqueta: str) -> bool:
    """`sha` solo sube la versión y cierra el registro: nada más, ni un byte ni un permiso."""
    padres = git(repo, "rev-list", "--parents", "-n", "1", sha).split()[1:]
    if len(padres) != 1:
        return False
    version = _EN_PYPROJECT.search(_leer(repo, sha, "pyproject.toml") or "")
    if not version:
        return False
    cabecera = rf"^## {re.escape(version[1])} · (\d{{4}}-\d\d-\d\d)$"
    fecha = re.search(cabecera, _leer(repo, sha, "CHANGELOG.md") or "", re.M)
    if not fecha:
        return False
    nueva, cambios = transformar(repo, padres[0], etiqueta, fecha[1])
    tocados = {}
    for linea in git(repo, "diff", "--raw", "--no-renames", padres[0], sha).splitlines():
        datos, _, ruta = linea.partition("\t")
        de, a, _, _, que = datos.lstrip(":").split()
        if de != a or que != "M":
            return False
        tocados[ruta] = _leer(repo, sha, ruta)
    return nueva == version[1] and tocados == cambios


def ultima_etiqueta(repo: Path, url: str) -> str:
    refs = git(repo, "ls-remote", "--tags", url)
    etiquetas = re.findall(r"refs/tags/(v\d+\.\d+\.\d+)$", refs, re.M)
    return max(etiquetas, key=lambda e: _tupla(e[1:]), default="")


def publicar(cola: Cola, pid: str, ahora: datetime | None = None) -> str:
    """Lo que hace el temporizador. Devuelve qué pasó, en una línea."""
    repo = cola._repo(pid)
    if not cola.ajustes(pid)["encendida"]:
        return _t("la cola está apagada")
    url = cola._origen(pid, repo)
    if not url:
        return _t("sin repositorio remoto no hay versiones que publicar")
    # Sin el turno de la cola: una pasada puede durar horas y la versión se saltaría su hora.
    rama = cola._rama(pid, repo)
    etiqueta = ultima_etiqueta(repo, url)
    if not etiqueta:
        return _t("no hay ninguna versión etiquetada de la que partir")
    git(repo, "fetch", "-q", "--no-tags", url, f"refs/tags/{etiqueta}")
    git(repo, "fetch", "-q", "--no-tags", url, f"+refs/heads/{rama}:refs/cola/version")
    punta = git(repo, "rev-parse", "refs/cola/version")
    # La etiqueta que hay en el remoto, no la que guarde esta carpeta con el mismo nombre.
    marca = git(repo, "ls-remote", url, f"refs/tags/{etiqueta}").split()[0]
    puesta = _EN_PYPROJECT.search(_leer(repo, punta, "pyproject.toml") or "")
    if not puesta:
        return _t("hacen falta la versión en pyproject.toml y un CHANGELOG.md")
    if _tupla(puesta[1]) > _tupla(etiqueta[1:]):  # subida y sin etiquetar: solo falta eso
        with cola._turno(pid) as libre:  # usa el clon de la cola: con una pasada en marcha, no
            if not libre:
                return _t("ya hay otra pasada")
            cola._guion_del_proyecto(pid, cola._preparar_clon(pid, repo, rama), punta)
        return _t("v{0} estaba sin etiquetar: se ha vuelto a intentar", puesta[1])
    if git(repo, "rev-list", "--count", f"{marca}..{punta}") == "0":
        return _t("nada nuevo desde {0}", etiqueta)
    if any(
        c["autor"] == AUTOR and c["estado"] in (ESPERANDO, PUBLICANDO)
        for c in cola._todos("SELECT * FROM cambios WHERE pid=?", pid)
    ):
        return _t("ya hay una versión esperando en la cola")
    carpeta = cola.carpeta / pid / "version"
    shutil.rmtree(carpeta, ignore_errors=True)
    git(repo, "worktree", "prune")
    git(repo, "worktree", "add", "-q", "--detach", str(carpeta), punta)
    try:
        fecha = (ahora or datetime.now()).strftime("%Y-%m-%d")
        nueva, cambios = transformar(repo, punta, marca, fecha)
        for ruta, texto in cambios.items():
            (carpeta / ruta).write_bytes(texto.encode())
        titulo = f"Versión {nueva}"
        git(carpeta, "commit", "-q", "--no-verify", "-m", titulo, "--", *cambios)
        sha = git(carpeta, "rev-parse", "HEAD")
        if not es_solo_version(carpeta, sha, marca):
            raise ErrorCola(_t("el commit de la versión lleva algo más: no entra"))
        cola._meter(pid, carpeta, sha, AUTOR, titulo, revisor=REVISOR)
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)
        git(repo, "worktree", "prune")
    return _t("{0} en la cola", titulo)
