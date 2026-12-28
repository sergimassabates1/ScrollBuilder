"""Lo que GitHub Actions está haciendo en un repositorio, leído con `gh`. Solo lectura.

`leer` da los runners propios, la última ejecución terminada de cada flujo y lo que corre ahora.
Nada de aquí guarda, registra ni devuelve el token: lo lee `gh` por su cuenta.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import quote

from bandeja import github_estado, i18n

Correr = Callable[[list[str]], str]

PLAZO_S = 15  # cada llamada
MAX_RUNS = 15  # runs activos de los que se leen los jobs (una llamada por run)
POR_PAGINA = 100  # trabajos por ejecución; de una con más, se dice que faltan
HILOS = 5
# Estados de un run sin terminar, en el orden en que avanza: así el que arranca entre dos llamadas
# sale en la siguiente. `pending` es el que espera a su grupo de `concurrency`.
SITUACIONES = ("requested", "waiting", "pending", "queued", "in_progress")


class ErrorGh(RuntimeError):
    """`gh` no dio respuesta. `motivo`: sin_gh, sin_sesion, sin_permiso, limite, lento u otro."""

    def __init__(self, motivo: str, detalle: str) -> None:
        super().__init__(detalle)
        self.motivo = motivo


def gh(args: list[str]) -> str:
    codigo, salida = github_estado.ejecutar(["gh", *args], plazo=PLAZO_S)
    if codigo == 0:
        return salida
    if codigo == 127:
        raise ErrorGh("sin_gh", i18n.t("no se pudo ejecutar gh"))
    if codigo == 124:
        raise ErrorGh("lento", i18n.t("GitHub no contestó en {0} s").format(PLAZO_S))
    if codigo == 4 or "HTTP 401" in salida:
        motivo = "sin_sesion"
    elif "rate limit" in salida.lower():
        motivo = "limite"
    elif "HTTP 403" in salida or "HTTP 404" in salida:
        motivo = "sin_permiso"
    else:
        motivo = "otro"
    raise ErrorGh(motivo, salida[:300] or i18n.t("gh salió con {0}").format(codigo))


def repo_de(raiz: Path, remoto: str = "origin") -> str | None:
    """`dueño/repo` de GitHub según el remoto (None si no hay repo o no es de GitHub)."""
    try:
        r = subprocess.run(
            ["git", "-C", str(raiz), "remote", "get-url", remoto],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(
        r"(?:^|//|@)(?:ssh\.)?github\.com(?::443)?[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$",
        r.stdout.strip(),
    )
    return m.group(1) if m else None


def flujos_de(correr: Correr, repo: str) -> list[dict[str, Any]]:
    """Los flujos activos del repo, según GitHub."""
    d = json.loads(correr(["api", f"repos/{repo}/actions/workflows?per_page={POR_PAGINA}"]))
    flujos = [
        {"fichero": PurePosixPath(w["path"]).name, "nombre": w["name"]}
        for w in d.get("workflows") or []
        if w.get("state") == "active" and str(w.get("path")).startswith(".github/workflows/")
    ]
    return sorted(flujos, key=lambda f: f["nombre"].lower())


def _jobs(correr: Correr, repo: str, run: Any) -> tuple[list[dict[str, Any]], int]:
    """Los trabajos de un run (los que caben en una página) y cuántos se han quedado sin leer."""
    ruta = f"repos/{repo}/actions/runs/{run}/jobs?per_page={POR_PAGINA}"
    d = json.loads(correr(["api", ruta]))
    jobs = list(d["jobs"])
    return jobs, max(int(d.get("total_count") or 0) - len(jobs), 0)


def _ultimos(correr: Correr, repo: str, fichero: str) -> dict[str, Any]:
    """El último run terminado del flujo (cualquier rama), el resultado de cada uno de sus jobs y si
    hay otro en marcha ahora."""
    ruta = f"repos/{repo}/actions/workflows/{quote(fichero)}/runs?per_page=10"
    runs = json.loads(correr(["api", ruta]))
    lista = runs.get("workflow_runs") or []
    en_marcha = any(r.get("status") != "completed" for r in lista)
    # Un run cancelado o con todos sus jobs saltados no dice nada: el último resultado es el del
    # último run que probó algo.
    hechos = [
        r
        for r in lista
        if r.get("status") == "completed" and r.get("conclusion") not in ("cancelled", "skipped")
    ]
    if not hechos:
        return {"en_marcha": en_marcha}
    run = hechos[0]
    jobs, sin_leer = _jobs(correr, repo, run["id"])
    return {
        "sin_leer": sin_leer,
        "en_marcha": en_marcha,
        "run": {
            "rama": run.get("head_branch"),
            "evento": run.get("event"),
            "at": run.get("created_at"),
            "url": run.get("html_url"),
            "resultado": run.get("conclusion"),  # el de la ejecución, no el de sus trabajos
        },
        "jobs": {
            j["name"]: {
                "estado": j.get("status"),
                "resultado": j.get("conclusion"),
                "url": j.get("html_url"),
                # Falla sin ejecutar ningún paso: no llegó a arrancar (facturación de GitHub).
                "no_arranco": j.get("conclusion") == "failure" and not j.get("steps"),
            }
            for j in jobs
        },
    }


def resumen_ahora(correr: Correr, repo: str, max_runs: int = MAX_RUNS) -> dict[str, Any]:
    """Lo que hay ahora en GitHub contado por jobs: un run en marcha puede tener jobs en cola."""
    activos: dict[int, dict[str, Any]] = {}
    total = 0
    for situacion in SITUACIONES:
        ruta = f"repos/{repo}/actions/runs?status={situacion}&per_page={max_runs}"
        d = json.loads(correr(["api", ruta]))
        lista = d.get("workflow_runs") or []
        repetidos = sum(r["id"] in activos for r in lista)
        total += max(int(d.get("total_count") or 0), len(lista)) - repetidos
        activos.update({r["id"]: r for r in lista})
    # Si no caben todos, primero los que están corriendo.
    orden = sorted(activos.values(), key=lambda r: r.get("status") != "in_progress")
    leidos = orden[:max_runs]

    def jobs_de(run: dict[str, Any]) -> tuple[list[dict[str, Any]], int] | None:
        try:
            return _jobs(correr, repo, run["id"])
        except Exception:  # no se sabe: ni cuenta ni es un fantasma
            return None

    with ThreadPoolExecutor(max_workers=HILOS) as hilos:
        listas = list(hilos.map(jobs_de, leidos))
    detalle = []
    cortado = any(x is not None and x[1] for x in listas)  # hay runs con trabajos sin leer
    for run, leido in zip(leidos, listas, strict=True):
        jobs = None if leido is None else leido[0]
        estados = [j.get("status") for j in jobs or []]
        detalle.append(
            {
                "rama": run.get("head_branch"),
                "flujo": run.get("name"),
                "url": run.get("html_url"),
                "at": run.get("created_at"),
                "en_cola": estados.count("queued"),
                "corriendo": estados.count("in_progress"),
                "huerfano": run.get("status") == "queued" and jobs == [],
                "sin_datos": jobs is None,
            }
        )
    nada_leido = total > 0 and all(x["sin_datos"] for x in detalle)  # no es un 0: no se sabe
    return {
        "jobs_en_cola": None if nada_leido else sum(x["en_cola"] for x in detalle),
        "jobs_corriendo": None if nada_leido else sum(x["corriendo"] for x in detalle),
        "runs_activos": total,
        "runs_huerfanos": sum(x["huerfano"] for x in detalle),
        "parcial": cortado or total > len(leidos) or any(x["sin_datos"] for x in detalle),
        "detalle": detalle,
    }


def leer(
    correr: Correr, repo: str, flujos: list[dict[str, Any]], max_runs: int = MAX_RUNS
) -> tuple[dict[str, Any], list[tuple[str, Exception]]]:
    """Rellena `flujos` (cada uno con su `fichero`) y devuelve `{runners, ahora | ahora_error}` más
    lo que no se pudo leer, como `(qué, excepción)`. Un flujo sin `jobs` recibe los de su último
    run; a los que ya los traen se les añade el resultado (`ultimo`) por nombre."""
    datos: dict[str, Any] = {"runners": []}
    fallos: list[tuple[str, Exception]] = []
    try:
        r = json.loads(correr(["api", f"repos/{repo}/actions/runners"]))
        datos["runners"] = [
            {
                "nombre": x["name"],
                "online": x.get("status") == "online",
                "ocupado": bool(x.get("busy")),
            }
            for x in r.get("runners", [])
        ]
    except Exception as exc:  # sin permiso de admin o sin red: el resto se enseña igual
        fallos.append(("runner", exc))

    def ultimo(fl: dict[str, Any]) -> dict[str, Any] | Exception:
        try:
            return _ultimos(correr, repo, fl["fichero"])
        except Exception as exc:
            return exc

    with ThreadPoolExecutor(max_workers=HILOS) as hilos:
        ultimos = list(hilos.map(ultimo, flujos))
    for fl, ult in zip(flujos, ultimos, strict=True):
        if isinstance(ult, Exception):
            fallos.append((fl["fichero"], ult))
            continue
        fl["ultimo_run"] = ult.get("run")
        fl["en_marcha"] = bool(ult.get("en_marcha"))
        jobs = ult.get("jobs") or {}
        if ult.get("sin_leer"):
            fl["jobs_sin_leer"] = ult["sin_leer"]
        if "jobs" not in fl:
            fl["jobs"] = [{"nombre": n, "ultimo": u} for n, u in jobs.items()]
        else:
            for j in fl["jobs"]:
                j["ultimo"] = jobs.get(j["nombre"])
    try:
        datos["ahora"] = resumen_ahora(correr, repo, max_runs)
    except Exception as exc:
        datos["ahora_error"] = i18n.t("No se pudo leer lo que corre ahora: {0}").format(exc)[:300]
    return datos, fallos
