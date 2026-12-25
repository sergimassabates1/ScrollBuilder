"""Ids y PRs clicables en el chat: la parte pura (partir) en node y el DOM en Chrome."""

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "bandeja" / "web"
ENLACES = WEB / "enlaces.js"
NODE = shutil.which("node")
CHROME = shutil.which("google-chrome") or shutil.which("chromium")

CTX = """{
  prefijos: ["DEMO", "PRA", "PRB"],
  existe: (id) => ["DEMO-12", "PRA-10", "PRB-67", "DEMO-117"].includes(id),
  pr: (n, explicito) => n === 56 ? {url: "https://github.com/o/r/pull/56", repo: "o/r", titulo: "T"}
    : (explicito && n === 99 ? {url: "https://github.com/o/r/pull/99", repo: "o/r"} : null),
}"""


def partir(texto: str, ctx: str = CTX, antes: str = "") -> list[dict[str, Any]]:
    codigo = (
        f"{antes}\n{ENLACES.read_text(encoding='utf-8')}\n"
        f"process.stdout.write(JSON.stringify(SBL.partir({json.dumps(texto)}, {ctx}).map("
        "(c) => ({tipo: c.tipo, t: c.t, id: c.id, url: c.url}))));"
    )
    out = subprocess.run(
        [str(NODE), "-e", codigo], capture_output=True, text=True, check=True, timeout=30
    )
    return json.loads(out.stdout)


def tipos(texto: str, **kw: str) -> list[tuple[str, str]]:
    return [(c["tipo"], c["t"]) for c in partir(texto, **kw)]


pytestmark = pytest.mark.skipif(NODE is None, reason="sin node")


def test_enlaza_ids_existentes_y_no_los_inventados() -> None:
    assert tipos("mira DEMO-12 y PRA-10, no DEMO-9999 ni ZZZ-1") == [
        ("txt", "mira "),
        ("tarea", "DEMO-12"),
        ("txt", " y "),
        ("tarea", "PRA-10"),
        ("txt", ", no "),
        ("pendiente", "DEMO-9999"),
        ("txt", " ni ZZZ-1"),
    ]


def test_los_prefijos_salen_del_contexto() -> None:
    assert tipos("PRB-67", ctx=CTX.replace('"PRB"', "")) == [("txt", "PRB-67")]
    assert tipos("PRB-67") == [("tarea", "PRB-67")]


@pytest.mark.parametrize(
    "texto",
    [
        "feat/demo-12-triaje",
        "rama feat/DEMO-12-triaje",
        "XDEMO-12",
        "DEMO-12x",
        "DEMO-120",
        "DEMO-12-b",
        "ruta/DEMO-12",
    ],
)
def test_no_enlaza_dentro_de_palabras_ramas_o_rutas(texto: str) -> None:
    assert all(t != "tarea" for t, _ in tipos(texto))


@pytest.mark.parametrize(
    "texto", ["(DEMO-12)", "DEMO-12.", "**DEMO-12**", "DEMO-12, DEMO-117", "«DEMO-12»"]
)
def test_enlaza_con_puntuacion_alrededor(texto: str) -> None:
    assert ("tarea", "DEMO-12") in tipos(texto)


def test_pr_solo_con_la_palabra_pr_delante() -> None:
    assert ("pr", "#56") in tipos("fusionado el PR #56")
    assert ("pr", "#56") in tipos("pull request #56")
    assert ("pr", "#99") in tipos("la PR #99")  # repo adivinado: solo con «PR» explícito
    assert tipos("el #7 de la lista") == [("txt", "el #7 de la lista")]
    # Un #N suelto no se enlaza aunque haya un PR con ese número («la opción #2»)
    assert all(t != "pr" for t, _ in tipos("fusionado #56"))
    assert all(t != "pr" for t, _ in tipos("el #99 de la lista"))


def test_urls_de_github_si_y_otras_no() -> None:
    assert tipos("ver https://github.com/o/r/pull/56.") == [
        ("txt", "ver "),
        ("url", "https://github.com/o/r/pull/56"),
        ("txt", "."),
    ]
    assert partir("https://github.com/o/r")[0]["url"] == "https://github.com/o/r"
    for malo in [
        "https://github.com.evil.es/o/r",
        "http://github.com/o/r",
        "https://evilgithub.com/o/r",
        "https://x.es/?u=https://github.com",
    ]:
        assert all(t != "url" for t, _ in tipos(malo)), malo


