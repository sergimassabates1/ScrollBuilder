"""Entrega lo que ya está fusionado e instalado y nadie entregó, por código y sin modelo.

Entregar dependía de que la conversación escribiera `lane.entregada`: si acababa antes de la
fusión, la tarea se quedaba en marcha para siempre. Aquí se mira `git` (lo rellena `git_tareas`) y,
con el cambio dentro (por un PR o subido directo a main), sin PR abierto y sin nadie trabajando, se
deja la entrega; la cierra o la devuelve la revisión de siempre. Nunca pone `done`.

Una vez por commit fusionado: `integrada.commits` apunta los ya entregados (a mano o aquí), así que
si la revisión la devuelve no se vuelve a entregar lo mismo.
"""

from __future__ import annotations

import json
import logging
import subprocess
from collections.abc import Mapping
from datetime import datetime, timedelta
from importlib import metadata
from pathlib import Path
from typing import Any

from bandeja import atascos, ciclo, git_tareas, i18n, pausas
from bandeja.config import Config
from bandeja.esperas import esperando_del_store
from bandeja.github_estado import ejecutar
from bandeja.linea import anadir, entrada, iso
from bandeja.store import DELETE, Store, VersionConflict
from bandeja.tareas import (
    espera_al_usuario,
    estado,
    fusiones,
    instante_o_none,
    por_revisar,
)

log = logging.getLogger(__name__)

POR = "planificador"
# Silencio antes de dar por acabado a quien la trabajaba: con sus conversaciones a la vista, poco
# (la que fusiona aún puede estar escribiendo su entrega); sin ellas solo queda el latido.
QUIETA = timedelta(minutes=30)
A_CIEGAS = timedelta(minutes=45)


def instalado() -> tuple[str, str] | None:
    """`(dueño/repo, commit)` de la versión de Scroll Builder que está corriendo; None si no se
    instaló desde git (entonces no se sabe)."""
    try:
        texto = metadata.distribution("bandeja").read_text("direct_url.json")
        info = json.loads(texto or "{}")
    except (metadata.PackageNotFoundError, ValueError):
        return None
    url = str(info.get("url") or "")
    if commit := (info.get("vcs_info") or {}).get("commit_id"):
        m = git_tareas._SLUG.match(url)
        return (m.group(1), str(commit)) if m else None
    if url.startswith("file://") and (info.get("dir_info") or {}).get("editable"):
        carpeta = Path(url.removeprefix("file://"))
        slug = git_tareas.slug_de(carpeta)
        head = git_tareas._git(carpeta, "rev-parse", "HEAD")
        return (slug, head) if slug and head else None
    return None


def _contiene(repo: Path, slug: str, commit: str, en: str) -> bool:
    """¿La versión `en` lleva `commit`? Si la copia local no los tiene, lo dice GitHub."""
    r = subprocess.run(
        ["git", "-C", str(repo), "merge-base", "--is-ancestor", commit, en], capture_output=True
    )
    if r.returncode in (0, 1):
        return r.returncode == 0
    codigo, salida = ejecutar(
        ["gh", "api", f"repos/{slug}/compare/{commit}...{en}", "--jq", ".status"]
    )
    return codigo == 0 and salida.strip() in ("ahead", "identical")


def _instalada(cfg: Config, task: Mapping[str, Any], version: tuple[str, str] | None) -> bool:
    """`fusionado` es que la copia desplegada aún no lo tiene. Y lo que es de este mismo programa,
    además tiene que estar en la versión que corre."""
    if task["git"].get("fase") == "fusionado":
        return False
    proyecto = cfg.scopes.get(str(task.get("scope")))
    if version is None or proyecto is None:
        return True
    slug, commit = version
    return all(
        _contiene(proyecto.repo, slug, p["mergeSha"], commit)
        for p in fusiones(task)
        if str(p.get("repo")).lower() == slug.lower()
    )


