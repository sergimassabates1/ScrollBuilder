"""La pasada del actualizador: busca, comprueba, prueba, cambia y, si falla, vuelve.

Corre aparte de la app (`bandeja actualizar pasada`, desde un temporizador de systemd o, en macOS,
un LaunchAgent) con la versión que hay puesta. Nada de la versión nueva se ejecuta antes de
comprobar su firma (canal `publicadas`) o que su CI salió verde (canal `main`, solo para quien
desarrolla la app).

Los datos no se restauran nunca solos: volver atrás cambia el programa, no lo que se hizo hoy. La
prueba arranca la versión nueva contra una copia y después, contra esa misma copia, la de ahora: ve
que las dos arrancan con esos datos, no que lean cada tarea o conversación. Quien cambie el formato
de los datos tiene que dejar que la versión anterior los siga leyendo.
"""

from __future__ import annotations

import contextlib
import fcntl
import json
import logging
import os
import re
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from bandeja import actualizacion as act
from bandeja import i18n, instalar
from bandeja.config import Config, huella_instalacion

log = logging.getLogger("bandeja.actualizar")

CONTADAS = ("tasks", "sessions")  # tareas y chats: tras cambiar no puede haber menos
ESPERA_ARRANQUE_S = 120.0
GUARDADAS = 3  # versiones que se conservan
MIRADOS = 20  # commits de main en los que se busca el último verde


class Fallo(Exception):
    """La versión no vale: no se repite hasta que salga otra."""


class Aplazada(Exception):
    """Ahora no se puede (red, CI en marcha, falta una firma): se reintenta más tarde."""


class Retirada(Exception):
    """Mientras tanto llegó un «No», o el instalador soltó el servicio: no se cambia ni se apunta
    la versión como mala."""


@dataclass(frozen=True)
class Candidata:
    id: str  # `v1.2.3` o el sha del commit
    ref: str  # lo que se pide al repositorio
    firmada: bool  # hay que comprobar su firma


def _t(texto: str, *huecos: object) -> str:
    return i18n.t(texto).format(*huecos)


def _run(orden: list[str], timeout: float = 120, **kw: Any) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(
            orden, capture_output=True, text=True, check=False, timeout=timeout, **kw
        )
    except (subprocess.TimeoutExpired, OSError) as e:
        return subprocess.CompletedProcess(orden, 124, "", str(e))


def _git(*args: str, cwd: Path | None = None) -> str:
    r = _run(["git", *args], cwd=cwd, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}, timeout=300)
    if r.returncode != 0:
        raise Aplazada(f"git {args[0]}: {r.stderr.strip()[-300:]}")
    return r.stdout


# --- qué hay de nuevo ----------------------------------------------------------------------------


def _numero(etiqueta: str) -> tuple[int, ...]:
    return tuple(int(x) for x in etiqueta.removeprefix("v").split("."))


def _github(ruta: str) -> Any:
    """Con `gh`, si este equipo lo tiene con sesión: sin cuenta GitHub da 60 consultas por hora y
    por IP, que se agotan solas. El canal `main` es el de quien desarrolla, que ya usa `gh`."""
    if gh := shutil.which("gh"):
        r = _run([gh, "api", f"repos/{ruta}"], 30, env={**os.environ, "GH_PROMPT_DISABLED": "1"})
        if r.returncode == 0:
            with contextlib.suppress(ValueError):
                return json.loads(r.stdout)
    try:
        with urllib.request.urlopen(f"https://api.github.com/repos/{ruta}", timeout=20) as r:
            return json.load(r)
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise Aplazada(_t("no pude mirar el CI: {0}", e)) from None


