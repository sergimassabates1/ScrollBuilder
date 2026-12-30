"""Añadir un proyecto desde la web: qué carpetas valen, cuáles se proponen y cómo se guarda.

Un proyecto añadido es una carpeta en la que las sesiones de Claude pueden escribir
(`permisos.carpetas_escribibles`), así que aquí se decide qué no se puede añadir nunca: la raíz,
la carpeta personal entera y lo que la contiene, lo oculto de la carpeta personal, las carpetas
del sistema, las rutas protegidas de la config, el `plugin_dir` y las carpetas de la propia bandeja.

Se guarda añadiendo una tabla al final del `config.toml`, sin reescribir lo que ya había: el
fichero nuevo se valida con `cargar_config` antes de reemplazar al de siempre.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import sys
import tempfile
import threading
import time
import tomllib
import unicodedata
from collections import Counter
from collections.abc import Callable, Iterator, Mapping, Set
from fnmatch import fnmatchcase
from pathlib import Path
from typing import TYPE_CHECKING, Any

from bandeja import analisis, codex, i18n
from bandeja.config import (
    Config,
    cargar_config,
    carpetas_reales,
    dir_config,
    dir_datos,
    dir_estado,
)

if TYPE_CHECKING:
    from bandeja.store import Store

PROFUNDIDAD_MAX = 4
CANDIDATOS_MAX = 30
TIEMPO_MAX_S = 2.0
NOMBRE_MAX = 60
# Las carpetas que enseña la bienvenida de una vez; las demás, escribiendo la ruta.
CARPETAS_MAX = 300
# `casa` es la carpeta personal en la pestaña Terminal; `quitados`, una ruta de la web.
IDS_RESERVADOS = frozenset({"casa", "quitados"})
_SALTAR = frozenset(
    {"node_modules", "venv", "env", "__pycache__", "site-packages", "Library", "snap"}
)
_SISTEMA = (
    *("/etc", "/usr", "/bin", "/sbin", "/lib", "/lib32", "/lib64", "/boot", "/dev", "/proc"),
    *("/sys", "/root", "/System", "/Library", "/private/etc"),
)
# Con estos, la ruta se leería como un patrón en las reglas de permisos.
_COMODINES = frozenset("*?[]{}")
# El disco de un Mac no suele distinguir mayúsculas: `~/library` es `~/Library`.
_SIN_MAYUSCULAS = sys.platform == "darwin"
# Lo que une o matiza un emoji compuesto (👨‍👩‍👧, banderas): formato, pero no «caracteres raros».
_DE_EMOJI = frozenset({0x200C, 0x200D, *range(0xE0020, 0xE0080)})

# Al lado de la config, lo que ella decía de los proyectos quitados (`proyectos_quitar`).
QUITADOS = "proyectos-quitados.json"
QUITADO = "Este proyecto está quitado. Para seguir, recupéralo en Ajustes, en «Por proyecto»."

_candado = threading.Lock()


def _resolver(ruta: Path) -> Path:
    try:
        return ruta.expanduser().resolve()
    except (OSError, RuntimeError):
        return ruta


def _raro(c: str) -> bool:
    """Controles, sustitutos y formato invisible (p. ej. el que da la vuelta al texto)."""
    return unicodedata.category(c) in ("Cc", "Cf", "Cs") and ord(c) not in _DE_EMOJI


def _partes(ruta: Path | str) -> tuple[str, ...]:
    partes = Path(ruta).parts
    if _SIN_MAYUSCULAS:
        return tuple(unicodedata.normalize("NFC", p).casefold() for p in partes)
    return partes


def _dentro(hija: Path, madre: Path) -> bool:
    """¿Es `hija` la carpeta `madre` o algo que cuelga de ella?"""
    m = _partes(madre)
    return _partes(hija)[: len(m)] == m


def _casa_patron(ruta: tuple[str, ...], patron: tuple[str, ...]) -> bool:
    """¿Casan los tramos de la ruta con los del patrón? `**` vale por cualquier número de tramos
    (también ninguno); `*`, `?` y `[…]`, dentro de un tramo."""
    if not patron:
        return not ruta
    if patron[0] == "**":
        return any(_casa_patron(ruta[i:], patron[1:]) for i in range(len(ruta) + 1))
    return bool(ruta) and fnmatchcase(ruta[0], patron[0]) and _casa_patron(ruta[1:], patron[1:])


def _protegida(cfg: Config, real: Path, *, contiene: bool = True) -> bool:
    """¿Cae la carpeta en las `rutas_protegidas`? Sí si ella (o una que la contiene) casa con el
    patrón, o si dentro tiene una carpeta protegida entera y sin comodines (`~/x/y/**`). Un fichero
    o un patrón con comodines por el medio no cierran las carpetas de encima: su regla `deny`
    sigue valiendo dentro del proyecto. Con `contiene=False`, solo si la protegida es ella (o una
    que la contiene): por dentro de una carpeta que guarda otra protegida sí se puede mirar."""
    for patron in cfg.rutas_protegidas:
        if patron.startswith("//"):  # sintaxis de permisos: `//ruta` es absoluta
            patron = patron[1:]
        if patron.startswith("~"):
            patron = os.path.expanduser(patron)
        tramos = Path(patron).parts
        if not tramos or not (Path(patron).is_absolute() or tramos[0] == "**"):
            continue  # relativa a no se sabe dónde
        n = next((i for i, t in enumerate(tramos) if _COMODINES & set(t)), len(tramos))
        fijo, resto = tramos[:n], tramos[n:]
        base = _resolver(Path(*fijo)) if Path(patron).is_absolute() and fijo else None
        completo = _partes(Path(*(base.parts if base else ()), *resto))
        partes = _partes(real)
        if any(_casa_patron(partes[:i], completo) for i in range(1, len(partes) + 1)):
            return True
        if not contiene or base is None or base == Path(base.anchor):
            # `~/x/**` protege también `~/x`, se mire como se mire.
            if base is not None and resto and all(t == "**" for t in resto) and real == base:
                return True
            continue
        entera = bool(resto) and all(t in ("*", "**") for t in resto)
        # La carpeta protegida en sí (`~/x/**` protege también `~/x`) y las que la contienen.
        if entera and _dentro(real, base):
            return True
        if (entera or (not resto and base.is_dir())) and _dentro(base, real):
            return True
    return False


def _de_la_bandeja(cfg: Config, config_ruta: Path | None) -> tuple[list[Path], list[Path]]:
    """Carpetas y ficheros de la propia bandeja."""
    carpetas = [dir_config(), dir_datos(), dir_estado(), *carpetas_reales()]
    carpetas += [cfg.data_dir, cfg.adjuntos, cfg.visuales, cfg.runs]
    ficheros = [cfg.auth_path, cfg.claves_path, cfg.push, cfg.claves_opencode, cfg.store_path]
    ficheros.append(codex.casa() / "auth.json")
    if config_ruta is not None:
        ficheros.append(config_ruta)
    return [_resolver(p) for p in carpetas], [_resolver(p) for p in ficheros]


class YaAnadida(ValueError):
    """La carpeta ya es un proyecto: `scope` dice cuál."""

    def __init__(self, mensaje: str, scope: str) -> None:
        super().__init__(mensaje)
        self.scope = scope


def validar_ruta(cfg: Config, texto: str, config_ruta: Path | None = None) -> Path:
    """La carpeta real (con `~` y enlaces resueltos) que se puede añadir, o `ValueError` con lo
    que tiene que hacer la persona."""
    texto = texto.strip()
    if not texto:
        raise ValueError(i18n.t("Escribe la ruta de la carpeta, por ejemplo ~/proyectos/mi-web."))
    if any(_raro(c) for c in texto):
        raise ValueError(i18n.t("La ruta tiene caracteres raros. Escríbela otra vez a mano."))
    try:
        ruta = Path(texto).expanduser()
        if not ruta.is_absolute():
            raise ValueError(i18n.t("Escribe la ruta completa: que empiece por ~ o por /."))
        real = ruta.resolve(strict=True)
        es_carpeta = real.is_dir()
        if es_carpeta and not os.access(real, os.R_OK | os.X_OK):
            raise PermissionError(texto)
    except FileNotFoundError:
        raise ValueError(i18n.t("Esa carpeta no existe. Revisa la ruta o créala antes.")) from None
    except (OSError, RuntimeError):
        raise ValueError(
            i18n.t("No puedo abrir esa carpeta. Revisa la ruta y sus permisos.")
        ) from None
    if not es_carpeta:
        raise ValueError(
            i18n.t("Eso es un fichero. Escribe la ruta de la carpeta que lo contiene.")
        )
    if _COMODINES & set(str(real)):
        raise ValueError(
            i18n.t("La ruta no puede llevar * ? [ ] { }. Cambia el nombre de la carpeta.")
        )
    casa = _resolver(Path.home())
    if _dentro(casa, real):
        raise ValueError(
            i18n.t("Esa carpeta abarca toda tu carpeta personal. Elige la carpeta de un proyecto.")
        )
    if _dentro(real, casa):
        partes = _partes(real)[len(casa.parts) :]
        if any(p.startswith(".") for p in partes) or partes[0] == _partes("Library")[0]:
            raise ValueError(
                i18n.t("Las carpetas ocultas o de configuración no se pueden añadir. Elige otra.")
            )
    elif any(_dentro(real, Path(s)) for s in _SISTEMA):
        raise ValueError(i18n.t("Esa es una carpeta del sistema. Elige la carpeta de un proyecto."))
    if _protegida(cfg, real):
        raise ValueError(i18n.t("Esa carpeta está protegida en tu configuración. Elige otra."))
    # Con él dentro de un proyecto, las sesiones podrían cambiar sus propias guardas.
    if cfg.plugin_dir is not None:
        plugin = _resolver(cfg.plugin_dir)
        if _dentro(real, plugin) or _dentro(plugin, real):
            raise ValueError(
                i18n.t("Ahí está el plugin que usan tus sesiones. Elige otra carpeta.")
            )
    carpetas, ficheros = _de_la_bandeja(cfg, config_ruta)
    if any(_dentro(real, c) or _dentro(c, real) for c in carpetas) or any(
        _dentro(f, real) for f in ficheros
    ):
        raise ValueError(
            i18n.t("Ahí guarda Scroll Builder sus datos o su configuración. Elige otra carpeta.")
        )
    for sid, s in cfg.scopes.items():
        if _partes(_resolver(s.repo)) == _partes(real):
            raise YaAnadida(i18n.t("Esa carpeta ya está añadida como «{0}».").format(s.name), sid)
    return real


def _se_puede_mirar(cfg: Config, real: Path, casa: Path, config_ruta: Path | None) -> bool:
    """¿Se enseña esta carpeta y lo que tiene dentro? Solo dentro de la carpeta personal, y nunca
    las ocultas, las protegidas, las de la bandeja ni la del plugin de las sesiones."""
    if not _dentro(real, casa):
        return False
    partes = _partes(real)[len(casa.parts) :]
    if partes and (any(p.startswith(".") for p in partes) or partes[0] == _partes("Library")[0]):
        return False
    if any(_raro(c) for c in str(real)) or _protegida(cfg, real, contiene=False):
        return False
    carpetas = _de_la_bandeja(cfg, config_ruta)[0]
    if cfg.plugin_dir is not None:
        carpetas = [*carpetas, _resolver(cfg.plugin_dir)]
    return not any(_dentro(real, c) for c in carpetas)


def _para_mirar(cfg: Config, texto: str | None, config_ruta: Path | None) -> tuple[Path, Path]:
    """`(carpeta real, personal)` de la carpeta que se quiere ver; sin `texto`, la personal."""
    casa = _resolver(Path.home())
    try:
        real = Path(texto).expanduser().resolve(strict=True) if texto else casa
        if real.is_dir() and _se_puede_mirar(cfg, real, casa, config_ruta):
            return real, casa
    except (OSError, RuntimeError, ValueError):
        pass
    raise ValueError(i18n.t("No puedo abrir esa carpeta. Revisa la ruta y sus permisos."))


def _subcarpetas(carpeta: Path) -> Iterator[Path]:
    """Las carpetas visibles de dentro, sin seguir enlaces."""
    try:
        with os.scandir(carpeta) as entradas:
            for e in entradas:
                if e.name.startswith(".") or e.name in _SALTAR:
                    continue
                if e.is_dir(follow_symlinks=False):
                    yield Path(e.path)
    except OSError:
        return


def ficha(cfg: Config, real: Path, config_ruta: Path | None = None) -> dict[str, Any]:
    """Lo que la pantalla necesita de una carpeta; `elegible` si se puede añadir o ya está."""
    casa = _resolver(Path.home())
    scope, elegible = None, True
    try:
        validar_ruta(cfg, str(real), config_ruta)
    except YaAnadida as e:
        scope = e.scope
    except ValueError:
        elegible = False
    return {
        "nombre": real.name,
        "ruta": str(real),
        "corta": corta(real, casa),
        "elegible": elegible,
        "scope": scope,
        "vacia": _vacia(real),
    }


def _vacia(real: Path) -> bool:
    """Sin nada dentro: al analizarla solo sale su nombre. Ante la duda, no."""
    try:
        return next(real.iterdir(), None) is None
    except OSError:
        return False


def listar(cfg: Config, texto: str | None, config_ruta: Path | None = None) -> dict[str, Any]:
    """Una carpeta y las que tiene dentro, para elegir pulsando. Solo nombres: no abre ficheros."""
    real, casa = _para_mirar(cfg, texto, config_ruta)
    hijas = sorted(_subcarpetas(real), key=lambda p: p.name.casefold())
    visibles = [p for p in hijas if _se_puede_mirar(cfg, p, casa, config_ruta)]
    return {
        **ficha(cfg, real, config_ruta),
        "arriba": None if real == casa else str(real.parent),
        "carpetas": [
            {**ficha(cfg, p, config_ruta), "dentro": next(_subcarpetas(p), None) is not None}
            for p in visibles[:CARPETAS_MAX]
        ],
        "hay_mas": len(visibles) > CARPETAS_MAX,
    }


def crear_carpeta(
    cfg: Config, madre: str | None, nombre: str, config_ruta: Path | None = None
) -> Path:
    """Crea una carpeta vacía para un proyecto nuevo dentro de `madre` (o de la personal)."""
    real, _ = _para_mirar(cfg, madre, config_ruta)
    nombre = " ".join(nombre.split())
    if not nombre:
        raise ValueError(i18n.t("Ponle un nombre a la carpeta."))
    if (
        nombre.startswith((".", "~"))
        or len(nombre) > NOMBRE_MAX
        or {"/", "\\"} & set(nombre)
        or _COMODINES & set(nombre)
        or any(_raro(c) for c in nombre)
    ):
        raise ValueError(
            i18n.t(
                "Ese nombre no vale. Usa letras, números y espacios, sin / ni punto al principio."
            )
        )
    nueva = real / nombre
    # Antes de crear: en un sitio protegido no se deja ni la carpeta vacía.
    if _protegida(cfg, nueva):
        raise ValueError(i18n.t("Esa carpeta está protegida en tu configuración. Elige otra."))
    try:
        nueva.mkdir()
    except FileExistsError:
        raise ValueError(
            i18n.t("Ya hay algo con ese nombre. Elígelo en la lista o usa otro nombre.")
        ) from None
    except (OSError, UnicodeEncodeError):
        raise ValueError(i18n.t("No pude crear la carpeta. Prueba con otro nombre.")) from None
    try:
        return validar_ruta(cfg, str(nueva), config_ruta)
    except ValueError:
        nueva.rmdir()
        raise


def madre(cfg: Config) -> str | None:
    """La carpeta donde el usuario ya tiene sus proyectos (dos o más); si no, la personal."""
    repos = {s.repo.expanduser().resolve() for s in cfg.scopes.values()}
    comun = Counter(r.parent for r in repos).most_common(1)
    if not comun or comun[0][1] < 2 or not comun[0][0].is_relative_to(Path.home().resolve()):
        return None
    return str(comun[0][0])


def corta(ruta: Path, casa: Path) -> str:
    return f"~/{ruta.relative_to(casa)}" if ruta.is_relative_to(casa) else str(ruta)


def repos_git(casa: Path, tiempo_s: float = TIEMPO_MAX_S) -> tuple[list[tuple[float, Path]], bool]:
    """Los repos git bajo `casa`, con la fecha de su último movimiento, sin orden ni filtro.

    Búsqueda acotada: por niveles (lo de arriba antes), hasta `PROFUNDIDAD_MAX`, sin seguir
    enlaces, sin entrar en ocultas ni en dependencias y con tope de tiempo. El segundo valor dice
    si el tiempo se acabó antes de mirarlo todo."""
    limite = time.monotonic() + tiempo_s
    hallados: list[tuple[float, Path]] = []
    nivel = [casa]
    incompleto = False
    for _ in range(PROFUNDIDAD_MAX):
        siguiente: list[Path] = []
        for carpeta in nivel:
            if time.monotonic() > limite:
                incompleto, siguiente = True, []
                break
            try:
                with os.scandir(carpeta) as entradas:
                    hijas = [
                        Path(e.path)
                        for e in entradas
                        if not e.name.startswith(".")
                        and e.name not in _SALTAR
                        and e.is_dir(follow_symlinks=False)
                    ]
            except OSError:
                continue
            for hija in hijas:
                if time.monotonic() > limite:
                    incompleto = True
                    break
                git = hija / ".git"
                try:
                    if os.path.isfile(hija / "pyvenv.cfg"):
                        continue
                    if git.is_dir() and not git.is_symlink():
                        marcas = [git, git / "HEAD", git / "index"]
                        fecha = max(m.stat().st_mtime for m in marcas if m.exists())
                        hallados.append((fecha, hija))
                        continue  # dentro de un repo no se busca
                except OSError:
                    continue
                siguiente.append(hija)
        nivel = siguiente
    return hallados, incompleto


def candidatos(
    cfg: Config, config_ruta: Path | None = None, *, tiempo_s: float = TIEMPO_MAX_S
) -> tuple[list[dict[str, Any]], bool]:
    """Los repos git bajo la carpeta personal que aún no son proyectos, el más reciente primero.
    `cambiado`: segundos desde 1970; `logo`: si trae uno que enseñar (`logo_de`)."""
    casa = _resolver(Path.home())
    hallados, incompleto = repos_git(casa, tiempo_s)
    out: list[dict[str, Any]] = []
    for fecha, repo in sorted(hallados, key=lambda x: (-x[0], str(x[1]))):
        try:
            validar_ruta(cfg, str(repo), config_ruta)
        except ValueError:
            continue
        out.append(
            {
                "ruta": str(repo),
                "nombre": repo.name,
                "corta": corta(repo, casa),
                "cambiado": int(fecha),
                "logo": bool(_logos_posibles(repo)),
            }
        )
        if len(out) == CANDIDATOS_MAX:
            break
    return out, incompleto


# Donde suele estar el logo: se miran solo estas, para no recorrer cada carpeta entera.
_DONDE_LOGO = (
    "",
    "public",
    "static",
    "assets",
    "src/assets",
    "web",
    "img",
    "images",
    "docs",
    "app",
    "icons",
    "public/icons",
    "assets/images",
)


def _logos_posibles(repo: Path) -> list[str]:
    hallados: list[str] = []
    for sub in _DONDE_LOGO:
        carpeta = repo / sub
        try:
            if not carpeta.resolve().is_relative_to(repo):
                continue
            with os.scandir(carpeta) as entradas:
                for e in entradas:
                    rel = f"{sub}/{e.name}" if sub else e.name
                    if analisis.puede_ser_logo(rel) and e.is_file(follow_symlinks=False):
                        hallados.append(rel)
        except (OSError, RuntimeError):
            continue
    return hallados


def logo_de(cfg: Config, texto: str, config_ruta: Path | None = None) -> analisis.Logo | None:
    """El logo que trae una carpeta, solo de las que se pueden mirar."""
    real, _ = _para_mirar(cfg, texto, config_ruta)
    return analisis.logo(real, _logos_posibles(real))


def editable(config_ruta: Path | None) -> bool:
    """¿Puede esta bandeja añadir proyectos desde la web? Hace falta un TOML donde escribirlos."""
    if config_ruta is None or config_ruta.suffix.lower() != ".toml":
        return False
    carpeta = config_ruta.resolve().parent
    return os.access(carpeta, os.W_OK) if carpeta.exists() else True


def carpeta_plugins() -> Path:
    """Donde quedan los plugins de quien aún no tiene ningún proyecto."""
    return Path.home() / "scrollbuilder-plugins"


def es_carpeta_plugins(repo: Path) -> bool:
    return _partes(_resolver(repo)) == _partes(_resolver(carpeta_plugins()))


def anadir_plugins(cfg: Config, config_ruta: Path | None) -> str | None:
    """«Crear uno» sin proyectos: el chat sin proyecto no puede escribir, así que se añade
    `carpeta_plugins` como proyecto «Plugins» y devuelve su id. None si ya hay otros proyectos o
    esta bandeja no puede añadirlos."""
    for sid, s in cfg.scopes.items():
        if es_carpeta_plugins(s.repo):
            return sid
    if cfg.scopes or not editable(config_ruta):
        return None
    carpeta = carpeta_plugins()
    try:
        carpeta.mkdir(exist_ok=True)
    except OSError as e:
        raise ValueError(
            i18n.t("No pude escribir en {0} ({1}). Revisa sus permisos.").format(
                carpeta, e.strerror
            )
        ) from None
    return anadir(cfg, config_ruta, str(carpeta), "Plugins")[0]


def _slug(nombre: str, usados: set[str]) -> str:
    plano = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode()
    base = re.sub(r"[^a-z0-9]+", "-", plano.lower()).strip("-")[:40].rstrip("-") or "proyecto"
    sid, n = base, 1
    while sid in usados:
        n += 1
        sid = f"{base}-{n}"
    return sid


def _cadena_toml(texto: str) -> str:
    """Una cadena básica de TOML, bien escapada."""
    out = []
    for c in texto:
        if c in '"\\':
            out.append("\\" + c)
        elif ord(c) < 0x20 or ord(c) == 0x7F:
            out.append(f"\\u{ord(c):04X}")
        else:
            out.append(c)
    return '"' + "".join(out) + '"'


def _sin_proyectos(cfg: Config) -> dict[str, Any]:
    return cfg.model_dump(mode="json", exclude={"scopes"})


def quitados_de(config_ruta: Path | None) -> dict[str, dict[str, Any]]:
    """Id → `{name, at, config?}` de cada proyecto quitado (`config`: lo que ella decía de él)."""
    if config_ruta is None:
        return {}
    try:
        datos = json.loads((config_ruta.resolve().parent / QUITADOS).read_text(encoding="utf-8"))
        return {
            str(sid): {**a, "name": str(a.get("name") or sid), "at": str(a.get("at") or "")}
            for sid, a in datos.items()
        }
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, AttributeError, TypeError):
        raise ValueError(
            i18n.t("No pude leer {0}. Revísalo y vuelve a probar.").format(QUITADOS)
        ) from None


def quitados_del_tablero(store: Store) -> set[str]:
    """Los que la ficha da por quitados: lo suyo no se enseña ni se cuenta hasta recuperarlos."""
    fichas = ((d["id"], d["data"]) for d in store.list("scopes"))
    return {sid for sid, f in fichas if f.get("fuera") and "quitado" in f}


def quitado_en(config_ruta: Path | None, real: Path) -> tuple[str, str] | None:
    """`(id, nombre)` del proyecto quitado que tenía esa carpeta, si lo hay."""
    for sid, apunte in quitados_de(config_ruta).items():
        repo = (apunte.get("config") or {}).get("repo")
        if isinstance(repo, str) and _partes(_resolver(Path(repo))) == _partes(real):
            return sid, apunte["name"]
    return None


def tabla_de(datos: Mapping[str, Any]) -> str:
    """La tabla del TOML donde están los proyectos."""
    return "scopes" if "scopes" in datos and "proyectos" not in datos else "proyectos"


def _valor_toml(valor: Any) -> str:
    if isinstance(valor, bool):
        return "true" if valor else "false"
    if isinstance(valor, int | float):
        return repr(valor)
    if isinstance(valor, str):
        return _cadena_toml(valor)
    if isinstance(valor, list):
        return "[" + ", ".join(_valor_toml(v) for v in valor) + "]"
    if isinstance(valor, dict):
        pares = (f"{_cadena_toml(str(k))} = {_valor_toml(v)}" for k, v in valor.items())
        return "{ " + ", ".join(pares) + " }" if valor else "{}"
    raise ValueError(f"valor TOML: {type(valor).__name__}")


def con_tabla(texto: str, tabla: str, sid: str, ficha: Mapping[str, Any]) -> str:
    """El TOML con el proyecto `sid` al final, en su propia tabla."""
    salto = "\r\n" if "\r\n" in texto else "\n"
    clave = sid if re.fullmatch(r"[A-Za-z0-9_-]+", sid) else _cadena_toml(sid)
    lineas = [f"[{tabla}.{clave}]", *(f"{k} = {_valor_toml(v)}" for k, v in ficha.items())]
    if texto and not texto.endswith("\n"):
        texto += salto
    return texto + (salto if texto else "") + salto.join(lineas) + salto


def sin_en_linea(texto: str, datos: Mapping[str, Any], tabla: str) -> str:
    """Con los proyectos en una sola línea (`proyectos = { … }`), el TOML no admite otra tabla
    detrás: esa línea pasa a una tabla por proyecto, al final. Si no está así, el mismo texto."""
    linea = rf"^[ \t]*{tabla}[ \t]*=[ \t]*\{{.*\}}[ \t]*(#.*?)?(\r?\n|\Z)"
    for m in re.finditer(linea, texto, re.M):
        with contextlib.suppress(ValueError):  # la de otra tabla (`[ext.algo]`) no es esta
            if datos.get(tabla) == tomllib.loads(m[0]).get(tabla):
                break
    else:
        return texto
    comentario = f"{m[1]}{m[2]}" if m[1] else ""
    texto = texto[: m.start()] + comentario + texto[m.end() :]
    for sid, ficha in datos[tabla].items():
        texto = con_tabla(texto, tabla, sid, ficha)
    return texto


def reemplazar(
    destino: Path,
    nuevo: str,
    modo: int,
    previa: Config | None,
    vale: Callable[[Config], bool],
    a_mano: str,
    antes: Callable[[], Callable[[], object]] | None = None,
) -> Config:
    """Cambia la config por `nuevo` de una vez y devuelve la leída. Antes comprueba que se lee, que
    los proyectos son los que tocan (`vale`) y que lo demás sigue igual; si no, `ValueError` con
    `a_mano` y el fichero intacto."""
    destino.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp_nombre = tempfile.mkstemp(dir=destino.parent, prefix=".config-", suffix=".toml")
    tmp = Path(tmp_nombre)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(nuevo)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, modo)
        try:
            revisada = cargar_config(tmp)
        except ValueError:
            raise ValueError(a_mano) from None
        if not vale(revisada) or (
            previa is not None and _sin_proyectos(revisada) != _sin_proyectos(previa)
        ):
            raise ValueError(a_mano)
        deshacer = antes() if antes else None
        try:
            os.replace(tmp, destino)
        except BaseException:
            if deshacer is not None:
                deshacer()
            raise
    finally:
        tmp.unlink(missing_ok=True)
    return revisada


def limpiar_nombre(nombre: str) -> str:
    """El nombre tal como se guarda: sin caracteres raros, espacios de sobra ni pasarse de largo."""
    return limpiar_texto(nombre)[:NOMBRE_MAX].strip()


def limpiar_texto(texto: str) -> str:
    """En una línea, sin caracteres raros ni espacios de sobra."""
    return " ".join("".join(" " if _raro(c) else c for c in texto).split())


# Recibe el id que va a tener el proyecto, justo antes de escribir la config, y devuelve cómo
# deshacer lo suyo si la config no llega a escribirse.
Antes = Callable[[str], Callable[[], object]]


def anadir(
    cfg: Config,
    config_ruta: Path | None,
    ruta: str,
    nombre: str | None = None,
    *,
    ocupados: Set[str] = frozenset(),
    antes: Antes | None = None,
    sid: str | None = None,
) -> tuple[str, str]:
    """Añade el proyecto a la config (fichero y memoria) y devuelve `(id, nombre)`.

    `cfg` es el objeto que comparten la web, el runner y los permisos: queda disponible sin
    reiniciar. `ocupados`: ids que tampoco se pueden usar. `sid`: el id, si el proyecto ya lo tiene
    (está en el tablero, sin carpeta)."""
    if config_ruta is None:
        raise ValueError(
            i18n.t(
                "Scroll Builder arrancó sin fichero de configuración: añade el "
                "proyecto en el código que la arranca."
            )
        )
    if config_ruta.suffix.lower() != ".toml":
        raise ValueError(
            i18n.t(
                "Tu configuración no es un TOML. Añade el proyecto a mano en {0} y "
                "reinicia Scroll Builder."
            ).format(config_ruta)
        )
    with _candado:
        real = validar_ruta(cfg, ruta, config_ruta)
        if (previo := quitado_en(config_ruta, real)) is not None:
            raise ValueError(
                i18n.t(
                    "Esa carpeta es la de «{0}», un proyecto que quitaste. Recupéralo en "
                    "Ajustes, en «Por proyecto»."
                ).format(previo[1])
            )
        limpio = limpiar_nombre(nombre or real.name) or "Proyecto"
        try:
            str(real).encode()
        except UnicodeEncodeError:
            raise ValueError(
                i18n.t("El nombre de la carpeta no es texto válido. Cámbialo y vuelve a probar.")
            ) from None
        try:
            sid = _guardar(cfg, config_ruta.resolve(), real, limpio, ocupados, antes, sid)
        except OSError as e:
            raise ValueError(
                i18n.t("No pude escribir en {0} ({1}). Revisa sus permisos.").format(
                    config_ruta, e.strerror
                )
            ) from None
    return sid, limpio


def _guardar(
    cfg: Config,
    destino: Path,
    repo: Path,
    nombre: str,
    ocupados: Set[str],
    antes: Antes | None,
    fijo: str | None = None,
) -> str:
    previa: Config | None = None
    datos: dict[str, Any] = {}
    modo = 0o600
    if destino.exists():
        modo = destino.stat().st_mode & 0o7777
        try:
            with destino.open(encoding="utf-8", newline="") as f:
                texto = f.read()
            datos = tomllib.loads(texto)
            previa = cargar_config(destino)
        except ValueError:  # TOML roto, campo desconocido o codificación
            raise ValueError(
                i18n.t(
                    "Tu configuración tiene un error. Ejecuta `bandeja doctor`, "
                    "corrige {0} y vuelve a probar."
                ).format(destino)
            ) from None
    else:
        texto = "# Configuración de la bandeja. Guía completa: README de la bandeja.\n"
        if cfg.port != Config().port:
            texto += f"port = {cfg.port}\n"
    en_disco = previa.scopes if previa else {}
    if any(_partes(_resolver(s.repo)) == _partes(repo) for s in en_disco.values()):
        raise ValueError(
            i18n.t("Esa carpeta ya está en tu configuración: reinicia Scroll Builder para verla.")
        )
    quitados = set(quitados_de(destino))  # su id guarda sus conversaciones: no se da a otro
    usados = set(cfg.scopes) | set(en_disco) | IDS_RESERVADOS | quitados
    if fijo in usados:
        raise ValueError(i18n.t("Ese proyecto ya tiene su carpeta."))
    sid = fijo or _slug(nombre, usados | ocupados)
    tabla = tabla_de(datos)
    texto = sin_en_linea(texto, datos, tabla)
    nuevo = con_tabla(texto, tabla, sid, {"repo": str(repo), "name": nombre})
    a_mano = i18n.t(
        "No puedo añadirlo sin tocar lo que ya tienes. Añádelo a mano en "
        "{0} con una tabla [{1}.{2}] y reinicia Scroll Builder."
    ).format(destino, tabla, sid)
    revisada = reemplazar(
        destino,
        nuevo,
        modo,
        previa,
        lambda c: (
            c.scopes.get(sid) is not None
            and c.scopes[sid].repo == repo
            and {k: v for k, v in c.scopes.items() if k != sid} == en_disco
        ),
        a_mano,
        (lambda: antes(sid)) if antes else None,
    )
    alta = revisada.scopes[sid]
    # Un diccionario nuevo (no se muta el de antes): quien lo esté recorriendo no se entera.
    cfg.scopes = {**cfg.scopes, sid: alta}
    return sid


# --- `bandeja proyectos`: id y nombre, y nada más de la config -----------------------------------


def del_tablero(store: Store) -> list[str]:
    """Los ids de los proyectos que enseña la app: los de la config y los del tablero."""
    from bandeja.circulo import proyectos

    return [p["id"] for p in proyectos(cargar_config(), store)]


def orden() -> int:
    from bandeja import cli_tablero
    from bandeja.circulo import proyectos
    from bandeja.store import Store

    try:
        lista = proyectos(cargar_config(), Store(cli_tablero.db_path()))
    except (OSError, ValueError):  # el detalle podría enseñar rutas o valores de la config
        print(
            i18n.t("error: no se puede leer la configuración; mira `bandeja doctor`"),
            file=sys.stderr,
        )
        return 1
    salida = [{"id": p["id"], "nombre": p["name"]} for p in lista]
    print(json.dumps(salida, ensure_ascii=False, indent=2))
    return 0
