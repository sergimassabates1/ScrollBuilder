"""La rama, el PR y la fase de entrega de cada tarea, leídos de git y de `gh`.

Cada tarea se reconoce por su ID en el nombre de la rama, el mensaje del commit o el título del
PR, y lo que se sabe se guarda en `git` de la tarea (la ficha lo enseña). Es determinista y solo
mira: ni hace `fetch`, ni sube, ni fusiona.

Fases, de más urgente a menos (con varias ramas o PRs manda la más urgente): `sin-subir`,
`sin-pr`, `ci-roto`, `fusionado` (fusionado, la copia desplegada aún no lo tiene),
`listo-para-fusionar`, `ci-en-curso`, `pr-abierto`, `desplegado` e `integrado` (fusionado en un
proyecto sin copia desplegada: ahí acaba su camino).

Sin `gh`, sin sesión, sin red o sin un remoto de GitHub no se lee nada y no se bloquea nada que no
se supiera ya.

Regla de cierre: una tarea no pasa a `done` con un PR abierto ni, si el proyecto dice dónde está
su copia desplegada, con uno fusionado que esa copia aún no tenga.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from collections.abc import Callable, Iterable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import i18n
from bandeja.config import Config
from bandeja.github_estado import ejecutar
from bandeja.linea import anadir, entrada
from bandeja.store import DELETE, Store, VersionConflict
from bandeja.tareas import aceptada, estado

log = logging.getLogger("bandeja.git_tareas")

CADA_MIN = 5
MAX_COMMITS = 5
_SEP = "\x1f"
_SLUG = re.compile(
    r"^(?:git@github\.com:|(?:https|ssh)://(?:[^/@]+@)?github\.com/)([\w.-]+/[\w.-]+?)(?:\.git)?/?$"
)
_CAMPOS_PR = "number,title,state,headRefName,headRefOid,mergeCommit,url,updatedAt,mergedAt"

# De más a menos urgente.
FASES = (
    "sin-subir",
    "sin-pr",
    "ci-roto",
    "fusionado",
    "listo-para-fusionar",
    "ci-en-curso",
    "pr-abierto",
    "desplegado",
)
# Minutos que una fase puede durar antes de considerarla atascada.
LIMITE_MIN = {
    "sin-subir": 20,
    "sin-pr": 60,
    "ci-roto": 60,
    "fusionado": 30,
    "listo-para-fusionar": 30,
    "ci-en-curso": 90,
    "pr-abierto": 240,
}

Prs = Callable[[str], list[dict[str, Any]]]
Ci = Callable[[str], dict[str, Any] | None]
Desplegado = Callable[[str, str], bool]
# El CI de cada repo (slug → sha → run) y si un commit ya está en la copia desplegada.
Fases = tuple[Callable[[str], Ci], Desplegado]


# ---------------------------------------------------------------- fase de entrega


def _fichas(git: dict[str, Any], campo: str) -> list[dict[str, Any]]:
    """Las ramas, PRs o commits que trae `git`. Quien escribe a mano en el tablero deja a veces solo
    sus nombres: eso se pasa por alto, que una tarea así no pare la lectura de todas."""
    lista = git.get(campo)
    return [x for x in lista if x and isinstance(x, dict)] if isinstance(lista, list) else []


def _t(valor: Any) -> datetime | None:
    if not isinstance(valor, str) or not valor:
        return None
    try:
        return datetime.fromisoformat(valor.replace("Z", "+00:00"))
    except ValueError:
        return None


def estado_ci(run: dict[str, Any] | None) -> str | None:
    """`ci-roto`, `ci-en-curso` o `listo-para-fusionar` según el CI del PR (None si no hay)."""
    if not run:
        return None
    if run.get("status") != "completed":
        return "ci-en-curso"
    c = run.get("conclusion")
    if c == "success":
        return "listo-para-fusionar"
    return None if c in ("cancelled", "skipped") else "ci-roto"


def calcular(
    g: dict[str, Any],
    ahora: datetime,
    ci: Ci = lambda sha: None,
    desplegado: Desplegado = lambda repo, sha: True,
) -> dict[str, Any] | None:
    """Fase de entrega de una tarea a partir de su `git` (ramas y PRs de `collect`).

    Devuelve `{fase, faseDesde, atascada}` o None si git no sabe nada (aún no hay rama).
    """
    prs = _fichas(g, "prs")
    fusionadas = {(p.get("repo"), p.get("head")) for p in prs if p.get("state") == "merged"}
    abiertas = {(p.get("repo"), p.get("head")) for p in prs if p.get("state") == "open"}
    cerradas = {(p.get("repo"), p.get("head")) for p in prs if p.get("state") == "closed"}
    # Una rama más vieja que lo último fusionado de la tarea está sustituida por ese trabajo.
    integrado = [p for p in prs if p.get("state") == "merged"]
    integrado += [{**d, "mergeSha": d.get("sha")} for d in _fichas(g, "directos")]
    ult_fusion = max((t for p in integrado if (t := _t(p.get("at")))), default=None)
    cand: list[tuple[str, datetime | None]] = []

    for b in _fichas(g, "branches"):
        clave = (b.get("repo"), b.get("name"))
        if not b.get("ahead") or clave in fusionadas:
            continue
        tip = _t(b.get("tipAt"))
        if clave not in abiertas and (
            clave in cerradas or (ult_fusion and tip and tip <= ult_fusion)
        ):
            continue  # PR cerrado sin fusionar o rama sustituida: no es trabajo pendiente
        if not b.get("pushed"):
            cand.append(("sin-subir", _t(b.get("tipAt"))))
        elif clave not in abiertas:
            cand.append(("sin-pr", _t(b.get("tipAt"))))

    for p in prs:
        if p.get("state") == "open":
            run = ci(p["sha"]) if p.get("sha") else None
            fase = estado_ci(run) or "pr-abierto"
            desde = _t((run or {}).get("at")) or _t(p.get("at"))
            cand.append((fase, desde))
    for p in integrado:
        if p.get("mergeSha") and not desplegado(str(p.get("repo")), p["mergeSha"]):
            cand.append(("fusionado", _t(p.get("at"))))

    if not cand:
        return {"fase": "desplegado", "faseDesde": None, "atascada": False} if integrado else None
    fase, desde = min(cand, key=lambda c: FASES.index(c[0]))
    minutos = (ahora - desde).total_seconds() / 60 if desde else 0
    return {
        "fase": fase,
        "faseDesde": desde.strftime("%Y-%m-%dT%H:%M:%SZ") if desde else None,
        "atascada": minutos > LIMITE_MIN.get(fase, 10**9),
    }


def sin_desplegar(git: Any) -> str | None:
    """Qué le falta a una tarea para estar en producción (None si nada, o no se sabe).

    Solo lo que GitHub afirma: un PR abierto o una fusión que la copia desplegada no tiene.
    `sin-pr` y `sin-subir` no cuentan: son casi todas ramas viejas ya integradas por otra vía."""
    if not isinstance(git, dict):
        return None
    abiertos = [f"#{p.get('n')}" for p in _fichas(git, "prs") if p.get("state") == "open"]
    if abiertos:
        return i18n.t("PR {0} sin fusionar").format(", ".join(abiertos))
    return i18n.t("fusionado sin desplegar") if git.get("fase") == "fusionado" else None


def desplegado_en(copias: dict[str, Path]) -> Desplegado:
    """¿Está `sha` en la copia desplegada del repo? Sin copia configurada, se da por desplegado."""

    def f(slug: str, sha: str) -> bool:
        copia = copias.get(slug)
        if copia is None:
            return True
        r = subprocess.run(
            ["git", "-C", str(copia), "merge-base", "--is-ancestor", sha, "HEAD"],
            capture_output=True,
        )
        return r.returncode == 0

    return f


# ---------------------------------------------------------------- ramas, commits y PRs


def _git(repo: Path, *args: str) -> str:
    try:
        r = subprocess.run(
            ["git", "-C", str(repo), *args], capture_output=True, text=True, errors="replace"
        )
    except OSError:
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _de_quien(asunto: str) -> str:
    """La parte de un asunto de commit que dice de qué tarea es: `X-1: …`, `feat(X-1): …` o
    `… (X-1)`. Una mención suelta no cuenta, ni los commits de fusión."""
    if asunto.startswith("Merge "):
        return ""
    cabeza = asunto.split(":", 1)[0] if ":" in asunto else ""
    cola = re.search(r"\(([^()]*)\)\s*$", asunto)
    return f"{cabeza} {cola.group(1) if cola else ''}"


def _default_branch(repo: Path) -> str:
    head = _git(repo, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    return head.removeprefix("origin/") if head else "main"


def _log(repo: Path, rev: str) -> list[dict[str, Any]]:
    out = _git(repo, "log", f"--format=%H{_SEP}%s{_SEP}%cI", *rev.split())
    rows = []
    for line in out.split("\n") if out else []:
        partes = line.split(_SEP)
        if len(partes) == 3:
            rows.append({"sha": partes[0], "msg": partes[1], "at": partes[2]})
    return rows


def _es_ancestro(repo: Path, sha: str, de: str) -> bool:
    orden = ["git", "-C", str(repo), "merge-base", "--is-ancestor", sha, de]
    return subprocess.run(orden, capture_output=True).returncode == 0


def _del_pr(repo: Path, fusion: str, cabeza: str | None) -> list[dict[str, Any]]:
    """Los commits que aporta un PR fusionado. Con el botón de GitHub, main es el primer padre de la
    fusión; si se unió main dentro de la rama y se subió así, es el otro, y `fusion^1..fusion` sería
    todo lo que main tenía de más."""
    padres = _git(repo, "rev-parse", f"{fusion}^@").split()
    if len(padres) > 1 and cabeza:
        rama = [p for p in padres if p == cabeza]
        rama = rama or [p for p in padres if _es_ancestro(repo, cabeza, p)]
        if len(rama) == 1:  # con más de uno no se distingue: vale el orden de GitHub
            return _log(repo, " ".join([rama[0], *(f"^{p}" for p in padres if p != rama[0])]))
    return _log(repo, f"{fusion}^1..{fusion}")


def _branches(repo: Path, default: str) -> dict[str, dict[str, Any]]:
    """Ramas locales y remotas (sin la principal): nombre → ref local y remota."""
    found: dict[str, dict[str, Any]] = {}
    for ref in _git(
        repo, "for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes/origin"
    ).splitlines():
        if ref.startswith("refs/heads/"):
            name, kind = ref.removeprefix("refs/heads/"), "local"
        else:
            name, kind = ref.removeprefix("refs/remotes/origin/"), "remote"
        if name in (default, "HEAD"):
            continue
        found.setdefault(name, {})[kind] = ref
    return found


def _empty() -> dict[str, Any]:
    return {"branches": [], "prs": [], "commits": [], "commitCount": 0}


def collect(
    repos: Iterable[tuple[str, Path]],
    prs: Prs,
    ids_in: Callable[[str], list[str]],
    aliases: dict[str, str] | None = None,
    fases: Fases | None = None,
) -> dict[str, dict[str, Any]]:
    """ID de tarea → {branches, prs, commits (últimos 5), commitCount; con `fases`, la fase}.

    `directos` (si hay): sus últimos commits que están en la rama principal sin venir de un PR."""
    aliases = aliases or {}
    repos = list(repos)
    out: dict[str, dict[str, Any]] = {}
    seen: dict[str, dict[str, dict[str, Any]]] = {}  # ID → sha → commit

    def ids_for(text: str) -> list[str]:
        ids = ids_in(text)
        if text in aliases and aliases[text] not in ids:
            ids.append(aliases[text])
        return ids

    def add_commit(tid: str, slug: str, c: dict[str, Any]) -> None:
        seen.setdefault(tid, {})[c["sha"]] = {
            "repo": slug,
            "sha": c["sha"][:7],
            "msg": c["msg"],
            "at": c["at"],
            "url": f"https://github.com/{slug}/commit/{c['sha']}",
        }

    for slug, repo in repos:
        repo = Path(repo).expanduser()
        default = _default_branch(repo)
        # Contra `origin/main`: el `main` local puede ir cientos de commits por detrás y colgaría en
        # la tarea fusiones ajenas. Sin remoto, el local.
        remota = f"origin/{default}"
        base = remota if _git(repo, "rev-parse", "--verify", "-q", remota) else default

        for name, refs in sorted(_branches(repo, default).items()):
            ids = ids_for(name)
            if not ids:
                continue
            tip = refs.get("local") or refs["remote"]
            commits = _log(repo, f"{base}..{tip}")
            local_ahead = (
                _git(repo, "rev-list", "--count", f"{refs['remote']}..{refs['local']}")
                if "local" in refs and "remote" in refs
                else None
            )
            pushed = "remote" in refs and (local_ahead in (None, "0"))
            tip_at = commits[0]["at"] if commits else None
            for tid in ids:
                out.setdefault(tid, _empty())["branches"].append(
                    {
                        "repo": slug,
                        "name": name,
                        "ahead": len(commits),
                        "pushed": pushed,
                        "tipAt": tip_at,
                        "url": f"https://github.com/{slug}/tree/{name}",
                    }
                )
                for c in commits:
                    add_commit(tid, slug, c)

        for c in _log(repo, "--all"):
            for tid in ids_in(c["msg"]):
                out.setdefault(tid, _empty())
                add_commit(tid, slug, c)

        de_pr: set[str] = set()
        for pr in prs(slug):
            nombradas = dict.fromkeys(
                ids_in(pr.get("title", "")) + ids_for(pr.get("headRefName", ""))
            )
            viajan = []  # las que van dentro: lo dice el asunto de alguno de sus commits
            if fusion := (pr.get("mergeCommit") or {}).get("oid"):
                suyos = _del_pr(repo, fusion, pr.get("headRefOid"))
                de_pr |= {fusion, *(c["sha"] for c in suyos)}
                viajan = [
                    tid
                    for c in suyos
                    for tid in ids_in(_de_quien(c["msg"]))
                    if tid not in nombradas
                ]
            for tid in [*nombradas, *dict.fromkeys(viajan)]:
                out.setdefault(tid, _empty())["prs"].append(
                    {
                        "repo": slug,
                        "n": pr["number"],
                        "title": pr["title"],
                        "state": str(pr["state"]).lower(),
                        "head": pr.get("headRefName"),
                        "sha": pr.get("headRefOid"),
                        "mergeSha": (pr.get("mergeCommit") or {}).get("oid"),
                        "url": pr["url"],
                        "at": pr.get("mergedAt") or pr.get("updatedAt"),
                    }
                )

        for c in _log(repo, base):
            if c["sha"] in de_pr:
                continue
            for tid in ids_in(_de_quien(c["msg"])):
                directos = out.setdefault(tid, _empty()).setdefault("directos", [])
                if len(directos) < MAX_COMMITS:
                    url = f"https://github.com/{slug}/commit/{c['sha']}"
                    directos.append({"repo": slug, "sha": c["sha"], "at": c["at"], "url": url})

    for tid, por_sha in seen.items():
        ordered = sorted(por_sha.values(), key=lambda c: c["at"], reverse=True)
        out[tid]["commits"] = ordered[:MAX_COMMITS]
        out[tid]["commitCount"] = len(ordered)
    if fases is not None:
        ci_de, desplegado = fases
        ahora = datetime.now(UTC)
        cis = {slug: ci_de(slug) for slug, _ in repos}
        for g in out.values():
            ci = lambda sha, g=g: next(  # noqa: E731
                (r for c in cis.values() if (r := c(sha))), None
            )
            f = calcular(g, ahora, ci, desplegado)
            if f:
                g.update(fase=f["fase"], faseDesde=f["faseDesde"], atascada=f["atascada"])
    return out


def sincronizar(store: Store, data: dict[str, dict[str, Any]]) -> dict[str, list[str]]:
    """Sube `git` a cada tarea existente de `data` (ID → git). Solo ese campo, sin `lastAction`.

    Lee la versión de cada tarea justo antes de escribir y reintenta una vez si otra sesión
    se adelantó (solo se manda `git`, así que releer y repetir no pisa nada). Un conflicto
    persistente se anota y la ronda sigue: la siguiente lo recalcula. Nunca crea tareas.
    """
    out: dict[str, list[str]] = {"escritas": [], "sin_tarea": [], "conflictos": []}
    for tid, git in sorted(data.items()):
        for _ in range(2):
            doc = store.get("tasks", tid)
            if doc is None:
                out["sin_tarea"].append(tid)
                break
            try:
                store.update("tasks", tid, {"git": git}, doc["version"])
            except VersionConflict:
                continue
            out["escritas"].append(tid)
            break
        else:
            out["conflictos"].append(tid)
    return out


# ---------------------------------------------------------------- los proyectos de la instalación


def slug_de(repo: Path, remoto: str = "origin") -> str | None:
    """`dueño/repo` si el remoto de la carpeta está en GitHub; None en otro caso."""
    m = _SLUG.match(_git(Path(repo).expanduser(), "remote", "get-url", remoto))
    return m.group(1) if m else None


def _lista_gh(slug: str, estado: str, campos: str) -> list[dict[str, Any]] | None:
    codigo, salida = ejecutar(
        ["gh", "pr", "list", "--repo", slug, "--state", estado, "--limit", "200", "--json", campos]
    )
    if codigo != 0:
        return None
    try:
        return list(json.loads(salida or "[]"))
    except ValueError:
        return None


def gh_prs(slug: str, checks: bool = False) -> list[dict[str, Any]] | None:
    """Los últimos 200 PRs y todos los abiertos (un PR viejo sin fusionar no puede perderse).

    None si `gh` falla (no está, sin sesión o sin red): es distinto de «no hay PRs». Con `checks`,
    los abiertos traen además el estado de su CI (`statusCheckRollup`)."""
    todos = _lista_gh(slug, "all", _CAMPOS_PR)
    if todos is None:
        return None
    abiertos = _lista_gh(slug, "open", _CAMPOS_PR + ",statusCheckRollup") if checks else None
    # Un token sin permiso para leer el CI tumba la consulta entera: sin CI, pero con los PRs.
    abiertos = abiertos if abiertos is not None else _lista_gh(slug, "open", _CAMPOS_PR)
    if abiertos is None:
        return None
    return list({p["number"]: p for p in [*todos, *abiertos]}.values())


def _run_de_checks(checks: Any) -> dict[str, Any] | None:
    """Resume los checks de un PR en un run (`status`, `conclusion`) como los de `estado_ci`."""
    filas = [c for c in checks or [] if isinstance(c, dict)]
    if not filas:
        return None
    pendiente = cancelado = False
    for c in filas:
        # CheckRun trae `status`+`conclusion`; un estado de commit, solo `state`.
        fin = str(c.get("conclusion") or c.get("state") or "").upper()
        if fin in ("FAILURE", "ERROR", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED"):
            return {"status": "completed", "conclusion": "failure"}
        cancelado = cancelado or fin == "CANCELLED"
        if str(c.get("status") or "").upper() not in ("", "COMPLETED") or fin in ("", "PENDING"):
            pendiente = True
    if pendiente:
        return {"status": "in_progress"}
    return {"status": "completed", "conclusion": "cancelled" if cancelado else "success"}


def ids_de(conocidos: Sequence[str]) -> Callable[[str], list[str]]:
    """Reconoce en un texto los ids de las tareas que existen (sin mirar mayúsculas). Solo los que
    llevan algún número: uno que sea una palabra saldría en cualquier mensaje."""
    por_clave = {t.lower(): t for t in conocidos if any(c.isdigit() for c in t)}
    if not por_clave:
        return lambda texto: []
    alternativas = "|".join(re.escape(t) for t in sorted(por_clave, key=len, reverse=True))
    patron = re.compile(rf"(?<![A-Za-z0-9])({alternativas})(?![A-Za-z0-9])", re.IGNORECASE)

    def f(texto: str) -> list[str]:
        return list(dict.fromkeys(por_clave[m.lower()] for m in patron.findall(texto or "")))

    return f


def leer_proyecto(cfg: Config, scope: str, ids: Sequence[str]) -> dict[str, dict[str, Any]] | None:
    """ID → `git` de las tareas `ids` del proyecto `scope`. None si no se puede leer: proyecto sin
    carpeta o sin GitHub, o `gh` que no responde."""
    proyecto = cfg.scopes.get(scope)
    if proyecto is None or not (proyecto.repo / ".git").exists() or shutil.which("gh") is None:
        return None
    slug = slug_de(proyecto.repo)
    if slug is None:
        return None
    prs = gh_prs(slug, checks=True)
    if prs is None:
        return None
    runs = {
        p["headRefOid"]: run
        for p in prs
        if p.get("headRefOid") and (run := _run_de_checks(p.get("statusCheckRollup")))
    }
    copia = proyecto.despliegue
    desplegado = desplegado_en({slug: copia} if copia else {})
    data = collect(
        [(slug, proyecto.repo)],
        lambda _: prs,
        ids_de(ids),
        fases=(lambda _: runs.get, desplegado),
    )
    if copia is None:  # sin copia desplegada el camino acaba al fusionar
        for g in data.values():
            if g.get("fase") == "desplegado":
                g["fase"] = "integrado"
    return data


def sin_rastro(git: dict[str, Any], ahora: datetime, desplegado: Desplegado) -> dict[str, Any]:
    """El `git` de una tarea de la que una lectura buena ya no encuentra ni rama, ni commit, ni PR:
    quedan sus PRs fusionados o cerrados, como historia. Sin ninguno, se quita."""
    prs = [p for p in _fichas(git, "prs") if p.get("state") != "open"]
    if not prs:
        return {DELETE: True}
    viejo = ("fase", "faseDesde", "atascada", "syncedAt", "directos")
    queda = {k: v for k, v in git.items() if k not in viejo} | {"branches": [], "prs": prs}
    return queda | (calcular(queda, ahora, desplegado=desplegado) or {})


def actualizar(cfg: Config, store: Store, ahora: datetime) -> list[str]:
    """Pone al día `git` en las tareas de cada proyecto con GitHub; devuelve las que cambian."""
    cambiadas: list[str] = []
    por_proyecto: dict[str, dict[str, dict[str, Any]]] = {}
    for d in store.list("tasks"):
        por_proyecto.setdefault(str(d["data"].get("scope") or ""), {})[d["id"]] = d["data"]
    for scope, tareas in por_proyecto.items():
        proyecto = cfg.scopes.get(scope)
        nuevas: dict[str, dict[str, Any]] = {}
        data = None
        sin_github = (
            proyecto is None or not (proyecto.repo / ".git").exists() or not slug_de(proyecto.repo)
        )
        if sin_github:
            # Sin GitHub no hay entrega que avisar
            for tid, t in tareas.items():
                previo = t.get("git")
                if isinstance(previo, dict) and previo.get("atascada"):
                    nuevas[tid] = {**previo, "atascada": False}
        elif proyecto and (data := leer_proyecto(cfg, scope, list(tareas))) is not None:
            copia, slug = proyecto.despliegue, str(slug_de(proyecto.repo))
            desplegado = desplegado_en({slug: copia} if copia else {})
            reconoce = ids_de(list(tareas))
            for tid, t in tareas.items():
                if tid not in data and isinstance(t.get("git"), dict) and reconoce(tid):
                    data[tid] = sin_rastro(t["git"], ahora, desplegado)
                    if copia is None and data[tid].get("fase") == "desplegado":
                        data[tid]["fase"] = "integrado"
            for tid, git in data.items():
                previo = tareas[tid].get("git")
                if isinstance(previo, dict):
                    previo = {k: v for k, v in previo.items() if k != "syncedAt"}
                if previo != git:
                    nuevas[tid] = git
        sello = ahora.strftime("%Y-%m-%dT%H:%M:%SZ")
        nuevas = {i: g if DELETE in g else {**g, "syncedAt": sello} for i, g in nuevas.items()}
        cambiadas += sincronizar(store, nuevas)["escritas"]
        if sin_github or data is not None:  # con la lectura fallida no se da nada por publicado
            cambiadas += cerrar_aceptadas(store, list(tareas), ahora)
    return cambiadas


def cerrar_aceptadas(store: Store, ids: Sequence[str], ahora: datetime) -> list[str]:
    """Deja `done` lo que la persona ya aceptó en el Feed y esperaba a publicarse
    (`resultados.cerrar` con `publicando`): solo con algo en main y nada por desplegar. Si ya no
    queda PR abierto ni fusionado ni nada subido directo, el cambio se descartó: se quita la
    respuesta y vuelve al Feed."""
    at = ahora.strftime("%Y-%m-%dT%H:%M:%SZ")
    cerradas: list[str] = []
    for tid in ids:
        doc = store.get("tasks", tid)
        if doc is None:
            continue
        t = doc["data"]
        lane = t.get("lane")  # sin `entregada`, alguien la reabrió y la está trabajando
        if estado(t) != "running" or not (isinstance(lane, dict) and lane.get("entregada")):
            continue
        if not aceptada(t) or sin_desplegar(t.get("git")) is not None:
            continue
        git = t["git"] if isinstance(t.get("git"), dict) else {}
        publicada = bool(_fichas(git, "directos")) or any(
            p.get("state") == "merged" for p in _fichas(git, "prs")
        )
        cambios: dict[str, Any] = {"veredicto": {DELETE: True}, "updatedAt": at}
        if publicada:
            cambios = {
                "status": "done",
                "doneOn": ahora.astimezone().date().isoformat(),
                "lane": {DELETE: True},
                "timeline": anadir(t.get("timeline"), entrada(at, "done", "yo")),
                "updatedAt": at,
            }
        try:
            store.update("tasks", tid, cambios, doc["version"])
        except VersionConflict:
            continue  # la siguiente ronda la recoge
        if publicada:
            cerradas.append(tid)
    return cerradas


def motivo_no_cerrar(
    cfg: Config, tid: str, antes: dict[str, Any], despues: dict[str, Any]
) -> str | None:
    """Por qué la tarea no puede pasar a `done` (None si puede). Se pregunta a GitHub en el momento
    (el dato guardado puede tener minutos); si no responde, vale lo guardado."""
    if despues.get("status") != "done" or antes.get("status") == "done":
        return None
    scope = despues.get("scope")
    if not isinstance(scope, str) or scope not in cfg.scopes:
        return None
    try:
        data = leer_proyecto(cfg, scope, [tid])
    except Exception:
        log.exception("git_tareas: no se pudo leer %s", tid)
        data = None
    git = despues.get("git") if data is None else data.get(tid)
    falta = sin_desplegar(git)
    if falta is None:
        return None
    if falta in i18n.variantes("fusionado sin desplegar"):
        texto = i18n.t(
            "{0} no puede quedar hecha: su cambio está fusionado pero aún no desplegado. "
            "Despliégalo y vuelve a cerrarla."
        )
        return texto.format(tid)
    numeros = ", ".join(
        f"#{p.get('n')}" for p in _fichas(git or {}, "prs") if p.get("state") == "open"
    )
    texto = i18n.t(
        "{0} no puede quedar hecha: el PR {1} sigue sin fusionar. Fusiónalo (o ciérralo) "
        "y vuelve a cerrarla."
    )
    return texto.format(tid, numeros)
