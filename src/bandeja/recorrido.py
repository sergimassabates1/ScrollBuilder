"""El «recorrido»: un proceso entero contado con las capturas de sus pasos.

Es la tercera fuente de `mostrar` (además de `ruta` y `url`): Claude pasa los pasos y sus capturas
y aquí sale un HTML autocontenido (imágenes y letra dentro, sin red ni JavaScript) que se guarda
como un visual `html` normal. Las primeras capturas se guardan además como visuales de imagen: son
la portada de su carta, y por sí solas no salen en ningún sitio.
"""

from __future__ import annotations

import base64
import os
import struct
import uuid
from functools import lru_cache
from html import escape
from pathlib import Path
from typing import Any

from bandeja import i18n, visuales
from bandeja.visuales import VisualInvalido, _una_linea

PARTES_MAX = 6
PASOS_POR_PARTE = 12
PASOS_MAX = 30
COLUMNAS = (2, 4)
FILAS_MAX = 8
PUNTOS_MAX = 5
PORTADA = 4  # las primeras capturas, para la tira de la carta
TITULO_MAX = 60
NOTA_MAX = 140
CELDA_MAX = 90
# Una captura más alargada que esto (una página entera) se recorta en la rejilla y, al abrirla, se
# recorre con scroll.
ALTO_MAX = 2.2
# La letra, los estilos y el texto, además de las imágenes.
_MARGEN = 512 * 1024
_FUENTES = Path(__file__).with_name("web") / "fonts"


def _objeto(valor: Any, donde: str) -> dict[str, Any]:
    if not isinstance(valor, dict):
        raise VisualInvalido(i18n.t("`{0}` debe ser un objeto").format(donde))
    return valor


def _lista(valor: Any, donde: str, minimo: int, maximo: int) -> list[Any]:
    if not isinstance(valor, list) or not minimo <= len(valor) <= maximo:
        raise VisualInvalido(
            i18n.t("`{0}` debe ser una lista de {1} a {2}").format(donde, minimo, maximo)
        )
    return valor


def _textos(valor: Any, donde: str, minimo: int, maximo: int, largo: int) -> list[str]:
    return [
        _una_linea(x, f"{donde}[{i}]", largo, obligatorio=False)
        for i, x in enumerate(_lista(valor, donde, minimo, maximo))
    ]


def validar(valor: Any) -> dict[str, Any]:
    """El recorrido normalizado, o `VisualInvalido` diciendo qué corregir. Los ficheros de las
    capturas se comprueban al guardar."""
    datos = _objeto(valor, "recorrido")
    partes = []
    for i, cruda in enumerate(_lista(datos.get("partes"), "recorrido.partes", 1, PARTES_MAX)):
        donde = f"recorrido.partes[{i}]"
        parte = _objeto(cruda, donde)
        pasos = []
        for j, p in enumerate(
            _lista(parte.get("pasos"), f"{donde}.pasos", 1, PASOS_POR_PARTE),
        ):
            aqui = f"{donde}.pasos[{j}]"
            paso = _objeto(p, aqui)
            imagen = paso.get("imagen")
            if not isinstance(imagen, str) or not imagen.strip():
                raise VisualInvalido(i18n.t("`{0}` debe ser un texto").format(f"{aqui}.imagen"))
            pasos.append(
                {
                    "imagen": imagen.strip(),
                    "titulo": _una_linea(
                        paso.get("titulo"), f"{aqui}.titulo", TITULO_MAX, obligatorio=True
                    ),
                    "nota": _una_linea(
                        paso.get("nota"), f"{aqui}.nota", NOTA_MAX, obligatorio=False
                    ),
                }
            )
        partes.append(
            {
                "titulo": _una_linea(
                    parte.get("titulo"), f"{donde}.titulo", TITULO_MAX, obligatorio=True
                ),
                "nota": _una_linea(parte.get("nota"), f"{donde}.nota", NOTA_MAX, obligatorio=False),
                "pasos": pasos,
            }
        )
    total = sum(len(p["pasos"]) for p in partes)
    if total > PASOS_MAX:
        raise VisualInvalido(
            i18n.t("el recorrido tiene {0} pasos y el máximo es {1}: deja los que importan").format(
                total, PASOS_MAX
            )
        )
    out: dict[str, Any] = {"partes": partes}
    if datos.get("resumen") is not None:
        resumen = _objeto(datos["resumen"], "recorrido.resumen")
        columnas = _textos(
            resumen.get("columnas"), "recorrido.resumen.columnas", *COLUMNAS, CELDA_MAX
        )
        filas = [
            _textos(f, f"recorrido.resumen.filas[{i}]", len(columnas), len(columnas), CELDA_MAX)
            for i, f in enumerate(
                _lista(resumen.get("filas"), "recorrido.resumen.filas", 1, FILAS_MAX)
            )
        ]
        out["resumen"] = {"columnas": columnas, "filas": filas}
    if datos.get("cierre") is not None:
        cierre = _objeto(datos["cierre"], "recorrido.cierre")
        out["cierre"] = {
            "titulo": _una_linea(
                cierre.get("titulo"), "recorrido.cierre.titulo", TITULO_MAX, obligatorio=True
            ),
            "puntos": _textos(
                cierre.get("puntos"), "recorrido.cierre.puntos", 1, PUNTOS_MAX, NOTA_MAX
            ),
        }
    return out