def _quieta(
    store: Store, pres: atascos.Presencia, tid: str, task: Mapping[str, Any], ahora: datetime
) -> bool:
    """Nadie trabajándola: ni un run, ni una pregunta, ni parada por la persona, y en silencio un
    rato. El margen corto solo vale con la conversación de quien la tiene (`lane`) a la vista."""
    propia = {**task, "id": tid}
    if pres.con_chat(propia):
        return False
    ids = pres.ids(propia)
    runs = store.list_in("runs", "session", ids, sin=("steps",)) if ids else []
    if ciclo.parada_al_final(r["data"] for r in runs):
        return False
    marcas = [instante_o_none(r["data"].get("endedAt")) for r in runs]
    lane = task.get("lane")
    lane = lane if isinstance(lane, dict) else {}
    marcas.append(instante_o_none(lane.get("beatAt")))
    ultima = max((m for m in marcas if m), default=None)
    suyas = {str(lane.get(k)) for k in ("session", "bandejaSession") if lane.get(k)}
    a_la_vista = any(r["data"].get("session") in suyas for r in runs)
    return ultima is None or ahora - ultima >= (QUIETA if a_la_vista else A_CIEGAS)


def _devuelta_despues(task: Mapping[str, Any]) -> bool:
    """En la cola: solo cuenta lo que se fusionó después de que volviera a ella (quien la devolvió
    antes ya tenía el cambio a la vista). Sin haber estado en marcha no hay nada que entregar."""
    historial = [h for h in task.get("timeline") or [] if isinstance(h, dict)]
    if not any(h.get("status") == "running" for h in historial):
        return False
    vueltas = [instante_o_none(h.get("at")) for h in historial if h.get("status") == "frontier"]
    vuelta = max((v for v in vueltas if v), default=None)
    fusion = max((f for p in fusiones(task) if (f := instante_o_none(p.get("at")))), default=None)
    return fusion is not None and (vuelta is None or fusion > vuelta)


def _toca(task: Mapping[str, Any]) -> bool:
    """Candidata por lo que dice el tablero, sin mirar si alguien sigue en ella."""
    if not por_revisar(task) or espera_al_usuario(task):
        return False
    if estado(task) == "running":
        return True
    return estado(task) == "frontier" and task.get("later") is not True and _devuelta_despues(task)


def _prueba_del_pr(slug: str, numero: Any) -> list[str]:
    """La aprobación y las comprobaciones del PR, como líneas de evidencia."""
    codigo, salida = ejecutar(
        ["gh", "pr", "view", str(numero), "--repo", slug, "--json", "comments,statusCheckRollup"]
    )
    try:
        datos = json.loads(salida) if codigo == 0 else None
    except ValueError:
        datos = None
    if not isinstance(datos, dict):
        return [i18n.t("PR #{0}: no pude leer su aprobación ni sus comprobaciones").format(numero)]
    aprobados = [
        linea
        for c in datos.get("comments") or []
        if (linea := str(c.get("body") or "").strip().split("\n")[0]).startswith("APROBADO")
    ]
    checks = git_tareas._run_de_checks(datos.get("statusCheckRollup")) or {}
    return [
        f"PR #{numero}: {aprobados[-1] if aprobados else i18n.t('sin aprobación escrita')}",
        i18n.t("PR #{0}: comprobaciones: {1}").format(
            numero, checks.get("conclusion") or checks.get("status") or i18n.t("ninguna")
        ),
    ]


