"""Elegir por nivel (Máximo, Equilibrado, Rápido) y no por modelo.

En cada nivel entra, como mucho, un modelo de cada suscripción: los que hacen un trabajo parecido
son intercambiables, y gana la suscripción con más cuota libre para lo que le queda de plazo. Todo
sale de lo que ya se sabe: la nota y el gasto de cada modelo (`modelos_web._ficha`) y las ventanas
de límite que dice cada proveedor (`suscripciones`). Sin nota no se adivina el nivel: ese modelo
solo está en la lista completa. Si una suscripción no tiene ninguno a la altura, no sale en ese
nivel.

El modelo gratis se ofrece aparte y no se elige solo: es por tiempo limitado. Solo salen los que su
proveedor sirve sin guardar lo enviado ni entrenar con ello (`GRATIS_SIN_RETENCION`).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from bandeja import i18n, uso

# (id, nombre, para qué, nota mínima, nota tope, gasto máximo frente a Sonnet). Se afina aquí.
NIVELES: tuple[tuple[str, str, str, float, float, float], ...] = (
    ("rapido", "Rápido", "Para lo sencillo: resumir, buscar, cambios pequeños", 1500, 1750, 0.4),
    ("medio", "Equilibrado", "Para el día a día", 1700, 1800, 2.0),
    ("maximo", "Máximo", "Para lo difícil: arquitectura, fallos raros", 1800, 1e9, 1e9),
)
_HORAS = {"five_hour": 5, "rolling": 5, "weekly": 168, "thirty_day": 720, "monthly": 720}
# https://opencode.ai/docs/zen (2026-12-27): «zero-retention policy and does not use your data for
# model training». Uno nuevo entra aquí solo tras leerlo ahí.
GRATIS_SIN_RETENCION = ("opencode/deepseek-v4.1-flash-free", "opencode/hy4-flash-free")
AGOTADA = 0.97  # con menos de un 3 % libre no se empieza nada ahí


def _horas(vid: str) -> int:
    return 168 if vid.startswith("seven_day") else _HORAS.get(vid, 168)


def _le_toca(vid: str, ref: str) -> bool:
    """`seven_day_opus` solo limita a Opus; las demás, a toda la suscripción."""
    extra = vid.removeprefix("seven_day_") if vid.startswith("seven_day_") else ""
    return not extra or extra == ref


def cuota(ventanas: Sequence[Mapping[str, Any]], ref: str, ahora: datetime) -> dict[str, Any]:
    """`{libre, ventana, agotada, margen}`. `margen` es lo libre entre el plazo que queda: 1 es ir
    justo al ritmo, y más de 1, que sobraría cuota al reiniciarse."""
    largas: list[tuple[float, float, str]] = []
    cortas: list[tuple[float, float, str]] = []
    agotada = False
    for w in ventanas:
        u, vid = w.get("utilization"), str(w.get("id") or "")
        if not isinstance(u, int | float) or not _le_toca(vid, ref):
            continue
        agotada = agotada or u >= AGOTADA
        horas = _horas(vid)
        fin = uso.fecha(w["resetsAt"]) if w.get("resetsAt") else None
        queda = (fin - ahora).total_seconds() / 3600 / horas if fin else 1.0
        margen = (1 - u) / min(max(queda, 0.02), 1.0)
        if 1 - u < 0.1:  # se acabaría a media conversación, y una empezada no cambia de motor
            margen = min(margen, 1 - u)
        # La sesión se renueva en horas: solo cuenta si está al límite o no hay otro dato.
        (cortas if horas < 24 and u < 0.9 else largas).append(
            (margen, 1 - u, str(w.get("nombre") or ""))
        )
    peor = min(largas or cortas, default=None)
    if peor is None:
        return {"libre": None, "ventana": "", "agotada": agotada, "margen": None}
    return {
        "libre": round(peor[1], 4),
        "ventana": peor[2],
        "agotada": agotada,
        "margen": round(peor[0], 3),
    }


def _mejor(fichas: Sequence[Mapping[str, Any]], nivel: tuple[Any, ...]) -> Mapping[str, Any] | None:
    _, _, _, desde, hasta, tope = nivel
    caben = [
        m
        for m in fichas
        if m.get("calidad") and m.get("gasto") and desde <= m["calidad"] < hasta
        if m["gasto"] <= tope
    ]
    return max(caben, key=lambda m: (m["calidad"], -m["gasto"]), default=None)


def _gratis(grupos: Sequence[Mapping[str, Any]], nivel: tuple[Any, ...]) -> dict[str, Any] | None:
    """El mejor gratis de OpenCode Zen, con la nota del mismo modelo de pago (`x-free` → `x`)."""
    notas = {
        str(m["ref"]).rpartition("/")[2]: m["calidad"]
        for g in grupos
        for m in g["modelos"]
        if m.get("calidad")
    }
    _, _, _, desde, hasta, _ = nivel
    out: list[tuple[float, dict[str, Any]]] = []
    for g in grupos:
        if g["id"] != "opencode":
            continue
        for m in g["modelos"]:
            ref = str(m["ref"])
            nota = notas.get(ref.rpartition("/")[2].removesuffix("-free"))
            if ref in GRATIS_SIN_RETENCION and nota and desde <= nota < hasta:
                out.append((nota, {"ref": ref, "nombre": m["nombre"], "grupo": g["id"]}))
    return max(out, key=lambda x: x[0])[1] if out else None


def calcular(
    grupos: Sequence[Mapping[str, Any]], subs: Mapping[str, Any], ahora: datetime | None = None
) -> list[dict[str, Any]]:
    """Los niveles, de menos a más, con sus opciones en el orden en que conviene gastarlas."""
    ahora = ahora or datetime.now(UTC)
    fichas = {str(s["id"]): s for s in subs.get("suscripciones") or []}
    orden = list(fichas)  # la principal va primero: desempata
    salida = []
    for nivel in NIVELES:
        opciones = []
        for g in grupos:
            if g["acceso"] != "suscripcion":
                continue
            m = _mejor(g["modelos"], nivel)
            if m is None:
                continue
            ventanas = (fichas.get(str(g["id"])) or {}).get("ventanas") or []
            opciones.append(
                {
                    "ref": m["ref"],
                    "nombre": m["nombre"],
                    "grupo": g["id"],
                    "suscripcion": g["nombre"],
                    "calidad": m["calidad"],
                    "gasto": m["gasto"],
                    **cuota(ventanas, str(m["ref"]), ahora),
                }
            )
        opciones.sort(
            key=lambda o: (
                o["agotada"],
                o["margen"] is None,  # sin dato no se le manda trabajo a ciegas
                -round(o["margen"] or 0, 1),
                orden.index(o["grupo"]) if o["grupo"] in orden else len(orden),
            )
        )
        salida.append(
            {
                "id": nivel[0],
                "nombre": i18n.t(nivel[1]),
                "para": i18n.t(nivel[2]),
                "opciones": opciones,
                "gratis": _gratis(grupos, nivel),
            }
        )
    return salida