def ci_verde(repo: str, sha: str, pedir: Callable[[str], Any] = _github) -> bool:
    """Ese commit exacto pasó las comprobaciones: el flujo CI de GitHub o, si GitHub no llegó a
    ejecutarlo, el estado `ci-local` (`ci-local.sh --publicar`) o la nota de la fusión
    (`_fusionado_con_ci_local`) sobre ese mismo código (el commit o el padre de la unión con igual
    árbol). Un CI que se ejecutó y salió rojo no lo tapa nada."""
    m = re.search(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", repo)
    if not m:
        return False
    r = m[1]
    runs = pedir(f"{r}/actions/workflows/ci.yml/runs?head_sha={sha}").get("workflow_runs", [])
    propios = [x for x in runs if x.get("event") == "push" and x.get("head_sha") == sha]
    if propios and all(x.get("conclusion") == "success" for x in propios):
        return True
    for run in propios:
        if run.get("conclusion") == "success":
            continue
        # En marcha, cancelado o sin tiempo: GitHub aún puede decir que no.
        if run.get("conclusion") not in ("failure", "startup_failure"):
            return False
        trabajos = pedir(f"{r}/actions/runs/{run['id']}/jobs").get("jobs", [])
        if any(j.get("conclusion") == "failure" and j.get("steps") for j in trabajos):
            return False
    commit = pedir(f"{r}/git/commits/{sha}")
    mismo = [sha]
    for padre in (p["sha"] for p in commit.get("parents", [])):
        if pedir(f"{r}/git/commits/{padre}")["tree"]["sha"] == commit["tree"]["sha"]:
            mismo.append(padre)
    locales = {
        e.get("state")
        for c in mismo
        for e in pedir(f"{r}/commits/{c}/status").get("statuses", [])
        if e.get("context") == "ci-local"
    }
    if "success" in locales:
        return True
    # Una prueba en rojo sobre este código manda sobre la nota de la fusión.
    return not locales & {"failure", "error"} and _fusionado_con_ci_local(r, sha, mismo, pedir)


def _fusionado_con_ci_local(
    r: str, sha: str, mismo: list[str], pedir: Callable[[str], Any]
) -> bool:
    """El dueño del repo dejó en el PR cuya fusión es `sha` la nota «Fusionado con CI local», que
    nombra la punta probada, y esa punta tiene el mismo código que lo fusionado. Lo que escriba
    cualquier otra cuenta no cuenta."""
    for pr in pedir(f"{r}/commits/{sha}/pulls"):
        probado = pr["head"]["sha"]
        if pr.get("merge_commit_sha") != sha or probado not in mismo:
            continue
        for c in pedir(f"{r}/issues/{pr['number']}/comments?per_page=100"):
            nota = c.get("body") or ""
            if (
                c.get("author_association") == "OWNER"
                and nota.startswith("**Fusionado con CI local**")
                and f"del commit `{probado}`" in nota
            ):
                return True
    return False


def buscar(repo: str, canal: str, version: str, commit: str) -> Candidata | None:
    if canal == "main":
        linea = _git("ls-remote", repo, "refs/heads/main").split()
        if not linea or linea[0] == commit:
            return None
        return Candidata(linea[0], "refs/heads/main", firmada=False)
    etiquetas = re.findall(r"refs/tags/(v\d+\.\d+\.\d+)$", _git("ls-remote", "--tags", repo), re.M)
    mayor = max(etiquetas, key=_numero, default="")
    if not mayor or _numero(mayor) <= _numero(version):
        return None
    return Candidata(mayor, f"refs/tags/{mayor}", firmada=True)


def historia(repo: str, punta: str, puesta: str) -> list[str] | None:
    """Los commits de la línea principal de `main`, de la punta hacia atrás, que llevan dentro el
    instalado (ninguno es volver atrás). `None` si `main` no lleva el instalado."""
    carpeta = act.dir_versiones() / "historia"
    shutil.rmtree(carpeta, ignore_errors=True)
    try:
        _git("init", "-q", "--bare", str(carpeta))
        # Solo la lista de commits: sin ficheros.
        _git("fetch", "-q", "--filter=tree:0", repo, punta, cwd=carpeta)

        def lleva(sha: str) -> bool:
            orden = ["git", "merge-base", "--is-ancestor", puesta, sha]
            return _run(orden, cwd=carpeta).returncode == 0

        if not lleva(punta):
            return None
        linea = _git("rev-list", "--first-parent", f"{puesta}..{punta}", cwd=carpeta).split()
        return [sha for sha in linea[:MIRADOS] if lleva(sha)]
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)