def medidas(datos: bytes) -> tuple[int, int] | None:
    """Ancho y alto de un PNG, JPEG, GIF o WEBP leyendo su cabecera; None si no se entiende."""
    w = h = 0
    try:
        if datos.startswith(b"\x89PNG\r\n\x1a\n") and datos[12:16] == b"IHDR":
            w, h = struct.unpack(">II", datos[16:24])
        elif datos[:6] in (b"GIF87a", b"GIF89a"):
            w, h = struct.unpack("<HH", datos[6:10])
        elif datos[:4] == b"RIFF" and datos[8:12] == b"WEBP":
            trozo = datos[12:16]
            if trozo == b"VP8 ":
                w, h = (n & 0x3FFF for n in struct.unpack("<HH", datos[26:30]))
            elif trozo == b"VP8L":
                bits = int.from_bytes(datos[21:25], "little")
                w, h = (bits & 0x3FFF) + 1, ((bits >> 14) & 0x3FFF) + 1
            elif trozo == b"VP8X":
                w = int.from_bytes(datos[24:27], "little") + 1
                h = int.from_bytes(datos[27:30], "little") + 1
        elif datos.startswith(b"\xff\xd8"):
            i = 2
            while i + 9 <= len(datos) and datos[i] == 0xFF:
                marca = datos[i + 1]
                if 0xC0 <= marca <= 0xCF and marca not in (0xC4, 0xC8, 0xCC):
                    h, w = struct.unpack(">HH", datos[i + 5 : i + 9])
                    break
                i += 1 if marca == 0xFF else 2 + int.from_bytes(datos[i + 2 : i + 4], "big")
    except struct.error:
        return None
    return (w, h) if w > 0 and h > 0 else None


def _leer(vis: visuales.Visuales, ruta: str, cwd: Path | None) -> tuple[Path, str, bytes]:
    """Una captura, con las mismas comprobaciones que `ruta`: `(fichero real, tipo, contenido)`."""
    real = vis.fichero(ruta, cwd)
    tipo, clase = visuales.TIPOS[real.suffix[1:].lower()]
    if clase != "imagen" or tipo == "image/svg+xml":
        raise VisualInvalido(
            i18n.t("cada paso lleva una captura png, jpg, gif o webp: {0}").format(ruta)
        )
    with os.fdopen(visuales._abrir(real, vis.raices), "rb") as f:
        return real, tipo, f.read(visuales.TAMANO_MAX + 1)


@lru_cache(maxsize=1)
def _letra() -> str:
    """La Inter de la app, dentro del documento (si no está, la del sistema)."""
    caras = []
    for nombre, rango in (
        ("inter-latin", "U+0000-00FF,U+2000-206F,U+20AC,U+2191-2193"),
        ("inter-latin-ext", "U+0100-02BA,U+1E00-1E9F"),
    ):
        try:
            datos = (_FUENTES / f"{nombre}.woff2").read_bytes()
        except OSError:
            continue
        b64 = base64.b64encode(datos).decode()
        caras.append(
            '@font-face{font-family:"Inter";font-weight:200 600;'
            f"src:url(data:font/woff2;base64,{b64}) format('woff2');unicode-range:{rango}}}"
        )
    return "".join(caras)


