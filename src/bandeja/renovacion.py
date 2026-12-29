"""Límite de uso de Claude: «Enviar cuando se renueve».

`claude -p` dice cuándo se renueva en `rate_limit_event` (`status: rejected`, `resetsAt`,
`rateLimitType`) y marca el `result` con `api_error: usage_limit_reached`. El run guarda `limite` y,
con **un toque** de la persona, la conversación apunta `alRenovar`: a esa hora se manda un solo
mensaje. Sin toque no se manda nada, y si ese envío vuelve a chocar no se programa otro.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from bandeja import errores, i18n, uso
from bandeja.store import Doc

if TYPE_CHECKING:
    from bandeja.runner import Runner

log = logging.getLogger(__name__)

ORIGEN = "al-renovar"
USO_AGOTADO = "usage_limit_reached"  # `result.api_error` de Claude Code
# Lo que no se arregla esperando: límites de gasto.
_DE_GASTO = ("spend limit", "spend cap", "usage credits", "credit balance")
MARGEN_S = 60.0  # pasada la hora, por si el reloj del equipo va adelantado
PASO_S = 30.0  # la hora se mira en el reloj del equipo: suspendido, `sleep` no avanza
OCUPADA_S = 5.0
# El mensaje rechazado ya está en la conversación de `claude`: basta con decirle que siga.
SIGUE = (
    "El límite de uso ya se ha renovado. Contesta lo que quedó sin contestar y, si algo quedó a "
    "medias, sigue desde donde estaba."
)
AVISO = "Enviado al renovarse tu límite de uso."


class NoSePuede(ValueError):
    pass


def limite(
    rechazo: Mapping[str, Any] | None, resultado: Mapping[str, Any]
) -> dict[str, Any] | None:
    """El `limite` de un run cuyo `result` es un límite de uso; None si falló por otra cosa.
    `rechazo`: el último `rate_limit_info` rechazado del turno."""
    if not resultado.get("is_error"):
        return None
    texto = str(resultado.get("result") or "")
    if resultado.get("api_error") != USO_AGOTADO and (
        errores.motivo_sin_respuesta(texto, contesto=True) != "limite"
    ):
        return None
    info = rechazo or {}
    tipo = str(info.get("rateLimitType") or "")
    hasta = info.get("resetsAt")
    out: dict[str, Any] = {"tipo": tipo}
    if isinstance(hasta, int | float) and hasta > 0:
        out["hasta"] = (
            datetime.fromtimestamp(hasta, UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
        )
    gasto = tipo == "overage" or any(f in texto.lower() for f in _DE_GASTO)
    out["sePuedeEsperar"] = "hasta" in out and not gasto
    return out


class AlRenovar:
    def __init__(self, runner: Runner) -> None:
        self.runner = runner
        self.esperas: dict[str, asyncio.Task[None]] = {}

    @property
    def store(self) -> Any:
        return self.runner.store

    def programar(self, session_id: str, run_id: str) -> dict[str, Any]:
        """El toque de la persona. Repetirlo no programa dos envíos."""
        sesion, run = self.store.get("sessions", session_id), self.store.get("runs", run_id)
        if sesion is None or run is None or run["data"].get("session") != session_id:
            raise KeyError(run_id)
        lim = run["data"].get("limite")
        if not isinstance(lim, dict) or not lim.get("sePuedeEsperar"):
            raise NoSePuede(i18n.t("este mensaje no se puede enviar al renovarse el límite"))
        if (sesion["data"].get("lastRun") or {}).get("id") != run_id:
            raise NoSePuede(i18n.t("la conversación ya ha seguido"))
        al = {"run": run_id, "hasta": lim["hasta"], "tipo": lim.get("tipo", "")}
        self.runner._actualizar("sessions", session_id, {"alRenovar": al})
        self._esperar(session_id)
        return al

    def anular(self, session_id: str) -> None:
        if (tarea := self.esperas.pop(session_id, None)) is not None:
            tarea.cancel()
        self._borrar(session_id)

    def al_cerrar(self, session_id: str, estado: str) -> None:
        """La conversación siguió (contestó) o la persona la paró: ya no hay nada que mandar."""
        if estado in ("done", "stopped"):
            sesion = self.store.get("sessions", session_id)
            if sesion is not None and sesion["data"].get("alRenovar"):
                self.anular(session_id)

    def recuperar(self) -> int:
        """Tras un reinicio, las esperas salen de lo guardado; lo que venció apagado, ya."""
        for doc in self.store.query("sessions", []):
            if doc["data"].get("alRenovar"):
                self._esperar(doc["id"])
        return len(self.esperas)

    def _borrar(self, session_id: str) -> None:
        sesion = self.store.get("sessions", session_id)
        if sesion is not None and sesion["data"].get("alRenovar"):
            self.runner._actualizar("sessions", session_id, {"alRenovar": {"__delete__": True}})

    def _esperar(self, session_id: str) -> None:
        if (vieja := self.esperas.pop(session_id, None)) is not None:
            vieja.cancel()
        tarea = asyncio.get_running_loop().create_task(
            self._enviar(session_id), name=f"al-renovar-{session_id}"
        )
        self.esperas[session_id] = tarea

    def _pendiente(self, session_id: str) -> dict[str, Any] | None:
        sesion = self.store.get("sessions", session_id)
        al = sesion["data"].get("alRenovar") if sesion else None
        return al if isinstance(al, dict) else None

    async def _enviar(self, session_id: str) -> None:
        try:
            while al := self._pendiente(session_id):
                hasta = uso.fecha(al.get("hasta"))
                if hasta is None:
                    return self._borrar(session_id)
                falta = (hasta + timedelta(seconds=MARGEN_S) - datetime.now(UTC)).total_seconds()
                if falta > 0:
                    await asyncio.sleep(min(falta, PASO_S))
                elif self.runner.busy(session_id):
                    await asyncio.sleep(OCUPADA_S)
                else:
                    break
            if (al := self._pendiente(session_id)) is None:
                return
            run = self.store.get("runs", str(al.get("run") or ""))
            sesion = self.store.get("sessions", session_id)
            if run is None or sesion is None or self.runner._frena_la_espera(sesion["data"]):
                return self._borrar(session_id)
            # Se borra antes de mandar: un corte aquí pierde el envío, nunca lo repite.
            self._borrar(session_id)
            await self._mandar(session_id, sesion["data"], run)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("sesión %s: no se pudo enviar al renovarse el límite", session_id)
        finally:
            if self.esperas.get(session_id) is asyncio.current_task():
                del self.esperas[session_id]

    async def _mandar(self, session_id: str, sesion: Mapping[str, Any], run: Doc) -> None:
        if sesion.get("started"):
            await self.runner.start(session_id, SIGUE, display=i18n.t(AVISO), origen=ORIGEN)
            return
        # `claude` no llegó a guardar la conversación: va el mensaje entero, con sus adjuntos.
        datos = run["data"]
        entrada = self.runner._entrada(run)
        if entrada is None:
            log.warning("sesión %s: falta un adjunto, no se envía al renovarse", session_id)
            return
        await self.runner.start(
            session_id, entrada, display=datos.get("display") or datos["prompt"], origen=ORIGEN
        )