def anterior_verde(
    repo: str, punta: Candidata, puesta: str, malas: list[str], verde: Callable[[str, str], bool]
) -> Candidata | None:
    """Con la punta de `main` sin verde, el commit verde más reciente por debajo y posterior al
    instalado. No se baja de uno que ya falló."""
    for sha in (historia(repo, punta.id, puesta) if puesta else None) or []:
        if sha == punta.id:
            continue
        if sha in malas:
            break
        if verde(repo, sha):
            return Candidata(sha, punta.ref, firmada=False)
    return None


def bajar(repo: str, c: Candidata, destino: Path, firmantes: Path) -> str:
    """El código de la candidata en `destino` y su commit. Solo lo trae git: nada se ejecuta."""
    shutil.rmtree(destino, ignore_errors=True)
    destino.mkdir(parents=True)
    _git("init", "-q", str(destino))
    if c.firmada:
        _git("fetch", "-q", "--depth", "1", repo, f"+{c.ref}:{c.ref}", cwd=destino)
        verificar_firma(destino, c.id, firmantes)
        commit = _git("rev-parse", f"{c.ref}^{{commit}}", cwd=destino).strip()
    else:
        _git("fetch", "-q", "--depth", "1", repo, c.id, cwd=destino)
        commit = c.id
    _git("checkout", "-q", "--detach", commit, cwd=destino)
    return commit


def verificar_firma(repo: Path, etiqueta: str, firmantes: Path) -> None:
    """La etiqueta la firmó alguien de la lista que trae la versión de ahora, y dice ser ella."""
    if not act.hay_firmantes(firmantes):
        raise Aplazada(_t("esta copia no sabe quién firma las versiones"))
    ajustes = ["-c", "gpg.format=ssh", "-c", f"gpg.ssh.allowedSignersFile={firmantes}"]
    # git elige el verificador por el tipo de firma que trae la etiqueta: sin esto, una PGP o X.509
    # se daría por buena con las claves que la persona tenga en su llavero.
    ajustes += ["-c", "gpg.openpgp.program=false", "-c", "gpg.x509.program=false"]
    r = _run(["git", *ajustes, "verify-tag", etiqueta], cwd=repo)
    if r.returncode != 0:
        raise Aplazada(_t("{0}: la firma no vale o falta; no se instala", etiqueta))
    # Una etiqueta firmada vieja publicada con un nombre más nuevo no cuela.
    cabecera = _git("cat-file", "tag", f"refs/tags/{etiqueta}", cwd=repo).partition("\n\n")[0]
    if f"tag {etiqueta}" not in cabecera.splitlines():
        raise Aplazada(_t("{0}: la firma es de otra etiqueta; no se instala", etiqueta))


# --- instalarla al lado --------------------------------------------------------------------------


def _lleva_el_codigo(entorno: Path, fuente: Path) -> bool:
    """El paquete montado tiene los mismos ficheros, con el mismo contenido, que `fuente`."""
    lista = _git("ls-files", "-z", "--", "src/bandeja", cwd=fuente)
    esperados = {Path(f).relative_to("src/bandeja") for f in lista.split("\0") if f}
    for paquete in entorno.glob("lib/python*/site-packages/bandeja"):
        montados = {
            f.relative_to(paquete)
            for f in paquete.rglob("*")
            if f.is_file() and "__pycache__" not in f.parts
        }
        return montados == esperados and all(
            (paquete / f).read_bytes() == (fuente / "src" / "bandeja" / f).read_bytes()
            for f in esperados
        )
    return False


