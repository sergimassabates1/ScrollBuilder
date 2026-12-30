"""La marca y el calendario de un proyecto, leídos de lo que guarda el plugin «Lanza tu Marca».

Solo lee: no escribe en los datos del plugin. Una marca es de un proyecto si lo dice (`proyecto`);
la que no dice ninguno, si se llama como él. Lo que Claude ha entregado y el plugin aún no ha
sumado (nadie lo ha abierto) se suma aquí igual que lo hace su pantalla, sin guardarlo."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Any
from urllib.parse import quote

from bandeja.plugins import ErrorPlugin, Plugins

PLUGIN = "lanza-tu-marca"
PUBLICACIONES_MAX = 200
TEXTO_MAX = 2200
_LISTAS = ("piezas", "publicaciones", "focos")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_FECHA = re.compile(r"\d{4}-\d\d-\d\d")
_HORA = re.compile(r"\d\d:\d\d")


def _obj(x: Any) -> dict[str, Any]:
    return x if isinstance(x, dict) else {}


def _lista(x: Any) -> list[dict[str, Any]]:
    return [y for y in x if isinstance(y, dict)] if isinstance(x, list) else []


def _texto(x: Any, tope: int = TEXTO_MAX) -> str:
    return x.strip()[:tope] if isinstance(x, str) else ""


def _frases(x: Any) -> list[str]:
    return [t for y in x if (t := _texto(y, 200))] if isinstance(x, list) else []


def _con_id(x: Any) -> list[dict[str, Any]]:
    """Los que traen un `id` de texto: con otra cosa no se puede ordenar ni casar."""
    return [dict(y) for y in _lista(x) if isinstance(y.get("id"), str) and y["id"]]


def _entero(x: Any) -> str:
    """Un nombre sin tildes, mayúsculas ni signos, para comparar."""
    plano = unicodedata.normalize("NFD", str(x or ""))
    plano = "".join(c for c in plano if not unicodedata.combining(c)).lower()
    return re.sub(r"[^a-z0-9]+", "-", plano).strip("-")


def _slug(x: Any) -> str:
    """El mismo identificador que hace el plugin con el nombre de una marca."""
    return _entero(x)[:24].rstrip("-")


def _una(d: Mapping[str, Any]) -> dict[str, Any]:
    marca = dict(_obj(d.get("marca")))
    return {
        "id": _slug(d.get("id") or marca.get("nombre")) or "marca",
        "marca": marca,
        **{clave: _con_id(d.get(clave)) for clave in _LISTAS},
    }


def _sumar(marcas: list[dict[str, Any]], entrega: Mapping[str, Any]) -> None:
    if entrega.get("para"):
        para = _slug(entrega["para"])
        suya = next((m for m in marcas if m["id"] == para), None)
        if suya is None:
            suya = _una({"id": para})
            marcas.append(suya)
    else:
        if not marcas:
            marcas.append(_una({"marca": {"nombre": _obj(entrega.get("marca")).get("nombre")}}))
        suya = marcas[0]
    quitar = _obj(entrega.get("quitar"))
    for clave, valor in _obj(entrega.get("marca")).items():
        if clave in ("logos", "visuales") and isinstance(valor, list):
            # Lo que la persona subió solo sale con `quitar`, como en la pantalla del plugin.
            nuevos = [x.get("medio") for x in _lista(valor)]
            valor = [*valor] + [
                x
                for x in _lista(suya["marca"].get(clave))
                if x.get("subida") and x.get("medio") not in nuevos
            ]
        if clave != "redes":
            suya["marca"][clave] = valor
    for clave in ("logos", "visuales"):
        fuera = quitar.get(clave)
        if isinstance(fuera, list):
            suya["marca"][clave] = [
                x for x in _lista(suya["marca"].get(clave)) if x.get("medio") not in fuera
            ]
    for clave in _LISTAS:
        por_id = {x["id"]: x for x in suya[clave]}
        for x in _con_id(entrega.get(clave)):
            por_id[x["id"]] = {**por_id.get(x["id"], {}), **x}
        fuera = quitar.get(clave)
        fuera = fuera if isinstance(fuera, list) else []
        suya[clave] = [x for i, x in por_id.items() if i not in fuera]


def _marcas(crudo: Mapping[str, Any]) -> list[dict[str, Any]]:
    guardado = _obj(crudo.get("guardado"))
    if isinstance(guardado.get("marcas"), list):
        marcas = [_una(m) for m in _con_id(guardado["marcas"])]
    else:  # hasta la 1.0, una sola marca y sin lista
        sola = _una(guardado)
        marcas = [sola] if sola["marca"] or any(sola[c] for c in _LISTAS) else []
    visto = str(guardado.get("visto") or "")
    nuevas = [
        e
        for e in _lista(crudo.get("entregas"))
        if e.get("via") != "chat" and str(e.get("cuando") or "") > visto
    ]
    for e in sorted(nuevas, key=lambda e: str(e.get("cuando"))):
        _sumar(marcas, _obj(e.get("datos")))
    return marcas


def _de_proyecto(marca: Mapping[str, Any], sid: str, nombre: str) -> bool:
    proyecto = marca["marca"].get("proyecto")
    if proyecto:
        return bool(proyecto == sid)
    # Por el nombre entero: dos que empiezan igual no son el mismo.
    como = _entero(marca["marca"].get("nombre")) or marca["id"]
    return como in {_entero(sid), _entero(nombre)}


def _guia(marcas: list[dict[str, Any]], url: Any) -> dict[str, Any]:
    """La guía de la primera de sus marcas."""
    m = marcas[0]["marca"]
    logos = [
        {"nombre": _texto(x.get("nombre"), 80), "url": u, "fondo": x.get("fondo")}
        for x in _lista(m.get("logos"))
        if (u := url(x.get("medio")))
    ]
    principal = url(m.get("logo"))
    if principal:
        logos.sort(key=lambda x: x["url"] != principal)
        if not logos or logos[0]["url"] != principal:
            logos.insert(0, {"nombre": "", "url": principal, "fondo": None})
    for x in logos:
        if not (isinstance(x["fondo"], str) and _HEX.fullmatch(x["fondo"])):
            x["fondo"] = None
    personajes = []
    for x in _lista(m.get("personajes")):
        if nombre := _texto(x.get("nombre"), 80):
            poses = (url(p.get("medio")) for p in _lista(x.get("poses")))
            personajes.append(
                {
                    "nombre": nombre,
                    "descripcion": _texto(x.get("descripcion")),
                    "reglas": _frases(x.get("reglas")),
                    "url": next((p for p in poses if p), None),
                }
            )
    voz = _obj(m.get("voz"))
    return {
        "nombre": _texto(m.get("nombre"), 80),
        "lema": _texto(m.get("lema"), 200),
        "descripcion": _texto(m.get("descripcion")),
        "logos": logos,
        "colores": [
            {"hex": h, "nombre": _texto(x.get("nombre"), 60), "uso": _texto(x.get("uso"), 120)}
            for x in _lista(m.get("colores"))
            if isinstance(h := x.get("hex"), str) and _HEX.fullmatch(h)
        ],
        "tipografias": [
            {
                "nombre": _texto(x.get("nombre"), 60),
                "uso": _texto(x.get("uso"), 120),
                "url": url(x.get("muestra")),
            }
            for x in _lista(m.get("tipografias"))
            if _texto(x.get("nombre"))
        ],
        "personajes": personajes,
        "visuales": [
            {"titulo": _texto(x.get("titulo"), 80), "url": u}
            for x in _lista(m.get("visuales"))
            if (u := url(x.get("medio")))
        ],
        "voz": {clave: _frases(voz.get(clave)) for clave in ("si", "no")},
    }


def _calendario(marcas: list[dict[str, Any]], url: Any) -> list[dict[str, Any]]:
    """Sin la red de cada una: esta vista no enseña redes sociales."""
    out: list[dict[str, Any]] = []
    for m in marcas:
        piezas = {p["id"]: p for p in m["piezas"]}
        for p in m["publicaciones"]:
            de = p.get("pieza")
            pieza = piezas.get(de, {}) if isinstance(de, str) else {}
            texto = _texto(p.get("texto"))
            fecha, hora = str(p.get("fecha") or ""), str(p.get("hora") or "")
            estado = p.get("estado")
            imagen = url(pieza.get("poster")) or url(p.get("imagen"))
            video = url(pieza.get("medio"))
            if video and str(pieza.get("medio")).endswith((".png", ".jpg", ".webp")):
                imagen, video = imagen or video, None
            out.append(
                {
                    "id": f"{m['id']}/{p['id']}",
                    "titulo": _texto(p.get("titulo") or pieza.get("titulo"), 90) or texto[:90],
                    "texto": texto,
                    "fecha": fecha if _FECHA.fullmatch(fecha) else "",
                    "hora": hora if _HORA.fullmatch(hora) else "",
                    "estado": estado if estado in ("listo", "publicado") else "borrador",
                    "imagen": imagen,
                    "video": video,
                }
            )
    out.sort(key=lambda p: (p["fecha"] or "9999", p["hora"], p["id"]))
    return out[-PUBLICACIONES_MAX:]


def leer(plugins: Plugins, sid: str, nombre: str) -> dict[str, Any]:
    """`instalado`, la guía de su marca (o None) y su calendario."""
    try:
        crudo = plugins.datos(PLUGIN)
        sello, medios = plugins.medios(PLUGIN)
    except (ErrorPlugin, OSError, ValueError):
        return {"instalado": False, "guia": None, "calendario": []}

    def url(medio: Any) -> str | None:
        if not isinstance(medio, str) or medio not in medios:
            return None
        return f"/api/plugins/{PLUGIN}/medios/{quote(medio)}?sello={sello}&v={medios[medio]}"

    suyas = [m for m in _marcas(crudo) if _de_proyecto(m, sid, nombre)]
    return {
        "instalado": True,
        "guia": _guia(suyas, url) if suyas else None,
        "calendario": _calendario(suyas, url),
    }
