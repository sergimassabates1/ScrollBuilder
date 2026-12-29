"""La regla «fusiona sola» de un proyecto. **Apagada de serie**; la enciende la persona en la app.

Une un PR solo si, sobre su commit actual exacto, hay una revisión `APROBADO` de alguien con
permiso de escritura y todas las comprobaciones están en verde. La fusión va atada a ese commit
(`--match-head-commit`): uno posterior la hace fallar.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from bandeja import ci, i18n
from bandeja.config import Config
from bandeja.publicar import ErrorPublicar
from bandeja.store import Store

log = logging.getLogger("bandeja.publicar")

COLECCION = "publicar_fusion"
_CAMPOS = (
    "number,headRefOid,state,isDraft,isCrossRepository,baseRefName,mergeStateStatus,"
    "statusCheckRollup,comments,reviewDecision"
)
# La misma forma que acepta `revision.yml`: nada detrás del sha.
_APRUEBA = re.compile(r"APROBADO(?:\s\([^()]*commit\s([0-9a-f]{40})\)|\s([0-9a-f]{40}))\.?")
# Un «no» se entiende aunque venga con negritas, en minúsculas o en inglés.
_RECHAZA = re.compile(r"[\W_]*(?:no\s+aprobado|rechazado|cambios|changes\s+requested)\b", re.I)
_CON_PERMISO = ("OWNER", "MEMBER", "COLLABORATOR")


def motivo_para_no(pr: Mapping[str, Any], base: str) -> str | None:
    """Por qué no se fusiona, o None si se puede."""
    if pr.get("state") != "OPEN" or pr.get("isDraft"):
        return i18n.t("no está abierto para fusionar")
    if pr.get("isCrossRepository"):
        return i18n.t("viene de un repositorio de fuera")
    if pr.get("baseRefName") != base:
        return i18n.t("no va contra {0}").format(base)
    veredicto, sha = None, None
    for c in pr.get("comments") or []:  # en orden: el último veredicto manda
        lineas = str(c.get("body") or "").strip().splitlines()
        if not lineas or c.get("authorAssociation") not in _CON_PERMISO:
            continue
        if m := _APRUEBA.fullmatch(lineas[0].strip()):
            veredicto, sha = "si", m[1] or m[2]
        elif _RECHAZA.match(lineas[0]):
            veredicto = "no"
    if veredicto != "si" or pr.get("reviewDecision") == "CHANGES_REQUESTED":
        return i18n.t("no tiene una revisión APROBADO")
    if sha != pr.get("headRefOid"):
        return i18n.t("hay un commit posterior a la revisión")
    estados = [
        str(x.get("conclusion") or x.get("state") or x.get("status") or "").upper()
        for x in pr.get("statusCheckRollup") or []
        # La marca que deja la propia revisión no es una prueba.
        if x.get("context") != "revision"
    ]
    if "SUCCESS" not in estados or set(estados) - {"SUCCESS", "NEUTRAL", "SKIPPED"}:
        return i18n.t("las comprobaciones no están en verde")
    if pr.get("mergeStateStatus") not in ("CLEAN", "HAS_HOOKS"):
        return i18n.t("GitHub no la deja fusionar tal como está")
    return None


@dataclass
class Fusion:
    store: Store
    cfg: Config
    gh: Callable[[list[str]], str] = ci.gh

    def encendida(self, pid: str) -> bool:
        doc = self.store.get(COLECCION, pid)
        return bool(doc and doc["data"].get("on") is True)

    def estado(self, pid: str) -> dict[str, Any]:
        self._repo(pid)
        doc = self.store.get(COLECCION, pid)
        datos = doc["data"] if doc else {}
        return {"on": datos.get("on") is True, "ultimas": datos.get("ultimas", [])}

    def _guardar(self, pid: str, **cambios: Any) -> None:
        doc = self.store.get(COLECCION, pid)
        datos = {**(doc["data"] if doc else {}), **cambios}
        self.store.set(COLECCION, pid, datos, doc["version"] if doc else None)

    def poner(self, pid: str, on: Any) -> dict[str, Any]:
        """Solo la llama la web con la sesión de la persona."""
        if not isinstance(on, bool):
            raise ValueError(i18n.t("`on` es verdadero o falso"))
        self._repo(pid)
        self._guardar(pid, on=on)
        return self.estado(pid)

    def _repo(self, pid: str) -> str | None:
        if pid not in self.cfg.scopes:
            raise KeyError(i18n.t("no existe el proyecto {0}").format(pid))
        return ci.repo_de(self.cfg.scopes[pid].repo)

    def _json(self, args: list[str]) -> Any:
        try:
            return json.loads(self.gh(args))
        except (ci.ErrorGh, ValueError) as exc:
            raise ErrorPublicar(
                i18n.t("No se pudo preguntar a GitHub: {0}").format(exc), "github"
            ) from exc

    def fusionar(self, pid: str, numero: int) -> dict[str, Any]:
        repo = self._repo(pid)
        if not self.encendida(pid):
            raise ErrorPublicar(i18n.t("La fusión está apagada en este proyecto."), "apagada")
        if not repo:
            raise ErrorPublicar(i18n.t("Este proyecto no está en GitHub."), "github")
        rama = self._json(["repo", "view", repo, "--json", "defaultBranchRef"])
        base = rama["defaultBranchRef"]["name"]
        pr = self._json(["pr", "view", str(int(numero)), "--repo", repo, "--json", _CAMPOS])
        if motivo := motivo_para_no(pr, base):
            raise ErrorPublicar(i18n.t("No se fusiona: {0}.").format(motivo), "no_se_puede")
        try:
            self.gh(
                [
                    *("pr", "merge", str(int(numero)), "--repo", repo, "--merge"),
                    *("--match-head-commit", str(pr["headRefOid"])),
                ]
            )
        except ci.ErrorGh as exc:
            raise ErrorPublicar(i18n.t("GitHub no la fusionó: {0}").format(exc), "github") from exc
        hechas = self.estado(pid)["ultimas"]
        self._guardar(pid, ultimas=[{"pr": int(numero), "sha": pr["headRefOid"]}, *hechas][:10])
        return self.estado(pid)

    def vuelta(self) -> bool:
        """Una por proyecto y vuelta: la siguiente se mira ya con la anterior dentro."""
        hubo = False
        for doc in self.store.list(COLECCION):
            pid = doc["id"]
            if doc["data"].get("on") is not True or pid not in self.cfg.scopes:
                continue
            repo = self._repo(pid)
            if not repo:
                continue
            try:
                lista = self._json(
                    ["pr", "list", "--repo", repo, "--limit", "30", "--json", "number,comments"]
                )
                for pr in lista:
                    cuerpos = (str(c.get("body") or "") for c in pr.get("comments") or [])
                    if not any(b.lstrip().startswith("APROBADO") for b in cuerpos):
                        continue  # sin aprobar: no se pregunta más por él
                    try:
                        self.fusionar(pid, pr["number"])
                    except ErrorPublicar as exc:
                        log.debug("pr=%s %s", pr["number"], exc)
                        continue
                    hubo = True
                    break
            except ErrorPublicar as exc:
                log.warning("fusion %s: %s", pid, exc)
        return hubo