def test_cualquier_url_http_suelta_es_un_enlace() -> None:
    assert tipos("abre https://example.com/cv, vale?") == [
        ("txt", "abre "),
        ("web", "https://example.com/cv"),
        ("txt", ", vale?"),
    ]
    assert tipos("(http://localhost:8790/x?a=1&b=2).") == [
        ("txt", "("),
        ("web", "http://localhost:8790/x?a=1&b=2"),
        ("txt", ")."),
    ]
    assert tipos("**https://demo.example.com/**") == [
        ("txt", "**"),
        ("web", "https://demo.example.com/"),
        ("txt", "**"),
    ]
    # otros esquemas, o dentro de otra palabra o URL, no
    for malo in ["javascript:alert(1)", "ftp://x.es/a", "ahttps://x.es", "https://"]:
        assert all(t != "web" for t, _ in tipos(malo)), malo
    # una URL de GitHub sigue siendo «url» (etiqueta corta), no «web»
    assert [t for t, _ in tipos("https://github.com/o/r/pull/56")] == ["url"]


def test_un_dominio_sin_esquema_ni_www_tambien_es_un_enlace() -> None:
    assert tipos("mira ejemplo-tienda.com, y x.es/ayuda. o foo.cat; bar.co") == [
        ("txt", "mira "),
        ("web", "ejemplo-tienda.com"),
        ("txt", ", y "),
        ("web", "x.es/ayuda"),
        ("txt", ". o "),
        ("web", "foo.cat"),
        ("txt", "; "),
        ("web", "bar.co"),
    ]
    assert (
        partir("entra en ejemplo-tienda.com/a?x=1")[1]["url"] == "https://ejemplo-tienda.com/a?x=1"
    )
    assert partir("www.example.org")[0]["url"] == "https://www.example.org"
    # ficheros, correos, ids de tarea y terminaciones en mayúscula no son dominios
    for malo in [
        "README.md app.py next.js e.g. v1.2",
        "yo@example.com",
        "juan.es@example.com",
        "DEMO-12.es",
        "Texto.Es",
        "hola.comida",
        "españa.es",
        "diseño.com",
        "agència.cat",
        "model.pt best.pt",
        "sb.nucleo.store",
        "ctx.info(x)",
    ]:
        assert all(t != "web" for t, _ in tipos(malo)), malo


def test_url_de_fichero_de_github_enlaza_entera() -> None:
    for u in [
        "https://github.com/o/r/blob/main/src/x.py",
        "https://github.com/o/r/tree/feat/demo-1",
        "https://github.com/o/r/blob/main/x.py#L10-L20",
        "https://github.com/o/r/pull/56/files",
        "https://github.com/o/r/commit/abc123",
        "https://github.com/o/r/actions?query=branch%3Amain",
    ]:
        assert tipos(f"mira {u}.") == [("txt", "mira "), ("url", u), ("txt", ".")], u
    assert tipos("(https://github.com/o/r/blob/main/x.py)") == [
        ("txt", "("),
        ("url", "https://github.com/o/r/blob/main/x.py"),
        ("txt", ")"),
    ]


def test_varios_ids_unidos_por_barra() -> None:
    assert tipos("DEMO-117/DEMO-123") == [
        ("tarea", "DEMO-117"),
        ("txt", "/"),
        ("pendiente", "DEMO-123"),
    ]
    assert tipos("DEMO-12/PRA-10/PRB-67") == [
        ("tarea", "DEMO-12"),
        ("txt", "/"),
        ("tarea", "PRA-10"),
        ("txt", "/"),
        ("tarea", "PRB-67"),
    ]
    assert all(
        t != "tarea" for t, _ in tipos("ruta/DEMO-12/PRA-10")
    )  # dentro de una ruta sigue sin enlazar


def test_un_id_dentro_de_una_url_no_se_enlaza_dos_veces() -> None:
    assert [t for t, _ in tipos("https://github.com/o/DEMO-12/pull/3")] == ["url"]


def test_los_datos_sin_cargar_dejan_el_id_pendiente() -> None:
    assert tipos("DEMO-12", ctx='{prefijos: ["DEMO"], existe: () => false, pendiente: true}') == [
        ("pendiente", "DEMO-12")
    ]


def test_enganche_para_extensiones() -> None:
    codigo = (
        f"{ENLACES.read_text(encoding='utf-8')}\n"
        "SBL.proveedor((t) => { const i = t.indexOf('Toph'); return i < 0 ? [] : [{ini: i, fin: i + 4, nodo: () => 'x'}]; });"
        f"process.stdout.write(JSON.stringify(SBL.partir('hola Toph y DEMO-12', {CTX}).map((c) => c.tipo)));"
    )
    out = subprocess.run(
        [str(NODE), "-e", codigo], capture_output=True, text=True, check=True, timeout=30
    )
    assert json.loads(out.stdout) == ["txt", "ext", "txt", "tarea"]


