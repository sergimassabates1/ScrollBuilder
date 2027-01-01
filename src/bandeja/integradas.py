"""Entrega lo que ya está fusionado e instalado y nadie entregó, por código y sin modelo.

Entregar dependía de que la conversación escribiera `lane.entregada`: si acababa antes de la
fusión, la tarea se quedaba en marcha para siempre. Aquí se mira `git` (lo rellena `git_tareas`) y,
con el cambio dentro (por un PR o subido directo a main), sin PR abierto y sin nadie trabajando, se
deja la entrega; la cierra o la devuelve la revisión de siempre. Nunca pone `done`.

Lo mismo con lo que publica la cola (`bandeja.cola`): se entrega al estar en producción. Y si su
commit espera una revisión que ya nadie va a pedir, se entrega para que la haya.

Una vez por commit fusionado: `integrada.commits` apunta los ya entregados (a mano o aquí), así que
si la revisión la devuelve no se vuelve a entregar lo mismo.

De una devuelta a la cola solo cuenta lo que llegó a producción después: `integrada.vistos` apunta
cuándo se vio cada commit ya puesto. No vale la fecha del commit ni la de su turno en la cola, que
son anteriores a publicarlo.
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

from bandeja import actualizacion, atascos, ciclo, cola, git_tareas, i18n, pausas, sitio
from bandeja.config import Config
from bandeja.esperas import esperando_del_store
from bandeja.github_estado import ejecutar
from bandeja.linea import anadir, entrada, iso
from bandeja.store import DELETE, Store, VersionConflict
from bandeja.tareas import (
    KIND_RECORDATORIO,
    es_ia,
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
    sabe. Lo que pone la cola sale de un clon local: el commit lo dice la marca del actualizador."""
    if commit := actualizacion.commit_instalado():
        url = actualizacion.repositorio()
        if m := git_tareas._SLUG.match(url):
            return m.group(1), commit
        carpeta = url.removeprefix("file://")
        slug = git_tareas.slug_de(Path(carpeta)) if carpeta else None
        return (slug, commit) if slug else None
    try:
        texto = metadata.distribution("bandeja").read_text("direct_url.json")
        info = json.loads(texto or "{}")
    except (metadata.PackageNotFoundError, ValueError):
        return None
    url = str(info.get("url") or "")
    if url.startswith("file://") and (info.get("dir_info") or {}).get("editable"):
        carpeta_suya = Path(url.removeprefix("file://"))
        slug = git_tareas.slug_de(carpeta_suya)
        head = git_tareas._git(carpeta_suya, "rev-parse", "HEAD")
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


def _en_produccion(
    cfg: Config,
    task: Mapping[str, Any],
    fusion: Mapping[str, Any],
    version: tuple[str, str] | None,
) -> bool:
    """`fusionado` es que la copia desplegada aún no lo tiene. Y lo que es de este mismo programa,
    además tiene que estar en la versión que corre."""
    if task["git"].get("fase") == "fusionado":
        return False
    proyecto = cfg.scopes.get(str(task.get("scope")))
    if version is None or proyecto is None:
        return True
    slug, commit = version
    if str(fusion.get("repo")).lower() != slug.lower():
        return True
    return _contiene(proyecto.repo, slug, fusion["mergeSha"], commit)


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
    if ciclo.parada_al_final((r["data"] for r in runs), task.get("dadaAt")):
        return False
    marcas = [instante_o_none(r["data"].get("endedAt")) for r in runs]
    lane = task.get("lane")
    lane = lane if isinstance(lane, dict) else {}
    marcas.append(instante_o_none(lane.get("beatAt")))
    ultima = max((m for m in marcas if m), default=None)
    suyas = {str(lane.get(k)) for k in ("session", "bandejaSession") if lane.get(k)}
    a_la_vista = any(r["data"].get("session") in suyas for r in runs)
    return ultima is None or ahora - ultima >= (QUIETA if a_la_vista else A_CIEGAS)


def _vistos(task: Mapping[str, Any]) -> dict[str, str]:
    """De cada commit, cuándo se vio por primera vez en producción."""
    return dict((task.get("integrada") or {}).get("vistos") or {})


