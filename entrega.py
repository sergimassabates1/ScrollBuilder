#!/usr/bin/env python3
"""¿Está en producción lo que has desarrollado? Dice por dónde va la entrega y el siguiente paso.

    ./entrega.py             la rama de la carpeta donde estás
    ./entrega.py --esperar   además, espera hasta 15 min a que lo fusionado esté instalado

Quien mantiene el repo entrega directo a `main`: subir, batería completa en verde y desplegar.
Con un PR abierto, o sin ser quien lo mantiene, el camino es el del PR: comprobaciones, revisión y
fusión.

Solo mira: no sube, no aprueba, no fusiona. Sale con 0 si el cambio está en `main` y, en un equipo
con Scroll Builder instalado, también en lo instalado y en marcha. Si no, sale con 1 y la última
línea dice qué falta. Que la revisión la hiciera otro no lo puede comprobar: comparten cuenta.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REPO = "https://github.com/sergimassabates1/scrollbuilder"
PAQUETE = "src/bandeja/"
APROBADO = re.compile(r"^APROBADO(?: \([^()]*commit ([0-9a-f]{40})\)| ([0-9a-f]{40}))\.?\s*$")
ESPERA_S, CADA_S = 15 * 60, 20
MIRAR = 50  # commits de `main`, los más nuevos, en los que se busca la batería
BIEN = {"SUCCESS", "NEUTRAL", "SKIPPED"}


class Falta(Exception):
    """El siguiente paso."""


def orden(*args: str) -> str | None:
    """La salida de una orden, o None si falla o no existe."""
    try:
        r = subprocess.run(args, capture_output=True, text=True, check=False)
    except OSError:
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def hecho(texto: str) -> None:
    print(f"✓ {texto}", flush=True)


def checks_verdes(rollup: list[dict[str, Any]]) -> bool:
    """Verde si nada falla y ha pasado `ci-local` o el CI de GitHub entero."""
    estados = {
        str(c.get("name") or c.get("context")): (
            c.get("workflowName"),
            str(c.get("conclusion") or c.get("state") or c.get("status")),
        )
        for c in rollup
    }
    ci = [e for w, e in estados.values() if w == "CI"]
    local = estados.get("ci-local", (None, ""))[1]
    if local == "SUCCESS":  # el mismo CI, en el equipo: vale aunque GitHub no llegara a correr
        return True
    return local == "" and bool(ci) and all(e in BIEN for e in ci)


def aprobado(comentarios: list[dict[str, Any]], sha: str) -> bool:
    """El último veredicto de quien es dueño del repo aprueba justo este commit."""
    vale = False
    for c in comentarios:
        if c.get("authorAssociation") != "OWNER":
            continue
        linea = str(c.get("body") or "").split("\n")[0].rstrip("\r")
        if linea.startswith("CAMBIOS SOLICITADOS"):
            vale = False
        elif m := APROBADO.match(linea):
            vale = sha in m.groups()
    return vale


def mantiene() -> bool:
    """¿`origin` es este repo y lo mira quien lo mantiene? Si no se sabe, no: camino del PR."""
    url = orden("git", "remote", "get-url", "origin") or ""
    datos = json.loads(orden("gh", "repo", "view", url, "--json", "url,viewerPermission") or "{}")
    mismo = str(datos.get("url")).lower() == REPO
    return mismo and datos.get("viewerPermission") == "ADMIN"


def bateria_verde(sha: str) -> str:
    """El commit de `main` que contiene `sha` y tiene `ci-local` en verde."""
    despues = (orden("git", "rev-list", "--ancestry-path", f"{sha}..origin/main") or "").split()
    rojo = None
    consulta = '[.statuses[] | select(.context=="ci-local") | .state][0] // ""'
    for commit in [*despues[:MIRAR], sha]:
        ruta = "repos/{owner}/{repo}/commits/" + commit + "/status"
        estado = orden("gh", "api", ruta, "--jq", consulta)
        if estado == "success":
            return commit
        if estado in ("failure", "error"):
            rojo = rojo or commit
    repetir = "./ci-local.sh --publicar --ref origin/main"
    if rojo:
        raise Falta(
            f"la batería salió roja en {rojo[:9]}: no instales; arréglalo o revierte (git revert), "
            f"súbelo y repite {repetir}"
        )
    raise Falta(f"batería completa en verde antes de instalar: {repetir}")


def instalado() -> Path | None:
    """La carpeta del paquete que usa la instalación de este equipo, si hay."""
    base = orden("uv", "tool", "dir")
    rutas = Path(base).glob("bandeja/lib/python*/site-packages/bandeja") if base else iter(())
    return next(rutas, None)


def sin_desplegar(desde: str, hasta: str, paquete: Path) -> list[str]:
    """Los ficheros del cambio (`desde`..`hasta`) que aún no están en lo instalado. Vale cualquier
    versión de `main` desde `hasta`: otro cambio posterior puede haber tocado el mismo fichero."""
    cambiados = orden("git", "diff", "--name-only", desde, hasta, "--", PAQUETE)
    if cambiados is None:
        raise Falta(f"no encuentro el commit {hasta[:9]}: git fetch origin")
    faltan = []
    for ruta in cambiados.splitlines():
        despues = orden("git", "rev-list", f"{hasta}..origin/main", "--", ruta) or ""
        validos = {orden("git", "rev-parse", f"{c}:{ruta}") for c in [hasta, *despues.split()]}
        copia = paquete / ruta.removeprefix(PAQUETE)
        actual = orden("git", "hash-object", "--no-filters", str(copia)) if copia.exists() else None
        if actual not in validos:  # `None` en los dos: se borró
            faltan.append(ruta)
    return faltan


def arrancado_despues(paquete: Path, desde: str, hasta: str) -> bool:
    """¿El servicio arrancó después de instalarse el cambio? Sin systemd no se sabe: sí."""
    cambiados = orden("git", "diff", "--name-only", desde, hasta, "--", PAQUETE) or ""
    copias = [paquete / r.removeprefix(PAQUETE) for r in cambiados.splitlines()]
    puesto = max((c.stat().st_ctime for c in copias if c.exists()), default=0.0)
    for servicio in ("bandeja", "scrollbuilder"):
        dato = orden("systemctl", "--user", "show", servicio, "--timestamp=unix",
                     "-p", "ActiveEnterTimestamp", "--value")  # fmt: skip
        if dato and dato.startswith("@"):  # parado, systemd conserva la hora: no basta con ella
            activo = orden("systemctl", "--user", "is-active", servicio) == "active"
            return activo and int(dato[1:]) + 1 >= puesto
    return True


def desplegado(desde: str, hasta: str, esperar: bool) -> None:
    paquete = instalado()
    if paquete is None:
        hecho("aquí no hay Scroll Builder instalado: estar en main es el último paso")
        return
    limite = time.monotonic() + (ESPERA_S if esperar else 0)
    while True:
        orden("git", "fetch", "-q", "origin")
        faltan = sin_desplegar(desde, hasta, paquete)
        if not faltan and arrancado_despues(paquete, desde, hasta):
            hecho("instalado y en marcha en este equipo")
            return
        if time.monotonic() >= limite:
            que = (
                f"faltan {', '.join(faltan[:3])}"
                if faltan
                else "el servicio no ha arrancado con él"
            )
            raise Falta(f"esperar al despliegue ({que}): ./entrega.py --esperar")
        time.sleep(CADA_S)


def avisar_changelog() -> None:
    tocados = (orden("git", "diff", "--name-only", "origin/main...HEAD") or "").splitlines()
    if any(t.startswith(PAQUETE) for t in tocados) and "CHANGELOG.md" not in tocados:
        print("  ojo: sin línea en CHANGELOG.md. Si el usuario lo va a notar, añádela.")


def directo(rama: str, sha: str, esperar: bool) -> None:
    """Sin PR: subir a `main`, batería completa sobre `main` y desplegar."""
    if orden("git", "merge-base", "--is-ancestor", sha, "origin/main") is None:
        hecho("cambio en un commit")
        avisar_changelog()
        if orden("git", "merge-base", "--is-ancestor", "origin/main", sha) is None:
            raise Falta("unir lo último de main y volver a probar: git merge origin/main")
        raise Falta(
            "probar en local (ruff, format, mypy y los tests de lo cambiado) y subir a main, sin "
            "forzar: git push origin HEAD:main"
        )
    # De dónde salió la rama: lo que haya desde ahí es lo que tiene que acabar instalado
    historia = (orden("git", "log", "-g", "--format=%H", f"refs/heads/{rama}") or "").split()
    if len(historia) < 2:
        raise Falta("hacer commit del cambio: esta rama no tiene nada que no esté en main")
    hecho("cambio en main")
    hecho(f"batería completa en verde en {bateria_verde(sha)[:9]}")
    desplegado(historia[-1], sha, esperar)


def revisar(esperar: bool) -> None:
    if orden("git", "fetch", "-q", "origin") is None:
        raise Falta("git fetch origin no funciona aquí: sin red o sin permiso no se puede entregar")
    rama = orden("git", "branch", "--show-current")
    if rama in ("main", "", None):
        raise Falta(
            "crear tu rama desde origin/main y llevar ahí los cambios: "
            "git worktree add ../_worktrees/<rama> -b <rama> origin/main"
        )
    hecho(f"rama {rama}")
    if orden("git", "status", "--porcelain", "--untracked-files=no"):
        raise Falta("hacer commit de los cambios que siguen sin guardar")
    if nuevos := orden("git", "ls-files", "--others", "--exclude-standard"):
        print("  ojo, sin añadir a git, por si son del cambio:", *nuevos.splitlines()[:5])
    sha = orden("git", "rev-parse", "HEAD") or ""
    pr = json.loads(
        orden("gh", "pr", "view", rama, "--json",
              "number,state,baseRefName,headRefOid,mergeable,mergeCommit,statusCheckRollup,comments")
        or "null"
    )  # fmt: skip
    if pr and pr["baseRefName"] != "main":
        raise Falta(f"el PR #{pr['number']} va a {pr['baseRefName']}: tiene que ir a main")
    # GitHub («Update branch») o una revisión añadieron commits a la rama, y aquí no están
    if pr and pr["headRefOid"] != sha:
        orden("git", "fetch", "-q", "origin", f"refs/pull/{pr['number']}/head")
        if orden("git", "merge-base", "--is-ancestor", sha, pr["headRefOid"]) is not None:
            raise Falta(f"traer lo último del PR: git merge --ff-only {pr['headRefOid']}")
    fusionado = bool(pr) and pr["state"] == "MERGED" and pr["headRefOid"] == sha
    if not fusionado and not (pr and pr["state"] == "OPEN") and mantiene():
        directo(rama, sha, esperar)
        return
    if fusionado:
        hecho(f"PR #{pr['number']} fusionado")
        if not checks_verdes(pr["statusCheckRollup"]):
            print("  ojo: se fusionó sin comprobaciones en verde en su último commit. Dilo.")
        if not aprobado(pr["comments"], sha):
            print("  ojo: se fusionó sin aprobar su último commit. Dilo.")
        fusion = pr["mergeCommit"]["oid"]
        desplegado(f"{fusion}^1", fusion, esperar)
        return
    if not orden("git", "rev-list", "-1", "origin/main..HEAD"):
        raise Falta("hacer commit del cambio: esta rama no tiene nada que no esté en main")
    hecho("cambio en un commit")
    avisar_changelog()
    if orden("git", "rev-parse", f"origin/{rama}") != sha:
        raise Falta(f"subir la rama: git push -u origin {rama}")
    hecho("rama subida")
    if not pr or pr["state"] != "OPEN" or pr["headRefOid"] != sha:
        raise Falta("abrir el PR contra main: gh pr create --base main")
    hecho(f"PR #{pr['number']} abierto")
    if pr["mergeable"] == "CONFLICTING":
        raise Falta("resolver el choque: git merge origin/main (sin rebase ni push forzado)")
    if not checks_verdes(pr["statusCheckRollup"]):
        raise Falta("comprobaciones en verde en este commit: ./ci-local.sh --publicar")
    hecho("comprobaciones en verde")
    if not aprobado(pr["comments"], sha):
        raise Falta(
            "revisión de alguien que no lo haya escrito (un subagente o una sesión nueva), con "
            f"«APROBADO (revisión independiente, commit {sha})» en el PR"
        )
    hecho("aprobado en este commit")
    raise Falta(f"fusionar: gh pr merge {pr['number']} --merge")


def main() -> int:
    try:
        revisar("--esperar" in sys.argv[1:])
    except Falta as falta:
        print(f"✗ NO está en producción. Siguiente paso: {falta}")
        return 1
    print("EN PRODUCCIÓN")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