def construir(fuente: Path, commit: str, extras: list[str]) -> Path:
    """Un entorno completo en `versiones/<commit>`, con las dependencias exactas de `uv.lock` y el
    código de `fuente`."""
    destino = act.dir_versiones() / commit[:12]
    pedidos = destino / "scrollbuilder-extras"
    if (destino / act.MARCA_COMMIT).is_file() and _lleva_el_codigo(destino, fuente):
        puesta = (act.dir_versiones() / "actual").resolve() == destino.resolve()
        # Si se añadió o quitó la voz desde que se construyó, se rehace (nunca la que corre).
        if puesta or (
            pedidos.is_file() and pedidos.read_text(encoding="utf-8") == ",".join(extras)
        ):
            return destino
    shutil.rmtree(destino, ignore_errors=True)
    orden = ["uv", "sync", "--project", str(fuente), "--frozen", "--no-dev", "--no-editable"]
    # uv guarda el paquete de una carpeta local y lo reutiliza aunque el código haya cambiado.
    orden += ["--reinstall-package", "bandeja", "--python", "3.13"]
    for extra in extras:
        orden += ["--extra", extra]
    r = _run(orden, timeout=1500, env={**os.environ, "UV_PROJECT_ENVIRONMENT": str(destino)})
    if r.returncode != 0:
        shutil.rmtree(destino, ignore_errors=True)
        error = r.stderr.strip()[-300:]
        raise Aplazada(_t("no se pudieron instalar sus dependencias: {0}", error))
    if not _lleva_el_codigo(destino, fuente):
        shutil.rmtree(destino, ignore_errors=True)
        raise Aplazada(_t("lo instalado no es el código de {0}: no se usa", commit[:9]))
    pedidos.write_text(",".join(extras), encoding="utf-8")
    # Lo último: sin esta marca, la carpeta es una instalación a medias y se rehace.
    (destino / act.MARCA_COMMIT).write_text(commit + "\n", encoding="utf-8")
    return destino


# --- probarla ------------------------------------------------------------------------------------


