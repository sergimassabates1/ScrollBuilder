"""Qué literales son texto que alguien lee en español (lo que exige traducción, ADR-045)."""

from __future__ import annotations

import ast
import re
from pathlib import Path

from .js import Literal, literales

# Un literal aquí es código (clase, selector, evento, clave…), no texto.
_CONTEXTO_CODIGO = re.compile(
    r"(?:\b(?:class|className|id|type|rel|d|fill|stroke|viewBox|points|autocomplete|inputmode|"
    r"method|credentials|target|accept|role|autocapitalize|preload|loading|decoding|kind|tag)"
    r"\s*[:=]"
    r"|\b(?:querySelector(?:All)?|closest|matches|getElementById|addEventListener|"
    r"removeEventListener|getItem|setItem|removeItem|createElement|createElementNS|getAttribute|"
    r"setAttribute|removeAttribute|hasAttribute|getContext|dispatchEvent|Event|CustomEvent|"
    r"classList\.\w+|console\.\w+|matchMedia|\$)\(|[=!]==?|\bcase|\bh\()$"
)
_ESPANOL = re.compile(r"[áéíóúñ¿¡«»ÁÉÍÓÚÑ]")
_PALABRAS_TXT = """
de del la las el los un una en con sin por para que qué no ya tu tus su sus hay más muy al y o
es son está están ver hoy ayer mañana ahora nada todo todos otra otro cada entre desde hasta
hace cuando como pero si sí aún solo nuevo nueva tarea tareas día días hora horas semana mes
trabajando apagado libre corriendo esperando ocupado ocupados
trabajando apagado libre corriendo esperando
proyecto proyectos abierto cerrado hecho listo lista guardar cerrar enviar
pregunta preguntas falta antes
"""
_PALABRAS = frozenset(_PALABRAS_TXT.split())
_CAPITALIZADA = re.compile(r"^[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+[.…:?!]?$")
_LETRAS = re.compile(r"[A-Za-zÁÉÍÓÚÑáéíóúñ]+")
# Nombres propios y términos técnicos que se escriben igual en los dos idiomas.
_IGUALES_TXT = """
Array Audio Blob Boolean Content Date Error Escape Enter Tab Home End Event Set Map JSON Image
Number Object String Promise Request Response URL Claude Opus Sonnet Haiku Fable Codex Bash Git
GitHub Google Gmail OpenCode Ollama Groq Whisper Parakeet Qwen Scroll Builder Chat Feed Live
Notification ArrowUp ArrowDown ArrowLeft ArrowRight Backspace Delete PageUp PageDown Accept
Authorization Meta Shift Control Alt Space Intl Math RegExp Symbol WebSocket Worker EventSource
AbortController FormData FileReader MediaRecorder Uint Float Int Inter
"""
_IGUALES = frozenset(_IGUALES_TXT.split())


_MARCADO = re.compile(r"</?[a-z][^<>]*>?|^[^<>]*=\"[^<>]*>|^\s*\"?\s*>")
_ATRIBUTO_TEXTO = re.compile(r'\b(?:title|aria-label|placeholder|alt)="([^"<>]*)')


def parece_texto(texto: str) -> bool:
    if re.search(r"</?[a-z]+[\s>/]|=\"[^\"]*\">", texto):
        # Un trozo de HTML (entero o partido): cuenta lo que se lee, no las etiquetas.
        partes = [*_ATRIBUTO_TEXTO.findall(texto), *_MARCADO.split(texto)]
        return any(_parece_frase(x) for x in partes)
    return _parece_frase(texto)


def _parece_frase(texto: str) -> bool:
    limpio = re.sub(r"\{\d+\}", " ", texto).strip()
    palabras = _LETRAS.findall(limpio)
    if not palabras or limpio.startswith(("/", "#", ".", "http", "--", "[")):
        return False
    if _ESPANOL.search(limpio):
        return True
    if _CAPITALIZADA.match(limpio):
        return limpio.rstrip(".…:?!") not in _IGUALES
    if any(p.lower() in _PALABRAS for p in palabras):
        # «lista» suelta puede ser texto; «b-lista» o «sb.lista» son identificadores.
        return not re.fullmatch(r"[\w$]*[-_.:][\w$.:-]*", limpio)
    return (
        bool(re.match(r"^[A-ZÁÉÍÓÚÑ¿¡][^\s]*(\s+\S+)+$", limpio)) and not set(palabras) <= _IGUALES
    )


