"""Tipos del decisor de la llamada: la tarjeta que ve la llamada y la decisión que sale.

La `Tarjeta` es la del contrato HTTP de la llamada con la pantalla: `key`, `titulo`, `contexto`,
`pregunta`, `opciones`, `proyecto`, `prioridad`.
`recomendada` y `tipo` son extras opcionales: la voz los usa para «sí» a una pregunta con varias
opciones y para saber qué rutas del Mazo toca cada decisión.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

# Acciones de la llamada local. `encargar` nunca se ejecuta sola: pide un «sí» hablado.
ACCIONES = (
    "resolver",
    "siguiente",
    "posponer",
    "descartar",
    "repetir",
    "leer_opciones",
    "pantalla",
    "mostrar_carta",
    "callar",
    "colgar",
    "deshacer",
    "encargar",
    # Lo que Gemini hace y la llamada local no tenía.
    "anotar_mejora",  # «apunta que…»: guarda una mejora de la llamada
    "abrir_conversacion",  # «abre la conversación de la tarjeta / de X»
    "volver",  # «vuelve a la que dejé para luego»: recupera lo apartado
    "responder_texto",  # «responde que…»: contesta la tarjeta con sus palabras (pide «sí»)
    # Lo que aún hacía solo Gemini.
    "preferencia",  # «más corto», «esto no me lo preguntes», «vuelve a preguntármelo»
    "listar_conversaciones",  # «¿qué conversaciones tengo?»: las más recientes, dichas en voz alta
    "nada",
)
# `auto`: puede decidir solo; `review`: mejor confirmar con la voz.
AUTO = "auto"
REVIEW = "review"
# Con esta confianza o más, las reglas se ejecutan sin preguntar.
CONFIANZA_AUTO = 0.8

_PREFIJO_LETRA = re.compile(r"^\s*[A-Za-z0-9][).:]\s+")
_RECOMENDADA = re.compile(r"\s*\((?:recomendada|recommended)\)", re.I)


def limpia_opcion(texto: str) -> str:
    """«A) 9 € al mes (Recomendada)» -> «9 € al mes»: lo que se dice y se compara."""
    return _RECOMENDADA.sub("", _PREFIJO_LETRA.sub("", str(texto))).strip()


@dataclass(frozen=True)
class Opcion:
    id: str
    texto: str

    def a_dict(self) -> dict[str, str]:
        return {"id": self.id, "texto": self.texto}


@dataclass(frozen=True)
class Tarjeta:
    key: str
    titulo: str
    contexto: str = ""
    pregunta: str | None = None
    opciones: tuple[Opcion, ...] = ()
    proyecto: str | None = None
    prioridad: str | None = None
    recomendada: int | None = None  # índice en `opciones`, si hay una recomendada
    tipo: str = "pregunta"  # `pregunta` (de una tarea) o `chat` (de una conversación)

    @classmethod
    def desde_dict(cls, d: Any) -> Tarjeta | None:
        if not isinstance(d, dict) or not isinstance(d.get("key"), str):
            return None
        ops = tuple(
            Opcion(str(o.get("id", i)), str(o.get("texto", "")))
            for i, o in enumerate(d.get("opciones") or [])
            if isinstance(o, dict)
        )
        rec = d.get("recomendada")
        return cls(
            key=d["key"],
            titulo=str(d.get("titulo") or ""),
            contexto=str(d.get("contexto") or ""),
            pregunta=str(d["pregunta"]) if d.get("pregunta") else None,
            opciones=ops,
            proyecto=str(d["proyecto"]) if d.get("proyecto") else None,
            prioridad=str(d["prioridad"]) if d.get("prioridad") else None,
            recomendada=rec if isinstance(rec, int) and 0 <= rec < len(ops) else None,
            tipo=str(d.get("tipo") or "pregunta"),
        )

    def a_dict(self) -> dict[str, Any]:
        """La forma del contrato HTTP (más `recomendada` y `tipo`, que la pantalla ignora)."""
        return {
            "key": self.key,
            "titulo": self.titulo,
            "contexto": self.contexto,
            "pregunta": self.pregunta,
            "opciones": [o.a_dict() for o in self.opciones],
            "proyecto": self.proyecto,
            "prioridad": self.prioridad,
            "recomendada": self.recomendada,
            "tipo": self.tipo,
        }


@dataclass
class Decision:
    accion: str
    confianza: float
    ruta: str
    motor: str
    opcion: int | None = None  # índice en `Tarjeta.opciones` (solo `resolver`)
    args: dict[str, Any] = field(default_factory=dict)
    ms: int = 0
    # `True` mientras existe la ventana de deshacer de la llamada (6 s): lo contestado por voz se
    # ejecuta al acabar la ventana y hasta entonces `Deshacer` lo cancela (`llamada.py`).
    reversible: bool = True
    # Por qué decidieron las reglas cuando el modelo debía decidir: `<modelo>_timeout`
    # (tardó más
    # del tope), `<modelo>_error` (no responde) o `<modelo>_ilegible` (respondió algo que no se
    # entiende).
    # `None` si decidió quien tocaba. Sale en la traza para medir cuántos turnos caen a reglas.
    fallo: str | None = None

    def a_dict(self) -> dict[str, Any]:
        """La decisión del contrato de la llamada, más los campos planos de la llamada."""
        args = {**self.args, **({"opcion": self.opcion} if self.opcion is not None else {})}
        return {
            "accion": self.accion,
            "opcion": self.opcion,
            "args": args,
            "confianza": round(self.confianza, 3),
            "ruta": self.ruta,
            "reversible": self.reversible,
            "motor": self.motor,
            "ms": self.ms,
            "decisiones": [
                {
                    "accion": self.accion,
                    "args": args,
                    "confianza": round(self.confianza, 3),
                    "ruta": self.ruta,
                    "reversible": self.reversible,
                }
            ],
            "cuando": "nunca" if self.accion == "nada" else "ahora",
        }


def ruta_de(confianza: float) -> str:
    return AUTO if confianza >= CONFIANZA_AUTO else REVIEW