def _devuelta_despues(task: Mapping[str, Any], turno: cola.Turno | None = None) -> bool:
    """En la cola de tareas: solo cuenta lo que llegó a producción después de que volviera a ella
    (quien la devolvió antes ya lo tenía puesto); lo que aún no se ha visto allí, llegará después.
    De un commit que espera revisión cuenta cuándo entró en la cola de publicación. Sin haber
    estado en marcha no hay nada que entregar, ni con lo de antes de cerrarse una reabierta."""
    historial = [h for h in task.get("timeline") or [] if isinstance(h, dict)]
    if not any(h.get("status") == "running" for h in historial):
        return False

    def ultima(*estados: str) -> datetime | None:
        marcas = [instante_o_none(h.get("at")) for h in historial if h.get("status") in estados]
        return max((m for m in marcas if m), default=None)

    vuelta, cierre = ultima("frontier"), ultima("done", "cancelled")
    if turno and not turno.publicado:
        entro = instante_o_none(turno.at)
        return entro is not None and (vuelta is None or entro > vuelta)
    cambios = (
        [(turno.sha, turno.at)] if turno else [(p["mergeSha"], p.get("at")) for p in fusiones(task)]
    )
    vistos, entregados = _vistos(task), _entregados(task)
    for sha, fecha in cambios:
        hecho = instante_o_none(fecha)
        if sha in entregados or (cierre and hecho and hecho <= cierre):
            continue
        visto = instante_o_none(vistos.get(sha))
        if vuelta is None or visto is None or visto > vuelta:
            return True
    return False


def _toca(task: Mapping[str, Any]) -> bool:
    """Candidata por lo que dice el tablero, sin mirar si alguien sigue en ella."""
    if not por_revisar(task) or espera_al_usuario(task):
        return False
    if estado(task) == "running":
        return True
    return estado(task) == "frontier" and task.get("later") is not True and _devuelta_despues(task)


def _entregados(task: Mapping[str, Any]) -> list[str]:
    return list((task.get("integrada") or {}).get("commits") or [])


def por_entregar(task: Mapping[str, Any], turno: cola.Turno) -> bool:
    """Lo que se entregará solo por su commit en la cola, en cuanto no quede nadie en ello: ya
    está en producción, o espera una revisión. Quien lanza no la toca mientras tanto."""
    lane, etiquetas = task.get("lane"), task.get("labels")
    lane = lane if isinstance(lane, Mapping) else {}
    if (
        turno.motivo
        or (turno.revisado and not turno.publicado)
        or turno.sha in _entregados(task)
        or lane.get("entregada")
        or lane.get("by") == "yo"
        or not es_ia(dict(task))
        or task.get("kind") in ("epic", "plan-epic", KIND_RECORDATORIO)
        or (isinstance(etiquetas, list) and "servicio" in etiquetas)
        or espera_al_usuario(task)
    ):
        return False
    if estado(task) == "running":
        return True
    return (
        estado(task) == "frontier"
        and task.get("later") is not True
        and _devuelta_despues(task, turno)
    )


def por_entregar_sin_turno(task: Mapping[str, Any]) -> bool:
    """Una devuelta con todo su cambio ya visto en producción: `pasada` la entregará en cuanto
    llegue su momento, y quien lanza no la pone a rehacerlo. Con algo aún sin poner no se retiene:
    puede que lo que falte sea justo ponerlo."""
    puestos = {*_vistos(task), *_entregados(task)}
    return (
        estado(task) == "frontier"
        and _toca(task)
        and all(p["mergeSha"] in puestos for p in fusiones(task))
    )


def _recien_puestos(
    cfg: Config,
    task: Mapping[str, Any],
    version: tuple[str, str] | None,
    turno: cola.Turno | None,
) -> list[str]:
    """Commits de la tarea que ya están en producción y aún no se habían apuntado."""
    if estado(task) in ("done", "cancelled"):  # al reabrirla ya cuenta desde que se cerró
        return []
    ya = {*_vistos(task), *_entregados(task)}
    shas = [
        p["mergeSha"]
        for p in fusiones(task)
        if p["mergeSha"] not in ya and _en_produccion(cfg, task, p, version)
    ]
    if turno and turno.publicado and turno.sha not in ya:
        shas.append(turno.sha)
    return shas


def aplazada(store: Store, task: Mapping[str, Any], ahora: datetime) -> bool:
    """Una devuelta que espera a otra tarea o una fecha: su revisión aún no podría cerrarla."""
    if estado(task) != "frontier":
        return False
    bloqueantes = (store.get("tasks", str(b)) for b in task.get("blockedBy") or [])
    tareas = {d["id"]: d["data"] for d in bloqueantes if d}
    return atascos.espera_su_momento(task, tareas, ahora)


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


def _entrega(task: Mapping[str, Any], at: str, turno: cola.Turno | None) -> dict[str, Any]:
    """Lo que había escrito se conserva; encima, lo que se sabe de la fusión. Sin dar nada por
    comprobado."""
    previa = task.get("deliverable")
    previa = previa if isinstance(previa, dict) else {}
    check = previa.get("check")
    check = check if isinstance(check, dict) else {}
    hecho, evidencia = list(previa.get("done") or []), list(check.get("evidence") or [])
    if turno:
        texto = (
            i18n.t("Publicado por la cola, en producción (commit {0})")
            if turno.publicado
            else i18n.t("En la cola de publicación, falta revisarlo (commit {0})")
        )
        hecho.append(texto.format(turno.sha[:7]))
        evidencia.append(f"commit {turno.sha}")
    for p in [] if turno else fusiones(task):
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
            "how": i18n.t("Entrega automática al ver el cambio instalado; nadie lo ha comprobado")
            if not turno or turno.publicado
            else i18n.t("Entrega automática para que se revise; nadie lo ha comprobado"),
            "evidence": evidencia,
        },
    }
    if previa.get("visuales"):
        nueva["visuales"] = previa["visuales"]
    return nueva