def _entrega(task: Mapping[str, Any], at: str) -> dict[str, Any]:
    """Lo que había escrito se conserva; encima, lo que se sabe de la fusión. Sin dar nada por
    comprobado."""
    previa = task.get("deliverable")
    previa = previa if isinstance(previa, dict) else {}
    check = previa.get("check")
    check = check if isinstance(check, dict) else {}
    hecho, evidencia = list(previa.get("done") or []), list(check.get("evidence") or [])
    for p in fusiones(task):
        sha = str(p["mergeSha"])[:7]
        if p.get("n") is None:
            hecho.append(i18n.t("Subido directo a main e instalado (commit {0})").format(sha))
            evidencia.append(f"{p.get('url')} · {sha}")
            continue
        hecho.append(i18n.t("PR #{0} fusionado e instalado (commit {1})").format(p.get("n"), sha))
        evidencia += [f"{p.get('url')} · {sha}", *_prueba_del_pr(str(p.get("repo")), p.get("n"))]
    nueva = {
        "at": at,
        "by": POR,
        "auto": True,
        "verdict": "parcial",
        "done": hecho,
        "notDone": previa.get("notDone")
        or [i18n.t("Entrega automática: falta comprobar el oráculo")],
        "check": {
            "oracle": str(task.get("oracle") or check.get("oracle") or ""),
            "result": "sin-comprobar",
            "how": i18n.t("Entrega automática al ver el cambio instalado; nadie lo ha comprobado"),
            "evidence": evidencia,
        },
    }
    if previa.get("visuales"):
        nueva["visuales"] = previa["visuales"]
    return nueva


def _cambios(task: Mapping[str, Any], ahora: datetime) -> dict[str, Any]:
    at = iso(ahora)
    lane = task.get("lane")
    lane = lane if isinstance(lane, dict) else {"by": task.get("owner"), "where": POR}
    nota = i18n.t("cambio instalado: a revisión")
    cambios: dict[str, Any] = {
        "lane": {**lane, "note": nota, "beatAt": at, "entregada": at},
        "updatedAt": at,
        "lastAction": {"at": at, "by": POR, "summary": i18n.t("Entregada sola: ya está instalada")},
    }
    if estado(task) != "running":
        cambios["status"] = "running"
        cambios["timeline"] = anadir(task.get("timeline"), entrada(at, "running", POR))
    cambios["deliverable"] = _entrega(task, at)
    if isinstance(previa := task.get("deliverable"), dict):
        antes = [x for x in task.get("deliverableLog") or [] if isinstance(x, dict)]
        cambios["deliverableLog"] = [*antes, previa][-ciclo.LOG_ENTREGAS :]
    if task.get("veredicto"):  # era de otra entrega: que no la cierre sin revisión
        cambios["veredicto"] = {DELETE: True}
    return cambios


def pasada(cfg: Config, store: Store, ahora: datetime) -> list[str]:
    """Entrega lo que toque; devuelve las tareas entregadas ahora."""
    docs = [d for d in store.list("tasks") if por_revisar(d["data"])]
    if not docs:
        return []
    pres = atascos.Presencia(store)
    version = instalado()
    en_pausa = {d["id"] for d in store.list(pausas.COLECCION)}
    esperando = esperando_del_store(store)
    entregadas: list[str] = []
    for doc in docs:
        tid, task = doc["id"], doc["data"]
        try:
            lane = task.get("lane")
            ya = isinstance(lane, dict) and bool(lane.get("entregada"))
            cambios: dict[str, Any] = {}
            if ya and estado(task) == "running":
                pass  # la entregó quien la hizo: se apunta, instalado o no
            elif (
                not _toca(task)
                or tid in en_pausa
                or tid in esperando
                or not _quieta(store, pres, tid, task, ahora)
                or not _instalada(cfg, task, version)
            ):
                continue
            else:
                cambios = _cambios(task, ahora)
            previos = (task.get("integrada") or {}).get("commits") or []
            commits = dict.fromkeys([*previos, *(p["mergeSha"] for p in fusiones(task))])
            cambios["integrada"] = {"at": iso(ahora), "commits": list(commits)}
            store.update("tasks", tid, cambios, doc["version"])
        except VersionConflict:
            continue  # la siguiente pasada la recoge
        except Exception:  # una tarea mal escrita no para a las demás
            log.exception(i18n.t("%s: no se pudo entregar sola"), tid)
            continue
        if "lane" in cambios:
            entregadas.append(tid)
    return entregadas
