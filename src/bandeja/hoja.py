"""La firma y el diseño de los HTML que se enseñan.

Todo HTML que Claude enseña acaba con «by Scroll Builder» y el logo. Al que viene sin CSS propio se
le pone además la hoja de estilo de la app: así un informe suelto se ve como el resto sin que nadie
la escriba cada vez. Uno con su `<style>` conserva su diseño.
"""

from __future__ import annotations

import base64
import re
from functools import lru_cache
from pathlib import Path

_WEB = Path(__file__).with_name("web")
_MARCA = b"<sb-firma"
_CON_ESTILO = re.compile(
    rb"<style\b|<link\b[^>]{0,500}\bstylesheet\b|createElement\(.style\b", re.IGNORECASE
)
# Colores fijos en las etiquetas, o lo que pinte un script (un `canvas` es negro de serie): están
# pensados para fondo claro y en oscuro no se leerían.
_CON_COLOR = re.compile(
    rb"<script\b|\bbgcolor=|\bstyle=(\"[^\"]*|'[^']*)(color|background|fill|stroke)\b"
    rb"|\b(fill|stroke|color)=[\"']?(?!none|currentcolor|transparent)[#\w]",
    re.IGNORECASE,
)
_CON_VIEWPORT = re.compile(rb"<meta\b[^>]{0,500}\bviewport\b", re.IGNORECASE)

# Los colores y medidas son los de la app (DESIGN.md §1.1 y §3).
_CLARO = """
:root{color-scheme:light;--bg:#f7f7f9;--panel:#fff;--line:#e4e5ea;--text:#1c1d21;\
--muted:#6c7079;--accent:#5e6ad2;\
--sombra:0 1px 2px rgba(20,22,28,.05),0 12px 32px rgba(20,22,28,.09)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);overflow-wrap:anywhere;\
-webkit-font-smoothing:antialiased;\
font:16px/1.55 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
h1{font-size:28px;line-height:1.08;font-weight:600;letter-spacing:-.03em;text-wrap:balance;\
margin:0 0 16px}
h2{font-size:20px;line-height:1.25;font-weight:600;letter-spacing:-.015em;margin:40px 0 8px}
h1+p{font-size:16px;line-height:1.45;color:var(--muted);max-width:60ch;margin:0 0 24px}
table{width:100%;margin:16px 0 24px;border-collapse:collapse;border-top:1px solid var(--line);\
font-size:14px;line-height:1.45}
th,td{text-align:left;vertical-align:top;padding:8px 16px 8px 0;\
border-bottom:1px solid var(--line)}
th{font-size:12px;font-weight:500;color:var(--muted)}
td:first-child{font-weight:600}
ul,ol{margin:8px 0 0;padding-left:20px}
li{margin:8px 0}
li::marker{color:var(--muted)}
@media (min-width:700px){h1{font-size:48px;letter-spacing:-.04em}h1+p{font-size:20px}}
"""

_OSCURO = """
@media (prefers-color-scheme:dark){:root{color-scheme:dark;--bg:#0f1012;--panel:#16171a;\
--line:#25272c;--text:#e7e8eb;--muted:#8d929b;--accent:#7c86ea;\
--sombra:0 16px 40px rgba(0,0,0,.45)}}
"""
COLORES = _CLARO + _OSCURO

# Lo que un HTML sin CSS puede usar: etiquetas normales, `<progress>` y tres clases.
_HOJA = """
body{max-width:752px;margin:auto;padding:24px 16px 0}
h3{font-size:16px;font-weight:600;margin:24px 0 4px}
p{margin:0 0 16px}
small,.nota,figcaption{font-size:14px;color:var(--muted)}
a{color:var(--accent)}
b,strong{font-weight:600}
hr{height:1px;border:0;background:var(--line);margin:40px 0}
img,video,svg{max-width:100%;height:auto}
svg:not([fill]){fill:currentColor}
figure{margin:24px 0}
figure img,body>img,main>img{display:block;border:1px solid var(--line);border-radius:16px;\
box-shadow:var(--sombra)}
figcaption{margin-top:8px}
pre,blockquote,details,.comparar>*{color:var(--text)}
pre,blockquote,details{margin:16px 0;padding:16px;border:1px solid var(--line);border-radius:16px;\
background:var(--panel)}
pre{overflow-x:auto;white-space:pre-wrap}
code,pre{font-family:"JetBrains Mono",ui-monospace,Menlo,Consolas,monospace;font-size:14px}
summary{cursor:pointer;font-weight:600}
p:has(+progress){margin-bottom:0}
progress{display:block;width:100%;height:8px;margin:8px 0 24px;border:0;border-radius:999px;\
overflow:hidden;background:var(--line);appearance:none;-webkit-appearance:none}
progress::-webkit-progress-bar{background:var(--line)}
progress::-webkit-progress-value{background:var(--accent);border-radius:999px}
progress::-moz-progress-bar{background:var(--accent);border-radius:999px}
.cifras,.comparar{display:grid;gap:16px;margin:24px 0}
.cifras{grid-template-columns:repeat(auto-fit,minmax(120px,1fr));font-size:14px;color:var(--muted)}
.cifras>*{padding:16px;border:1px solid var(--line);border-radius:16px;background:var(--panel)}
.cifras b{display:block;font-size:28px;line-height:1.15;letter-spacing:-.03em;color:var(--text)}
.comparar{grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr))}
.comparar>*{min-width:0;padding:16px;border:1px solid var(--line);border-radius:16px;\
background:var(--panel)}
.comparar>*>:first-child{margin-top:0}
.comparar>*>:last-child{margin-bottom:0}
"""

