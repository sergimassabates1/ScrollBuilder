"""Las webs privadas: `/w/<proyecto>/`, en el Scroll Builder de la persona y solo con su sesión.

Los ficheros no salen del equipo: publicar guarda la copia y se sirve desde aquí.

Una web corre **aislada** (`sandbox`, origen opaco): no lee la sesión ni la API. Por eso mismo el
navegador no manda la sesión cuando ella pide sus ficheros, así que cada página sale **entera en
una sola respuesta**, con sus estilos, scripts, imágenes y letras dentro (`data:`). Esa respuesta la
pide `/w/<proyecto>/` (nuestra página), que sí lleva la sesión y sirve igual por el acceso de fuera.

Límite: lo que la web pida **mientras corre** (`fetch` de un fichero suyo, `import` entre módulos,
formularios) no funciona.
"""

from __future__ import annotations

import base64
import mimetypes
import posixpath
import re
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

TOPE = 40 * 1024 * 1024  # una página con todo dentro; más no abre bien en un móvil

# No se carga nada de fuera (las letras y librerías van en la carpeta) ni hay `fetch`. No es un
# muro contra una web hecha para filtrar: el navegador no deja cortar WebRTC con CSP (Chromium
# ignora `webrtc 'block'`), así que un script suyo podría mandar fuera lo que la propia web lleva.
# Lo que no puede es leer la sesión ni la API.
CSP_PAGINA = (
    "sandbox allow-scripts; default-src 'none'; script-src 'unsafe-inline' data: blob:; "
    "style-src 'unsafe-inline' data:; img-src data: blob:; media-src data: blob:; font-src data:; "
    "connect-src 'none'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'"
)
# Que ningún intermediario guarde nada: ni la caché del acceso de fuera.
CABECERAS = {
    "Cache-Control": "private, no-store",
    "CDN-Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Resource-Policy": "same-origin",
}
_TIPOS = {
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".json": "application/json",
}
_URL_CSS = re.compile(r"""url\(\s*(?:"([^"]*)"|'([^']*)'|([^()"'\s]+))\s*\)""", re.I)
_IMPORT_CSS = re.compile(r"""@import\s+(?:"([^"]+)"|'([^']+)')""", re.I)
# (etiqueta, atributo) que cargan un fichero.
_CARGAN = {
    ("img", "src"),
    ("script", "src"),
    ("source", "src"),
    ("video", "src"),
    ("video", "poster"),
    ("audio", "src"),
    ("track", "src"),
    ("input", "src"),
    ("image", "href"),
    ("image", "xlink:href"),
}

# Va al principio de cada página. `localStorage` no existe en un origen opaco y sin él muchas webs
# se paran; y los enlaces los abre nuestra página, que es la que tiene la sesión.
_PUENTE = """<script>(function(){
["localStorage","sessionStorage"].forEach(function(n){try{window[n].length}catch(e){var m={};
Object.defineProperty(window,n,{value:{getItem:function(k){return k in m?m[k]:null},
setItem:function(k,v){m[k]=String(v)},removeItem:function(k){delete m[k]},clear:function(){m={}},
key:function(i){return Object.keys(m)[i]||null},get length(){return Object.keys(m).length}}})}});
var AQUI=%s,BASE="https://web.invalid/";
function decir(d){parent.postMessage(d,"*")}
addEventListener("click",function(e){
var a=e.target.closest&&e.target.closest("a[href],area[href]");if(!a||e.defaultPrevented)return;
var h=a.getAttribute("href");if(!h)return;
if(h.charAt(0)==="#"){e.preventDefault();var t=document.getElementById(h.slice(1));
if(t)t.scrollIntoView();else scrollTo(0,0);return}
var u;try{u=new URL(h,BASE+AQUI)}catch(x){return}
e.preventDefault();
if(u.origin+"/"===BASE)decir({sb:"ir",ruta:u.pathname.slice(1),ancla:u.hash});
else decir({sb:"fuera",url:u.href})});
addEventListener("DOMContentLoaded",function(){decir({sb:"titulo",titulo:document.title});
var t=location.hash&&document.getElementById(location.hash.slice(1));if(t)t.scrollIntoView()});
})()</script>"""


