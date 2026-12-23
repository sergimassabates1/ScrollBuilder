"""El vocabulario de quien dicta: nombres y términos que hay que escribir bien.

Actúa en dos sitios:

- **Dentro del modelo** (`para_modelo`): Parakeet recibe los términos como pistas y los prefiere
  cuando suenan parecido. Lleva los del usuario, los nombres de sus proyectos, los que salen en la
  conversación en la que se dicta (`de_conversacion`) y una base corta de términos técnicos en
  inglés que se dicen en medio del español.
- **En el texto** (`corregir`, `corregir_palabras`): cada término puede llevar «sale como…», lo que
  el modelo escribe cuando se equivoca siempre igual. Solo cambia esa escritura exacta, en palabras
  completas: nunca adivina por parecido, que en español estropea palabras corrientes.

La idea de juntar términos con sus errores habituales es del diccionario de T3 Code (MIT,
https://github.com/pingdotgg/t3code); el código es propio.
"""

from __future__ import annotations

import difflib
import functools
import re
import unicodedata
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from bandeja import i18n

TERMINOS_MAX = 100
ALIAS_MAX = 8
LARGO_MAX = 50
# Sin palabras que también son español corriente u otra cosa: esas, que las ponga quien las use.
BASE = (
    "Claude Code",
    "Codex",
    "OpenCode",
    "OpenRouter",
    "Anthropic",
    "OpenAI",
    "Gemini",
    "GitHub",
    "Cloudflare",
    "Vercel",
    "Stripe",
    "Sonnet",
    "Haiku",
    "pull request",
    "code review",
    "commit",
    "frontend",
    "backend",
    "deploy",
    "pipeline",
    "linter",
    "webhook",
    "endpoint",
    "timeout",
    "dashboard",
    "onboarding",
    "browser",
    "benchmark",
    "API key",
    "streaming",
    "speech to text",
    "mini PC",
    "developer",
)


def _llano(t: str) -> str:
    return " ".join(unicodedata.normalize("NFC", t).split())


def validar(crudo: Any) -> list[dict[str, Any]]:
    """La lista `[{termino, alias: [...]}]` limpia, o ValueError con un texto para el usuario."""
    if not isinstance(crudo, list):
        raise ValueError(i18n.t("el vocabulario es una lista de términos"))
    if len(crudo) > TERMINOS_MAX:
        raise ValueError(i18n.t("caben {0} términos como mucho").format(TERMINOS_MAX))
    out: list[dict[str, Any]] = []
    vistos: dict[str, str] = {}
    for x in crudo:
        termino = _llano(str(x.get("termino") or "")) if isinstance(x, dict) else ""
        alias_crudos = x.get("alias") if isinstance(x, dict) else None
        if not termino:
            raise ValueError(i18n.t("falta el término"))
        if not any(c.isalnum() for c in termino):
            raise ValueError(i18n.t("el término necesita alguna letra o número"))
        if termino.casefold() in vistos:
            raise ValueError(i18n.t("«{0}» ya está en tu vocabulario").format(termino))
        vistos[termino.casefold()] = termino
        alias: list[str] = []
        for a in alias_crudos if isinstance(alias_crudos, list) else []:
            v = _llano(str(a))
            if not any(c.isalnum() for c in v) or v.casefold() == termino.casefold():
                continue
            if v.casefold() in vistos:
                raise ValueError(
                    i18n.t("«{0}» ya se corrige como «{1}»").format(v, vistos[v.casefold()])
                )
            vistos[v.casefold()] = termino
            alias.append(v)
        if len(alias) > ALIAS_MAX:
            raise ValueError(
                i18n.t("caben {0} formas de «sale como» por término").format(ALIAS_MAX)
            )
        if any(len(v) > LARGO_MAX for v in (termino, *alias)):
            raise ValueError(i18n.t("cada término, de {0} letras como mucho").format(LARGO_MAX))
        out.append({"termino": termino, "alias": alias})
    return out


def para_modelo(
    propios: Iterable[Mapping[str, Any]],
    nombres: Iterable[str] = (),
    conversacion: Iterable[str] = (),
) -> list[str]:
    """Los términos que se le dan al modelo: los del usuario primero, sin repetir. Los de la
    conversación, al final y solo si no se confunden con uno de los otros."""
    out: dict[str, str] = {}
    for t in (*(str(x["termino"]) for x in propios), *nombres, *BASE):
        limpio = _llano(t)
        if limpio and len(limpio) <= LARGO_MAX:
            out.setdefault(limpio.casefold(), limpio)
    conocidos = tuple(out.values())
    return [*conocidos, *_sin_parecidos(tuple(conversacion), conocidos)]


PARECIDO = 0.7