# La firma va en su propio árbol (shadow DOM declarado en el HTML): el CSS del documento no la toca.
# Fondo de tinta propio, para que se lea sobre cualquier color.
_FIRMA_CSS = (
    ":host{all:initial;display:block;clear:both;padding:40px 16px 24px;text-align:center}"
    "span{display:inline-flex;align-items:center;gap:8px;padding:8px 16px 8px 8px;"
    "border:1px solid rgba(255,255,255,.14);border-radius:999px;background:#10140f;color:#a9ada6;"
    'font:400 12px/1 Inter,-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;'
    "white-space:nowrap}b{font-weight:600;color:#fff}svg{width:22px;height:22px}"
)
# En un `body` en fila (flex o grid) la firma saldría al lado del contenido: pasa a ir debajo.
_DEBAJO = (
    "if(/flex|grid/.test(getComputedStyle(document.body).display))"
    "document.documentElement.append(f);"
)
# Un HTML que avisa de su alto (`sbAltura`) no cuenta la firma: ella dice
# el suyo y visuales.js los suma.
_ALTURA = "parent.postMessage({sbFirma:f.offsetHeight},'*');"


@lru_cache(maxsize=1)
def letra() -> str:
    """La Inter de la app, dentro del documento (si no está, la del sistema)."""
    caras = []
    for nombre, rango in (
        ("inter-latin", "U+0000-00FF,U+2000-206F,U+20AC,U+2191-2193"),
        ("inter-latin-ext", "U+0100-02BA,U+1E00-1E9F"),
    ):
        try:
            datos = (_WEB / "fonts" / f"{nombre}.woff2").read_bytes()
        except OSError:
            continue
        b64 = base64.b64encode(datos).decode()
        caras.append(
            '@font-face{font-family:"Inter";font-weight:200 600;'
            f"src:url(data:font/woff2;base64,{b64}) format('woff2');unicode-range:{rango}}}"
        )
    return "".join(caras)


@lru_cache(maxsize=1)
def firma() -> str:
    """«by Scroll Builder» con su logo (`web/icon.svg`), para el final de un documento."""
    svg = (_WEB / "icon.svg").read_text("utf-8").strip()
    svg = re.sub(r"<title>.*?</title>| xmlns=\"[^\"]*\"| role=\"img\"", "", svg)
    svg = re.sub(r"aria-label=\"[^\"]*\"", 'aria-hidden="true"', svg)
    return (
        f'<sb-firma><template shadowrootmode="open"><style>{_FIRMA_CSS}</style>'
        f'<span>{svg}<i style="font-style:normal">by <b>Scroll Builder</b></i></span>'
        "</template></sb-firma>"
    )


def vestir(datos: bytes) -> bytes:
    """El HTML con su firma y, si no trae CSS, con la hoja de la app. Se añade al final del fichero:
    el navegador lo mete en el `body` aunque ya esté cerrado, y no hay que buscar dónde."""
    if _MARCA in datos or datos[:2] in (b"\xff\xfe", b"\xfe\xff"):  # ya firmado, o UTF-16
        return datos
    cola = ""
    if not _CON_ESTILO.search(datos):
        if not _CON_VIEWPORT.search(datos):
            cola += '<meta name="viewport" content="width=device-width,initial-scale=1">'
        colores = _CLARO if _CON_COLOR.search(datos) else COLORES
        cola += f"<style>{letra()}{colores}{_HOJA}</style>"
    guion = _DEBAJO + (_ALTURA if b"sbAltura" in datos else "")
    cola += (
        f"{firma()}<script>(function(f){{{guion}}})(document.currentScript.previousElementSibling)"
    )
    return datos + f"\n{cola}</script>\n".encode("ascii")