class Demasiado(Exception):
    """La página con todo dentro pasa de `TOPE`."""


def pagina_de(carpeta: Path, ruta: str) -> str | None:
    """La página HTML que responde a `ruta` (`""`, `blog/`, `sobre`…), relativa a la carpeta."""
    ruta = ruta.strip("/")
    for candidata in (ruta, f"{ruta}.html", posixpath.join(ruta, "index.html")):
        if candidata.lower().endswith((".html", ".htm")) and _fichero(carpeta, candidata):
            return candidata
    return None


def _fichero(carpeta: Path, rel: str) -> Path | None:
    try:
        fichero = (carpeta / rel).resolve()
        if not fichero.is_file() or not fichero.is_relative_to(carpeta.resolve()):
            return None
    except (OSError, ValueError):
        return None
    return fichero


class _Caja:
    """Los ficheros de la web convertidos en `data:`, con la cuenta de lo que van ocupando."""

    def __init__(self, carpeta: Path) -> None:
        self.carpeta = carpeta
        self.puesto = 0
        self.hechos: dict[str, str] = {}

    def _contar(self, n: int) -> None:
        self.puesto += n
        if self.puesto > TOPE:
            raise Demasiado

    def rel(self, ref: str, desde: str) -> str | None:
        """El fichero de la web que nombra `ref`; `None` si es de fuera, `data:` o no está."""
        try:
            partes = urlsplit(ref.strip())
        except ValueError:
            return None
        if partes.scheme or partes.netloc or not partes.path:
            return None
        camino = unquote(partes.path)
        base = "" if camino.startswith("/") else posixpath.dirname(desde)
        rel = posixpath.normpath(posixpath.join(base, camino.lstrip("/")))
        return rel if rel != ".." and not rel.startswith("../") else None

    def data(self, ref: str, desde: str, vistos: frozenset[str] = frozenset()) -> str:
        """`ref` con su contenido dentro, o tal cual si no es un fichero de la web."""
        rel = self.rel(ref, desde)
        fichero = _fichero(self.carpeta, rel) if rel else None
        # `vistos`: los CSS que ya se están metiendo, para no dar vueltas ni bajar sin fin.
        if rel is None or fichero is None or rel in vistos or len(vistos) > 8:
            return ref
        hecho = self.hechos.get(rel)
        if hecho is None:
            tipo = _TIPOS.get(fichero.suffix.lower()) or mimetypes.guess_type(fichero.name)[0]
            tipo = tipo or "application/octet-stream"
            if fichero.stat().st_size > TOPE:
                raise Demasiado
            crudo = fichero.read_bytes()
            if tipo == "text/css":
                crudo = self.css(crudo.decode("utf-8", "replace"), rel, vistos | {rel}).encode()
            hecho = f"data:{tipo};charset=utf-8;base64," if tipo.startswith("text/") else ""
            hecho = hecho or f"data:{tipo};base64,"
            hecho += base64.b64encode(crudo).decode()
            self.hechos[rel] = hecho
        self._contar(len(hecho))
        ancla = urlsplit(ref).fragment
        return f"{hecho}#{ancla}" if ancla else hecho

    def css(self, texto: str, desde: str, vistos: frozenset[str] = frozenset()) -> str:
        def url(m: re.Match[str]) -> str:
            ref = next(g for g in m.groups() if g is not None)
            nuevo = self.data(ref, desde, vistos)
            return m[0] if nuevo == ref else f'url("{nuevo}")'

        def importar(m: re.Match[str]) -> str:
            ref = m[1] or m[2]
            nuevo = self.data(ref, desde, vistos)
            return m[0] if nuevo == ref else f'@import "{nuevo}"'

        return _IMPORT_CSS.sub(importar, _URL_CSS.sub(url, texto))