def es_codigo(lit: Literal) -> bool:
    """El literal se usa como identificador: clave de objeto, comparación, selector…"""
    if lit.antes.endswith("/*id*/"):  # marca a mano: un identificador que parece texto
        return True
    if lit.antes.endswith("/*tr*/"):  # marca a mano: texto que se compara con otro ya traducido
        return False
    if es_forma_plural(lit):
        return False
    if lit.despues.startswith(":") and lit.antes.endswith(("{", ",")):
        return True
    if lit.despues.startswith(("===", "!==", "==", "!=")):
        return True
    if (
        lit.antes.endswith("[")
        and lit.despues.startswith("]")
        and re.search(r"[\w)\]]\[$", lit.antes)
    ):
        return True
    return bool(_CONTEXTO_CODIGO.search(lit.antes))


# Las dos formas de un plural: `n === 1 ? "tarea" : "tareas"` o `plural(n, "tarea", "tareas")`.
_PLURAL = re.compile(
    r"""(?:(?:===|!==) 1 \?(?: (?:"[^"]*"|`[^`]*`) :)?"""
    r"""|\b(?:plural|pl)\([^()]*(?:\([^()]*\))?,(?: "[^"]*",)?)$"""
)


def es_forma_plural(lit: Literal) -> bool:
    return bool(_PLURAL.search(lit.antes)) and bool(re.search(r"[^\W\d_]{3}", lit.texto))


def es_texto(lit: Literal) -> bool:
    """Lo mismo decide qué hay que traducir y qué se cambia al servir: un literal que no parece
    texto («voz», «cartas» como id) se queda como está aunque esté en el catálogo."""
    if lit.antes.endswith("/*tr*/"):  # marca a mano: es texto aunque no lo parezca
        return True
    return es_forma_plural(lit) or (parece_texto(lit.texto) and not es_codigo(lit))


def textos_js(src: str) -> list[str]:
    return [x.texto for x in literales(src) if es_texto(x)]


_HTML_ATRIBUTO = re.compile(r'\b(?:aria-label|title|alt|placeholder|content)="([^"<>]+)"')
_HTML_TEXTO = re.compile(r">([^<>]+)<")
_HTML_FUERA = re.compile(r"<!--.*?-->|<style\b.*?</style>|<script\b[^>]*>.*?</script>", re.DOTALL)
_HTML_SCRIPT = re.compile(r"<script>(.*?)</script>", re.DOTALL)


def textos_html(src: str) -> list[str]:
    """Los del marcado y los de sus `<script>` incrustados (los plugins incluidos)."""
    fuera = _HTML_FUERA.sub("", src)
    crudos = [*_HTML_ATRIBUTO.findall(fuera), *_HTML_TEXTO.findall(fuera)]
    marcado = [t for t in (c.strip() for c in crudos) if parece_texto(t)]
    return marcado + [x for script in _HTML_SCRIPT.findall(src) for x in textos_js(script)]


def _bilingues(arbol: ast.AST) -> set[int]:
    """Las cadenas que ya van en los dos idiomas: `tr(es, en)` y `{"es": …, "en": …}`. Solo si
    están las dos versiones, con texto y distintas; si no, se siguen pidiendo."""
    out: set[int] = set()
    for n in ast.walk(arbol):
        par: list[ast.expr] = []
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "tr":
            par = n.args
        elif isinstance(n, ast.Dict):
            claves = [k.value if isinstance(k, ast.Constant) else None for k in n.keys]
            if sorted(map(str, claves)) == ["en", "es"]:
                par = n.values
        if (
            len(par) == 2
            and all(
                isinstance(x, ast.JoinedStr)
                or (isinstance(x, ast.Constant) and isinstance(x.value, str) and x.value.strip())
                for x in par
            )
            and ast.dump(par[0]) != ast.dump(par[1])
        ):
            out.update(id(c) for x in par for c in ast.walk(x))
    return out


def textos_py(src: str, *, bilingue: bool = False) -> list[str]:
    """Cadenas de un módulo de Python que parecen español, sin las docstrings. Con `bilingue`
    (lo que corre fuera de la app y no puede usar `i18n.t()`), tampoco las que ya llevan las dos."""
    arbol = ast.parse(src)
    hechas = _bilingues(arbol) if bilingue else set()
    docs = {
        id(n.body[0].value)
        for n in ast.walk(arbol)
        if isinstance(n, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and n.body
        and isinstance(n.body[0], ast.Expr)
        and isinstance(n.body[0].value, ast.Constant)
    }
    # En Python casi todo identificador es una palabra: se exige un espacio o una letra española.
    return [
        n.value
        for n in ast.walk(arbol)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and id(n) not in docs
        and id(n) not in hechas
        and (" " in n.value.strip() or _ESPANOL.search(n.value))
        and parece_texto(n.value)
    ]


def textos(fichero: Path) -> list[str]:
    src = fichero.read_text(encoding="utf-8")
    if fichero.suffix == ".py":
        # Las guardas de git corren aparte, con solo la biblioteca estándar.
        return textos_py(src, bilingue=fichero.parent.name == "guardas")
    if fichero.suffix == ".html":
        return textos_html(src)
    return textos_js(src)
