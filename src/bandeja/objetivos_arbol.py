"""Árbol de objetivos de un proyecto: avance, bloqueos, rango efectivo y orden de las tareas.

Solo lee. Manda el plan de la semana: el rango de un objetivo de semana es su `order` entre los
de la semana (S1, S2…), y el de uno de día, el de su semana más el suyo (S1.2). Después van los
de mes que aún no se han descompuesto (M1…) y al final el destino (D1). Un objetivo del que
depende otro hereda el rango del más importante que espera por él, y sus hijos lo heredan con él.
"""

from dataclasses import dataclass
from datetime import date
from typing import Any

from bandeja import i18n
from bandeja import objetivos_modelo as modelo
from bandeja.tareas import estado as estado_tarea

Rango = tuple[int, ...]
SIN_RANGO: Rango = (999,)
URGENTE = 1
ABIERTAS = ("frontier", "pending", "running", "blocked-question")


def _dia(valor: Any) -> date | None:
    try:
        return date.fromisoformat(str(valor)[:10]) if valor else None
    except ValueError:
        return None


def _prioridad(task: dict[str, Any]) -> int:
    p = task.get("priority")
    return p if isinstance(p, int) and not isinstance(p, bool) else 9


NIVEL = {"semana": 0, "dia": 0, "mes": 1, "destino": 2}
LETRA = {0: "S", 1: "M", 2: "D"}


def rango_texto(r: Rango) -> str:
    if r == SIN_RANGO or not r:
        return "-"
    return LETRA.get(r[0], "?") + ".".join(str(x) for x in r[1:])


@dataclass(frozen=True)
class Progreso:
    hechas: int
    total: int
    kpi: dict[str, Any] | None

    @property
    def pct(self) -> int:
        if self.kpi and isinstance(self.kpi.get("target"), int | float) and self.kpi["target"]:
            valor = self.kpi.get("value")
            v = valor if isinstance(valor, int | float) else 0
            return min(100, round(v / float(self.kpi["target"]) * 100))
        return round(self.hechas / self.total * 100) if self.total else 0

    @property
    def cumplido(self) -> bool:
        if self.kpi and isinstance(self.kpi.get("target"), int | float):
            valor = self.kpi.get("value")
            return isinstance(valor, int | float) and valor >= self.kpi["target"]
        return False


