#!/usr/bin/env python3
"""Guarda `PreToolUse` de este repositorio, que es público.

El gancho `pre-push` de git ve lo que se sube con git; aquí se mira lo que se escaparía por otro
lado al trabajar con Claude Code:

- texto que sale por `gh` (título y cuerpo de PR o incidencia, comentarios, reviews, releases y
  `gh api`): no puede llevar rutas de tu equipo, correos ni claves;
- `gh pr checkout` y bajar `pull/N/head` de alguien que no sea la cuenta dueña ni tú;
- un push a mano a `gh-pages`: la web se publica con su script, no a mano.

Protege de accidentes, no de quien quiera saltárselo (no ve `curl` ni lo que haga un script).
Si tienes un revisor propio (con tu lista de nombres privados, fuera del repo), apúntalo con
`git config revision.script <ruta>` y se usa además del de aquí. Un fallo de la guarda no deja
pasar lo que iba a mirar.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SOSPECHA = re.compile(r"\bgh\b|pull/|push")
MOTIVO_WEB = "la web (rama gh-pages) se publica con su script, nunca con un push a mano"


def _bloquear_sin_guarda(error: BaseException) -> None:
    """No se pudo cargar el lector de órdenes: lo que podría ser nuestro no pasa."""
    try:
        orden = str(json.load(sys.stdin).get("tool_input", {}).get("command") or "")
    except (ValueError, AttributeError):
        orden = "push"
    if SOSPECHA.search(re.sub(r"\\\r?\n|[\\'\"]", "", orden)):
        print(f"La guarda del repo público no carga ({error!r}): la orden no se ejecuta.",
              file=sys.stderr)  # fmt: skip
        sys.exit(2)
    sys.exit(0)


try:
    sys.path.insert(0, str(RAIZ / "src"))
    from bandeja.guardas import git_push as g
except BaseException as e:
    if __name__ != "__main__":
        raise
    _bloquear_sin_guarda(e)

VIVO = "\x01"  # donde la shell pondrá algo que desde aquí no se ve
URL_DE_REPO = re.compile(r"github\.com/([\w.-]+/[\w.-]+)/(?:pull|issues|releases|commit)\b", re.I)
REF_DE_PR = re.compile(r"(?:^|[:+/])pull/(\d+|\*)/(?:head|merge)")
# Lo que nunca debe salir. Los correos `noreply` y los de dominios de ejemplo sí valen.
DATOS = (
    ("una ruta de tu equipo", re.compile(r"(?:/home/|/Users/|[A-Z]:\\Users\\)(?!<|\.\.\.)[\w.-]+")),
    ("una clave", re.compile(r"\b(?:sk-[\w-]{20,}|gh[pousr]_\w{30,}|github_pat_\w{30,}"
                             r"|AKIA[0-9A-Z]{16})")),
    ("una clave privada", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("un correo", re.compile(
        r"\b(?!no-?reply@|git@github\.com)[\w.+-]+@(?!users\.noreply\.github\.com)"
        r"(?![\w.-]*(?:example|ejemplo|invalid|\.test\b))[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b", re.I)),
)  # fmt: skip

# Por orden de `gh`: letras cortas que llevan texto, la de fichero y las demás que llevan valor
_PR = (("t", "b"), "F", "BHalmprTR")
_NOTA = (("b",), "F", "R")
_CIERRE = (("c",), "", "rR")
_RELEASE = (("t", "n"), "F", "R")
PUBLICAN: dict[tuple[str, str], tuple[tuple[str, ...], str, str]] = {
    **{("pr", x): _PR for x in ("create", "new", "edit")},
    **{("issue", x): _PR for x in ("create", "new", "edit")},
    ("pr", "comment"): _NOTA,
    ("issue", "comment"): _NOTA,
    ("pr", "review"): _NOTA,
    ("pr", "merge"): (("t", "b"), "F", "AR"),
    **{(a, x): _CIERRE for a in ("pr", "issue") for x in ("close", "reopen")},
    **{("release", x): _RELEASE for x in ("create", "new", "edit", "upload")},
}
TEXTO_LARGO = {"--title", "--body", "--notes", "--comment", "--subject"}
FICHERO_LARGO = {"--body-file", "--notes-file"}
OTRO_LARGO = {
    "--repo", "--base", "--head", "--assignee", "--label", "--milestone", "--project", "--reviewer",
    "--template", "--target", "--reason", "--author-email", "--match-head-commit", "--recover",
    "--discussion-category", "--notes-start-tag", "--add-label", "--remove-label",
}  # fmt: skip
API_CON_VALOR = {
    "-X", "--method", "-H", "--header", "-f", "--raw-field", "-F", "--field", "--input", "-q",
    "--jq", "-t", "--template", "--hostname", "--cache", "-p", "--preview",
}  # fmt: skip

Autor = Callable[[str, str], bool]


class Denegado(Exception):
    """El motivo por el que la orden no pasa."""


def _salida(args: list[str], cwd: str | None = None, plazo: int = 10) -> str:
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=plazo, check=False,
                           cwd=cwd if cwd and os.path.isdir(cwd) else None)  # fmt: skip
    except (OSError, ValueError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def _repo(valor: str) -> str:
    """«dueño/repo» en minúsculas desde `-R`, una URL, un remoto SSH o `host/dueño/repo`."""
    valor = re.sub(r"^(https?://|ssh://)?(git@)?(github\.com[:/])?", "", valor.strip(), flags=re.I)
    return valor.removesuffix("/").removesuffix(".git").lower()


def publico() -> str:
    """El «dueño/repo» de este clon (el de `origin`)."""
    return _repo(_salida(["git", "-C", str(RAIZ), "remote", "get-url", "origin"]))


def _es_clon(cwd: str) -> bool:
    if cwd == g.INCIERTO:
        return False
    remotos = _salida(["git", "-C", cwd, "remote", "-v"]).split()
    return any(_repo(x) == publico() for x in remotos)


def _de_confianza(seleccion: str, cwd: str) -> bool:
    """¿El PR es de la cuenta dueña o de quien está trabajando?"""
    autor = _salida(["gh", "pr", "view", seleccion, "--repo", publico(), "--json", "author",
                     "--jq", ".author.login"], cwd, 20).lower()  # fmt: skip
    if not autor:
        return False
    if autor == publico().partition("/")[0]:
        return True
    return autor == _salida(["gh", "api", "user", "--jq", ".login"], cwd, 20).lower()


def _marcar(texto: str) -> str:
    """Cambia por `VIVO` cada `$…` y comilla invertida que la shell expande (no entre simples)."""
    out: list[str] = []
    comilla = ""
    i, n = 0, len(texto)
    while i < n:
        c = texto[i]
        if c == "\\" and comilla != "'":
            out.append(texto[i : i + 2])
            i += 2
            continue
        if c in "'\"" and comilla in ("", c):
            comilla = "" if comilla else c
        elif comilla != "'" and (
            c == "`" or (c == "$" and re.match(r"[A-Za-z0-9_{(@*#?'\"]", texto[i + 1 : i + 2]))
        ):
            c = VIVO
        out.append(c)
        i += 1
    return "".join(out)


def _leer(ruta: str, cwd: str, comando: str) -> str:
    """El texto de un fichero que la orden va a publicar, tal como estará cuando corra."""
    if ruta == "-":
        raise Denegado("el texto llega por stdin y no se puede revisar")
    if VIVO in ruta or any(c in ruta for c in "*?["):
        raise Denegado("la ruta del fichero lleva variables o comodines: escríbela entera")
    p = Path(os.path.expanduser(ruta))
    if not p.is_absolute():
        if cwd == g.INCIERTO:
            raise Denegado(f"no se sabe desde dónde se lee {ruta}: usa la ruta absoluta")
        p = Path(cwd, p)
    if comando.count(p.name) > 1:
        raise Denegado(f"la orden nombra {p.name} más de una vez: escríbelo en una llamada aparte")
    if not p.is_file():
        raise Denegado(f"no existe {p}: escríbelo antes, en una llamada aparte")
    datos = p.read_bytes()
    if b"\0" in datos or len(datos) > 1_000_000:
        raise Denegado(f"{p.name} es binario o enorme y no se puede revisar")
    return datos.decode("utf-8", "replace")


def _revisar(textos: list[str]) -> None:
    if not textos:
        return
    if any(VIVO in t for t in textos):
        raise Denegado(
            "el título o el cuerpo sale de una variable o de una orden: escríbelo en un fichero "
            "y usa --body-file (el título, literal)"
        )
    todo = "\n".join(textos) + "\n"
    hallado = [f"{que}: {m[0][:60]}" for que, patron in DATOS if (m := patron.search(todo))]
    propio = _salida(["git", "-C", str(RAIZ), "config", "--get", "revision.script"])
    if propio and not hallado:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt") as f:
            f.write(todo)
            f.flush()
            r = subprocess.run([sys.executable, "-I", propio, "--historial", f.name],
                               capture_output=True, text=True, timeout=30, check=False)  # fmt: skip
        if r.returncode != 0:
            hallado = [(r.stdout + r.stderr).strip()[:600] or "tu revisor ha fallado"]
    if hallado:
        raise Denegado("el texto lleva datos que no se pueden publicar:\n" + "\n".join(hallado))


def _textos(
    orden: tuple[str, str], args: list[str], cwd: str, comando: str
) -> tuple[list[str], list[str]]:
    """(textos que se publican, argumentos sueltos) de `gh <pr|issue|release> <verbo> …`."""
    cortas, fichero, otras = PUBLICAN[orden]
    textos: list[str] = []
    sueltos: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        clase = valor = None
        if a.startswith("--"):
            nombre, igual, pegado = a.partition("=")
            if nombre in TEXTO_LARGO:
                clase = "texto"
            elif nombre in FICHERO_LARGO:
                clase = "fichero"
            elif nombre in OTRO_LARGO:
                clase = "otro"
            valor = pegado if igual else None
        elif a.startswith("-") and len(a) > 1:
            for k, letra in enumerate(a[1:], 1):
                if letra in cortas:
                    clase = "texto"
                elif letra == fichero:
                    clase = "fichero"
                elif letra in otras:
                    clase = "otro"
                if clase:
                    valor = a[k + 1 :].removeprefix("=") or None
                    break
        else:
            sueltos.append(a)
        if clase:
            if valor is None:
                i += 1
                valor = args[i] if i < len(args) else ""
            if clase == "texto":
                textos.append(valor)
            elif clase == "fichero":
                textos.append(_leer(valor, cwd, comando))
        i += 1
    return textos, sueltos


def _api(args: list[str], cwd: str, comando: str) -> None:
    """`gh api …` que escribe: revisa la consulta, los campos y el cuerpo."""
    metodo = ruta = ""
    campos: list[tuple[bool, str]] = []  # (¿admite `@fichero`?, clave=valor)
    entrada: str | None = None
    i = 0
    while i < len(args):
        a = args[i]
        nombre, valor = a, None
        if a.startswith("--") and "=" in a:
            nombre, valor = a.split("=", 1)
        elif len(a) > 2 and a[:2] in ("-X", "-f", "-F"):
            nombre, valor = a[:2], a[2:].removeprefix("=")
        if nombre in API_CON_VALOR:
            if valor is None:
                i += 1
                valor = args[i] if i < len(args) else ""
            if nombre in ("-X", "--method"):
                metodo = valor.upper()
            elif nombre in ("-f", "--raw-field"):
                campos.append((False, valor))
            elif nombre in ("-F", "--field"):
                campos.append((True, valor))
            elif nombre == "--input":
                entrada = valor
        elif not a.startswith("-") and not ruta:
            ruta = a
        i += 1
    metodo = metodo or ("POST" if campos or entrada is not None else "GET")
    if metodo == "GET":
        return
    if ruta == "graphql" and entrada is None:
        consulta = " ".join(v for _, v in campos if v.startswith("query="))
        if "mutation" not in consulta and VIVO not in consulta and "=@" not in consulta:
            return
    if re.search(r"/(contents|git)/", ruta):
        raise Denegado("los ficheros se suben con `git push`, no con la API")
    textos = [ruta.partition("?")[2]] if "?" in ruta else []
    for con_arroba, campo in campos:
        valor = campo.partition("=")[2]
        if con_arroba and valor.startswith("@"):
            valor = _leer(valor[1:], cwd, comando)
        textos.append(valor)
    if entrada is not None:
        textos.append(_leer(entrada, cwd, comando))
    _revisar(textos)


def _gh(
    seg: list[str], env: dict[str, str], cwd: str, comando: str, xargs: bool, autor: Autor
) -> None:
    args = seg[1:]
    nombrados: list[str] = []
    resto: list[str] = []
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("-R", "--repo") and i + 1 < len(args):
            nombrados.append(args[i + 1])
            i += 2
            continue
        if a.startswith("--repo=") or (a.startswith("-R") and len(a) > 2):
            nombrados.append(a[7:] if a.startswith("--") else a[2:].removeprefix("="))
        else:
            resto.append(a)
        i += 1
    if not resto:
        return
    if resto[0] == "api":
        orden = ("api", "")
        ruta = next((x for x in resto[1:] if re.match(r"/?repos/|https://", x)), "")
        m = re.search(r"(?:^|/)repos/([^/?]+/[^/?]+)", ruta)
        if m and "{" not in m[1]:  # `{owner}/{repo}` sale del directorio
            nombrados = [m[1]]
        despues = resto[1:]
    else:
        if resto[0] == "co":
            resto = ["pr", "checkout", *resto[1:]]
        orden = (resto[0], resto[1] if len(resto) > 1 else "")
        despues = resto[2:]
        if orden not in PUBLICAN and orden != ("pr", "checkout"):
            return
        nombrados += [m[1] for x in despues[:1] if (m := URL_DE_REPO.search(x))]
    nombrados = nombrados or ([env["GH_REPO"]] if env.get("GH_REPO") else [])
    nombre = publico().partition("/")[2]
    if nombrados and not any(VIVO in x for x in nombrados):
        va = any(_repo(x) == publico() for x in nombrados)
    else:
        dudoso = cwd == g.INCIERTO or bool(nombrados)
        va = _es_clon(cwd) or (dudoso and nombre in comando.lower())
    if not va:
        return
    try:
        if xargs:
            raise Denegado("tras `xargs` los argumentos llegan por la entrada y no se ven")
        if orden == ("pr", "checkout"):
            _de_la_casa(next((x for x in despues if not x.startswith("-")), ""), cwd, autor)
        elif orden[0] == "api":
            _api(despues, cwd, comando)
        else:
            textos, sueltos = _textos(orden, despues, cwd, comando)
            if orden[0] == "release" and orden[1] in ("create", "new", "upload"):
                for adjunto in sueltos[1:]:  # el primero es la etiqueta
                    fichero, _, rotulo = adjunto.partition("#")
                    textos += [rotulo, Path(fichero).name, _leer(fichero, cwd, comando)]
            _revisar(textos)
    except Denegado:
        raise
    except Exception as e:  # ya se sabe que va al repo público: ante la duda, no sale
        raise Denegado(f"error al revisar la orden ({type(e).__name__})") from e


def _de_la_casa(seleccion: str, cwd: str, autor: Autor) -> None:
    if not (seleccion and VIVO not in seleccion and autor(seleccion, cwd)):
        raise Denegado(
            f"el PR {seleccion or '?'} no es tuyo ni de la cuenta dueña: un PR de fuera no se baja "
            "ni se ejecuta en tu equipo; revísalo con `gh pr diff`"
        )


def _push(args: list[str], cwd: str, comando: str) -> None:
    """Un push a mano de `gh-pages` de este repo."""
    rama = _salida(["git", "-C", cwd, "rev-parse", "--abbrev-ref", "HEAD"])
    if "gh-pages" not in comando and rama != "gh-pages":
        return
    remoto = next((a for a in args if not a.startswith("-")), "") or "origin"
    if "/" not in remoto and ":" not in remoto:
        remoto = _salida(["git", "-C", cwd, "remote", "get-url", "--push", remoto])
    if not remoto or _repo(remoto) == publico():
        raise Denegado(MOTIVO_WEB)


def _git(seg: list[str], env: dict[str, str], cwd: str, comando: str, autor: Autor) -> None:
    i, trabajo, _ = g._cabeza(seg, cwd, env)
    if i >= len(seg):
        return
    if seg[i] == "push":
        _push(seg[i + 1 :], trabajo, comando)
    if seg[i] not in ("fetch", "pull"):
        return
    refs = [m[1] for x in seg[i + 1 :] if (m := REF_DE_PR.search(x))]
    if not refs or not (_es_clon(trabajo) or any(_repo(x) == publico() for x in seg)):
        return
    for n in refs:
        _de_la_casa("" if n == "*" else n, trabajo, autor)


def _evalua(comando: str, cwd: str, autor: Autor, nivel: int, entero: str) -> None:
    if nivel > g.MAX_PROFUNDIDAD:
        return
    for cuerpo in g._sustituciones(comando):
        _evalua(cuerpo, cwd, autor, nivel + 1, entero)
    exportado: dict[str, str] = {}
    for seg in g._segmentos(g._tokens(_marcar(comando))):
        if os.path.basename(seg[0]) in ("cd", "pushd") and len(seg) > 1:
            cwd = g._ruta(cwd, seg[1])
            continue
        if seg[0] == "export":
            exportado.update(x.split("=", 1) for x in seg[1:] if "=" in x)
            continue
        seg, env, envoltorios = g.desenvolver(seg)
        if not seg:
            continue
        env = {**exportado, **env}
        base = os.path.basename(seg[0])
        if base == "gh":
            _gh(seg, env, cwd, entero, "xargs" in envoltorios, autor)
        elif base == "git":
            _git(seg, env, cwd, entero, autor)
        elif base == "eval":
            _evalua(" ".join(seg[1:]).replace(VIVO, "$"), cwd, autor, nivel + 1, entero)
        elif base in g.SHELLS:
            for k, tok in enumerate(seg[1:], 1):
                if tok.startswith("-") and not tok.startswith("--") and "c" in tok:
                    if k + 1 < len(seg):
                        dentro = seg[k + 1].replace(VIVO, "$")
                        _evalua(dentro, cwd, autor, nivel + 1, entero)
                    break


def evaluar(comando: str, cwd: str, autor: Autor = _de_confianza) -> str | None:
    """Motivo por el que la orden se deniega, o None."""
    comando = comando.replace("\\\r\n", "").replace("\\\n", "")
    try:
        _evalua(g._sin_comentarios(comando), cwd or os.getcwd(), autor, 0, comando)
    except Denegado as e:
        return str(e)
    return None


def main() -> None:
    comando = ""
    try:
        entrada = json.loads(sys.stdin.read() or "{}")
        if entrada.get("tool_name") not in ("Bash", "Monitor"):
            return
        comando = str((entrada.get("tool_input") or {}).get("command") or "")
        if not SOSPECHA.search(re.sub(r"\\\r?\n|[\\'\"]", "", comando)):
            return
        motivo = evaluar(comando, str(entrada.get("cwd") or Path.cwd()))
    except Exception as e:
        print(f"guarda del repo público: {type(e).__name__}: {e}", file=sys.stderr)
        sys.exit(2 if SOSPECHA.search(comando) else 0)
    if motivo:
        salida = {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": f"Bloqueado, este repositorio es público: {motivo}",
        }
        print(json.dumps({"hookSpecificOutput": salida}, ensure_ascii=False))


if __name__ == "__main__":
    main()