def _cambios(
    task: Mapping[str, Any], ahora: datetime, turno: cola.Turno | None = None
) -> dict[str, Any]:
    at = iso(ahora)
    lane = task.get("lane")
    lane = lane if isinstance(lane, dict) else {"by": task.get("owner"), "where": POR}
    falta = turno is not None and not turno.publicado
    nota = (
        i18n.t("en la cola sin revisar: a revisión")
        if falta
        else i18n.t("cambio instalado: a revisión")
    )
    cambios: dict[str, Any] = {
        "lane": {**lane, "note": nota, "beatAt": at, "entregada": at},
        "updatedAt": at,
        "lastAction": {
            "at": at,
            "by": POR,
            "summary": i18n.t("Entregada sola: falta revisar su cambio")
            if falta
            else i18n.t("Entregada sola: ya está instalada"),
        },
    }
    if estado(task) != "running":
        cambios["status"] = "running"
        cambios["timeline"] = anadir(task.get("timeline"), entrada(at, "running", POR))
    cambios["deliverable"] = _entrega(task, at, turno)
    if isinstance(previa := task.get("deliverable"), dict):
        antes = [x for x in task.get("deliverableLog") or [] if isinstance(x, dict)]
        cambios["deliverableLog"] = [*antes, previa][-ciclo.LOG_ENTREGAS :]
    if task.get("veredicto"):  # era de otra entrega: que no la cierre sin revisión
        cambios["veredicto"] = {DELETE: True}
    return cambios


def pasada(cfg: Config, store: Store, ahora: datetime) -> list[str]:
    """Entrega lo que toque; devuelve las tareas entregadas ahora."""
    turnos = cola.turnos(cfg, store)
    docs = [d for d in store.list("tasks") if por_revisar(d["data"]) or d["id"] in turnos]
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
            turno = turnos.get(tid)
            previo = task.get("integrada") or {}
            nuevos = dict.fromkeys(_recien_puestos(cfg, task, version, turno), iso(ahora))
            vistos = {**_vistos(task), **nuevos}
            if nuevos:
                task = {**task, "integrada": {**previo, "vistos": vistos}}
            lane = task.get("lane")
            ya = isinstance(lane, dict) and bool(lane.get("entregada"))
            suyo = turno is not None and por_entregar(task, turno)
            if suyo and turno and not turno.revisado and sitio.revision_abierta(store, turno.sha):
                suyo = False  # ya tiene quién la revise
            # Con su commit aún esperando en la cola, lo de `git` todavía no es todo
            espera = turno is not None and not turno.motivo and not turno.publicado
            cambios: dict[str, Any] = {}
            apuntados: list[str] = []
            if ya and estado(task) == "running":  # la entregó quien la hizo: se apunta
                if turno and turno.publicado:
                    apuntados = [turno.sha, turno.union]
            elif (
                (suyo or (not espera and _toca(task)))
                and tid not in en_pausa
                and tid not in esperando
                and not aplazada(store, task, ahora)
                and _quieta(store, pres, tid, task, ahora)
                and (suyo or all(_en_produccion(cfg, task, p, version) for p in fusiones(task)))
            ):
                cambios = _cambios(task, ahora, turno if suyo else None)
                if turno and suyo and turno.publicado:
                    apuntados = [turno.sha, turno.union]
            previos = commits = _entregados(task)
            if cambios or (ya and estado(task) == "running"):
                # Solo lo puesto: lo demás, si la devuelven, se entrega al instalarse
                pendientes = {turno.sha, turno.union} if turno and not turno.publicado else set()
                fusionados = [
                    p["mergeSha"]
                    for p in fusiones(task)
                    if p["mergeSha"] not in pendientes and _en_produccion(cfg, task, p, version)
                ]
                commits = list(dict.fromkeys(x for x in [*previos, *fusionados, *apuntados] if x))
            if not cambios and not nuevos and commits == previos:
                continue
            cambios["integrada"] = {"at": iso(ahora), "commits": commits, "vistos": vistos}
            store.update("tasks", tid, cambios, doc["version"])
        except VersionConflict:
            continue  # la siguiente pasada la recoge
        except Exception:  # una tarea mal escrita no para a las demás
            log.exception(i18n.t("%s: no se pudo entregar sola"), tid)
            continue
        if "lane" in cambios:
            entregadas.append(tid)
    return entregadas