# Los colores son los de la app (DESIGN.md §3). Una captura se abre en grande con `<details>`: su
# `<summary>` pasa a ocupar la pantalla. Sin `:target`, que dejaría entradas en el historial y
# rompería el «atrás» del visor.
_CSS = """
:root{color-scheme:light dark;--bg:#f7f7f9;--panel:#fff;--line:#e4e5ea;--text:#1c1d21;\
--muted:#6c7079}
@media (prefers-color-scheme:dark){:root{--bg:#0f1012;--panel:#16171a;--line:#25272c;\
--text:#e7e8eb;--muted:#8d929b}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);overflow-wrap:anywhere;\
font:14px/1.45 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:1180px;margin:auto;padding:24px 16px 40px}
h1{font-size:28px;line-height:1.15;font-weight:600;letter-spacing:-.02em;margin:0 0 16px}
h2{font-size:20px;font-weight:600;letter-spacing:-.01em;margin:40px 0 4px}
p{margin:0;color:var(--muted)}
h1+p{margin:-8px 0 16px}
table{width:100%;border-collapse:separate;border-spacing:0;background:var(--panel);\
border:1px solid var(--line);border-radius:16px;overflow:hidden}
th,td{text-align:left;vertical-align:top;padding:8px 16px;border-bottom:1px solid var(--line)}
tr:last-child td{border-bottom:0}
th{font-size:12px;font-weight:500;color:var(--muted)}
td:first-child{font-weight:600}
.g{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:16px;align-items:start;\
margin-top:16px}
figure{margin:0;min-width:0}
.v{grid-column:span 3}
.a{grid-column:span 4}
.c{width:100%}
details,summary{display:block;width:100%;height:100%}
summary{list-style:none;cursor:zoom-in}
summary::-webkit-details-marker{display:none}
summary img{display:block;width:100%;height:100%;object-fit:cover;object-position:top;\
border:1px solid var(--line);border-radius:8px;background:var(--panel)}
details[open] summary{position:fixed;inset:0;z-index:2;display:flex;width:auto;height:auto;\
overflow:auto;padding:16px;background:rgba(8,9,11,.96);cursor:zoom-out}
details[open] summary img{margin:auto;flex:none;width:auto;height:auto;max-width:100%;\
max-height:calc(100vh - 32px);object-fit:contain;border:0;border-radius:0}
details.largo[open] summary img{max-height:none}
details[open] summary::after{content:"\\00d7";position:fixed;top:8px;right:8px;width:44px;\
height:44px;border-radius:50%;background:var(--panel);color:var(--text);\
font-size:28px;line-height:42px;text-align:center}
figcaption{padding:8px 2px 0;color:var(--muted)}
figcaption b{display:block;font-weight:600;color:var(--text)}
ul{margin:8px 0 0;padding-left:20px}
li{margin:8px 0}
@media (max-width:700px){.v{grid-column:span 6}.a{grid-column:span 12}
th,td{padding:8px}table{font-size:12px}}
"""


def _p(texto: str) -> str:
    return f"<p>{escape(texto)}</p>" if texto else ""


def _figura(n: int, paso: dict[str, str], tipo: str, datos: bytes, wh: tuple[int, int]) -> str:
    ancho, alto = wh
    clases = "v" if alto > ancho else "a"
    largo = alto > ancho * ALTO_MAX
    proporcion = f"{ancho}/{min(alto, round(ancho * ALTO_MAX))}"
    titulo = escape(paso["titulo"])
    nota = escape(paso["nota"])
    etiqueta = escape(i18n.t("Ver en grande: {0}").format(paso["titulo"]))
    return (
        f'<figure class="{clases}"><div class="c" style="aspect-ratio:{proporcion}">'
        f'<details{' class="largo"' if largo else ""}><summary aria-label="{etiqueta}">'
        f'<img src="data:{tipo};base64,{base64.b64encode(datos).decode()}" alt="{titulo}">'
        f"</summary></details></div><figcaption><b>{n}. {titulo}</b>{nota}</figcaption></figure>"
    )