# Día y noche de cualquier HTML, sin que quien lo escribe haga nada. Se añade al servirlo, así vale
# también para los ya guardados. El visor lo pide al abrir (`#sbtema=oscuro`) o después
# (`postMessage({sbPon})`) y el documento contesta cómo se ve (`{sbTema}`). Primero se fuerzan sus
# reglas `prefers-color-scheme`; si aun así no queda como se pide (no trae ese tema), se invierten
# los colores, menos los de imágenes y vídeos. Sin petición, no se toca nada.
_TEMA = """
(function(){
var d=document.documentElement,quiere=null,regla=new Map(),hoja=null,
  mq=matchMedia("(prefers-color-scheme:dark)"),
  pincel=document.createElement("canvas").getContext("2d",{willReadFrequently:true});
function color(c){pincel.clearRect(0,0,1,1);pincel.fillStyle="#000";pincel.fillStyle=c;
  pincel.fillRect(0,0,1,1);return pincel.getImageData(0,0,1,1).data}
function luz(c){return(c[0]*299+c[1]*587+c[2]*114)/1000}
function reglas(lista,osc){for(var r of lista){
  if(r.media&&(regla.has(r)||/prefers-color-scheme/i.test(r.media.mediaText))){
    if(!regla.has(r))regla.set(r,r.media.mediaText);
    r.media.mediaText=osc===null?regla.get(r):regla.get(r).replace(
      /\\(\\s*prefers-color-scheme\\s*:\\s*(dark|light)\\s*\\)/gi,function(_,q){
        return(q.toLowerCase()==="dark")===osc?"(min-width:0px)":"(max-width:0px)"})}
  if(r.cssRules)reglas(r.cssRules,osc)}}
function detras(e){for(;e;e=e.parentElement){var s=getComputedStyle(e),c=color(s.backgroundColor);
  if(c[3]>127)return luz(c)<128;
  if((e===document.body||e===d)&&/gradient/.test(s.backgroundImage))
    return luz(color(getComputedStyle(document.body).color))>=128}
  return getComputedStyle(d).colorScheme==="dark"||
    (/dark/.test(getComputedStyle(d).colorScheme)&&(quiere===null?mq.matches:quiere))}
function oscuro(){var n=0,t=0;for(var x of[.1,.5,.9])for(var y of[.1,.5,.9]){
  var e=document.elementFromPoint(innerWidth*x,innerHeight*y);
  if(e){t++;if(detras(e))n++}}
  return t?n*2>t:detras(document.body)}
function aplicar(){
  if(hoja){hoja.remove();hoja=null}
  d.style.removeProperty("color-scheme");
  for(var h of document.styleSheets){try{reglas(h.cssRules,quiere)}catch(_){}}
  if(quiere!==null){var cs=getComputedStyle(d).colorScheme;
    if(/dark/.test(cs)&&/light/.test(cs))d.style.colorScheme=quiere?"dark":"light"}
  var es=oscuro();
  if(quiere!==null&&es!==quiere){
    var liso=[d,document.body].every(function(e){var s=getComputedStyle(e);
      return color(s.backgroundColor)[3]===0&&s.backgroundImage==="none"});
    hoja=document.createElement("style");
    hoja.textContent="html{filter:invert(1) hue-rotate(180deg)!important"+
      (liso?";background:"+(es?"#000":"#fff")+"!important":"")+"}"+
      "img,video,iframe,svg image,sb-firma{filter:invert(1) hue-rotate(180deg)!important}";
    document.head.append(hoja);es=quiere}
  if(parent!==window)parent.postMessage({sbTema:es?"oscuro":"claro"},"*")}
function pedir(t){quiere=t==="oscuro"?true:t==="claro"?false:null;aplicar()}
addEventListener("message",function(ev){
  if(parent!==window&&ev.source===parent&&ev.data&&"sbPon" in ev.data)pedir(ev.data.sbPon)});
mq.addEventListener("change",aplicar);addEventListener("load",aplicar);
pedir((/[#&]sbtema=(claro|oscuro)/.exec(location.hash)||[])[1])})()
"""


def con_tema(datos: bytes) -> bytes:
    """El HTML con el guion de día y noche al final (ver `_TEMA`)."""
    if datos[:2] in (b"\xff\xfe", b"\xfe\xff"):  # UTF-16
        return datos
    return datos + f"\n<script>{_TEMA}</script>\n".encode("ascii")