@functools.lru_cache(maxsize=8)  # se pide en cada pasada del texto en vivo
def _sin_parecidos(nuevos: tuple[str, ...], conocidos: tuple[str, ...]) -> tuple[str, ...]:
    """Sin los que ya están ni las palabras sueltas que se parecen a una conocida: con «Cloud» de
    pista, el modelo deja de oír «Claude» y «Cloudflare»."""
    ya = {c.casefold() for c in conocidos}
    palabras = {p for c in ya for p in c.split()}

    def choca(t: str) -> bool:
        return " " not in t and any(
            p.startswith(t) or difflib.SequenceMatcher(None, p, t).ratio() >= PARECIDO
            for p in palabras
        )

    return tuple(t for t in nuevos if t.casefold() not in ya and not choca(t.casefold()))


# --- los nombres de la conversación ---------------------------------------------------------------

DE_CONVERSACION_MAX = 60
TEXTO_MAX = 60_000  # letras que se miran, de lo último hacia atrás: de sobra, y son milisegundos
_RACHA_MAX = 3
_PALABRA = re.compile(r"[^\W_](?:[\w+#]*[^\W_])?")
_LETRAS = re.compile(r"[^\W\d_]+")
# Con tope: una comilla sin cerrar haría recorrer todo el texto una y otra vez.
_CITAS = re.compile(r"```.*?```|«[^»]{0,300}»|\"[^\"\n]{0,300}\"|“[^”]{0,300}”", re.DOTALL)
_RUTA = re.compile(r"[/\\_]|\.\w{1,5}[^\w\s]*$")
_LARGA = 60  # una tirada más larga sin espacios no es una palabra
_ADORNOS = re.compile(r"[*`#>]")
_FRASES = re.compile(r"[|.!?:;,()\n]+|\s[-\u2013\u2014·→]\s")


def _rara(palabra: str) -> bool:
    """Por su forma no es una palabra corriente: mayúscula por dentro («OpenAI») o letras y cifras
    («T3»)."""
    dentro = any(c.isupper() for c in palabra[1:]) and not palabra.isupper()
    return dentro or (palabra[0].isalpha() and any(c.isdigit() for c in palabra))


def _rachas(texto: str, corrientes: set[str]) -> Iterable[list[str]]:
    """Los nombres de un texto, como listas de palabras seguidas. Apunta en `corrientes` las que
    van en minúsculas. La primera de cada frase lleva mayúscula sea lo que sea: no cuenta."""
    lineas = _CITAS.sub(" | ", texto).split("\n")
    limpio = "\n".join(
        " ".join(w for w in ln.split() if len(w) <= _LARGA and not _RUTA.search(w)) for ln in lineas
    )
    for frase in _FRASES.split(_ADORNOS.sub(" ", limpio)):
        racha: list[str] = []
        for i, cruda in enumerate(frase.split()):
            w = cruda.strip("'\u2019…-\"“”«»")
            vale = len(w) <= 25 and _PALABRA.fullmatch(w) is not None
            if vale and w.islower():
                corrientes.add(w)
            nombre = vale and w[0].isupper() and (bool(racha) or (i > 0 and not w.isupper()))
            if vale and (_rara(w) or (nombre and (racha or len(w) > 2))):
                racha.append(w)
                if len(racha) < _RACHA_MAX:
                    continue
            if racha:
                yield racha
            racha = []
        if racha:
            yield racha


def de_conversacion(
    textos: Sequence[str], del_usuario: Iterable[str] = (), maximo: int = DE_CONVERSACION_MAX
) -> list[str]:
    """Los nombres y términos raros de una conversación, por su forma: sin modelo, sin diccionario y
    en milisegundos. `textos` es lo que escribió el asistente, lo último primero. Lo que dictó el
    usuario no da nombres (traería los errores del propio dictado, y el modelo los repetiría): solo
    dice qué palabras son corrientes, igual que lo citado y el código no cuentan.

    Una palabra con mayúscula solo vale si sale dos veces y nunca en minúsculas."""
    corrientes: set[str] = set()
    for t in del_usuario:
        corrientes.update(w for w in _LETRAS.findall(t[:TEXTO_MAX]) if w.islower())
    cuenta: Counter[tuple[str, ...]] = Counter()
    quedan = TEXTO_MAX
    for t in textos:
        if quedan <= 0:
            break
        for racha in _rachas(t[:quedan], corrientes):
            cuenta[tuple(racha)] += 1  # Counter guarda el orden: lo más reciente, primero
        quedan -= len(t)
    # Varias palabras juntas una sola vez pueden ser casualidad: cada una por su lado.
    sueltas: Counter[tuple[str, ...]] = Counter()
    for racha_, n in cuenta.items():
        for trozo in [racha_] if n > 1 or len(racha_) == 1 else [(p,) for p in racha_]:
            sueltas[trozo] += n
    out = [
        " ".join(ps)
        for ps, n in sueltas.items()
        if any(_rara(p) for p in ps) or (n > 1 and any(p.lower() not in corrientes for p in ps))
    ]
    return out[:maximo]


