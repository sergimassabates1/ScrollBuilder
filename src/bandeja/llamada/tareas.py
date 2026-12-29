"""Fechas habladas, consultas y acciones sobre tareas de la llamada.

Lo que la persona pide hablando sobre sus tareas:

- `fecha_hablada`: «mañana», «el lunes», «en dos días», «el 15», «2026-12-20» → un instante.
  Lo calcula el servidor (la voz no sabe qué día es) y se lo cuenta a la persona en una frase.
- `suscripcion` y `estado_tarea`: lo que cuenta la voz (N0, solo lectura) de
  `/api/uso` y `/api/tareas/{id}`.
- `cambiar_prioridad` y `posponer_tarea`: N1, se deshacen al momento y de forma exacta.
- `apartadas` y `volver`: recuperar lo que se dejó «para luego» o se descartó, pasada la ventana
  de «deshaz».

Nada de esto lee datos de terceros: solo títulos, estados y fechas de tareas del tablero, como ya
leen `consultar` y el Mazo.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from bandeja import bandeja, i18n, mazo_voz, uso
from bandeja import mazo_plantillas as plantillas
from bandeja.store import Store, VersionConflict

ZONA = ZoneInfo("Europe/Madrid")
HORA_DEFECTO = 9  # «mañana» sin hora es a las 9 de Madrid
HORA_TARDE = 17
HORA_NOCHE = 21
MAX_DIAS = 365  # como `bandeja.POSPUESTA_MAX`
DECIDIDAS_DIAS = 14  # lo apartado hace más no se ofrece al «vuelve a la que dejé»

DIAS = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
_NOMBRE_DIA = {
    "lunes": "lunes",
    "martes": "martes",
    "miercoles": "miércoles",
    "jueves": "jueves",
    "viernes": "viernes",
    "sabado": "sábado",
    "domingo": "domingo",
}
_NUMEROS = {
    "un": 1,
    "una": 1,
    "uno": 1,
    "dos": 2,
    "tres": 3,
    "cuatro": 4,
    "cinco": 5,
    "seis": 6,
    "siete": 7,
    "ocho": 8,
    "nueve": 9,
    "diez": 10,
    "once": 11,
    "doce": 12,
    "quince": 15,
    "veinte": 20,
    "treinta": 30,
}
_ISO = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{1,2})(?::(\d{2}))?)?")
_EN = re.compile(r"\b(?:en|dentro de)\s+(\w+)\s+(minutos?|horas?|dias?|semanas?|meses|mes)\b")
_A_LAS = re.compile(r"\ba las (\d{1,2})(?:[:.h](\d{2}))?(?:\s*(?:de la )?(manana|tarde|noche))?")
_DIA_MES = re.compile(r"\b(?:el )?(?:dia )?(\d{1,2})(?: de (\w+))?\b")


def _plano(texto: Any) -> str:
    t = unicodedata.normalize("NFD", str(texto).lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _a_utc(dia: date, hora: int, minuto: int = 0) -> datetime:
    return datetime.combine(dia, time(hora, minuto), tzinfo=ZONA).astimezone(UTC)


def _numero(palabra: str) -> int | None:
    if palabra.isdigit():
        return int(palabra)
    return _NUMEROS.get(palabra)


def _hora_pedida(t: str) -> tuple[int, int] | None:
    """«a las 5 de la tarde», «a las 17:30» → (17, 0) / (17, 30); None si no dijo hora."""
    m = _A_LAS.search(t)
    if not m:
        return None
    h, mi, franja = int(m.group(1)), int(m.group(2) or 0), m.group(3)
    if franja in ("tarde", "noche") and h < 12:
        h += 12
    if h > 23 or mi > 59:
        return None
    return h, mi


def fecha_hablada(texto: Any, ahora: datetime) -> tuple[datetime, str] | str:
    """El instante (UTC) que se quiso decir y cómo se lo cuenta la voz; o por qué no se sabe.

    Entiende «mañana», «pasado mañana», «el lunes» (el próximo, nunca hoy), «la semana que viene»,
    «en dos días / tres horas», «el 15», «el 15 de enero» y `AAAA-MM-DD` (con hora opcional), con
    «por la mañana / tarde / noche» o «a las 5». Sin hora, las 9 de Madrid. Tiene que quedar en el
    futuro y dentro de un año.
    """
    t = _plano(texto).strip()
    if not t:
        return "Dime para cuándo: «mañana», «el lunes», «en dos días»."
    hoy = ahora.astimezone(ZONA).date()
    pedida = _hora_pedida(t)
    hora: tuple[int, int] | None = pedida
    # «por la mañana» es una hora del día, no el día de mañana.
    t = re.sub(r"\b(?:por|de) la manana\b", " ", t)
    resto = _A_LAS.sub(" ", t)
    if hora is None:
        if re.search(r"\bnoche\b", t):
            hora = (HORA_NOCHE, 0)
        elif re.search(r"\btarde\b", t) and "mas tarde" not in t:
            hora = (HORA_TARDE, 0)
    semana = next((i for i, n in enumerate(DIAS) if re.search(rf"\b{n}\b", resto)), None)
    dia: date | None = None
    en_horas: datetime | None = None
    if m := _ISO.match(str(texto)):
        try:
            dia = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return "Esa fecha no existe."
        if m.group(4) is not None:
            hora = (int(m.group(4)), int(m.group(5) or 0))
    elif m := _EN.search(resto):
        n = _numero(m.group(1))
        if n is None or n <= 0:
            return "No he entendido cuánto: dime «en dos días» o «en tres horas»."
        unidad = m.group(2)
        if unidad.startswith("minuto"):
            en_horas = ahora + timedelta(minutes=n)
        elif unidad.startswith("hora"):
            en_horas = ahora + timedelta(hours=n)
        elif unidad.startswith("dia"):
            dia = hoy + timedelta(days=n)
        elif unidad.startswith("semana"):
            dia = hoy + timedelta(weeks=n)
        else:
            dia = hoy + timedelta(days=30 * n)
    elif "pasado manana" in resto:
        dia = hoy + timedelta(days=2)
    elif re.search(r"\bmanana\b", resto):
        dia = hoy + timedelta(days=1)
    elif re.search(r"\b(?:semana que viene|proxima semana|semana proxima)\b", resto):
        dia = hoy + timedelta(days=7 - hoy.weekday())  # el lunes que viene
    elif "fin de semana" in resto:
        dia = hoy + timedelta(days=(5 - hoy.weekday()) % 7 or 7)
    elif semana is not None:
        dia = hoy + timedelta(days=(semana - hoy.weekday()) % 7 or 7)  # el próximo, nunca hoy
    elif re.search(r"\b(?:hoy|esta tarde|esta noche)\b", resto):
        dia = hoy
    elif m := _DIA_MES.search(resto):
        n = int(m.group(1))
        mes = next((i + 1 for i, nombre in enumerate(MESES) if nombre == (m.group(2) or "")), None)
        try:
            if mes is None:
                cand = hoy.replace(day=n)
                if cand <= hoy:
                    y, mm = (hoy.year + 1, 1) if hoy.month == 12 else (hoy.year, hoy.month + 1)
                    cand = date(y, mm, n)
            else:
                cand = date(hoy.year, mes, n)
                if cand <= hoy:
                    cand = date(hoy.year + 1, mes, n)
        except ValueError:
            return "Ese día no existe en el calendario."
        dia = cand
    elif pedida is not None:  # solo «a las 5»: hoy si queda, si no mañana
        dia = (
            hoy if _a_utc(hoy, *pedida) > ahora + timedelta(minutes=1) else hoy + timedelta(days=1)
        )
    else:
        return (
            f"No sé cuándo es «{plantillas.para_voz(str(texto), 40)}»: dime «mañana», «el lunes»."
        )
    if en_horas is not None:
        instante = en_horas
    else:
        assert dia is not None
        h, mi = hora if hora is not None else (HORA_DEFECTO, 0)
        instante = _a_utc(dia, h, mi)
    if instante <= ahora + timedelta(minutes=1):
        return "Esa hora ya ha pasado: dime una fecha futura."
    if instante - ahora > timedelta(days=MAX_DIAS):
        return "Eso queda a más de un año: dime una fecha más cercana."
    return instante, cuando_dicho(
        instante, ahora, con_hora=pedida is not None or en_horas is not None
    )


def cuando_dicho(instante: datetime, ahora: datetime, *, con_hora: bool = False) -> str:
    """«mañana», «el lunes 14 de diciembre» (y «a las 17:30» si la hora importa)."""
    local = instante.astimezone(ZONA)
    hoy = ahora.astimezone(ZONA).date()
    d = local.date()
    if i18n.idioma() == "en":
        return _cuando_en(local, (d - hoy).days, con_hora)
    if d == hoy:
        base = "hoy"
    elif d == hoy + timedelta(days=1):
        base = "mañana"
    elif d == hoy + timedelta(days=2):
        base = "pasado mañana"
    else:
        base = f"el {_NOMBRE_DIA[DIAS[d.weekday()]]} {d.day} de {MESES[d.month - 1]}"
    if con_hora or local.hour != HORA_DEFECTO or local.minute:
        base += f" a las {local.hour}" + (f":{local.minute:02d}" if local.minute else "")
    return base


def _cuando_en(local: datetime, dias: int, con_hora: bool) -> str:
    """Lo mismo que `cuando_dicho` con la app en inglés: «tomorrow», «on Monday 14 December»."""
    cerca = {0: "today", 1: "tomorrow", 2: "the day after tomorrow"}
    base = cerca.get(dias) or f"on {local:%A} {local.day} {local:%B}"
    if con_hora or local.hour != HORA_DEFECTO or local.minute:
        base += f" at {local.hour}:{local.minute:02d}"
    return base


def _iso(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instante(valor: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(valor).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def _hace(desde: Any, ahora: datetime) -> str:
    d = _instante(desde)
    if d is None:
        return ""
    s = max(0, int((ahora - d).total_seconds()))
    if s < 90:
        return "ahora mismo"
    if s < 3600:
        return f"hace {s // 60} minutos"
    if s < 86400:
        h = s // 3600
        return f"hace {h} hora" + ("" if h == 1 else "s")
    dd = s // 86400
    return f"hace {dd} día" + ("" if dd == 1 else "s")


def _dic(valor: Any) -> dict[str, Any]:
    return valor if isinstance(valor, dict) else {}


def corto(texto: Any, maximo: int = 80) -> str:
    return plantillas.para_voz(str(texto or ""), maximo)


def titulo_voz(texto: Any, maximo: int = 80) -> str:
    """El título de una tarea como lo dice la voz: sin su código (ABC-218…)."""
    return corto(plantillas.sin_codigos(str(texto or "")), maximo)


def de_la_carta(store: Store, ahora: datetime) -> dict[str, mazo_voz.Carta]:
    """La carta del Mazo de cada tarea que pregunta algo a la persona: su título redactado por el
    editor y su tema son lo que la voz dice en vez del código."""
    out: dict[str, mazo_voz.Carta] = {}
    for c in mazo_voz.cartas(store, ahora, con_ocultas=True):
        tid = c.crudo.get("id") if c.tipo == "pregunta" else c.crudo.get("task")
        if isinstance(tid, str) and tid:
            out.setdefault(tid, c)
    return out


# --- consultas (N0) ----------------------------------------------------------------------------


def suscripcion(
    store: Store,
    ahora: datetime,
    ritmo_uso: Callable[[Store, datetime], float | None] | None = None,
) -> str:
    """«Cuánto me queda de suscripción»: la semana (lo que importa), cuándo se renueva y, si va a
    ese ritmo, cuándo se acaba. Misma fuente que `GET /api/uso`.
    `ritmo_uso(store, ahora)` es el ritmo real de la semana (fracción por hora) que da una
    extensión (`Extension.ritmo_uso`); sin él no se dice cuándo se acaba."""
    dato = uso.leer(store, ahora)
    semanal = (dato.get("windows") or {}).get(uso.VENTANA_SEMANAL)
    if not semanal:
        return "No tengo ahora el dato de la suscripción: mira Ajustes."
    ritmo = ritmo_uso(store, ahora) if ritmo_uso is not None else None
    gastado = float(semanal.get("utilization") or 0)
    partes = [
        f"Llevas el {round(gastado * 100)} % de la semana; "
        f"te queda el {round((1 - gastado) * 100)} %."
    ]
    renueva = _instante(semanal.get("resetsAt"))
    if renueva is not None:
        partes.append(f"Se renueva {cuando_dicho(renueva, ahora, con_hora=True)}.")
    agota = _instante(uso.agota_at(gastado, ritmo, ahora))
    if agota is not None and (renueva is None or agota < renueva):
        partes.append(
            f"Al ritmo de ahora se acaba {cuando_dicho(agota, ahora, con_hora=True)}, "
            "antes de renovarse."
        )
    elif ritmo is not None:
        partes.append("Al ritmo de ahora te llega hasta la renovación.")
    corta = (dato.get("windows") or {}).get("five_hour")
    if corta:
        partes.append(
            f"En la ventana de 5 horas llevas el {round(float(corta['utilization']) * 100)} %."
        )
    return " ".join(partes)


_ESTADOS = {
    "running": "en marcha",
    "frontier": "lista para arrancar",
    "pending": "pendiente de otra",
    "done": "terminada",
    "failed": "fallida",
    "cancelled": "cancelada",
    "blocked-question": "esperando una respuesta",
}
# Cómo suena el prefijo de un id dicho en voz alta («abecé 362»). El paquete solo sabe
# deletrear («a be ce 362» -> ABC-362); las pronunciaciones que dependen de los proyectos de cada
# instalación entran con `registrar_alias_prefijo`.
_ALIAS_PREFIJO: dict[str, str] = {}


_EJEMPLO_ID = ["ABC 375"]  # el id de ejemplo que la voz dice al pedir una tarea


def registrar_ejemplo_id(ejemplo: str) -> None:
    """El id de ejemplo que la voz dice cuando no entiende de qué tarea hablas («por ejemplo
    ABC 375»): una instalación pone uno de sus proyectos, con las letras y el número sueltos."""
    if not re.fullmatch(r"[A-Z][A-Z0-9]{1,7} \d{1,5}", ejemplo):
        raise ValueError(f"ejemplo de id no vale: {ejemplo!r}")
    _EJEMPLO_ID[:] = [ejemplo]


def ejemplo_id() -> str:
    """El id de ejemplo de la instalación («ABC 375»), tal como lo dice la voz."""
    return _EJEMPLO_ID[0]


def registrar_alias_prefijo(alias: Mapping[str, str]) -> None:
    """Suma pronunciaciones de prefijos de id («abece» -> «ABC»): las letras pegadas y en minúscula,
    como las dejaría `ids_dichos`. Una instalación lo llama una vez al cargar su extensión."""
    for dicho, prefijo in alias.items():
        if not re.fullmatch(r"[a-z]+", dicho) or not re.fullmatch(r"[A-Z][A-Z0-9]{1,7}", prefijo):
            raise ValueError(f"alias de prefijo no vale: {dicho!r} -> {prefijo!r}")
        _ALIAS_PREFIJO[dicho] = prefijo


def ids_dichos(texto: Any) -> list[str]:
    """Los ids de tarea que puede ser lo que la persona dijo, del más probable al menos («ABC 362»,
    «abecé 362», «la abc-362»): solo la forma, sin mirar si existen. Vacío si no hay un número
    precedido de letras."""
    toks = re.findall(r"[a-z]+|\d+", _plano(texto))
    out: list[str] = []
    for n, tok in enumerate(toks):
        if not tok.isdigit() or n == 0:
            continue
        numero = int(tok)
        for k in (1, 2, 3, 4):
            previas = toks[max(0, n - k) : n]
            if len(previas) < k or any(p.isdigit() for p in previas):
                continue
            junto = "".join(previas)
            pref = _ALIAS_PREFIJO.get(junto) or (junto.upper() if 2 <= len(junto) <= 8 else None)
            if pref and f"{pref}-{numero}" not in out:
                out.append(f"{pref}-{numero}")
    return out


def tarea_dicha(store: Store, texto: Any) -> tuple[str, dict[str, Any], int] | None:
    """La tarea del tablero que la persona nombró por su id, dicho como sea, o `None`."""
    for tid in ids_dichos(texto):
        doc = store.get("tasks", tid)
        if doc is not None:
            return tid, doc["data"], doc["version"]
    return None


def _espera_a_la_persona(t: dict[str, Any]) -> bool:
    q = _dic(t.get("question"))
    if t.get("status") in ("done", "cancelled"):
        return False
    return (q.get("to") == "yo" and not q.get("answer")) or t.get("owner") == "yo"


def sin_carta(store: Store, ref: Any, ahora: datetime, *, de: str = "carta del Feed") -> str | None:
    """Lo que la voz dice cuando la persona pide una carta (o conversación: `de`) que no hay pero sí
    existe una tarea con ese id o ese título (la lista de pendientes la mostró): «está esperando
    pero no es una carta del mazo». `None` si tampoco hay tarea: entonces vale el «no encuentro» de
    siempre. Plantilla pura, cero `claude -p`."""
    r = tarea_dicha(store, ref)
    if r is None:
        hallada = buscar_tarea(store, ref)
        if isinstance(hallada, str):
            return None
        r = hallada
    tid, t, _ = r
    titulo = f"«{titulo_voz(t.get('title'))}»"
    if _espera_a_la_persona(t):
        return (
            f"{titulo} está esperándote pero no es una {de}: es una tarea tuya, de tus "
            "pendientes del móvil; por aquí puedo decirte cómo va."
        )
    return f"No hay ninguna {de} sobre eso, pero sí una tarea. {estado_tarea(store, tid, ahora)}"


def buscar_tarea(store: Store, ref: Any) -> tuple[str, dict[str, Any], int] | str:
    """La tarea que la persona nombró, por su id («ABC 375») o por palabras de su título: `(id,
    datos, versión)` o por qué no. Si varias encajan, las abiertas mandan; si siguen siendo varias,
    se pregunta (nunca se actúa sobre una adivinada)."""
    texto = str(ref or "").strip()
    if not texto:
        return f"Dime cuál: su id (por ejemplo {_EJEMPLO_ID[0]}) o palabras de su título."
    if dicha := tarea_dicha(store, texto):
        return dicha
    docs = store.list("tasks")
    textos = [str(d["data"].get("title") or "") for d in docs]
    hallados = mazo_voz.coincidencias(textos, texto)
    if not hallados:
        return f"No encuentro ninguna tarea sobre «{corto(texto, 50)}»."
    cand = [docs[i] for i in hallados]
    if len(cand) > 1:
        abiertas = [d for d in cand if d["data"].get("status") not in ("done", "cancelled")]
        cand = abiertas or cand
    if len(cand) > 1:
        cuales = "; ".join(titulo_voz(d["data"].get("title"), 50) for d in cand[:3])
        return f"Hay varias: {cuales}. Dime cuál, con palabras de su título."
    return cand[0]["id"], cand[0]["data"], cand[0]["version"]


def estado_tarea(store: Store, ref: Any, ahora: datetime) -> str:
    """«Cómo va <tarea>»: estado, quién la trabaja, prioridad y lo último que se anotó."""
    r = buscar_tarea(store, ref)
    if isinstance(r, str):
        return r
    _tid, t, _ = r
    estado = _ESTADOS.get(str(t.get("status")), str(t.get("status") or "sin estado"))
    partes = [f"«{titulo_voz(t.get('title'), 90)}»: {estado}"]
    if t.get("status") == "blocked-question":
        q = _dic(t.get("question"))
        partes[0] += " de " + (
            "ti" if q.get("to") == "yo" else corto(q.get("to") or "otra persona", 30)
        )
    if t.get("status") == "done" and t.get("doneOn"):
        partes[0] += f" el {corto(t['doneOn'], 10)}"
    lane = _dic(t.get("lane"))
    if t.get("status") == "running" and lane.get("by"):
        partes.append(f"La trabaja {corto(lane['by'], 40)}")
    elif t.get("owner") and t["owner"] != "yo":
        partes.append(f"Es de {corto(t['owner'], 40)}")
    if isinstance(t.get("priority"), int) and 1 <= t["priority"] <= 4:
        partes.append(f"Prioridad {t['priority']}")
    hasta = _instante(t.get("snoozeUntil"))
    if hasta is not None and hasta > ahora:
        partes.append(f"La dejaste para {cuando_dicho(hasta, ahora)}")
    nota = lane.get("note") or _dic(t.get("lastAction")).get("summary")
    cuando = _dic(t.get("lastAction")).get("at")
    if nota:
        cola = f" ({_hace(cuando, ahora)})" if cuando else ""
        partes.append(f"Lo último: «{corto(nota, 140)}»{cola}")
    return ". ".join(partes) + "."


# --- acciones sobre una tarea (N1, se deshacen al momento) --------------------------------------


def _abierta(store: Store, ref: Any) -> tuple[str, dict[str, Any], int] | dict[str, Any]:
    r = buscar_tarea(store, ref)
    if isinstance(r, str):
        return {"ok": False, "texto": r}
    tid, t, version = r
    if t.get("status") in ("done", "cancelled"):
        return {
            "ok": False,
            "texto": f"«{titulo_voz(t.get('title'), 60)}» ya está "
            + ("terminada." if t["status"] == "done" else "cancelada."),
        }
    return tid, t, version


def cambiar_prioridad(store: Store, body: dict[str, Any], ahora: datetime) -> dict[str, Any]:
    """«Sube la prioridad de ABC 12» / «ponla urgente»: 1 es la más alta y 4 la más baja. Solo toca
    `priority` (con `lastAction`), con la versión leída: si el agente escribe a la vez, se reintenta
    una vez y, si vuelve a chocar, se dice."""
    r = _abierta(store, body.get("id") or body.get("ref"))
    if isinstance(r, dict):
        return r
    tid, t, version = r
    previa = (
        t.get("priority")
        if isinstance(t.get("priority"), int) and 1 <= t["priority"] <= 4
        else None
    )
    nivel = body.get("nivel")
    sentido = _plano(body.get("sentido") or "")
    if isinstance(nivel, int) and not isinstance(nivel, bool) and 0 <= nivel <= 4:
        nuevo: int | None = nivel or None
    elif nivel is not None and sentido not in ("subir", "bajar"):
        # Un nivel que no es de 1 a 4 y sin «subir»/«bajar» no se adivina: se pregunta.
        return {"ok": False, "texto": "Dime si la subo o la bajo, o qué nivel de 1 a 4."}
    else:
        base = previa or 3
        sentido = sentido or "subir"
        if sentido not in ("subir", "bajar"):
            return {"ok": False, "texto": "Dime si la subo o la bajo, o qué nivel de 1 a 4."}
        nuevo = max(1, base - 1) if sentido == "subir" else min(4, base + 1)
        if nuevo == base and previa is not None:
            tope = "la más alta" if sentido == "subir" else "la más baja"
            nombre = titulo_voz(t.get("title"), 60)
            return {"ok": False, "texto": f"«{nombre}» ya tiene la prioridad {tope} ({base})."}
    if nuevo == previa:
        return {
            "ok": True,
            "texto": f"«{titulo_voz(t.get('title'), 60)}» ya tenía esa prioridad.",
            "key": None,
        }
    at = _iso(ahora)
    resumen = f"Prioridad {previa or 'sin ella'} → {nuevo or 'sin ella'} (por voz)"
    for _ in range(2):
        try:
            doc = store.update(
                "tasks",
                tid,
                {
                    "priority": nuevo,
                    "updatedAt": at,
                    "lastAction": {"at": at, "by": "yo", "summary": resumen},
                },
                version,
            )
            break
        except VersionConflict:
            actual = store.get("tasks", tid)
            if actual is None:
                return {"ok": False, "texto": "Esa tarea ya no existe."}
            version = actual["version"]
    else:
        return {"ok": False, "texto": "La tarea se estaba cambiando a la vez: dímelo otra vez."}
    dicho = i18n.t("prioridad {0}").format(nuevo) if nuevo else i18n.t("sin prioridad")
    return {
        "ok": True,
        "hecho": True,
        "key": None,
        "id": tid,
        "version": doc["version"],
        "deshacer": {
            "url": "/api/llamada/live/tarea",
            "body": {"accion": "prioridad", "id": tid, "nivel": previa or 0},
        },
        "texto": i18n.t("Hecho: «{0}», ahora con {1}. Di «deshaz» y vuelve a como estaba.").format(
            titulo_voz(t.get("title"), 60), dicho
        ),
    }


def posponer_tarea(store: Store, body: dict[str, Any], ahora: datetime) -> dict[str, Any]:
    """«Pospón ABC 12 hasta el lunes»: `snoozeUntil`, como el «Más tarde» de la Bandeja. Deshacer
    la deja como estaba (la fecha de antes o ninguna)."""
    r = _abierta(store, body.get("id") or body.get("ref"))
    if isinstance(r, dict):
        return r
    tid, t, version = r
    if "hasta" in body:  # el «deshaz»: la fecha exacta de antes, o ninguna
        hasta = _instante(body["hasta"])
        if body["hasta"] is not None and hasta is None:
            return {"ok": False, "texto": "Esa fecha no vale."}
        if hasta is not None and hasta <= ahora:
            hasta = None  # aquella fecha ya pasó
        elif hasta is not None:  # apartada de antes del tope de un año: vuelve a lo más lejos
            hasta = min(hasta, ahora + bandeja.POSPUESTA_MAX)
        dicho = i18n.t("para cuando estaba")
    else:
        f = fecha_hablada(body.get("cuando"), ahora)
        if isinstance(f, str):
            return {"ok": False, "texto": f}
        hasta, dicho = f[0], i18n.t("para {0}").format(f[1])
    previa = _instante(t.get("snoozeUntil"))
    previa_iso = _iso(previa) if previa and previa > ahora else None
    for _ in range(2):
        try:
            doc = bandeja.posponer(store, tid, if_version=version, hasta=hasta, ahora=ahora)
            break
        except VersionConflict:
            actual = store.get("tasks", tid)
            if actual is None:
                return {"ok": False, "texto": "Esa tarea ya no existe."}
            version = actual["version"]
    else:
        return {"ok": False, "texto": "La tarea se estaba cambiando a la vez: dímelo otra vez."}
    return {
        "ok": True,
        "hecho": True,
        "key": None,
        "id": tid,
        "version": doc["version"],
        "deshacer": {
            "url": "/api/llamada/live/tarea",
            "body": {"accion": "posponer", "id": tid, "hasta": previa_iso},
        },
        "texto": i18n.t("Hecho: «{0}», pospuesta {1}. Di «deshaz» y vuelve.").format(
            titulo_voz(t.get("title"), 60), dicho
        ),
    }


# --- recuperar lo apartado del Mazo (c1) --------------------------------------------------------


def apartadas(store: Store, ahora: datetime) -> list[dict[str, Any]]:
    """Lo que la persona apartó del Mazo y se puede recuperar, lo último primero: lo dejado «para
    luego» (aún aplazado) y lo descartado de una conversación o de una imagen. Las preguntas de
    tarea descartadas pasan al equipo y no vuelven (`bandeja.descartar_tarea`)."""
    limite = ahora - timedelta(days=DECIDIDAS_DIAS)
    estados = {d["id"]: d["data"] for d in store.list(bandeja.MAZO)}
    out: list[dict[str, Any]] = []
    sueltas, elecciones = bandeja.repartir_opciones(
        bandeja.ensenado_por_juzgar(store, None, ahora), ahora
    )
    candidatas: list[dict[str, Any]] = [
        *(
            {**p, "tipo": "chat"}
            for p in (*elecciones, *bandeja.preguntas_chat(store, None, ahora))
        ),
        *({**v, "tipo": "imagen", "title": v.get("titulo") or v.get("title")} for v in sueltas),
    ]
    for it in candidatas:
        e = estados.get(it["key"])
        if not e:
            continue
        at = _instante(e.get("at"))
        if at is None or at < limite:
            continue
        if e.get("estado") == "pospuesta":
            hasta = _instante(e.get("hasta"))
            if hasta is None or hasta <= ahora:
                continue  # ya volvió sola
            out.append(_fila(it, "pospuesta", at, hasta))
        elif e.get("estado") == "descartada":
            out.append(_fila(it, "descartada", at, None))
    for doc in store.list("tasks"):
        t = doc["data"]
        q = _dic(t.get("question"))
        hasta = _instante(t.get("snoozeUntil"))
        if (
            t.get("status") == "blocked-question"
            and q.get("to") == "yo"
            and not q.get("answer")
            and hasta is not None
            and hasta > ahora
        ):
            at = _instante(_dic(t.get("lastAction")).get("at")) or _instante(t.get("updatedAt"))
            if at is not None and at >= limite:
                tarea_it: dict[str, Any] = dict(bandeja._item(doc))
                out.append(_fila({**tarea_it, "tipo": "pregunta"}, "pospuesta", at, hasta))
    return sorted(out, key=lambda f: f["at"], reverse=True)


def _fila(it: dict[str, Any], estado: str, at: datetime, hasta: datetime | None) -> dict[str, Any]:
    return {
        "key": it["key"],
        "titulo": plantillas.sin_codigos(str(it.get("title") or it["key"])),
        "tipo": it["tipo"],
        "id": it.get("id"),
        "scope": str(it.get("scope") or ""),
        "estado": estado,
        "at": at,
        "hasta": hasta,
    }


def volver(store: Store, body: dict[str, Any], ahora: datetime) -> dict[str, Any]:
    """«Vuelve a la que dejé para luego / descarté» (con palabras de su título si quiere una
    concreta): la tarjeta recupera su sitio en el Mazo y se puede deshacer."""
    todas = apartadas(store, ahora)
    pide = _plano(body.get("estado") or "")
    if pide in ("pospuesta", "pospuestas", "luego", "mas_tarde"):
        todas = [f for f in todas if f["estado"] == "pospuesta"]
    elif pide in ("descartada", "descartadas"):
        todas = [f for f in todas if f["estado"] == "descartada"]
    if not todas:
        return {
            "ok": False,
            "texto": (
                "No hay nada apartado que recuperar. "
                "Lo descartado de una tarea pasa al equipo y no vuelve."
            ),
        }
    ref = str(body.get("ref") or "").strip()
    if ref:
        idx = mazo_voz.coincidencias([f["titulo"] for f in todas], ref)
        if not idx:
            return {"ok": False, "texto": plantillas.carta_no_encontrada(ref)}
        if len(idx) > 1:
            return {
                "ok": False,
                "texto": plantillas.cartas_parecidas([todas[i]["titulo"] for i in idx]),
            }
        elegida = todas[idx[0]]
    else:
        elegida = todas[0]  # la última que apartó
    try:
        deshacer, key = _recuperar(store, elegida, ahora)
    except (KeyError, VersionConflict):
        return {"ok": False, "texto": "Esa tarjeta ya cambió: dime otra vez cuál recuperas."}
    quedan = len(todas) - 1
    otras = ""
    if quedan and not ref:
        mas = "Hay {0} apartada más." if quedan == 1 else "Hay {0} apartadas más."
        otras = " " + i18n.t(mas).format(quedan)
    verbo = i18n.t("dejada para luego" if elegida["estado"] == "pospuesta" else "descartada")
    return {
        "ok": True,
        "hecho": True,
        "key": key,
        "deshacer": deshacer,
        "texto": i18n.t(
            "Recuperada «{0}», la tenías {1}. Ya está en el Feed; di «deshaz» y vuelve a apartarse."
        ).format(corto(elegida["titulo"], 70), verbo)
        + otras,
    }


def _recuperar(store: Store, f: dict[str, Any], ahora: datetime) -> tuple[dict[str, Any], str]:
    """Devuelve la tarjeta al Mazo, la orden que la aparta otra vez (el «deshaz») y su clave de
    ahora: la de una pregunta de tarea cambia al escribirla (`bandeja._item`)."""
    if f["tipo"] == "pregunta":
        doc = store.get("tasks", str(f["id"]))
        if doc is None:
            raise KeyError(f["id"])
        nuevo = bandeja.posponer(
            store, doc["id"], if_version=doc["version"], hasta=None, ahora=ahora
        )
        orden = {
            "url": f"/api/tareas/{doc['id']}/posponer",
            "body": {
                "if_version": nuevo["version"],
                "hasta": _iso(f["hasta"]) if f["hasta"] else None,
            },
        }
        return orden, str(bandeja._item(nuevo)["key"])
    if not bandeja.restaurar(store, f["key"]):
        raise KeyError(f["key"])
    if f["estado"] == "pospuesta":
        orden = {
            "url": "/api/mazo/posponer",
            "body": {"key": f["key"], "hasta": _iso(f["hasta"] or ahora + timedelta(hours=1))},
        }
        return orden, str(f["key"])
    return {"url": "/api/mazo/descartar", "body": {"key": f["key"]}}, str(f["key"])
