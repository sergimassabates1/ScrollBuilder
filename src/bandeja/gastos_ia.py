"""Lo que se paga por la IA, para un plugin con el permiso `gastos.leer`.

Dos fuentes, las dos en el equipo: el plan de Claude (lo dice `claude auth status`; de ahí solo
sale el nombre del plan, nunca el correo ni la organización) con su precio de lista, y el gasto de
cada integración mes a mes, el mismo que enseña «Integraciones». Todo es una estimación: Anthropic
publica el precio en dólares y sin impuestos, y no hay forma de leer el recibo."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
import threading
from datetime import UTC, datetime, timedelta
from time import monotonic
from typing import Any

from bandeja import i18n
from bandeja.extensiones import Nucleo
from bandeja.imagen.generador import USD_A_EUR

log = logging.getLogger("bandeja.gastos_ia")

# Dólares al mes sin impuestos, pagado en la web. Fuentes (22-12-2026): Pro, claude.com/pricing;
# Max, support.claude.com/en/articles/11049741-what-is-the-max-plan.
PLANES_CLAUDE = {
    "pro": ("Pro", 20),
    "max_5x": ("Max 5x", 100),
    "max_20x": ("Max 20x", 200),
}
MESES = 12
PLAN_S = 3600.0
_plan: dict[str, Any] = {}
_cerrojo = threading.Lock()


def _preguntar_plan() -> str | None:
    """El plan con el que está iniciada la sesión de `claude`, o None si no se sabe."""
    ruta = shutil.which("claude")
    if ruta is None:
        return None
    try:
        r = subprocess.run(
            [ruta, "auth", "status"], capture_output=True, text=True, timeout=15, check=False
        )
        datos = json.loads(r.stdout)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    if not isinstance(datos, dict) or datos.get("authMethod") != "claude.ai":
        return None
    plan = datos.get("planTier") or datos.get("subscriptionType")
    return plan if isinstance(plan, str) else None


def plan_claude() -> str | None:
    with _cerrojo:
        if not _plan or monotonic() - _plan["cuando"] > PLAN_S:
            _plan.update(plan=_preguntar_plan(), cuando=monotonic())
        return _plan["plan"]  # type: ignore[no-any-return]


def _meses(ahora: datetime) -> list[datetime]:
    """El último instante de cada uno de los meses anteriores, y ahora."""
    out = [ahora]
    for _ in range(MESES - 1):
        primero = out[-1].replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        # Mediodía: que el cambio de hora no lo lleve a otro mes.
        out.append((primero - timedelta(days=1)).replace(hour=12))
    return out


def leer(n: Nucleo, ahora: datetime) -> list[dict[str, Any]]:
    """`{id, nombre, cada, mes, eur, nota}`: `cada` es «mes» en una suscripción (y `mes` va vacío)
    y vacío en el gasto ya hecho de un `mes` («2026-12»)."""
    from bandeja.integraciones_ext import servicio

    local = ahora.astimezone()
    meses = _meses(local)
    if f"{local:%Y-%m}" != f"{ahora.astimezone(UTC):%Y-%m}":
        # Unos cuentan el mes en UTC y otros en hora local: en esas horas el nuevo aún no se sabe.
        meses = meses[1:]
    out: list[dict[str, Any]] = []
    if (plan := PLANES_CLAUDE.get(plan_claude() or "")) is not None:
        nombre, usd = plan
        out.append(
            {
                "id": f"claude:{nombre.lower().replace(' ', '-')}",
                "nombre": f"Claude {nombre}",
                "cada": "mes",
                "mes": "",
                "eur": round(usd * USD_A_EUR, 2),
                "nota": i18n.t("precio de lista, {0} $ sin impuestos").format(usd),
            }
        )
    for d in servicio(n).catalogo.values():
        if d.gasto is None:
            continue
        for momento in meses:
            try:
                eur = float((d.gasto(momento) or {}).get("eur") or 0.0)
            except Exception:  # un proveedor que falla no esconde a los demás
                log.exception(i18n.t("gasto de %s"), d.id)
                break
            if eur >= 0.005:
                mes = f"{momento:%Y-%m}"
                out.append(
                    {
                        "id": f"{d.id}:{mes}",
                        "nombre": d.nombre,
                        "cada": "",
                        "mes": mes,
                        "eur": round(eur, 2),
                        "nota": i18n.t("estimado por tu uso"),
                    }
                )
    return out
