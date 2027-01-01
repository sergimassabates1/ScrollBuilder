"""Versiones de cada proyecto y «Volver a la versión de ayer», sin que la persona vea git.

Cada proyecto tiene un repositorio propio **fuera de su carpeta**
(`<datos>/versiones/<proyecto>/fotos.git`) que la mira como árbol de trabajo. Así, en un proyecto
que ya usa git no se toca nada suyo (ni ramas, ni índice, ni registro, ni objetos, ni se sube
nada), y en uno que no lo usa no aparece ningún `.git`.

Una **foto** se hace al empezar y al acabar cada turno, solo si cambió algo. Quedan fuera lo que
el proyecto ignora, los ficheros de claves, las dependencias, las bases de datos y lo que pese más
de `TOPE_FICHERO`.

**Volver** guarda antes lo de hoy y después escribe los ficheros de la versión elegida, uno a uno:
nunca `reset` ni `checkout`, nunca a través de un enlace, y nunca encima (ni borra) de algo que la
foto de hoy no tenga guardado.

La **copia fuera** es opcional: un `git bundle` en la carpeta (sincronizada o no) que la persona
elija y confirme desde la web.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import shutil
import stat
import subprocess
import tempfile
from collections.abc import Iterator, Sequence
from datetime import datetime
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

from bandeja import i18n
from bandeja.config import Config

log = logging.getLogger("bandeja.versiones")

REF = "refs/heads/fotos"
TOPE_FICHERO = 10 * 1024 * 1024
TOPE_TOTAL = 1024 * 1024 * 1024
TOPE_FICHEROS = 20_000
ESPERA_GIT_S = 120
ANTES_DE_VOLVER = "antes-de-volver"
A_MEDIAS = "a-medias"  # lo que dejó una vuelta cortada, guardado al deshacerla
DESHECHA = "deshecha"  # deshecha una vuelta cortada: desde aquí no hay nada que ofrecer

# Carpetas que se regeneran (dependencias y cachés) o que guardan claves.
CARPETAS_FUERA = (
    *("node_modules", ".venv", "venv", "__pycache__", "site-packages", ".next", ".nuxt"),
    *(".cache", ".pytest_cache", ".mypy_cache", ".ruff_cache", ".git"),
    *(".ssh", ".aws", "secretos", "secrets", ".secrets"),
)
# En minúsculas: se comparan con el nombre en minúsculas.
CLAVES_FUERA = (
    *(".env", ".env.*", "*.env", ".envrc", ".dev.vars", "*.pem", "*.key", "*.p12", "*.pfx"),
    *("*.jks", "*.keystore", "*.kdbx", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*"),
    *(".npmrc", ".netrc", ".pypirc", ".git-credentials", ".htpasswd", "credentials*.json"),
    *("*credentials.json", "client_secret*.json", "service-account*.json", "serviceaccount*.json"),
    *("claves.json", "secrets.json", "secrets.yml", "secrets.yaml", "secrets.toml"),
    *("*.tfstate", "*.tfstate.*", "settings.local.json"),
)
PLANTILLAS = ("*.example", "*.sample", "*.template", "*.dist")  # `.env.example` sí se guarda
# La base de datos de una app no vuelve: restaurar la de ayer borraría lo escrito hoy.
BASES_FUERA = ("*.db", "*.sqlite", "*.sqlite3", "*.db-wal", "*.db-shm", "*.db-journal")


class SinVersiones(ValueError):
    """No se puede guardar o volver; el mensaje es para la persona."""


def fuera(ruta: str) -> bool:
    """Si esta ruta (relativa, con `/`) no entra en ninguna foto, por su nombre."""
    *carpetas, nombre = ruta.split("/")
    if any(c in CARPETAS_FUERA for c in carpetas):
        return True
    n = nombre.lower()
    if any(fnmatchcase(n, p) for p in BASES_FUERA):
        return True
    return any(fnmatchcase(n, p) for p in CLAVES_FUERA) and not any(
        fnmatchcase(n, p) for p in PLANTILLAS
    )


def aviso() -> str:
    return i18n.t(
        "Vuelven textos, fotos y diseño. Lo apuntado en tu app y tus contraseñas se quedan como "
        "hoy. No tienes que hacer nada."
    )


class Versiones:
    def __init__(self, datos: Path, scope: str, carpeta: Path) -> None:
        self.scope = scope
        self.carpeta = carpeta.expanduser().resolve()
        self.base = datos / "versiones" / scope
        self.git_dir = self.base / "fotos.git"

    # ------------------------------------------------------------ git

    def _git(
        self,
        *args: str,
        entrada: bytes | None = None,
        env: dict[str, str] | None = None,
        cwd: Path | None = None,
        vale: tuple[int, ...] = (0,),
    ) -> bytes:
        limpio = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        limpio.update(
            GIT_DIR=str(self.git_dir),
            GIT_WORK_TREE=str(self.carpeta),
            # Ni la config ni los filtros de la persona: los ficheros se guardan byte a byte.
            GIT_CONFIG_GLOBAL=os.devnull,
            GIT_CONFIG_NOSYSTEM="1",
            GIT_AUTHOR_NAME="Scroll Builder",
            GIT_AUTHOR_EMAIL="versiones@localhost",
            GIT_COMMITTER_NAME="Scroll Builder",
            GIT_COMMITTER_EMAIL="versiones@localhost",
        )
        limpio.update(env or {})
        ajustes = ("core.hooksPath", "core.excludesFile", "core.attributesFile")
        r = subprocess.run(
            ["git", *(a for k in ajustes for a in ("-c", f"{k}={os.devnull}")), *args],
            cwd=cwd or self.carpeta,
            env=limpio,
            input=entrada,
            capture_output=True,
            timeout=ESPERA_GIT_S,
        )
        if r.returncode not in vale:
            raise OSError(f"git {args[0]}: {r.stderr.decode(errors='replace').strip()[:300]}")
        return r.stdout

    @contextlib.contextmanager
    def _cerrojo(self) -> Iterator[None]:
        """Uno a la vez por proyecto, también entre el servidor y la orden de terminal."""
        self.base.mkdir(parents=True, exist_ok=True, mode=0o700)
        with open(self.base / "cerrojo", "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            yield

    def _crear(self) -> None:
        if not (self.git_dir / "HEAD").exists():
            self._git("init", "--quiet")
        info = self.git_dir / "info"
        info.mkdir(exist_ok=True)
        (info / "exclude").write_text("".join(f"{c}/\n" for c in CARPETAS_FUERA), "utf-8")
        (info / "attributes").write_text(
            "* -text -ident -filter -eol -working-tree-encoding\n", "utf-8"
        )

    def _punta(self) -> str | None:
        try:
            return self._git("rev-parse", "--verify", "--quiet", REF).decode().strip()
        except OSError:
            return None

    # ------------------------------------------------------------ foto

    def _ficheros(self) -> list[str]:
        """Lo que entra en la foto: lo no ignorado, menos lo de `fuera` y lo grande."""
        with tempfile.TemporaryDirectory(dir=self.base) as tmp:
            # Con un índice vacío, «los que no están» son todos los que no se ignoran.
            salida = self._git(
                "ls-files", "-z", "--others", "--exclude-standard",
                env={"GIT_INDEX_FILE": str(Path(tmp) / "indice")},
            )  # fmt: skip
        dentro: list[str] = []
        total = 0
        for ruta in os.fsdecode(salida).split("\0"):
            if not ruta or ruta.endswith("/") or fuera(ruta):  # «/»: un repo metido dentro
                continue
            try:
                s = os.lstat(self.carpeta / ruta)
            except OSError:
                continue
            if not (stat.S_ISREG(s.st_mode) or stat.S_ISLNK(s.st_mode)):
                continue
            # Uno que no se puede leer no deja sin versión a los demás.
            ilegible = stat.S_ISREG(s.st_mode) and not os.access(self.carpeta / ruta, os.R_OK)
            # En un enlace, `st_size` es el largo de su ruta: el tope es solo de ficheros.
            if ilegible or (stat.S_ISREG(s.st_mode) and s.st_size > TOPE_FICHERO):
                continue
            total += s.st_size
            dentro.append(ruta)
            if len(dentro) > TOPE_FICHEROS or total > TOPE_TOTAL:
                raise SinVersiones(
                    i18n.t("Este proyecto es demasiado grande para guardar versiones solo.")
                )
        return dentro

    def _arbol(self) -> str:
        """El árbol de la carpeta tal como está, sin guardar ninguna versión."""
        self._crear()
        problema = self.base / "problema"
        try:
            quiero = self._ficheros()
        except SinVersiones as e:
            problema.write_text(str(e), "utf-8")  # la pantalla lo dice; el turno no se rompe
            raise
        problema.unlink(missing_ok=True)
        indice = os.fsdecode(self._git("ls-files", "-z")).split("\0")
        sobran = [r for r in indice if r and r not in set(quiero)]
        for orden, rutas in (("--force-remove", sobran), ("--add --remove", quiero)):
            if rutas:
                entrada = b"".join(os.fsencode(r) + b"\0" for r in rutas)
                self._git("update-index", *orden.split(), "-z", "--stdin", entrada=entrada)
        return self._git("write-tree").decode().strip()

    def _foto(self, tipo: str, forzar: bool, ahora: datetime) -> str | None:
        arbol = self._arbol()
        punta = self._punta()
        if (
            punta
            and not forzar
            and self._git("rev-parse", f"{punta}^{{tree}}").decode() == (arbol + "\n")
        ):
            return None
        fecha = ahora.astimezone().isoformat(timespec="seconds")
        nueva = self._git(
            "commit-tree", arbol, *(["-p", punta] if punta else []), "-m", tipo,
            env={"GIT_AUTHOR_DATE": fecha, "GIT_COMMITTER_DATE": fecha},
        ).decode().strip()  # fmt: skip
        self._git("update-ref", REF, nueva)
        return nueva

    def foto(
        self, tipo: str = "turno", *, forzar: bool = False, ahora: datetime | None = None
    ) -> str | None:
        """Guarda la carpeta como está. Devuelve el id, o None si no cambió nada."""
        with self._cerrojo():
            nueva = self._foto(tipo, forzar, ahora or datetime.now())
            if nueva:
                with contextlib.suppress(OSError, subprocess.SubprocessError):
                    self._git("gc", "--auto", "--quiet")
                self._copiar()
            return nueva

    # ------------------------------------------------------------ consultar

    def lista(self, n: int = 50) -> list[dict[str, str]]:
        """Las versiones, la más reciente primero."""
        if self._punta() is None:
            return []
        salida = self._git("log", f"--max-count={n}", "--format=%H%x09%cI%x09%s", REF, "--")
        out = []
        for linea in salida.decode().splitlines():
            ident, fecha, tipo = linea.split("\t", 2)
            out.append({"id": ident, "fecha": fecha, "tipo": tipo})
        return out

    def _buscar(self, *filtro: str) -> str | None:
        if self._punta() is None:
            return None
        salida = self._git("log", "--max-count=1", "--format=%H", *filtro, REF, "--")
        return salida.decode().strip() or None

    def ayer(self, ahora: datetime | None = None) -> str | None:
        """Cómo estaba el proyecto al acabar el último día anterior a hoy con versiones."""
        hoy = (ahora or datetime.now()).astimezone()
        medianoche = hoy.replace(hour=0, minute=0, second=0, microsecond=0)
        return self._buscar(f"--until=@{int(medianoche.timestamp()) - 1}")

    def ficha(self, ident: str) -> dict[str, str]:
        """`{id, fecha}` de una versión, esté o no entre las que enseña `lista`."""
        fecha = self._git("log", "--max-count=1", "--format=%cI", ident, "--").decode().strip()
        return {"id": ident, "fecha": fecha}

    def iguales(self, a: str, b: str) -> bool:
        """Si dos versiones guardan exactamente los mismos ficheros."""
        arbol_a, arbol_b = self._git("rev-parse", f"{a}^{{tree}}", f"{b}^{{tree}}").split()
        return bool(arbol_a == arbol_b)

    def igual_que_ahora(self, *versiones_: str) -> list[bool]:
        """Para cada versión, si la carpeta está ahora mismo como en ella (aunque se haya
        tocado a mano y aún no haya foto)."""
        with self._cerrojo():
            try:
                actual = self._arbol()
            except SinVersiones:
                return [False] * len(versiones_)
            return [
                self._git("rev-parse", f"{v}^{{tree}}").decode().strip() == actual
                for v in versiones_
            ]

    def vuelta(self) -> dict[str, Any] | None:
        """Si lo último fue volver atrás, `{a, deshacer}`: la versión que se ve y la que lo
        deshace. None si después hubo cambios, o si ya se ha deshecho. `a` es None si la vuelta
        se cortó a medias (se apagó el equipo, o git no contestó).

        Deshacer lleva a lo que había antes de la **primera** de las vueltas seguidas: volver a
        ayer y luego al día 26 se deshace volviendo a hoy, no a ayer."""
        with self._cerrojo():
            return self._vuelta()

    def _vuelta(self) -> dict[str, Any] | None:
        """`vuelta` con el cerrojo ya cogido."""
        punta = self._punta()
        if punta is None:
            return None
        a = deshacer = ""
        cortada = False
        salida = self._git("log", "--format=%H%x09%s", REF, "--").decode()
        for n, linea in enumerate(salida.splitlines()):
            ident, tipo = linea.split("\t", 1)
            if tipo.startswith("vuelta:"):
                a = a or tipo.removeprefix("vuelta:")
            elif tipo in (ANTES_DE_VOLVER, A_MEDIAS):
                cortada = cortada or n == 0  # no llegó a apuntarse la vuelta
                if tipo == ANTES_DE_VOLVER:
                    deshacer = ident
            else:
                break
        if not deshacer:
            return None
        if cortada:  # la punta es lo de antes: se compara con la carpeta
            try:
                sin_tocar = self._git("rev-parse", f"{deshacer}^{{tree}}").decode().strip()
                if sin_tocar == self._arbol():
                    return None
            except SinVersiones:
                pass
            return {"a": None, "deshacer": self.ficha(deshacer)}
        if self.iguales(deshacer, punta):
            return None
        return {"a": self.ficha(a), "deshacer": self.ficha(deshacer)}

    def problema(self) -> str | None:
        """Por qué no se pudo guardar la última vez; None si se guardó."""
        try:
            return (self.base / "problema").read_text("utf-8") or None
        except OSError:
            return None

    def _resolver(self, a: str, ahora: datetime) -> str:
        if a == "ayer":
            if ident := self.ayer(ahora):
                return ident
            raise SinVersiones(i18n.t("Todavía no hay ninguna versión de antes de hoy."))
        if a == "hoy":
            if vuelta := self._vuelta():
                return str(vuelta["deshacer"]["id"])
            raise SinVersiones(i18n.t("No has vuelto atrás: ya estás en la versión de hoy."))
        if len(a) >= 7 and all(c in "0123456789abcdef" for c in a):
            with contextlib.suppress(OSError):
                ident = self._git("rev-parse", "--verify", f"{a}^{{commit}}").decode().strip()
                self._git("merge-base", "--is-ancestor", ident, REF)
                return ident
        raise SinVersiones(i18n.t("Esa versión no existe."))

    # ------------------------------------------------------------ volver

    def _hueco(self, ruta: str) -> Path | None:
        """El fichero donde escribir, o None si para llegar habría que seguir un enlace o quitar
        un fichero que no está guardado."""
        destino = self.carpeta
        for parte in ruta.split("/")[:-1]:
            destino = destino / parte
            if destino.is_symlink() or (destino.exists() and not destino.is_dir()):
                return None
        return self.carpeta / ruta

    def _quitar_vacias(self, carpeta: Path) -> None:
        while carpeta != self.carpeta:
            try:
                carpeta.rmdir()
            except OSError:
                return
            carpeta = carpeta.parent

    def _escribir(self, destino: Path, modo: str, contenido: bytes) -> None:
        destino.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=destino.parent, prefix=".sb-")
        os.close(fd)
        try:
            if modo == "120000":
                os.unlink(tmp)
                os.symlink(os.fsdecode(contenido), tmp)
            else:
                Path(tmp).write_bytes(contenido)
                previo = destino.lstat().st_mode if destino.exists() else 0o644
                permisos = stat.S_IMODE(previo) & ~0o111
                if modo == "100755":
                    permisos |= (permisos & 0o444) >> 2
                os.chmod(tmp, permisos)
            os.replace(tmp, destino)
        finally:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(tmp)

    def _ignorados(self, version: str, rutas: list[str]) -> set[str]:
        """De `rutas`, las que los `.gitignore` de esa versión dejaban fuera: que no estén en
        ella no significa que no existieran, así que no se borran."""
        if not rutas:
            return set()
        with tempfile.TemporaryDirectory(dir=self.base) as tmp:
            raiz = Path(tmp)
            listado = self._git("ls-tree", "-r", "-z", version).split(b"\0")
            for linea in filter(None, listado):
                meta, nombre = linea.split(b"\t", 1)
                modo, _, blob = meta.decode().split()
                ruta = os.fsdecode(nombre)
                if modo != "120000" and ruta.rsplit("/", 1)[-1] == ".gitignore":
                    (raiz / ruta).parent.mkdir(parents=True, exist_ok=True)
                    (raiz / ruta).write_bytes(self._git("cat-file", "blob", blob))
            salida = self._git(
                "check-ignore", "--no-index", "-z", "--stdin",
                entrada=b"".join(os.fsencode(r) + b"\0" for r in rutas),
                env={"GIT_WORK_TREE": tmp},
                cwd=raiz,
                vale=(0, 1),  # 1: ninguna
            )  # fmt: skip
        return {r for r in os.fsdecode(salida).split("\0") if r}

    def volver(self, a: str, *, ahora: datetime | None = None) -> dict[str, Any]:
        """Deja la carpeta como en la versión `a` («ayer», «hoy» o un id), tras guardar la de
        ahora. `saltados`: lo que no se ha tocado porque pisaría algo que no está guardado."""
        ahora = ahora or datetime.now()
        with self._cerrojo():
            self._crear()
            destino = self._resolver(a, ahora)
            actual = self._punta()
            assert actual  # `_resolver` solo devuelve versiones que existen
            previa = self._vuelta()
            cortada = previa is not None and previa["a"] is None
            deshace = previa is not None and cortada and destino == previa["deshacer"]["id"]
            # Lo de ahora, guardado. Lo que dejó una vuelta cortada no es un punto al que volver.
            self._foto(A_MEDIAS if cortada else "turno", False, ahora)
            actual = self._punta()
            assert actual
            if not self._diferencias(actual, destino):
                if cortada and not deshace:  # ya estaba todo escrito: la vuelta queda apuntada
                    self._foto(f"vuelta:{destino}", True, ahora)
                    self._copiar()
                return {"version": destino, "cambiados": 0, "borrados": 0, "saltados": []}
            actual = self._foto(ANTES_DE_VOLVER, True, ahora)
            assert actual
            cambios = self._diferencias(actual, destino)
            saltados: list[str] = []
            borrados = cambiados = 0
            quedan = self._ignorados(destino, [r for _, _, e, r in cambios if e == "D"])
            # Un fichero que falle (sin permiso, disco lleno) no deja los demás a medias.
            for _, _, estado, ruta in cambios:
                if estado != "D":
                    continue
                if ruta in quedan:
                    saltados.append(ruta)
                elif (f := self._hueco(ruta)) is not None:
                    try:
                        f.unlink(missing_ok=True)
                    except OSError:
                        saltados.append(ruta)
                        continue
                    self._quitar_vacias(f.parent)
                    borrados += 1
            for modo, blob, estado, ruta in cambios:
                if estado == "D":
                    continue
                try:
                    f = self._hueco(ruta)
                    if f is not None and f.is_dir() and not f.is_symlink():
                        with contextlib.suppress(OSError):
                            f.rmdir()
                        if f.exists():
                            f = None
                    # «A»: hoy no está guardado; si aun así existe, es algo que quedó fuera.
                    if f is None or (estado == "A" and os.path.lexists(f)):
                        saltados.append(ruta)
                        continue
                    self._escribir(f, modo, self._git("cat-file", "blob", blob))
                    cambiados += 1
                except OSError:
                    saltados.append(ruta)
            self._foto(DESHECHA if deshace else f"vuelta:{destino}", True, ahora)
            self._copiar()
            return {
                "version": destino,
                "cambiados": cambiados,
                "borrados": borrados,
                "saltados": saltados,
            }

    def _diferencias(self, desde: str, hasta: str) -> list[tuple[str, str, str, str]]:
        """`(modo, blob, estado, ruta)` de lo que hay que hacer para pasar de `desde` a `hasta`."""
        salida = self._git("diff-tree", "-r", "-z", "--no-renames", desde, hasta)
        trozos = salida.split(b"\0")
        out = []
        for meta, ruta in zip(trozos[::2], trozos[1::2], strict=False):
            _, modo, _, blob, estado = meta.decode().lstrip(":").split()
            out.append((modo, blob, estado, os.fsdecode(ruta)))
        return out

    # ------------------------------------------------------------ copia fuera

    def copia(self) -> dict[str, str]:
        """`{carpeta, hecha?, error?}` de la copia fuera; vacío si no hay."""
        try:
            data = json.loads((self.base / "copia.json").read_text("utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) and data.get("carpeta") else {}

    def poner_copia(self, carpeta: str | None) -> dict[str, str]:
        """Activa la copia en `carpeta` (que la persona ha elegido y confirmado) o la quita. Al
        quitarla no se borra lo ya copiado."""
        with self._cerrojo():
            if carpeta is None:
                (self.base / "copia.json").unlink(missing_ok=True)
                return {}
            destino = Path(carpeta).expanduser()
            if not destino.is_absolute() or not destino.is_dir():
                raise SinVersiones(i18n.t("Esa carpeta no existe."))
            destino = destino.resolve()
            if destino.is_relative_to(self.carpeta) or destino.is_relative_to(self.base.parent):
                raise SinVersiones(i18n.t("Elige una carpeta que esté fuera del proyecto."))
            (self.base / "copia.json").write_text(json.dumps({"carpeta": str(destino)}), "utf-8")
            self._copiar()
            return self.copia()

    def _copiar(self) -> None:
        """Deja el fichero de la copia al día. Un fallo queda apuntado, no rompe la foto."""
        previa = self.copia()
        if not previa or self._punta() is None:
            return
        nueva = {"carpeta": previa["carpeta"]}
        try:
            with tempfile.TemporaryDirectory(dir=self.base) as tmp:
                paquete = Path(tmp) / "copia.bundle"
                self._git("bundle", "create", "--quiet", str(paquete), REF)
                final = Path(previa["carpeta"]) / f"scroll-builder-{self.scope}.bundle"
                parcial = final.with_name(f".{final.name}.parcial")
                shutil.copyfile(paquete, parcial)
                os.replace(parcial, final)
            nueva["hecha"] = datetime.now().astimezone().isoformat(timespec="seconds")
        except (OSError, subprocess.SubprocessError) as e:
            log.warning("versiones %s: no se pudo copiar fuera: %s", self.scope, e)
            nueva["error"] = i18n.t("No pude escribir en la carpeta de la copia.")
        (self.base / "copia.json").write_text(json.dumps(nueva), "utf-8")


def de_proyecto(cfg: Config, scope: str | None) -> Versiones | None:
    """Las versiones del proyecto, o None si no las admite (sin carpeta, sin git en el equipo o
    una carpeta que contiene la personal o los datos de la app)."""
    sc = cfg.scopes.get(scope) if scope else None
    if sc is None or not scope or cfg.quitado(scope) or shutil.which("git") is None:
        return None
    if scope.startswith(".") or "/" in scope or "\\" in scope:
        return None
    carpeta = sc.repo.expanduser().resolve()
    datos = cfg.data_dir.expanduser().resolve()
    if not carpeta.is_dir() or Path.home().resolve().is_relative_to(carpeta):
        return None
    if datos.is_relative_to(carpeta):
        return None
    return Versiones(datos, scope, carpeta)


def foto_de_turno(cfg: Config, scope: str | None, tipo: str) -> None:
    """La foto automática: nunca rompe un turno."""
    try:
        if (v := de_proyecto(cfg, scope)) is not None:
            v.foto(tipo)
    except SinVersiones as e:
        log.warning("versiones %s: %s", scope, e)
    except Exception:
        log.exception("versiones %s: no se pudo guardar", scope)


def sin_remoto(carpeta: Path) -> str | None:
    """«sin-git», «sin-remoto» o None si la carpeta es de un repo con remoto (o no se sabe)."""
    if not carpeta.is_dir() or shutil.which("git") is None:
        return None
    try:
        r = subprocess.run(
            ["git", "-C", str(carpeta), "remote"],
            capture_output=True,
            text=True,
            timeout=5,
            env={**os.environ, "LC_ALL": "C"},  # el mensaje que se mira, en inglés
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode:
        return "sin-git" if "not a git repository" in r.stderr else None
    return None if r.stdout.strip() else "sin-remoto"


def proyecto_de(cfg: Config, carpeta: Path) -> str | None:
    """El proyecto cuya carpeta contiene `carpeta` (el más cercano)."""
    carpeta = carpeta.resolve()
    dentro: Sequence[tuple[int, str]] = [
        (len(r.parts), sid)
        for sid, sc in cfg.scopes.items()
        if carpeta.is_relative_to(r := sc.repo.expanduser().resolve())
    ]
    return max(dentro)[1] if dentro else None