# --- las piezas del modelo ------------------------------------------------------------------------


def cargar_piezas(tokens: Path) -> dict[str, int]:
    """`tokens.txt` de sherpa-onnx: una pieza y su número por línea."""
    out: dict[str, int] = {}
    for linea in tokens.read_text(encoding="utf-8").splitlines():
        pieza, _, n = linea.rpartition(" ")
        if pieza:
            out[pieza] = int(n)
    return out


def en_piezas(frase: str, piezas: dict[str, int]) -> list[str] | None:
    """`frase` partida como la parte el propio modelo (BPE de SentencePiece: se une siempre el par
    vecino cuya unión tiene el número más bajo). Una pista partida de otra forma no casa nunca.
    `None` si lleva letras que el modelo no conoce."""
    s = list("▁" + "▁".join(frase.split()))
    while len(s) > 1:
        i = min(range(len(s) - 1), key=lambda k: piezas.get(s[k] + s[k + 1], len(piezas)))
        if s[i] + s[i + 1] not in piezas:
            break
        s[i : i + 2] = [s[i] + s[i + 1]]
    return s if all(x in piezas for x in s) else None


def pistas(terminos: Iterable[str], piezas: dict[str, int]) -> str:
    """Los términos como los pide `create_stream(hotwords=…)`: piezas con espacios, `/` entre
    términos (así que uno con `/` no puede ir). Una pieza que empieza por `:`, `#` o `@` es para
    sherpa-onnx una opción del término: no la entiende y descarta la lista entera."""
    partidos = (en_piezas(t, piezas) for t in terminos if "/" not in t)
    return "/".join(" ".join(p) for p in partidos if p and not any(x[0] in ":#@" for x in p))


# --- «sale como…» ---------------------------------------------------------------------------------

# Solo la puntuación de una frase: «C#», «100%» o «.env» son la palabra entera.
_BORDES = re.compile(r"^([¿¡\"'«(\[{“]*)(.*?)([.,;:!?…\"'»)\]}”]*)$", re.DOTALL)


def _partes(palabra: str) -> tuple[str, str, str]:
    m = _BORDES.match(palabra)
    assert m is not None  # el patrón casa con cualquier cosa
    return m[1], m[2], m[3]


def corregir_palabras(
    palabras: list[dict[str, Any]], vocabulario: Iterable[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Cambia cada «sale como» por su término en una lista de palabras `{ini, fin, texto}`. Varias
    palabras seguidas pueden quedar en una entrada, con el tiempo de todas y la puntuación de los
    extremos; con una coma o un punto en medio no es el mismo término."""
    formas = sorted(
        (
            ([_partes(p)[1].casefold() for p in a.split()], str(x["termino"]))
            for x in vocabulario
            for a in x.get("alias") or []
        ),
        key=lambda f: -len(f[0]),
    )
    if not formas:
        return palabras
    trozos = [_partes(unicodedata.normalize("NFC", str(p["texto"]))) for p in palabras]
    claves = [t[1].casefold() for t in trozos]
    out: list[dict[str, Any]] = []
    i = 0
    while i < len(palabras):
        for forma, termino in formas:
            n = len(forma)
            if claves[i : i + n] != forma:
                continue
            if any(trozos[k][2] or trozos[k + 1][0] for k in range(i, i + n - 1)):
                continue
            texto = trozos[i][0] + termino + trozos[i + n - 1][2]
            out.append({**palabras[i], **_fin(palabras[i + n - 1]), "texto": texto})
            i += n
            break
        else:
            out.append(palabras[i])
            i += 1
    return out


def en_respuesta(res: dict[str, Any], vocabulario: list[dict[str, Any]]) -> dict[str, Any]:
    """La respuesta de una pasada en vivo (`parcial`) con lo oído ya corregido."""
    if not any(x.get("alias") for x in vocabulario):
        return res
    return {
        **res,
        "palabras": corregir_palabras(res.get("palabras") or [], vocabulario),
        "segmentos": [
            {**s, "texto": corregir(str(s["texto"]), vocabulario)}
            for s in res.get("segmentos") or []
        ],
    }


def _fin(palabra: dict[str, Any]) -> dict[str, Any]:
    return {"fin": palabra["fin"]} if "fin" in palabra else {}


def corregir(texto: str, vocabulario: Iterable[dict[str, Any]]) -> str:
    """Lo mismo sobre un texto; respeta los saltos de línea."""
    voc = list(vocabulario)
    if not any(x.get("alias") for x in voc):
        return texto
    lineas = [[{"texto": w} for w in ln.split()] for ln in texto.split("\n")]
    return "\n".join(" ".join(str(p["texto"]) for p in corregir_palabras(ln, voc)) for ln in lineas)
