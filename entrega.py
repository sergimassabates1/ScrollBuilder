#!/usr/bin/env python3
"""¿Está en producción lo que has desarrollado? Dice por dónde va la entrega y el siguiente paso.

    ./entrega.py             la rama de la carpeta donde estás
    ./entrega.py --esperar   además, espera hasta 15 min a que lo fusionado esté instalado

Solo mira: no sube, no aprueba, no fusiona. Sale con 0 si el cambio está fusionado y, en un equipo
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

PAQUETE = "src/bandeja/"
APROBADO = re.compile(r"^APROBADO(?: \([^()]*commit ([0-9a-f]{40})\)| ([0-9a-f]{40}))\.?\s*$")
ESPERA_S, CADA_S = 15 * 60, 20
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


def instalado() -> Path | None:
    """La carpeta del paquete que usa la instalación de este equipo, si hay."""
    base = orden("uv", "tool", "dir")
    rutas = Path(base).glob("bandeja/lib/python*/site-packages/bandeja") if base else iter(())
    return next(rutas, None)


def sin_desplegar(fusion: str, paquete: Path) -> list[str]:
    """Los ficheros del cambio que aún no están en lo instalado. Vale cualquier versión de `main`
    desde la fusión: otro cambio posterior puede haber tocado el mismo fichero."""
    cambiados = orden("git", "diff", "--name-only", f"{fusion}^1", fusion, "--", PAQUETE)
    if cambiados is None:
        raise Falta(f"no encuentro la fusión {fusion[:9]}: git fetch origin")
    faltan = []
    for ruta in cambiados.splitlines():
        despues = orden("git", "rev-list", f"{fusion}..origin/main", "--", ruta) or ""
        validos = {orden("git", "rev-parse", f"{c}:{ruta}") for c in [fusion, *despues.split()]}
        copia = paquete / ruta.removeprefix(PAQUETE)
        actual = orden("git", "hash-object", "--no-filters", str(copia)) if copia.exists() else None
        if actual not in validos:  # `None` en los dos: se borró
            faltan.append(ruta)
    return faltan


def arrancado_despues(paquete: Path, fusion: str) -> bool:
    """¿El servicio arrancó después de instalarse el cambio? Sin systemd no se sabe: sí."""
    cambiados = orden("git", "diff", "--name-only", f"{fusion}^1", fusion, "--", PAQUETE) or ""
    copias = [paquete / r.removeprefix(PAQUETE) for r in cambiados.splitlines()]
    puesto = max((c.stat().st_ctime for c in copias if c.exists()), default=0.0)
    for servicio in ("bandeja", "scrollbuilder"):
        dato = orden("systemctl", "--user", "show", servicio, "--timestamp=unix",
                     "-p", "ActiveEnterTimestamp", "--value")  # fmt: skip
        if dato and dato.startswith("@"):  # parado, systemd conserva la hora: no basta con ella
            activo = orden("systemctl", "--user", "is-active", servicio) == "active"
            return activo and int(dato[1:]) + 1 >= puesto
    return True


def desplegado(fusion: str, esperar: bool) -> None:
    paquete = instalado()
    if paquete is None:
        hecho("aquí no hay Scroll Builder instalado: fusionar es el último paso")
        return
    limite = time.monotonic() + (ESPERA_S if esperar else 0)
    while True:
        orden("git", "fetch", "-q", "origin")
        faltan = sin_desplegar(fusion, paquete)
        if not faltan and arrancado_despues(paquete, fusion):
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
    if pr and pr["state"] == "MERGED" and pr["headRefOid"] == sha:
        hecho(f"PR #{pr['number']} fusionado")
        if not checks_verdes(pr["statusCheckRollup"]):
            print("  ojo: se fusionó sin comprobaciones en verde en su último commit. Dilo.")
        if not aprobado(pr["comments"], sha):
            print("  ojo: se fusionó sin aprobar su último commit. Dilo.")
        desplegado(pr["mergeCommit"]["oid"], esperar)
        return
    if not orden("git", "rev-list", "-1", "origin/main..HEAD"):
        raise Falta("hacer commit del cambio: esta rama no tiene nada que no esté en main")
    hecho("cambio en un commit")
    tocados = (orden("git", "diff", "--name-only", "origin/main...HEAD") or "").splitlines()
    if any(t.startswith(PAQUETE) for t in tocados) and "CHANGELOG.md" not in tocados:
        print("  ojo: sin línea en CHANGELOG.md. Si el usuario lo va a notar, añádela.")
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
