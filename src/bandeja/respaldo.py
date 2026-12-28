"""Copia de seguridad del store en el repo de datos.

El SQLite no se sube (`*.db` está en `.gitignore`); se sube su volcado JSON en
`tablero/docs/`. Si el PC falla, el store se reconstruye con `bandeja tablero importar`.
"""

import logging
import subprocess
from datetime import UTC, datetime
from pathlib import Path

from bandeja import i18n
from bandeja.store import Store
from bandeja.volcado import volcar

log = logging.getLogger(__name__)
CARPETA = Path("tablero") / "docs"


def _git(repo: Path, *args: str, timeout: int = 120) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            ["git", *args], cwd=repo, capture_output=True, text=True, check=False, timeout=timeout
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(["git", *args], 124, "", "tiempo agotado")


def respaldar(store: Store, repo: Path, *, push: bool = True) -> str | None:
    """Vuelca, commitea solo `tablero/docs` y empuja; devuelve el sha o None si no hubo cambios.
    Si el volcado, `git add` o el commit fallan, lanza (el planificador no lo da por hecho)."""
    volcar(store, repo / CARPETA)
    anadido = _git(repo, "add", "-A", "--", str(CARPETA))
    if anadido.returncode != 0:
        log.error("respaldo: git add fallido: %s", anadido.stderr.strip())
        raise RuntimeError(f"git add fallido: {anadido.stderr.strip()[:200]}")
    if _git(repo, "diff", "--cached", "--quiet", "--", str(CARPETA)).returncode == 0:
        if push and _sin_subir(repo):  # un commit anterior que no llegó a subirse
            _subir(repo)
        return None
    momento = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    hecho = _git(repo, "commit", "-q", "-m", f"tablero: respaldo {momento}", "--", str(CARPETA))
    if hecho.returncode != 0:
        log.error("respaldo: commit fallido: %s", hecho.stderr.strip())
        raise RuntimeError(f"git commit fallido: {hecho.stderr.strip()[:200]}")
    sha = _git(repo, "rev-parse", "--short", "HEAD").stdout.strip()
    if push:
        _subir(repo)
    return sha


def _sin_subir(repo: Path) -> bool:
    """Hay commits locales que el remoto no tiene (sin remoto o sin rama de seguimiento, no)."""
    r = _git(repo, "rev-list", "--count", "@{u}..HEAD")
    return r.returncode == 0 and r.stdout.strip() not in ("", "0")


def _subir(repo: Path) -> None:
    """Empuja; si falla lanza: el respaldo no está en GitHub y el planificador no lo da por hecho
    (el commit local queda y el siguiente intento lo sube). Si el remoto avanzó por su lado (un PR
    fusionado allí), une sus commits y lo intenta otra vez."""
    subido = _git(repo, "push", "-q")
    if subido.returncode != 0 and _unir_remoto(repo):
        subido = _git(repo, "push", "-q")
    if subido.returncode != 0:
        log.warning(
            i18n.t("respaldo: push fallido (el commit local queda): %s"), subido.stderr.strip()
        )
        raise RuntimeError(i18n.t("git push fallido: {0}").format(subido.stderr.strip()[:200]))


def _unir_remoto(repo: Path) -> bool:
    """Trae el remoto y une lo que el local no tiene; False si no había nada que unir.

    El repo puede estar en uso, así que nunca queda una unión a medias: `merge-tree` y
    `commit-tree` la construyen sin tocar los ficheros y luego la rama solo avanza hasta ella (git
    se niega si pisaría algo sin guardar). Con choque, otra unión en curso o la historia del remoto
    reescrita, lanza y lo resuelve una persona."""
    antes = _git(repo, "rev-parse", "-q", "--verify", "@{u}").stdout.strip()
    if not antes or _git(repo, "fetch", "-q").returncode != 0:
        return False
    local, remoto = _git(repo, "rev-parse", "HEAD", "@{u}").stdout.split()
    detras = _git(repo, "rev-list", "--count", f"{local}..{remoto}").stdout.strip()
    if detras in ("", "0"):
        return False
    if _git(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD").returncode == 0:
        raise RuntimeError(
            i18n.t("hay una unión de git a medias en el repo del respaldo: termínala antes")
        )
    # Unir una historia reescrita volvería a subir lo que alguien quitó de ella (un secreto, p. ej.)
    comun = _git(repo, "merge-base", "--fork-point", "@{u}", local).stdout.strip()
    for visto in {antes, comun} - {""}:
        if _git(repo, "merge-base", "--is-ancestor", visto, remoto).returncode != 0:
            raise RuntimeError(
                i18n.t("la historia del remoto se reescribió: no la uno para no deshacerlo")
            )
    arbol = _git(repo, "merge-tree", "--write-tree", "--name-only", "--no-messages", local, remoto)
    if arbol.returncode == 1:
        choques = [f for f in arbol.stdout.split("\n")[1:] if f]
        raise RuntimeError(
            i18n.t("GitHub y este equipo cambiaron lo mismo en {0} fichero(s): {1}").format(
                len(choques), ", ".join(choques[:3])
            )
        )
    if arbol.returncode != 0:
        raise RuntimeError(
            i18n.t("no puedo unir (hace falta git 2.38 o más): {0}").format(
                arbol.stderr.strip()[:120]
            )
        )
    mensaje = i18n.t("respaldo: une lo que avanzó en el remoto")
    unido = _git(
        repo, "commit-tree", arbol.stdout.strip(), "-p", local, "-p", remoto, "-m", mensaje
    )
    avance = unido
    if unido.returncode == 0:
        opciones = ("--ff-only", "--no-autostash", "--no-overwrite-ignore")
        avance = _git(repo, "merge", "-q", *opciones, unido.stdout.strip(), timeout=600)
    if avance.returncode != 0:
        raise RuntimeError(
            i18n.t("no pude unir el remoto: {0}").format(avance.stderr.strip()[:200])
        )
    log.info(i18n.t("respaldo: unidos %s commits del remoto"), detras)
    return True