class Arbol:
    """Objetivos de `scope` (sin hitos) y las tareas del tablero que cuelgan de ellos."""

    # Quién lo decidió, en el texto del árbol: quien usa la app las cambia por sus nombres.
    DE_LA_PERSONA = "de la persona"
    DE_CLAUDE = "de Claude"

    def __init__(
        self, goals: dict[str, dict[str, Any]], tasks: dict[str, dict[str, Any]], scope: str
    ) -> None:
        self.scope = scope
        self.goals = {
            i: g for i, g in goals.items() if g.get("scope") == scope and modelo.es_objetivo(g)
        }
        # `goal` leído como id o None: un valor raro escrito con `sb tablero` no tumba el árbol.
        self.tasks = {
            i: t if isinstance(t.get("goal"), str | None) else {**t, "goal": None}
            for i, t in tasks.items()
            if t.get("scope") == scope
        }
        self.hijos: dict[str, list[str]] = {i: [] for i in self.goals}
        for i, g in self.goals.items():
            if modelo.padre(g) in self.goals:
                self.hijos[str(modelo.padre(g))].append(i)
        for h in self.hijos.values():
            h.sort(key=lambda i: (modelo.orden(self.goals[i]), i))
        self._efectivo = self._calcular_efectivo()

    # --- estructura -------------------------------------------------------------------------
    def raices(self) -> list[str]:
        return sorted(
            (i for i, g in self.goals.items() if modelo.padre(g) not in self.goals),
            key=lambda i: (
                modelo.HORIZONTES.index(modelo.horizonte(self.goals[i])),
                modelo.orden(self.goals[i]),
                i,
            ),
        )

    def rama(self, i: str) -> list[str]:
        """De `i` a su raíz (sin repetir, por si hubiera un ciclo mal guardado)."""
        out: list[str] = []
        actual: Any = i
        while actual in self.goals and actual not in out:
            out.append(actual)
            actual = modelo.padre(self.goals[actual])
        return out

    def descendientes(self, i: str) -> list[str]:
        out, pila = [], list(self.hijos.get(i, []))
        while pila:
            h = pila.pop()
            if h not in out:
                out.append(h)
                pila.extend(self.hijos.get(h, []))
        return out

    def camino(self, i: str) -> Rango:
        """Orden de cada nivel de la rama, del destino a `i` (para listar el árbol)."""
        return tuple(modelo.orden(self.goals[g]) for g in reversed(self.rama(i)))

    def base(self, i: str) -> Rango:
        """Rango propio (sin herencias): nivel (0 semana o día, 1 mes, 2 destino) y órdenes."""
        hz = modelo.horizonte(self.goals[i])
        if hz not in ("semana", "dia"):
            return (NIVEL[hz], modelo.orden(self.goals[i]))
        rama = self.rama(i)
        corta = [g for g in rama if modelo.horizonte(self.goals[g]) in ("semana", "dia")]
        return (0, *(modelo.orden(self.goals[g]) for g in reversed(corta)))

    def activo(self, i: Any) -> bool:
        return isinstance(i, str) and i in self.goals and modelo.estado(self.goals[i]) == "activo"

    def bloqueado_por(self, i: str) -> list[str]:
        """Dependencias aún vivas (propuestas o activas) de `i` o de su rama."""
        out: list[str] = []
        for g in self.rama(i):
            for d in modelo.dependencias(self.goals[g]):
                vivo = d in self.goals and modelo.estado(self.goals[d]) in modelo.VIVOS
                if vivo and d not in out:
                    out.append(d)
        return out

    def progreso(self, i: str) -> Progreso:
        ids = {i, *self.descendientes(i)}
        suyas = [
            t for t in self.tasks.values() if t.get("goal") in ids and t.get("later") is not True
        ]
        kpi = self.goals[i].get("kpi")
        return Progreso(
            hechas=sum(1 for t in suyas if estado_tarea(t) == "done"),
            total=sum(1 for t in suyas if estado_tarea(t) not in ("failed", "cancelled")),
            kpi=kpi if isinstance(kpi, dict) else None,
        )

    def abiertas(self, i: str) -> list[str]:
        return sorted(
            k for k, t in self.tasks.items() if t.get("goal") == i and estado_tarea(t) in ABIERTAS
        )

    # --- rango ------------------------------------------------------------------------------
    def _calcular_efectivo(self) -> dict[str, Rango]:
        activos = [i for i in self.goals if self.activo(i)]
        ef = {i: self.base(i) for i in activos}
        for _ in range(len(activos) + 1):
            cambio = False
            for g in sorted(activos):
                for d in modelo.dependencias(self.goals[g]):
                    if d in ef and ef[g] < ef[d]:
                        ef[d] = ef[g]
                        cambio = True
                for h in self.hijos[g]:
                    nuevo = (*ef[g], modelo.orden(self.goals[h]))
                    if h in ef and nuevo < ef[h]:
                        ef[h] = nuevo
                        cambio = True
            if not cambio:
                break
        return ef

    def efectivo(self, i: str) -> Rango:
        return self._efectivo.get(i, SIN_RANGO)

    # --- orden de las tareas ----------------------------------------------------------------
    def grupo(self, task: dict[str, Any]) -> tuple[int, str]:
        """0 = objetivo activo y libre; 1 = objetivo bloqueado; 2 = sin objetivo activo."""
        g = str(task.get("goal") or "")
        if not self.activo(g):
            return 2, "sin objetivo activo"
        bloqueos = self.bloqueado_por(g)
        if bloqueos:
            return 1, i18n.t("su objetivo {0} espera a {1}").format(g, ", ".join(bloqueos))
        return 0, f"objetivo {g} (rango {rango_texto(self.efectivo(g))})"

    def clave(self, task: dict[str, Any]) -> tuple[Any, ...]:
        grupo, _ = self.grupo(task)
        g = str(task.get("goal") or "")
        p = _prioridad(task)
        return (
            0 if p == URGENTE else 1,
            grupo,
            self.efectivo(g) if grupo < 2 else SIN_RANGO,
            p,
            str(task.get("due") or "9999-99-99"),
            str(task.get("id") or ""),
        )

    def orden(self, ids: list[str]) -> list[dict[str, Any]]:
        """Las tareas `ids` en el orden en que se arrancan (ADR-025 §2), con el porqué."""
        tareas = [self.tasks[i] | {"id": i} for i in dict.fromkeys(ids) if i in self.tasks]
        out = []
        for t in sorted(tareas, key=self.clave):
            grupo, motivo = self.grupo(t)
            if _prioridad(t) == URGENTE:
                motivo = f"urgente (prioridad 1); {motivo}"
            out.append(
                {
                    "tarea": t["id"],
                    "objetivo": t.get("goal") if grupo < 2 else None,
                    "rango": rango_texto(self.efectivo(t["goal"])) if grupo < 2 else "-",
                    "motivo": motivo,
                }
            )
        return out

    # --- texto para prompts -----------------------------------------------------------------
    def linea(self, i: str) -> str:
        g = self.goals[i]
        pr = self.progreso(i)
        partes = [
            f"[{modelo.estado(g)}] {modelo.horizonte(g)} · {g.get('title')} ({i})",
            i18n.t("rango {0}").format(rango_texto(self.efectivo(i))) if self.activo(i) else "",
            f"{pr.kpi.get('value', 0)}/{pr.kpi.get('target')} {pr.kpi.get('unit') or ''}".strip()
            if pr.kpi and pr.kpi.get("target") is not None
            else (
                i18n.t("{0}/{1} tareas").format(pr.hechas, pr.total)
                if pr.total
                else i18n.t("sin tareas")
            ),
            i18n.t("vence {0}").format(g["due"]) if g.get("due") else "",
            i18n.t(self.DE_LA_PERSONA if modelo.de_la_persona(g) else self.DE_CLAUDE),
        ]
        bloqueos = self.bloqueado_por(i) if modelo.estado(g) in modelo.VIVOS else []
        if bloqueos:
            partes.append(i18n.t("espera a {0}").format(", ".join(bloqueos)))
        return " · ".join(p for p in partes if p)

    def texto(self, solo_vivos: bool = True) -> str:
        """El árbol como lista sangrada, para releerlo antes de cada paso (ADR-025 §5)."""
        lineas: list[str] = []

        def pintar(i: str, nivel: int) -> None:
            if solo_vivos and modelo.estado(self.goals[i]) not in modelo.VIVOS:
                return
            lineas.append("  " * nivel + "- " + self.linea(i))
            for h in self.hijos[i]:
                pintar(h, nivel + 1)

        for r in self.raices():
            pintar(r, 0)
        return "\n".join(lineas)

    def texto_rama(self, task: dict[str, Any]) -> str:
        """La rama de objetivos de una tarea, de lo concreto al destino; vacío si no tiene."""
        g = task.get("goal")
        if not isinstance(g, str) or g not in self.goals:
            return ""
        lineas = [f"- {self.linea(x)}" for x in self.rama(g)]
        return "Objetivos a los que sirve esta tarea (del más concreto al destino):\n" + "\n".join(
            lineas
        )