def documento(
    titulo: str, nota: str, recorrido: dict[str, Any], capturas: list[tuple[str, bytes, str]]
) -> str:
    """El HTML. `capturas`: `(tipo MIME, contenido, origen)` de cada paso, en orden."""
    partes = [f"<h1>{escape(titulo)}</h1>", _p(nota)]
    if resumen := recorrido.get("resumen"):
        cabeza = "".join(f"<th>{escape(c)}</th>" for c in resumen["columnas"])
        filas = "".join(
            "<tr>" + "".join(f"<td>{escape(c)}</td>" for c in f) + "</tr>" for f in resumen["filas"]
        )
        partes.append(f"<table><tr>{cabeza}</tr>{filas}</table>")
    k = 0
    for parte in recorrido["partes"]:
        figuras = []
        for n, paso in enumerate(parte["pasos"], 1):
            tipo, datos, origen = capturas[k]
            k += 1
            wh = medidas(datos)
            assert wh is not None  # `guardar` ya lo ha comprobado
            if origen == visuales.ORIGEN_GENERADA:  # quien lo lee sabe que no es una captura
                extra = i18n.t("Imagen generada.")
                paso = {**paso, "nota": f"{extra} {paso['nota']}".strip()}
            figuras.append(_figura(n, paso, tipo, datos, wh))
        partes.append(
            f"<section><h2>{escape(parte['titulo'])}</h2>{_p(parte['nota'])}"
            f'<div class="g">{"".join(figuras)}</div></section>'
        )
    if cierre := recorrido.get("cierre"):
        puntos = "".join(f"<li>{escape(x)}</li>" for x in cierre["puntos"])
        partes.append(f"<h2>{escape(cierre['titulo'])}</h2><ul>{puntos}</ul>")
    return (
        f'<!doctype html><html lang="{i18n.idioma()}"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(titulo)}</title><style>{_letra()}{_CSS}</style></head>"
        f"<body><main>{''.join(partes)}</main></body></html>"
    )


def guardar(vis: visuales.Visuales, v: dict[str, Any], cwd: Path | None) -> dict[str, Any]:
    """Comprueba todas las capturas, guarda el HTML y las capturas de portada y devuelve lo que ve
    la web. Si una captura no vale, no se guarda nada."""
    recorrido = v["recorrido"]
    pasos = [p for parte in recorrido["partes"] for p in parte["pasos"]]
    leidas: list[tuple[Path, str, bytes, str]] = []
    peso = _MARGEN
    for paso in pasos:
        real, tipo, datos = _leer(vis, paso["imagen"], cwd)
        peso += 4 * ((len(datos) + 2) // 3)  # lo que ocupa en base64
        if peso > visuales.TAMANO_MAX:
            tope = (visuales.TAMANO_MAX - _MARGEN) * 3 // 4 // (1024 * 1024)
            raise VisualInvalido(
                i18n.t(
                    "las capturas del recorrido pasan de {0} MB en total: redúcelas (menos "
                    "tamaño o jpg/webp)"
                ).format(tope)
            )
        if medidas(datos) is None:
            raise VisualInvalido(
                i18n.t("no es una imagen que se pueda leer: {0}").format(real.name)
            )
        origen = (
            visuales.ORIGEN_GENERADA if visuales._origen_generada(real) else v.get("origen", "")
        )
        leidas.append((real, tipo, datos, origen))
    html = documento(
        v["titulo"], v["nota"], recorrido, [(t, d, o) for _, t, d, o in leidas]
    ).encode()

    vis.carpeta.mkdir(parents=True, exist_ok=True, mode=0o700)
    borrador = vis.carpeta / f"{uuid.uuid4().hex}.html"
    fd = os.open(borrador, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(html)
        meta = vis.guardar_fichero(borrador, v["titulo"], v["nota"], de_confianza=True)
    finally:
        borrador.unlink(missing_ok=True)
    portada = [
        vis.guardar_fichero(real, paso["titulo"], "", origen=origen or None)["id"]
        for (real, _, _, origen), paso in zip(leidas[:PORTADA], pasos, strict=False)
    ]
    ficha = {"pasos": len(pasos), "partes": len(recorrido["partes"]), "capturas": portada}
    cambios: dict[str, Any] = {"nombre": "recorrido.html", "recorrido": ficha}
    if all(o == visuales.ORIGEN_GENERADA for *_, o in leidas):  # un concepto no es una prueba
        cambios["origen"] = visuales.ORIGEN_GENERADA
    return vis.anotar(meta["id"], cambios)