def copiar_base(origen: Path, destino: Path) -> None:
    """Copia coherente con la base en uso (API de backup de SQLite)."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    with (
        contextlib.closing(sqlite3.connect(f"file:{origen}?mode=ro", uri=True, timeout=30)) as de,
        contextlib.closing(sqlite3.connect(destino)) as a,
    ):
        de.backup(a)
    destino.chmod(0o600)


def contar(base: Path) -> dict[str, int]:
    with contextlib.closing(sqlite3.connect(f"file:{base}?mode=ro", uri=True, timeout=30)) as con:
        filas = dict(con.execute("SELECT coll, COUNT(*) FROM docs GROUP BY coll").fetchall())
    return {c: int(filas.get(c, 0)) for c in CONTADAS}


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def salud(puerto: int) -> dict[str, Any] | None:
    return instalar.salud_de(puerto)


def _responde(puerto: int, ruta: str) -> int:
    try:
        with urllib.request.urlopen(f"{instalar.url_local(puerto)}{ruta}", timeout=10) as r:
            return int(r.status)
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, OSError):
        return 0


def ensayar(entorno: Path, config: Path | None, datos: Path, commit: str) -> None:
    """Arranca esa versión contra `datos` (una copia) sin planificador, runs ni avisos y mira que
    responde. `claude` no se llama: no gasta suscripción."""
    puerto = _puerto_libre()
    orden = [str(entorno / "bin" / "python"), "-m", "bandeja"]
    orden += ["--config", str(config)] if config else []
    orden += ["serve", "--port", str(puerto)]
    env = {**os.environ, act.ENSAYO: str(datos), "XDG_STATE_HOME": str(datos / "estado")}
    with tempfile.TemporaryFile(mode="w+") as salida:
        proc = subprocess.Popen(orden, env=env, stdout=salida, stderr=subprocess.STDOUT)
        try:
            fin = time.monotonic() + ESPERA_ARRANQUE_S
            visto = None
            while not visto and proc.poll() is None and time.monotonic() < fin:
                time.sleep(0.5)
                visto = salud(puerto)
            portada, sin_login = _responde(puerto, "/"), _responde(puerto, "/api/yo")
        finally:
            proc.terminate()
            try:
                proc.wait(20)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        salida.seek(0)
        cola = salida.read()[-600:]
    if not visto:
        raise Fallo(_t("no arranca: {0}", cola))
    # La de ahora puede ser anterior a que `/api/salud` dijera su commit.
    if commit and visto.get("commit") != commit:
        raise Fallo(_t("responde con otra versión"))
    if portada != 200 or sin_login != 401:
        raise Fallo(_t("no responde bien (portada {0}, sesión {1})", portada, sin_login))


def sabe_ensayar(entorno: Path) -> bool:
    """Sin el modo de prueba arrancaría de verdad, con planificador y runs, contra la copia."""
    orden = [str(entorno / "bin" / "python"), "-c", "from bandeja.actualizacion import ENSAYO"]
    return _run(orden).returncode == 0


def probar(nueva: Path, ahora: Path, cfg: Config, config: Path | None, commit: str) -> None:
    if not sabe_ensayar(nueva):
        raise Fallo(_t("esa versión no sabe probarse: no se arranca"))
    with tempfile.TemporaryDirectory(prefix="scrollbuilder-ensayo-") as tmp:
        datos = Path(tmp)
        base = datos / "tablero.db"
        if cfg.store_path.is_file():
            copiar_base(cfg.store_path, base)
        antes = contar(base) if base.exists() else {}
        ensayar(nueva, config, datos, commit)
        if antes and any(contar(base)[c] < n for c, n in antes.items()):
            raise Fallo(_t("al abrir la copia se pierden tareas o chats"))
        try:
            ensayar(ahora, config, datos, "")
        except Fallo as e:
            raise Fallo(_t("la versión de ahora no podría leer sus datos: {0}", e)) from None


# --- cambiar y, si falla, volver -----------------------------------------------------------------


def reiniciar() -> None:
    if act.es_mac():
        # `kickstart` arrancaría la definición que launchd ya tiene, no la del plist.
        if error := instalar.cargar_agente(
            instalar.ruta_plist(), instalar.ETIQUETA, instalar.ejecutar
        ):
            log.warning("%s", error)
        return
    r = instalar.ejecutar(["systemctl", "--user", "restart", act.unidad()], 90)
    if r.returncode != 0:
        log.warning("systemctl restart: %s", r.stderr.strip())


def esperar_version(puerto: int, huella: str, commit: str) -> bool:
    fin = time.monotonic() + ESPERA_ARRANQUE_S
    seguidas = 0
    while time.monotonic() < fin:
        visto = salud(puerto) or {}
        bien = visto.get("instalacion") == huella and (not commit or visto.get("commit") == commit)
        seguidas = seguidas + 1 if bien else 0
        if seguidas >= 5:  # no vale arrancar y caerse
            return True
        time.sleep(1)
    return False


def _momento() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _apuntar_resultado(resultado: str, version: str, detalle: str = "") -> None:
    act.guardar_estado(
        ultimo={
            "resultado": resultado,
            "version": version,
            "detalle": detalle[:600],
            "at": _momento(),
        }
    )


def _volver(en_curso: dict[str, Any], puerto: int, huella: str, motivo: str) -> None:
    act.apuntar(act.dir_versiones() / "actual", Path(en_curso["desde"]))
    reiniciar()
    bien = esperar_version(puerto, huella, "")
    malas = act.leer_estado().get("malas", [])
    act.guardar_estado(en_curso=None, malas=[*malas, en_curso["id"]][-20:])
    _apuntar_resultado("vuelta" if bien else "rota", en_curso["id"], motivo)
    log.error(_t("vuelta atrás desde {0}: {1}", en_curso["id"], motivo))


def _sin_permiso() -> bool:
    return act.leer_estado().get("consentimiento") != "si"


def _soltado() -> Retirada:
    return Retirada(_t("se ha instalado otra cosa mientras tanto: no se cambia"))


def cambiar(
    nueva: Path, c_id: str, commit: str, cfg: Config, puerto: int, partida: list[object]
) -> bool:
    """Cambia el enlace, reinicia y comprueba. Si no responde con la versión nueva, vuelve."""
    actual = act.dir_versiones() / "actual"
    huella = huella_instalacion(cfg.data_dir)
    hay_base = cfg.store_path.is_file()
    antes = contar(cfg.store_path) if hay_base else {}
    if hay_base:  # por si alguien necesita mirar cómo estaban: nunca se restaura sola
        copiar_base(cfg.store_path, act.dir_versiones() / "antes-del-ultimo-cambio.db")
    # Lo último antes de mover el enlace: bajar, probar y copiar tardan.
    if _sin_permiso():
        raise Retirada(_t("sin permiso: no sale nada"))
    if not act.por_lanzador() or act.puesta() != partida:
        raise _soltado()
    en_curso = {"id": c_id, "desde": str(actual.resolve()), "hacia": str(nueva), "commit": commit}
    act.guardar_estado(en_curso=en_curso)
    act.apuntar(actual, nueva)
    reiniciar()
    if not esperar_version(puerto, huella, commit):
        # Repetir el instalador a la vez reinicia con su versión: el fallo no es de la nueva.
        if not act.por_lanzador() or actual.resolve() != nueva.resolve():
            if actual.resolve() == nueva.resolve():
                act.apuntar(actual, Path(en_curso["desde"]))
            act.guardar_estado(en_curso=None)
            raise _soltado()
        _volver(en_curso, puerto, huella, _t("no responde con la versión nueva"))
        return False
    if antes and any(contar(cfg.store_path)[k] < n for k, n in antes.items()):
        _volver(en_curso, puerto, huella, _t("faltan tareas o chats tras el cambio"))
        return False
    act.guardar_estado(en_curso=None, anterior=en_curso["desde"])
    _apuntar_resultado("actualizada", c_id)
    log.info(_t("actualizada a {0}", c_id))
    return True


def terminar_lo_cortado(cfg: Config, puerto: int) -> None:
    """Una pasada cortada entre el cambio y la comprobación (se apagó el equipo)."""
    en_curso = act.leer_estado().get("en_curso")
    if not en_curso:
        return
    huella = huella_instalacion(cfg.data_dir)
    puesta = (act.dir_versiones() / "actual").resolve() == Path(en_curso["hacia"])
    if puesta and esperar_version(puerto, huella, en_curso["commit"]):
        act.guardar_estado(en_curso=None, anterior=en_curso["desde"])
        _apuntar_resultado("actualizada", en_curso["id"])
    else:
        _volver(en_curso, puerto, huella, _t("el cambio se quedó a medias"))


# --- limpiar -------------------------------------------------------------------------------------


def _en_uso() -> str | None:
    """Las órdenes de lo que está corriendo, o `None` si no se puede saber."""
    if act.es_mac():  # sin `/proc`
        r = instalar.ejecutar(["ps", "-axww", "-o", "command="])
        return r.stdout if r.returncode == 0 else None
    lineas = []
    for f in Path("/proc").glob("[0-9]*/cmdline"):
        with contextlib.suppress(OSError):
            lineas.append(f.read_text(errors="replace"))
    return "\n".join(lineas)


def podar() -> None:
    """Deja las últimas versiones; nunca la puesta, la anterior ni una que use algo en marcha."""
    carpeta = act.dir_versiones()
    hechas = sorted(
        (p.parent for p in carpeta.glob(f"*/{act.MARCA_COMMIT}")),
        key=lambda p: (p / act.MARCA_COMMIT).stat().st_mtime,
        reverse=True,
    )
    fijas = {(carpeta / "actual").resolve(), Path(act.leer_estado().get("anterior", carpeta))}
    usadas = _en_uso()
    if usadas is None:
        return
    for vieja in hechas[GUARDADAS:]:
        # El lanzador arranca por la ruta ya resuelta, que puede no ser la de `vieja`.
        rutas = (str(vieja), str(vieja.resolve()))
        if vieja.resolve() not in fijas and not any(r in usadas for r in rutas):
            shutil.rmtree(vieja, ignore_errors=True)


# --- la pasada -----------------------------------------------------------------------------------


@contextlib.contextmanager
def _turno() -> Iterator[bool]:
    act.dir_versiones().mkdir(parents=True, exist_ok=True, mode=0o700)
    with (act.dir_versiones() / "turno").open("w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        yield True


def pasada(
    cfg: Config,
    config: Path | None,
    version: str,
    *,
    verde: Callable[[str, str], bool] = ci_verde,
) -> str:
    """Una vuelta entera. Devuelve qué pasó, para el registro."""
    with _turno() as libre:
        if not libre:
            return _t("ya hay otra pasada")
        puerto = act.puerto_del_servicio(cfg.port)
        terminar_lo_cortado(cfg, puerto)
        estado = act.leer_estado()
        if estado.get("consentimiento") != "si":
            return _t("sin permiso: no sale nada")
        actual = act.dir_versiones() / "actual"
        if not actual.exists():
            return _t("sin preparar")
        if act.por_lanzador():  # con el servicio soltado mandan las órdenes del instalador
            act.enlazar_ordenes()
        try:
            que = _actualizar(cfg, config, version, puerto, estado, verde)
        except Aplazada as e:
            log.warning("%s", e)
            _apuntar_resultado("aplazada", "", str(e))
            que = str(e)
        except Retirada as e:
            que = str(e)
        act.guardar_estado(mirado={"at": _momento(), "que": que})  # para «Ver detalle»
        return que


def _repo_normal(url: str) -> str:
    """La misma dirección escrita de una sola forma. GitHub no distingue mayúsculas."""
    github = r"^(git@github\.com:|ssh://git@github\.com/|https?://([^/@]+@)?github\.com/)"
    url = re.sub(github, "https://github.com/", url.strip(), flags=re.I).removesuffix("/")
    if url.startswith("https://github.com/"):
        url = url.lower()
    return url.removesuffix(".git")


def es_la_app(origen: str) -> bool:
    """Ese repositorio es del que salen las versiones de esta copia."""
    return bool(origen) and _repo_normal(origen) == _repo_normal(act.repositorio())


def instalar_probada(
    fuente: Path, commit: str, cfg: Config, *, ruta: Callable[[], Path | None] | None = None
) -> tuple[str, str]:
    """La entrada de la cola de publicación (`bandeja.cola`): instala y comprueba un commit ya
    probado **antes** de que llegue a `main`. `fuente` es su copia del repositorio en ese commit.
    Devuelve `(instalada | sin_instalar | fallo, motivo)`; `Aplazada` de la cola si ahora no.

    Con algo abierto no se reinicia, pero tampoco se frena la cola: ya probado el arranque contra
    una copia, es `sin_instalar` y la pone `pasada` cuando haya hueco."""
    from bandeja.cola import Aplazada as DeLaCola

    if not es_la_app(_git("remote", "get-url", "origin", cwd=fuente).strip()):
        return "sin_instalar", ""  # otro proyecto: no es la app
    estado = act.leer_estado()
    actual = act.dir_versiones() / "actual"
    if estado.get("consentimiento") != "si" or not actual.exists():
        return "sin_instalar", _t("guardado sin instalar: la actualización sola está apagada")
    if estado.get("canal", act.CANALES[0]) == "publicadas":
        return "sin_instalar", ""  # como el resto: solo lo que llega en una versión firmada
    config = act.config_del_servicio() if ruta is None else ruta()
    puerto = act.puerto_del_servicio(cfg.port)
    with _turno() as libre:
        if not libre:
            raise DeLaCola(_t("ya hay otra pasada"))
        terminar_lo_cortado(cfg, puerto)
        marca = actual / act.MARCA_COMMIT
        if marca.is_file() and marca.read_text(encoding="utf-8").strip() == commit:
            act.guardar_estado(de_la_cola=commit)
            return (
                "instalada",
                "",
            )  # una pasada cortada ya la puso: ni reinicio ni perder la anterior
        partida = act.puesta()
        try:
            nueva = construir(fuente, commit, list(estado.get("extras", [])))
            ahora = actual.resolve()
            if estado.get("probada") != [commit, str(ahora)]:
                probar(nueva, ahora, cfg, config, commit)
                if act.puesta() == partida:  # si han instalado entretanto, se vuelve a probar
                    act.guardar_estado(probada=[commit, str(ahora)])
        except Aplazada as e:
            raise DeLaCola(str(e)) from None
        except Fallo as e:
            if act.puesta() != partida:  # se estaba instalando otra: el fallo no es de esta
                raise DeLaCola(str(e)) from None
            return "fallo", str(e)
        # La prueba tarda minutos: algo abierto o un «No» dado entretanto mandan.
        if (salud(puerto) or {}).get("ocupada"):
            log.info(_t("hay algo abierto que un reinicio cortaría: en la próxima pasada"))
            return "sin_instalar", ""
        apagada = _t("guardado sin instalar: la actualización sola está apagada")
        if _sin_permiso():
            return "sin_instalar", apagada
        # Hasta que `main` lo tenga, la pasada del actualizador no vuelve a la versión anterior.
        act.guardar_estado(de_la_cola=commit)
        try:
            puesta = cambiar(nueva, commit, commit, cfg, puerto, partida)
        except Retirada as e:
            act.guardar_estado(de_la_cola=None)
            if _sin_permiso():
                return "sin_instalar", apagada
            raise DeLaCola(str(e)) from None
        if not puesta:
            act.guardar_estado(de_la_cola=None)
            return "fallo", _t("no arrancó")
        podar()
    return "instalada", ""


def _actualizar(
    cfg: Config,
    config: Path | None,
    version: str,
    puerto: int,
    estado: dict[str, Any],
    verde: Callable[[str, str], bool],
) -> str:
    repo, canal = act.repositorio(), estado.get("canal", "publicadas")
    partida = act.puesta()  # antes de buscar: mirar el CI tarda y se puede instalar entretanto
    ahora = (act.dir_versiones() / "actual").resolve()
    c = buscar(repo, canal, version, act.commit_instalado())
    if c is None:
        act.guardar_estado(de_la_cola=None)
        return _t("al día")
    puesta = act.commit_instalado()
    if canal == "main" and puesta and estado.get("de_la_cola") == puesta:
        if historia(repo, c.id, puesta) is None:
            return _t("la cola ya puso una versión más nueva que main: se espera a que la guarde")
        act.guardar_estado(de_la_cola=None)  # `main` ya la tiene, con más cambios encima
    malas = estado.get("malas", [])
    if c.id in malas:
        return _t("{0} ya falló: se espera a la siguiente", c.id)
    if canal == "main" and not verde(repo, c.id):
        anterior = anterior_verde(repo, c, puesta, malas, verde)
        if anterior is None:
            return _t("{0}: el CI aún no está en verde", c.id[:9])
        c = anterior
    fuente = act.dir_versiones() / "fuente"
    try:
        commit = bajar(repo, c, fuente, act.firmantes())
        nueva = construir(fuente, commit, list(estado.get("extras", [])))
    finally:
        shutil.rmtree(fuente, ignore_errors=True)
    if (salud(puerto) or {}).get("ocupada"):
        return _t("hay algo abierto que un reinicio cortaría: en la próxima pasada")
    try:
        # La que ya se probó y esperaba hueco no se vuelve a probar.
        if estado.get("probada") != [commit, str(ahora)]:
            probar(nueva, ahora, cfg, config, commit)
            if act.puesta() == partida:  # si han instalado entretanto, se vuelve a probar
                act.guardar_estado(probada=[commit, str(ahora)])
    except Fallo as e:
        if act.puesta() != partida:
            raise _soltado() from None
        act.guardar_estado(malas=[*estado.get("malas", []), c.id][-20:])
        _apuntar_resultado("descartada", c.id, str(e))
        log.error(_t("{0} no vale: {1}", c.id, e))
        return _t("{0} no pasa la prueba", c.id)
    if (salud(puerto) or {}).get("ocupada"):
        return _t("hay algo abierto que un reinicio cortaría: en la próxima pasada")
    if not cambiar(nueva, c.id, commit, cfg, puerto, partida):
        return _t("{0} falló: vuelta a la anterior", c.id)
    podar()
    return _t("actualizada a {0}", c.id)