class _Pagina(HTMLParser):
    """Repite el HTML tal cual, salvo las etiquetas que cargan ficheros de la web."""

    def __init__(self, caja: _Caja, desde: str) -> None:
        super().__init__(convert_charrefs=False)
        self.caja = caja
        self.desde = desde
        self.trozos: list[str] = []
        self.puente = 0  # dónde va: tras `<head>` o, sin él, tras el doctype
        self.en_estilo = False

    def _etiqueta(self, tag: str, attrs: list[tuple[str, str | None]], fin: str) -> None:
        d = dict(attrs)
        rel = (d.get("rel") or "").lower().split()
        cambiados: list[tuple[str, str | None]] = []
        cambia = False
        for nombre, valor in attrs:
            nuevo = valor
            if valor is not None:
                if (tag, nombre) in _CARGAN or (
                    tag == "link" and nombre == "href" and {"stylesheet", "icon"} & set(rel)
                ):
                    nuevo = self.caja.data(valor, self.desde)
                elif nombre == "srcset" and tag in ("img", "source"):
                    nuevo = self._srcset(valor)
                elif nombre == "style":
                    nuevo = self.caja.css(valor, self.desde)
            cambia = cambia or nuevo != valor
            cambiados.append((nombre, nuevo))
        if not cambia:
            self.trozos.append(self.get_starttag_text() or "")
            return
        partes = [tag]
        for nombre, valor in cambiados:
            # La firma ya no cuadraría y un `data:` no pide permiso de origen.
            if nombre in ("integrity", "crossorigin"):
                continue
            partes.append(nombre if valor is None else f'{nombre}="{escape(valor)}"')
        self.trozos.append(f"<{' '.join(partes)}{fin}>")

    def _srcset(self, valor: str) -> str:
        if "data:" in valor:
            return valor
        fuentes = []
        for trozo in valor.split(","):
            ref, *medida = trozo.split() or [""]
            fuentes.append(" ".join([self.caja.data(ref, self.desde), *medida]))
        return ", ".join(fuentes)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._etiqueta(tag, attrs, "")
        self.en_estilo = tag == "style"
        if tag == "head" and self.puente <= 0:
            self.puente = len(self.trozos)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._etiqueta(tag, attrs, " /")

    def handle_endtag(self, tag: str) -> None:
        self.en_estilo = False
        self.trozos.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        self.trozos.append(self.caja.css(data, self.desde) if self.en_estilo else data)

    def handle_entityref(self, name: str) -> None:
        self.trozos.append(f"&{name};")

    def handle_charref(self, name: str) -> None:
        self.trozos.append(f"&#{name};")

    def handle_comment(self, data: str) -> None:
        self.trozos.append(f"<!--{data}-->")

    def handle_decl(self, decl: str) -> None:
        self.trozos.append(f"<!{decl}>")
        if decl.lower().startswith("doctype") and not self.puente:
            self.puente = -len(self.trozos)  # provisional: un `<head>` manda

    def handle_pi(self, data: str) -> None:
        self.trozos.append(f"<?{data}>")


def montar(carpeta: Path, pagina: str) -> str:
    """La página `pagina` (relativa) con todo lo suyo dentro."""
    fichero = _fichero(carpeta, pagina)
    if fichero is None:
        raise FileNotFoundError(pagina)
    if fichero.stat().st_size > TOPE:
        raise Demasiado
    lector = _Pagina(_Caja(carpeta), pagina)
    # Un `<head>` después del doctype gana a la marca provisional.
    lector.feed(fichero.read_text(encoding="utf-8-sig", errors="replace"))
    lector.close()
    donde = abs(lector.puente)
    aqui = '"' + quote(pagina, safe="/") + '"'
    lector.trozos.insert(donde, _PUENTE % aqui)
    return "".join(lector.trozos)
