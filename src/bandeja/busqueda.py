"""Buscador del chat de la bandeja.

Busca en el título de cada conversación y en lo que se dijo en ella: los mensajes del usuario, el
texto de las respuestas de Claude y los informes de los subagentes. No busca en lo que devuelven
las herramientas (ficheros, comandos), que es ruido y puede llevar datos que no se buscan.

Sin tildes ni mayúsculas, y todas las palabras tienen que estar en la misma conversación. El texto
de cada run se guarda en memoria con su versión: solo se relee un run cuando cambia.
"""

from __future__ import annotations

import threading
import unicodedata
from typing import Any

from bandeja.store import Store

SNIPPET = 140  # caracteres del extracto alrededor de lo encontrado
LIMITE = 50


def normalizar(texto: str) -> str:
    """Minúsculas y sin tildes, carácter a carácter: no mueve las posiciones (para el extracto)."""
    out = []
    for ch in texto:
        base = unicodedata.normalize("NFD", ch)[0].lower()
        out.append(base if len(base) == 1 else ch)
    return "".join(out)


def actividad(data: dict[str, Any]) -> str:
    """Hora del último mensaje de la conversación (las antiguas, la de creación)."""
    return str(data.get("lastMessageAt") or data.get("createdAt") or "")


def _texto_run(data: dict[str, Any]) -> str:
    partes = [str(data["display"] if data.get("display") is not None else data.get("prompt") or "")]
    for paso in data.get("steps") or []:
        if not isinstance(paso, dict):
            continue
        if paso.get("type") == "text":
            partes.append(str(paso.get("text") or ""))
        agente = paso.get("agent")
        if isinstance(agente, dict):
            partes.append(str(agente.get("report") or agente.get("summary") or ""))
    if not data.get("steps") and data.get("result"):  # runs de antes
        partes.append(str(data["result"]))
    return "\n".join(p for p in partes if p)


def _extracto(original: str, normal: str, palabra: str) -> str:
    i = normal.find(palabra)
    ini = max(0, i - SNIPPET // 3)
    trozo = " ".join(original[ini : ini + SNIPPET].split())
    return ("…" if ini else "") + trozo + ("…" if ini + SNIPPET < len(original) else "")


class Buscador:
    def __init__(self) -> None:
        # run → (versión, sesión, hora, texto, texto normalizado)
        self._runs: dict[str, tuple[int, str, str, str, str]] = {}
        # Corre en hilos (`asyncio.to_thread`): dos búsquedas a la vez no tocan la caché juntas.
        self._candado = threading.Lock()

    def _al_dia(self, store: Store) -> None:
        versiones = store.versiones("runs")
        for rid in set(self._runs) - set(versiones):
            del self._runs[rid]
        for rid, v in versiones.items():
            if rid in self._runs and self._runs[rid][0] == v:
                continue
            doc = store.get("runs", rid)
            if doc is None:
                continue
            d = doc["data"]
            texto = _texto_run(d)
            self._runs[rid] = (
                doc["version"],
                str(d.get("session") or ""),
                str(d.get("createdAt") or ""),
                texto,
                normalizar(texto),
            )

    def buscar(self, store: Store, q: str, limite: int = LIMITE) -> list[dict[str, Any]]:
        palabras = normalizar(q).split()
        if not palabras:
            return []
        with self._candado:
            self._al_dia(store)
            runs = list(self._runs.values())
        por_sesion: dict[str, list[tuple[str, str, str]]] = {}
        for _v, sid, at, texto, normal in runs:
            por_sesion.setdefault(sid, []).append((at, texto, normal))
        encontradas = []
        for doc in store.list("sessions"):
            d = doc["data"]
            titulo = str(d.get("title") or "")
            textos = sorted(por_sesion.get(doc["id"], []), reverse=True)  # el más reciente, antes
            todo = normalizar(
                " ".join([titulo, str(d.get("scope") or ""), str(d.get("task") or "")])
            )
            todo += " " + " ".join(n for _a, _t, n in textos)
            if not all(p in todo for p in palabras):
                continue
            if all(p in normalizar(titulo) for p in palabras):
                en, snippet = "titulo", ""
            else:
                en, snippet = "mensaje", ""
                for _at, texto, normal in textos:
                    if palabras[0] in normal:
                        snippet = _extracto(texto, normal, palabras[0])
                        break
            encontradas.append({"id": doc["id"], "en": en, "snippet": snippet, "at": actividad(d)})
        encontradas.sort(key=lambda x: x["at"], reverse=True)
        return encontradas[:limite]