def test_el_chat_usa_el_modulo_y_se_carga_antes_de_tablero() -> None:
    app = (WEB / "app.js").read_text(encoding="utf-8")
    assert "SBL.nodos" in app and "mensajeConSkill(m.texto" in app and "enlazar(p[1])" in app
    # el código en línea y los bloques no pasan por el enlazador
    assert 'h("code", {}, m[1].slice(1, -1))' in app
    # los bloques van por bloqueCodigo (botón «Copiar», #307), que pinta el texto tal cual
    assert (
        'bloqueCodigo(codigo.join("\\n"))' in app and 'h("pre", {}, h("code", {}, codigo))' in app
    )
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert html.index("enlaces.js") < html.index("tablero.js")
    js = ENLACES.read_text(encoding="utf-8")
    assert "innerHTML" not in js and "insertAdjacentHTML" not in js


@pytest.mark.skipif(CHROME is None, reason="sin Chrome")
def test_dom_en_chrome_sin_html_inyectado(tmp_path: Path) -> None:
    hostil = '<img src=x onerror="window.__x=1"> DEMO-12 `DEMO-12` <script>window.__y=1</script> "><b>x</b> #56 https://github.com/o/r/pull/56'
    pagina = tmp_path / "p.html"
    pagina.write_text(
        "<!doctype html><meta charset=utf-8><body><div id=o></div><script>\n"
        "window.SBN = {scopeChat: () => 'proy'};\n"
        "window.SBT = {refs: () => ({listo: () => true, prefijos: () => ['DEMO'], existe: (i) => i === 'DEMO-12',\n"
        "  info: () => ({estado: 'running', titulo: 'Un <b>título</b>'}),\n"
        "  pr: (n) => n === 56 ? {url: 'https://github.com/o/r/pull/56', repo: 'o/r', titulo: 't'} : null})};\n"
        "</script><script src='" + ENLACES.as_uri() + "'></script><script>\n"
        f"document.getElementById('o').append(SBL.nodos({json.dumps(hostil).replace('</', '<\\/')}));\n"
        "document.title = String(window.__x) + String(window.__y);\n"
        "</script>",
        encoding="utf-8",
    )
    out = subprocess.run(
        [
            str(CHROME),
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--allow-file-access-from-files",
            "--dump-dom",
            pagina.as_uri(),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout
    cuerpo = out[out.index('<div id="o">') : out.index("</div>")]
    assert "<img" not in cuerpo and "<b>x" not in cuerpo and "<script" not in cuerpo
    assert "<title>undefinedundefined</title>" in out
    assert (
        cuerpo.count('data-open="DEMO-12"') == 2
    )  # el código en línea lo separa app.js antes de llamar aquí
    assert (
        'href="https://github.com/o/r/pull/56"' in cuerpo and 'rel="noopener noreferrer"' in cuerpo
    )
    assert "Un &lt;b&gt;título&lt;/b&gt;" in cuerpo  # el título va en un atributo, escapado


PAGINA_BASE = (
    "<!doctype html><meta charset=utf-8><body><div id=o></div><script>\n"
    "window.SBN = {scopeChat: () => 'proy'};\n"
    "const existen = new Set(['DEMO-12']);\n"
    "window.SBT = {refs: () => ({listo: () => true, prefijos: () => ['DEMO'], existe: (i) => existen.has(i),\n"
    "  info: (i) => ({estado: 'running', titulo: i}), pr: () => null})};\n"
    "</script><script src='" + ENLACES.as_uri() + "'></script><script>\n"
)


def chrome(html: str, tmp_path: Path) -> str:
    pagina = tmp_path / "p.html"
    pagina.write_text(html, encoding="utf-8")
    return subprocess.run(
        [
            str(CHROME),
            "--headless=new",
            "--no-sandbox",
            "--disable-gpu",
            "--allow-file-access-from-files",
            "--dump-dom",
            pagina.as_uri(),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout


@pytest.mark.skipif(CHROME is None, reason="sin Chrome")
def test_un_id_de_una_tarea_creada_despues_de_pintar_se_resuelve_sin_recargar(
    tmp_path: Path,
) -> None:
    out = chrome(
        PAGINA_BASE
        + "document.getElementById('o').append(SBL.nodos('creada DEMO-130 y DEMO-12, no DEMO-9999'));\n"
        "const antes = document.querySelectorAll('[data-open]').length + '/' + document.querySelectorAll('.sb-ref-pend').length;\n"
        "existen.add('DEMO-130'); window.dispatchEvent(new Event('sb-datos'));\n"
        "document.title = antes + '|' + [...document.querySelectorAll('[data-open]')].map((e) => e.dataset.open).join(',')"
        " + '|' + [...document.querySelectorAll('.sb-ref-pend')].map((e) => e.textContent).join(',')"
        " + '|' + document.getElementById('o').textContent;\n"
        "</script>",
        tmp_path,
    )
    # el que sigue sin existir sigue esperando y se lee como texto plano (texto visible del mensaje)
    assert (
        "<title>1/2|DEMO-130,DEMO-12|DEMO-9999|creada DEMO-130 y DEMO-12, no DEMO-9999</title>"
        in out
    )


@pytest.mark.skipif(CHROME is None, reason="sin Chrome")
def test_repintar_300_lineas_con_600_tareas_recorre_el_tablero_una_vez(tmp_path: Path) -> None:
    """Antes ~65-75 ms porque cada fragmento recorría todas las tareas. No se cronometra
    (fallaba con la máquina cargada): se cuentan las pasadas por el tablero en un
    repintado, que no deben crecer con el número de fragmentos."""
    tablero = (WEB / "tablero.js").read_text(encoding="utf-8")
    refs = tablero[tablero.index("function refsChat(){") : tablero.index("window.SBT=")]
    out = chrome(
        "<!doctype html><meta charset=utf-8><body><div id=o></div><script>\n"
        "const own=(o,k)=>Object.prototype.hasOwnProperty.call(o,k);\n"
        "const D={scopes:{a:{prefix:'DEMO'},b:{prefix:'PRA'},c:{prefix:'PRB'}},tasks:{}};const got={tasks:true};\n"
        "for(let i=1;i<=600;i++){const p=['DEMO','PRA','PRB'][i%3];D.tasks[p+'-'+i]={id:p+'-'+i,scope:['proy','pra','prb'][i%3],title:'t'+i,status:'done',\n"
        " git:{prs:[{n:i,url:'https://github.com/o/r/pull/'+i,repo:'o/r',title:'x'},{n:i+1000,url:'https://github.com/o/r/pull/'+(i+1000),repo:'o/r'}]}};}\n"
        "const tasksArr=()=>Object.values(D.tasks);let lecturas=0;const gitOf=t=>{lecturas++;return t.git;};const safeUrl=u=>/^https:[/][/]github[.]com[/]/.test(String(u||''))?u:'#';const stOf=t=>t.status;\n"
        + refs
        + "\nwindow.SBN={scopeChat:()=>'proy'};window.SBT={refs:refsChat};\n"
        "</script><script src='" + ENLACES.as_uri() + "'></script><script>\n"
        "const ls=[];for(let i=0;i<300;i++)ls.push(['Hecho ','DEMO-'+(i+1),' y PRA-'+(i+2)+', ver PR #'+(i+3)+' (https://github.com/o/r/pull/'+(i+3)+') y DEMO-9999 y la opcion #2']);\n"
        "function pintar(){const f=document.createDocumentFragment();for(const l of ls)for(const x of l)f.append(SBL.nodos(x));return f;}\n"
        "let recorridos=0;D.tasks=new Proxy(D.tasks,{ownKeys(t){recorridos++;return Reflect.ownKeys(t);}});\n"
        "const f=pintar();document.title='n='+[recorridos,lecturas,f.querySelectorAll('[data-open]').length,"
        "f.querySelectorAll('a.sb-pr').length].join(',');\n"
        "</script>",
        tmp_path,
    )
    titulo = out.split("<title>n=")[1].split("</title>")[0]
    recorridos, lecturas, tareas, prs = (int(x) for x in titulo.split(","))
    assert tareas >= 200 and prs >= 300, titulo  # el repintado ha enlazado de verdad
    # Hoy 2 pasadas (prefijos y PRs) y 200 lecturas; sin las cachés son cientos de miles.
    assert 1 <= recorridos <= 4, titulo
    assert 1 <= lecturas <= 600, titulo


def test_el_css_de_la_etiqueta_de_pr_no_desborda_en_movil() -> None:
    css = (WEB / "styles.css").read_text(encoding="utf-8")
    linea = next(
        ln for ln in css.splitlines() if ln.startswith(".sb-ref.sb-pr{") and "max-width" in ln
    )
    assert (
        "overflow:hidden" in linea
        and "text-overflow:ellipsis" in linea
        and "max-width:100%" in linea
    )


def test_las_tareas_nuevas_avisan_a_los_enlaces_del_chat() -> None:
    tablero = (WEB / "tablero.js").read_text(encoding="utf-8")
    cargar = tablero[tablero.index("async function cargar(refs)") : tablero.index("let sondeando")]
    assert (
        cargar.count('dispatchEvent(new Event("sb-datos"))') == 2
    )  # carga completa y carga parcial con tareas
