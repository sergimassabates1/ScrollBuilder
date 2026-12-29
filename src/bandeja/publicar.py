"""Publicar la web de un proyecto: se aprueba una vez y después es un toque.

Una **receta** dice qué carpeta del proyecto sale, con qué comando se construye (si hace falta) y a
qué destino (`publicar_destinos`). La escribe Claude (`publicar_mcp`) o la persona. **Publica la
app, nunca la conversación**: la herramienta de las sesiones solo prepara y consulta.

Como en las demos, la persona aprueba lo que se le enseñó (`firma`): destino, receta, los programas
que la construyen, los tipos de fichero y los datos con pinta de personales. Si cambia algo, o
aparece un fichero privado o una clave, no sale nada y se dice por qué.

No es un aislamiento: Claude trabaja con el mismo usuario del equipo. Evita errores y deja rastro.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import uuid
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from bandeja import demos, i18n, publicar_destinos, publicar_revisar
from bandeja.claves import Claves
from bandeja.config import Config
from bandeja.store import Store, VersionConflict

COLECCION = "publicaciones"
GUARDADAS = 5
CONSTRUIR_PLAZO = 600
# Lo que decide qué hace el comando de construir, a cualquier profundidad. El código fuente que se
# construye (`src/*.js`) no está: cambia en cada publicación.
_PROGRAMAS = re.compile(
    r"(?:^|/)(?:package(?:-lock)?\.json|pnpm-lock\.yaml|yarn\.lock|bun\.lockb|uv\.lock"
    r"|requirements[^/]*\.txt|[^/]*\.toml|(?:GNU)?[Mm]akefile|[^/]*\.mk|Dockerfile|[Jj]ustfile"
    r"|[^/]*\.(?:sh|bash|py|rb|pl|mjs|cjs)|[^/]*\.config\.[cm]?[jt]s|tsconfig[^/]*\.json"
    r"|\.[^/]*rc(?:\.[^/]*)?)$"
    r"|(?:^|/)(?:gulpfile|Gruntfile|\.eleventy)\.[cm]?[jt]s$"
    r"|(?:^|/)(?:scripts|tools|bin|build-tools)/"
)
_CODIGO = (".js", ".cjs", ".mjs", ".jsx", ".ts", ".cts", ".mts", ".tsx", ".sh", ".bash", ".py")
# `node hacer.js`, `sh x`, `python -u x.py`: el fichero que se le da a un intérprete (tras sus
# opciones; `-r x` y `--require x` cargan además ese otro).
_INTERPRETE = re.compile(
    r"(?:^|[\s;&|(\"'])(?:node|bun|deno run|tsx|ts-node|sh|bash|source|python3?|ruby|perl)"
    r"((?:[ \t]+(?:(?:-r|--require|--import)[ \t]+[^\s;&|)]+|-[^\s;&|)]*))*)"
    r"[ \t]+([^\s;&|)]+)"
)
# `./hacer.js` solo donde va una orden: en una configuración, `"./public"` no es un programa.
_DIRECTO = re.compile(r"(?:^|[;&|\n])[ \t]*(\.\.?/[\w./-]+)")
_CONFIG = re.compile(r"--config[ =]([\w./-]+)")
_IMPORTA = re.compile(
    r"""(?:\bfrom\s*|\bimport(?:\s*\()?\s*|\brequire\s*\(\s*)["'](\.\.?/[^"']+)["']"""
)
_CD = re.compile(r"(?:\bcd|(?:^|\s)-C)[ \t]+([\w./-]+)")  # `cd x`, `make -C x`
# Lo que un programa lanza aparte: `spawn("node", ["x.js"])`, `subprocess.run(["sh", "x.sh"])`.
_LANZA = re.compile(
    r"\b(?:spawn|spawnSync|execFile|execFileSync|exec|execSync|fork|run|Popen)\s*\("
)
_CADENA = re.compile(r"""["']([^"'\n]+)["']""")
# `npm run x`, `yarn x`: el script de `package.json` que se llama, aunque suela no construir.
_SCRIPT = re.compile(r"\b(?:npm|pnpm|yarn|bun)[ \t]+(?:run(?:-script)?[ \t]+)?([\w:.-]+)")
# Adonde va una redirección es salida del comando, no un programa.
_REDIRIGE = re.compile(r">>?[ \t]*[\w./\"'-]+")
# Lo que deja un build: cambia solo. Lo que el comando nombra sigue contando esté donde esté.
_GENERADO = {"dist", "out", ".output", ".next", ".nuxt", ".svelte-kit", ".astro"}
_DE_ORDENES = ("package.json", "Makefile", "makefile", "GNUmakefile", "justfile", "Justfile")
# Scripts de `package.json` que no construyen: suelen nombrar lo ya construido.
_NO_CONSTRUYEN = {"start", "dev", "serve", "preview", "test", "watch", "deploy"}


def _llamados(texto: str, fichero: Path | None) -> list[str]:
    """Las rutas que el comando o un programa ejecuta o importa."""
    if fichero is not None and fichero.suffix in _CODIGO and fichero.suffix not in (".sh", ".bash"):
        return _IMPORTA.findall(texto) + _lanzados(texto)
    if fichero is not None and not (
        fichero.name in _DE_ORDENES or fichero.suffix in (".sh", ".bash", ".mk")
    ):
        return []  # una configuración (`tsconfig.json`…) no ejecuta nada
    nombres = []
    for m in _INTERPRETE.finditer(texto):
        nombres += [t for t in m[1].split() if not t.startswith("-")]
        nombres.append(m[2])
    nombres += _DIRECTO.findall(texto) + _CONFIG.findall(texto)
    return [n.strip("\"',") for n in nombres]


def _lanzados(texto: str) -> list[str]:
    nombres: list[str] = []
    for m in _LANZA.finditer(texto):
        for cadena in _CADENA.findall(texto[m.end() : m.end() + 200].split(")")[0]):
            if cadena.endswith(_CODIGO):
                nombres.append(cadena)
            else:
                nombres += [t[2] for t in _INTERPRETE.finditer(cadena)]
    return nombres


def _scripts(scripts: Mapping[str, Any], comando: str) -> str:
    """Los que construyen, y los que el comando o esos llaman."""
    usados = {k for k in scripts if k not in _NO_CONSTRUYEN}
    usados |= {k for k in _SCRIPT.findall(comando) if k in scripts}
    pendientes = list(usados)
    while pendientes:
        for k in _SCRIPT.findall(str(scripts[pendientes.pop()])):
            if k in scripts and k not in usados:
                usados.add(k)
                pendientes.append(k)
    return "\n".join(str(scripts[k]) for k in scripts if k in usados)


def _generado(repo: Path, ruta: Path) -> bool:
    return not _GENERADO.isdisjoint(Path(os.path.relpath(ruta, repo)).parts[:-1])


def _seguir(repo: Path, comando: str, partida: set[Path]) -> set[Path]:
    """`partida` más lo que sus programas llaman, y lo que llaman esos."""
    raiz = repo.resolve()
    vistos: set[Path] = set()
    cola: list[tuple[Path | None, str]] = [(None, comando)]
    cola += [(p, "") for p in sorted(partida)]
    carpetas = [repo / c for c in _CD.findall(comando)]
    while cola:
        ruta, texto = cola.pop()
        if ruta is not None:
            if ruta in vistos or not os.path.isfile(ruta):
                continue
            vistos.add(ruta)
            if ruta.stat().st_size > 1_000_000:
                continue
            texto = ruta.read_text("utf-8", "replace")
            if ruta.name == "package.json":
                try:
                    texto = _scripts(dict(json.loads(texto)["scripts"]), comando)
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
        bases = [ruta.parent if ruta else repo, repo, *carpetas]
        bases += [repo / c for c in _CD.findall(texto)]
        for nombre in _llamados(texto, ruta):
            if len(nombre) > 200:
                continue  # no es una ruta
            for base in bases:
                otra = Path(os.path.normpath(base / nombre))
                posibles = [otra, *(otra.parent / (otra.name + e) for e in _CODIGO)]
                posibles += [otra / f"index{e}" for e in _CODIGO]
                if otra.suffix in (".js", ".jsx", ".mjs", ".cjs"):  # TypeScript lo importa así
                    ts = otra.suffix.replace("j", "t")
                    posibles += [otra.with_suffix(ts)]
                for p in posibles:
                    if (
                        p.suffix in _CODIGO
                        and os.path.isfile(p)
                        and p.resolve().is_relative_to(raiz)
                        # Un `dist/` importado desde fuera es lo que acaba de salir del build.
                        and (ruta is None or _generado(repo, ruta) or not _generado(repo, p))
                    ):
                        cola.append((p, ""))
    return vistos | partida


class ErrorPublicar(Exception):
    """Lo que no se pudo hacer, en llano. `codigo` es lo que la web distingue."""

    def __init__(self, detalle: str, codigo: str = "publicar") -> None:
        super().__init__(detalle)
        self.codigo = codigo


def clave_id(pid: str) -> str:
    return f"publicar.{pid}"


def _relativa(valor: Any, que: str) -> str:
    texto = str(valor or "").strip()
    ruta = PurePosixPath(texto)
    if not texto or not texto.isprintable() or ruta.is_absolute() or ".." in ruta.parts:
        raise ValueError(i18n.t("{0} es una ruta dentro del proyecto").format(que))
    return ruta.as_posix()


def validar_receta(datos: Mapping[str, Any]) -> dict[str, Any]:
    if set(datos) - {"destino", "carpeta", "construir", "programas"}:
        raise ValueError(i18n.t("la receta lleva `destino`, `carpeta`, `construir` y `programas`"))
    receta: dict[str, Any] = {
        "destino": publicar_destinos.validar(datos.get("destino")),
        "carpeta": _relativa(datos.get("carpeta"), "`carpeta`"),
    }
    if datos.get("construir"):
        receta["construir"] = demos._texto(datos["construir"], "`construir`", demos.COMANDO_MAX)
    if datos.get("programas"):
        if not isinstance(datos["programas"], list) or len(datos["programas"]) > 30:
            raise ValueError(i18n.t("`programas` es una lista de hasta 30 ficheros"))
        receta["programas"] = [_relativa(p, "`programas`") for p in datos["programas"]]
    return receta


def _huella(que: Any) -> str:
    return hashlib.sha256(json.dumps(que, sort_keys=True).encode()).hexdigest()[:24]


def responde_con(url: str, version: str, plazo: float = 90) -> bool:
    """¿La dirección enseña ya esa versión?"""
    fin = time.monotonic() + plazo
    while True:
        try:
            pet = urllib.request.Request(
                f"{url.rstrip('/')}/{publicar_revisar.VERSION}?v={uuid.uuid4().hex}",
                headers={"User-Agent": "bandeja", "Cache-Control": "no-cache"},
            )
            with urllib.request.urlopen(pet, timeout=5) as r:
                if r.read(200).decode("utf-8", "replace").strip() == version:
                    return True
        except (OSError, ValueError):
            pass
        if time.monotonic() >= fin:
            return False
        time.sleep(3)


@dataclass
class Publicaciones:
    store: Store
    cfg: Config
    responde: Callable[[str, str], bool] = responde_con
    reloj: Callable[[], datetime] = lambda: datetime.now(UTC)

    def __post_init__(self) -> None:
        self.claves = Claves(self.cfg.claves_path)
        self._candados: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)

    # --- lo guardado ---

    def _repo(self, pid: str) -> Path:
        if pid not in self.cfg.scopes:
            raise KeyError(i18n.t("no existe el proyecto {0}").format(pid))
        return Path(self.cfg.scopes[pid].repo)

    def _doc(self, pid: str) -> dict[str, Any]:
        doc = self.store.get(COLECCION, pid)
        return dict(doc["data"]) if doc else {}

    def _poner(self, pid: str, **cambios: Any) -> None:
        for intento in range(4):
            doc = self.store.get(COLECCION, pid)
            datos = {**(doc["data"] if doc else {}), **cambios}
            datos = {k: v for k, v in datos.items() if v is not None}
            try:
                self.store.set(COLECCION, pid, datos, doc["version"] if doc else None)
                return
            except VersionConflict:
                if intento == 3:
                    raise

    def _copias(self, pid: str) -> Path:
        return self.cfg.data_dir / COLECCION / pid

    # --- receta y aprobación ---

    def preparar(self, pid: str, datos: Mapping[str, Any]) -> dict[str, Any]:
        self._repo(pid)
        receta = validar_receta(datos)
        with self._candados[pid]:
            self._poner(pid, receta=receta, fallo=None)
        return self.estado(pid)

    def poner_clave(self, pid: str, clave: Any) -> None:
        """`None` o vacía: desconecta."""
        self._repo(pid)
        if clave:
            self.claves.guardar(clave_id(pid), clave)
        else:
            self.claves.borrar(clave_id(pid))

    def _carpeta(self, pid: str, receta: Mapping[str, Any]) -> Path:
        repo = self._repo(pid).resolve()
        carpeta: Path = (repo / receta["carpeta"]).resolve()
        if not carpeta.is_relative_to(repo):
            raise ErrorPublicar(i18n.t("La carpeta se sale del proyecto."), "bloqueo")
        return carpeta

    def _programas(self, pid: str, receta: Mapping[str, Any]) -> dict[str, str]:
        """La huella de cada programa que construye. Sin comando no se ejecuta nada."""
        comando = receta.get("construir")
        if not comando:
            return {}
        repo = self._repo(pid)
        sin_salidas = _REDIRIGE.sub(" ", str(comando))
        trozos = [p.strip("\"';&|()=") for p in re.split(r"[\s=]+", sin_salidas)]
        nombres = {PurePosixPath(t).name for t in trozos if t and not t.startswith("-")}
        declarados = {repo / n for n in trozos if n and not n.startswith("-")}
        for patron in receta.get("programas", []):
            declarados.update(repo.glob(patron))
        salida = repo / receta["carpeta"]
        for carpeta in _CD.findall(str(comando)):
            dentro = Path(os.path.normpath(repo / carpeta))
            if dentro.is_dir() and dentro.is_relative_to(repo):
                declarados.update(
                    f
                    for f in dentro.iterdir()
                    if f.is_file() and _PROGRAMAS.search(f.relative_to(repo).as_posix())
                )
        rutas = set(declarados)  # lo nombrado o declarado cuenta esté donde esté
        for raiz, dirs, ficheros in os.walk(repo):
            aqui = Path(raiz)
            dirs[:] = [d for d in dirs if d not in publicar_revisar.FUERA]
            en_salida = salida != repo and aqui.is_relative_to(salida)
            for f in ficheros:
                rel = (aqui / f).relative_to(repo).as_posix()
                # En la salida solo cuenta lo que el comando nombra o llama: el resto lo deja
                # el build y cambia cada vez.
                construye = not en_salida and not _generado(repo, aqui / f)
                if f in nombres or (construye and _PROGRAMAS.search(rel)):
                    rutas.add(aqui / f)
        rutas = _seguir(repo, str(comando), rutas)
        return {
            os.path.relpath(r, repo): hashlib.sha256(r.read_bytes()).hexdigest()
            for r in sorted(rutas)
            if r.is_file()
        }

    def firma_receta(self, pid: str, receta: Mapping[str, Any]) -> str:
        return _huella(
            {
                "receta": receta,
                "donde": str(self._repo(pid)),
                "programas": self._programas(pid, receta),
            }
        )

    def _secretos(self, pid: str) -> list[str]:
        return [c for c in [self.claves.obtener(clave_id(pid))] if c]

    def _vista(
        self, pid: str, receta: Mapping[str, Any]
    ) -> tuple[publicar_revisar.Informe, str, str]:
        """El informe, la firma de lo que se enseña y la de la receta que va dentro."""
        informe = publicar_revisar.revisar(self._carpeta(pid, receta), self._secretos(pid))
        de_receta = self.firma_receta(pid, receta)
        firma = _huella([de_receta, informe.tipos, sorted(h["id"] for h in informe.hallazgos)])
        return informe, firma, de_receta

    def aprobar(self, pid: str, firma: str) -> dict[str, Any]:
        """Solo la llama la web con la sesión de la persona: `firma`, la de lo que se enseñó."""
        with self._candados[pid]:
            receta = self._receta(pid)
            informe, actual, de_receta = self._vista(pid, receta)
            if firma != actual:
                raise ErrorPublicar(
                    i18n.t("Ha cambiado algo: revísalo y aprueba otra vez."), "cambio"
                )
            self._bloquear(informe)
            previo = self._doc(pid).get("aprobado") or {}
            igual = previo.get("receta") == de_receta
            self._poner(
                pid,
                aprobado={
                    "receta": de_receta,
                    "destino": receta["destino"],
                    # Lo aceptado antes con esta misma receta sigue aceptado.
                    "tipos": sorted({*informe.tipos, *(previo.get("tipos", []) if igual else [])}),
                    "hallazgos": sorted(
                        {
                            *(h["id"] for h in informe.hallazgos),
                            *(previo.get("hallazgos", []) if igual else []),
                        }
                    ),
                    "at": demos._iso(self.reloj()),
                },
                fallo=None,
            )
        return self.estado(pid)

    def retirar(self, pid: str) -> dict[str, Any]:
        self._repo(pid)
        with self._candados[pid]:
            self._poner(pid, aprobado=None)
        return self.estado(pid)

    def _receta(self, pid: str) -> dict[str, Any]:
        self._repo(pid)
        receta = self._doc(pid).get("receta")
        if not receta:
            raise ErrorPublicar(i18n.t("Aún no está preparado."), "receta")
        return dict(receta)

    @staticmethod
    def _bloquear(informe: publicar_revisar.Informe) -> None:
        if informe.bloqueos:
            raise ErrorPublicar(
                i18n.t("No se publica. {0}").format("; ".join(informe.bloqueos[:5])), "bloqueo"
            )

    # --- publicar y volver ---

    def _construir(self, pid: str, comando: str) -> None:
        env = demos._entorno(0)
        env.pop("PORT")
        try:
            r = subprocess.run(
                demos._shell(comando),
                cwd=self._repo(pid),
                env=env,
                capture_output=True,
                text=True,
                timeout=CONSTRUIR_PLAZO,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise ErrorPublicar(i18n.t("Construir tardó demasiado."), "construir") from None
        if r.returncode != 0:
            raise ErrorPublicar(
                i18n.t("No se pudo construir: {0}").format((r.stderr or r.stdout).strip()[-500:]),
                "construir",
            )

    def _copiar(self, pid: str, carpeta: Path, version: str) -> Path:
        copia = self._copias(pid) / version
        copia.mkdir(parents=True, mode=0o700)
        for rel, ruta in publicar_revisar.recorrer(carpeta):
            if rel == publicar_revisar.VERSION and not ruta.is_symlink():
                continue  # lo pone la app
            destino = copia / rel
            destino.parent.mkdir(parents=True, exist_ok=True)
            if ruta.is_symlink():
                destino.symlink_to(ruta.readlink())  # no se sigue: la revisión lo bloquea
            else:
                shutil.copyfile(ruta, destino)
        return copia

    def _enviar(self, pid: str, destino: Mapping[str, str], version: str) -> None:
        try:
            publicar_destinos.publicar(
                destino,
                self._copias(pid) / version,
                version,
                self.claves.obtener(clave_id(pid)),
                self.cfg.data_dir,
            )
        except publicar_destinos.ErrorDestino as exc:
            codigo = "dudoso" if exc.dudoso else "destino"
            raise ErrorPublicar(i18n.t("No se pudo publicar: {0}").format(exc), codigo) from exc

    def _comprobar(self, destino: Mapping[str, str], version: str) -> None:
        if not self.responde(destino["url"], version):
            raise ErrorPublicar(
                i18n.t(
                    "Se ha enviado, pero {0} aún no enseña la versión nueva. Puedes volver a la "
                    "anterior."
                ).format(destino["url"]),
                "sin_respuesta",
            )

    def publicar(self, pid: str) -> dict[str, Any]:
        with self._unico(pid):
            receta = self._receta(pid)
            aprobado = self._doc(pid).get("aprobado")
            if not aprobado:
                raise ErrorPublicar(i18n.t("Apruébalo antes, una vez."), "aprobar")
            cambiado = i18n.t(
                "Han cambiado el destino, la receta o los programas que construyen: revísalo y "
                "aprueba otra vez."
            )
            if aprobado["receta"] != self.firma_receta(pid, receta):
                raise ErrorPublicar(cambiado, "aprobar")
            if comando := receta.get("construir"):
                self._construir(pid, comando)
                if aprobado["receta"] != self.firma_receta(pid, receta):
                    raise ErrorPublicar(cambiado, "aprobar")
            carpeta = self._carpeta(pid, receta)
            if not carpeta.is_dir():
                raise ErrorPublicar(
                    i18n.t("No existe la carpeta «{0}».").format(receta["carpeta"]), "carpeta"
                )
            version = f"{self.reloj():%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
            copia = self._copiar(pid, carpeta, version)
            try:
                # Se revisa la copia, que es lo que sale: nada puede cambiar entre medias.
                informe = publicar_revisar.revisar(copia, self._secretos(pid))
                self._bloquear(informe)
                if not informe.ficheros:
                    raise ErrorPublicar(i18n.t("La carpeta está vacía."), "carpeta")
                if nuevos := sorted(set(informe.tipos) - set(aprobado["tipos"])):
                    raise ErrorPublicar(
                        i18n.t("Hay un tipo de fichero nuevo ({0}): míralo y aprueba.").format(
                            ", ".join(nuevos)
                        ),
                        "aprobar",
                    )
                if datos := [h for h in informe.hallazgos if h["id"] not in aprobado["hallazgos"]]:
                    raise ErrorPublicar(
                        i18n.t(
                            "Hay datos con pinta de personales ({0}): míralos y aprueba."
                        ).format(", ".join(f"{h['que']} en {h['fichero']}" for h in datos[:5])),
                        "aprobar",
                    )
                with (copia / publicar_revisar.VERSION).open("x", encoding="utf-8") as f:
                    f.write(version + "\n")
            except BaseException:
                shutil.rmtree(copia, ignore_errors=True)  # no llegó a salir
                raise
            try:
                self._enviar(pid, receta["destino"], version)
            except ErrorPublicar as exc:
                if exc.codigo == "dudoso":  # puede estar en la calle: la copia se queda
                    self._apuntar(pid, version, receta["destino"])
                else:
                    shutil.rmtree(copia, ignore_errors=True)
                raise
            self._apuntar(pid, version, receta["destino"])
            self._comprobar(receta["destino"], version)
            self._poner(pid, publicada=True)
        return self.estado(pid)

    def _apuntar(self, pid: str, version: str, destino: Mapping[str, str]) -> None:
        """Lo que ha salido: a dónde y qué había antes, que es a lo que se vuelve."""
        doc = self._doc(pid)
        nueva = {
            "id": version,
            "at": version[:15],
            "destino": dict(destino),
            "antes": doc.get("actual"),
        }
        versiones = [*doc.get("versiones", []), nueva]
        self._poner(pid, versiones=versiones, actual=version, publicada=False, fallo=None)
        self._podar(pid)

    @staticmethod
    def _anterior(doc: Mapping[str, Any], destino: Mapping[str, str]) -> str | None:
        """La que estaba puesta antes de la actual, solo si salió a este mismo destino."""
        por_id = {v["id"]: v for v in doc.get("versiones", [])}
        actual = por_id.get(doc.get("actual"))
        previa = por_id.get(actual["antes"]) if actual else None
        if actual and previa and previa["destino"] == actual["destino"] == destino:
            return str(previa["id"])
        return None

    def volver(self, pid: str) -> dict[str, Any]:
        """Publica otra vez la copia que estaba antes, en el mismo destino."""
        with self._unico(pid):
            receta = self._receta(pid)
            doc = self._doc(pid)
            aprobado = doc.get("aprobado")
            if not aprobado or aprobado["destino"] != receta["destino"]:
                raise ErrorPublicar(i18n.t("Apruébalo antes, una vez."), "aprobar")
            anterior = self._anterior(doc, receta["destino"])
            if not anterior:
                raise ErrorPublicar(i18n.t("No hay una versión anterior."), "sin_anterior")
            self._enviar(pid, receta["destino"], anterior)
            self._poner(pid, actual=anterior, publicada=False, fallo=None)
            self._comprobar(receta["destino"], anterior)
            self._poner(pid, publicada=True)
        return self.estado(pid)

    def _unico(self, pid: str) -> Any:
        """Una publicación por proyecto a la vez; un segundo toque no espera: se le dice."""
        candado = self._candados[pid]

        class _Turno:
            def __enter__(_) -> None:
                if not candado.acquire(blocking=False):
                    raise ErrorPublicar(i18n.t("Ya se está publicando."), "a_la_vez")

            def __exit__(_, tipo: Any, exc: Any, _tb: Any) -> None:
                if isinstance(exc, ErrorPublicar):
                    self._poner(pid, fallo=str(exc))
                candado.release()

        return _Turno()

    def _podar(self, pid: str) -> None:
        doc = self._doc(pid)
        versiones = doc.get("versiones", [])
        quedan = versiones[-GUARDADAS:]
        # Si se volvió atrás, la que está puesta no se borra aunque sea vieja.
        actual: dict[str, Any] = next((v for v in versiones if v["id"] == doc.get("actual")), {})
        quedan_ids = {v["id"] for v in quedan} | {actual.get("id"), actual.get("antes")}
        for v in versiones:
            if v["id"] not in quedan_ids:
                shutil.rmtree(self._copias(pid) / v["id"], ignore_errors=True)
        self._poner(pid, versiones=[v for v in versiones if v["id"] in quedan_ids])

    # --- lectura ---

    def estado(self, pid: str) -> dict[str, Any]:
        self._repo(pid)
        doc = self._doc(pid)
        receta = doc.get("receta")
        fila: dict[str, Any] = {
            "id": pid,
            "nombre": self.cfg.scopes[pid].name,
            "receta": receta,
            "aprobada": False,
            "firma": None,
            "vista": None,
            "clave": self.claves.mascara(clave_id(pid)),
            "versiones": doc.get("versiones", []),
            "actual": doc.get("actual"),
            "publicada": bool(doc.get("publicada")),
            "puedeVolver": bool(receta and self._anterior(doc, receta["destino"])),
            "programas": [],
            "fallo": doc.get("fallo"),
            "limite": i18n.t(
                "No es un aislamiento: Claude trabaja con tu mismo usuario en este equipo."
            ),
        }
        if not receta:
            return fila
        try:
            informe, fila["firma"], _ = self._vista(pid, receta)
            fila["programas"] = sorted(self._programas(pid, receta))
        except ErrorPublicar as exc:
            return {**fila, "fallo": str(exc)}
        fila["vista"] = asdict(informe)
        aprobado = doc.get("aprobado")
        fila["aprobada"] = aprobado is not None and aprobado["receta"] == self.firma_receta(
            pid, receta
        )
        return fila
