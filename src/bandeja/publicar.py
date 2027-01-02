"""Publicar la web de un proyecto: se aprueba una vez y después es un toque.

Una **receta** dice qué carpeta del proyecto sale y a qué destino (`publicar_destinos`). La escribe
Claude (`publicar_mcp`) o la persona. **Publica la app, nunca la conversación**: la herramienta de
las sesiones solo prepara y consulta.

La carpeta tiene que estar **ya lista**: la app copia y envía, no ejecuta nada del proyecto. Una web
que se construye se construye antes, en su conversación.

Una web `privada` no sale del equipo y solo la ve su dueño: no pide el sí previo; los bloqueos
(un `.env`, una clave) valen igual.

Como en las demos, la persona aprueba lo que se le enseñó (`firma`): destino, carpeta, los tipos de
fichero y los datos con pinta de personales. Si cambia algo, o aparece un fichero privado o una
clave, no sale nada y se dice por qué.

No es un aislamiento: Claude trabaja con el mismo usuario del equipo. Evita errores y deja rastro.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import threading
import time
import urllib.request
import uuid
from collections import defaultdict
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any

from bandeja import bandeja, demos, i18n, publicar_destinos, publicar_revisar
from bandeja.claves import Claves
from bandeja.config import Config
from bandeja.store import Store, VersionConflict

COLECCION = "publicaciones"
GUARDADAS = 5


class ErrorPublicar(Exception):
    """Lo que no se pudo hacer, en llano. `codigo` es lo que la web distingue."""

    def __init__(self, detalle: str, codigo: str = "publicar") -> None:
        super().__init__(detalle)
        self.codigo = codigo


def es_privada(destino: Mapping[str, Any] | None) -> bool:
    return bool(destino) and destino.get("tipo") == publicar_destinos.PRIVADA  # type: ignore[union-attr]


def clave_id(pid: str) -> str:
    return f"publicar.{pid}"


def _relativa(valor: Any, que: str) -> str:
    texto = str(valor or "").strip()
    ruta = PurePosixPath(texto)
    if not texto or not texto.isprintable() or ruta.is_absolute() or ".." in ruta.parts:
        raise ValueError(i18n.t("{0} es una ruta dentro del proyecto").format(que))
    return ruta.as_posix()


def validar_receta(datos: Mapping[str, Any]) -> dict[str, Any]:
    if datos.get("construir") or datos.get("programas"):
        raise ValueError(
            i18n.t("solo se publica una carpeta ya lista: construye la web antes y di esa carpeta")
        )
    if set(datos) - {"destino", "carpeta", "construir", "programas"}:
        raise ValueError(i18n.t("la receta lleva `destino` y `carpeta`"))
    return {
        "destino": publicar_destinos.validar(datos.get("destino")),
        "carpeta": _relativa(datos.get("carpeta"), "`carpeta`"),
    }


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
        self._fases: dict[str, str] = {}  # por dónde va lo que se está publicando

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
            cambios: dict[str, Any] = {
                "receta": receta,
                "preparada": demos._iso(self.reloj()),
                "fallo": None,
            }
            # Mientras es privada cambia sin que nadie lo apruebe: volver a sacarla pide el sí.
            if es_privada(receta["destino"]):
                cambios["aprobado"] = None
            self._poner(pid, **cambios)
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

    def firma_receta(self, pid: str, receta: Mapping[str, Any]) -> str:
        return _huella({"receta": receta, "donde": str(self._repo(pid))})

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
                    "carpeta": receta["carpeta"],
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

    def retirar_web(self, pid: str) -> dict[str, Any]:
        """Cierra el enlace de una privada; las copias se quedan y se puede volver a ellas. Lo que
        salió fuera está en su sitio y desde aquí no se quita."""
        if self.web_privada(pid) is None:
            raise ErrorPublicar(i18n.t("No hay ninguna web privada puesta."), "sin_web")
        with self._unico(pid):
            self._poner(pid, actual=None, publicada=False, fallo=None)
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
            privada = es_privada(receta["destino"])
            aprobado = self._doc(pid).get("aprobado")
            if not privada and aprobado is None:
                raise ErrorPublicar(i18n.t("Apruébalo antes, una vez."), "aprobar")
            if not privada and (aprobado or {}).get("receta") != self.firma_receta(pid, receta):
                raise ErrorPublicar(
                    i18n.t("Ha cambiado la carpeta o el destino: revísalo y aprueba otra vez."),
                    "aprobar",
                )
            carpeta = self._carpeta(pid, receta)
            if not carpeta.is_dir():
                raise ErrorPublicar(
                    i18n.t("No existe la carpeta «{0}».").format(receta["carpeta"]), "carpeta"
                )
            self._fases[pid] = "copia"
            version = f"{self.reloj():%Y%m%dT%H%M%S}-{uuid.uuid4().hex[:6]}"
            copia = self._copiar(pid, carpeta, version)
            try:
                # Se revisa la copia, que es lo que sale: nada puede cambiar entre medias.
                informe = publicar_revisar.revisar(copia, self._secretos(pid))
                self._bloquear(informe)
                if not informe.ficheros:
                    raise ErrorPublicar(i18n.t("La carpeta está vacía."), "carpeta")
                visto = {"tipos": informe.tipos, "hallazgos": [h["id"] for h in informe.hallazgos]}
                si: Mapping[str, Any] = visto if privada or aprobado is None else aprobado
                if nuevos := sorted(set(informe.tipos) - set(si["tipos"])):
                    raise ErrorPublicar(
                        i18n.t("Hay un tipo de fichero nuevo ({0}): míralo y aprueba.").format(
                            ", ".join(nuevos)
                        ),
                        "aprobar",
                    )
                if datos := [h for h in informe.hallazgos if h["id"] not in si["hallazgos"]]:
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
            self._fases[pid] = "subiendo"
            try:
                self._enviar(pid, receta["destino"], version)
            except ErrorPublicar as exc:
                if exc.codigo == "dudoso":  # puede estar en la calle: la copia se queda
                    self._apuntar(pid, version, receta["destino"])
                else:
                    shutil.rmtree(copia, ignore_errors=True)
                raise
            self._apuntar(pid, version, receta["destino"])
            self._fases[pid] = "comprobando"
            if not privada:  # la privada no tiene dirección fuera que preguntar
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

    def _volvibles(self, pid: str, doc: Mapping[str, Any]) -> set[str]:
        """Las versiones a las que `volver` no diría que no: guardadas y del destino aprobado."""
        destino = (doc.get("receta") or {}).get("destino")
        aprobado = es_privada(destino) or (doc.get("aprobado") or {}).get("destino") == destino
        if not destino or not aprobado:
            return set()
        return {
            v["id"]
            for v in doc.get("versiones", [])
            if v["destino"] == destino
            and v["id"] != doc.get("actual")
            and (self._copias(pid) / v["id"]).is_dir()
        }

    @staticmethod
    def _anterior(doc: Mapping[str, Any]) -> str | None:
        """La que estaba puesta antes de la actual."""
        for v in doc.get("versiones", []):
            if v["id"] == doc.get("actual"):
                return v["antes"]  # type: ignore[no-any-return]
        return None

    def volver(self, pid: str, version: str | None = None) -> dict[str, Any]:
        """Publica otra vez una copia guardada, en el mismo destino. Sin `version`, la de antes."""
        with self._unico(pid):
            receta = self._receta(pid)
            doc = self._doc(pid)
            privada = es_privada(receta["destino"])
            if not privada and (doc.get("aprobado") or {}).get("destino") != receta["destino"]:
                raise ErrorPublicar(i18n.t("Apruébalo antes, una vez."), "aprobar")
            cual = version or self._anterior(doc)
            if cual not in self._volvibles(pid, doc):
                raise ErrorPublicar(i18n.t("No hay una versión anterior."), "sin_anterior")
            assert cual is not None
            self._fases[pid] = "subiendo"
            try:
                self._enviar(pid, receta["destino"], cual)
            except ErrorPublicar as exc:
                if exc.codigo == "dudoso":  # puede estar en la calle
                    self._poner(pid, actual=cual, publicada=False)
                raise
            self._poner(pid, actual=cual, publicada=False, fallo=None)
            self._fases[pid] = "comprobando"
            if not privada:
                self._comprobar(receta["destino"], cual)
            self._poner(pid, publicada=True)
        return self.estado(pid)

    @contextmanager
    def _unico(self, pid: str) -> Iterator[None]:
        """Una publicación por proyecto a la vez; un segundo toque no espera: se le dice."""
        candado = self._candados[pid]
        if not candado.acquire(blocking=False):
            privada = es_privada((self._doc(pid).get("receta") or {}).get("destino"))
            motivo = (
                i18n.t("Tu web ya se está preparando.")
                if privada
                else i18n.t("Ya se está publicando.")
            )
            raise ErrorPublicar(motivo, "a_la_vez")
        try:
            yield
        except (ErrorPublicar, OSError) as exc:
            motivo = str(exc)
            if isinstance(exc, OSError):
                motivo = i18n.t("No se pudo copiar la carpeta: {0}").format(exc.strerror or exc)
            self._poner(pid, fallo=motivo)
            if isinstance(exc, OSError):
                raise ErrorPublicar(motivo, "carpeta") from exc
            raise
        finally:
            self._fases.pop(pid, None)
            candado.release()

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

    def web_privada(self, pid: str) -> Path | None:
        """La copia que sirve `/w/<pid>/`: la publicada ahora, si salió como privada."""
        self._repo(pid)
        doc = self._doc(pid)
        for v in doc.get("versiones", []):
            if v["id"] == doc.get("actual") and es_privada(v["destino"]):
                copia = self._copias(pid) / v["id"]
                return copia if copia.is_dir() else None
        return None

    # --- lectura ---

    def _cambio(
        self,
        pid: str,
        receta: Mapping[str, Any],
        aprobado: Mapping[str, Any],
        informe: publicar_revisar.Informe,
    ) -> dict[str, Any] | None:
        """Qué hay distinto de lo que se aprobó; `None`, nada."""
        tipos = [t for t in informe.tipos if t not in aprobado["tipos"]]
        hallazgos = [h["id"] for h in informe.hallazgos if h["id"] not in aprobado["hallazgos"]]
        destino = aprobado["destino"] != receta["destino"]
        carpeta = not destino and aprobado["receta"] != self.firma_receta(pid, receta)
        carpeta = carpeta or aprobado["carpeta"] != receta["carpeta"]
        que = [
            nombre
            for nombre, hay in (
                ("destino", destino),
                ("carpeta", carpeta),
                ("tipos", tipos),
                ("hallazgos", hallazgos),
            )
            if hay
        ]
        return {"que": que, "tipos": tipos, "hallazgos": hallazgos} if que else None

    def estado(self, pid: str) -> dict[str, Any]:
        self._repo(pid)
        doc = self._doc(pid)
        receta = doc.get("receta")
        volvibles = self._volvibles(pid, doc)
        anterior = self._anterior(doc)
        fila: dict[str, Any] = {
            "id": pid,
            "nombre": self.cfg.scopes[pid].name,
            "receta": receta,
            "fase": self._fases.get(pid),
            "aprobada": False,
            "cambio": None,
            "firma": None,
            "vista": None,
            "clave": self.claves.mascara(clave_id(pid)),
            "versiones": [
                {**v, "puedeVolver": v["id"] in volvibles} for v in doc.get("versiones", [])
            ],
            "actual": doc.get("actual"),
            "anterior": anterior if anterior in volvibles else None,
            "publicada": bool(doc.get("publicada")),
            "puedeVolver": anterior in volvibles,
            "fallo": doc.get("fallo"),
            "limite": i18n.t(
                "No es un aislamiento: Claude trabaja con tu mismo usuario en este equipo."
            ),
        }
        if not receta or fila["fase"]:  # publicando se pregunta cada poco: no se relee la carpeta
            return fila
        try:
            informe, fila["firma"], _ = self._vista(pid, receta)
        except ErrorPublicar as exc:
            return {**fila, "fallo": str(exc)}
        fila["vista"] = asdict(informe)
        if es_privada(receta["destino"]):
            fila["aprobada"] = True
        elif aprobado := doc.get("aprobado"):
            fila["cambio"] = self._cambio(pid, receta, aprobado, informe)
            fila["aprobada"] = fila["cambio"] is None
        return fila

    def _corto(self, pid: str, doc: Mapping[str, Any]) -> str:
        """El estado en una palabra, sin leer la carpeta."""
        if not doc.get("receta"):
            return "sin"
        if pid in self._fases:
            return "publicando"
        privada = es_privada(doc["receta"]["destino"])
        firma = self.firma_receta(pid, doc["receta"])
        if not privada and (doc.get("aprobado") or {}).get("receta") != firma:
            return "aprobar"
        if doc.get("actual") and not doc.get("publicada"):
            return "dudoso"
        if doc.get("fallo"):
            return "fallo"
        return "publicada" if doc.get("publicada") else "lista"

    def lista(self) -> list[dict[str, Any]]:
        filas = []
        for pid, scope in self.cfg.scopes.items():
            doc = self._doc(pid)
            filas.append(
                {
                    "id": pid,
                    "nombre": scope.name,
                    "estado": self._corto(pid, doc),
                    "privada": es_privada((doc.get("receta") or {}).get("destino")),
                    "at": (doc.get("actual") or "")[:15] or None,
                }
            )
        return filas

    def pendientes(self, scope: str | None, ahora: datetime) -> list[dict[str, Any]]:
        """Las cartas del Feed: una web preparada que espera el sí. Otra receta es otra carta."""
        out = []
        for pid in self.cfg.scopes:
            if scope is not None and pid != scope:
                continue
            doc = self._doc(pid)
            corto = self._corto(pid, doc)
            privada = es_privada((doc.get("receta") or {}).get("destino"))
            # Una privada no pide el sí: su carta es la que avisa de que está lista y nunca salió.
            if not (
                corto == "aprobar" or (privada and corto == "lista" and not doc.get("versiones"))
            ):
                continue
            key = f"w:{pid}:{self.firma_receta(pid, doc['receta'])}"
            apartada = self.store.get(bandeja.MAZO, key)
            if bandeja._apartada(apartada["data"] if apartada else None, ahora):
                continue
            out.append(
                {
                    "key": key,
                    "id": pid,
                    "scope": pid,
                    "titulo": i18n.t("Tu web privada está lista")
                    if privada
                    else i18n.t("¿Publico tu web?"),
                    "url": "" if privada else doc["receta"]["destino"]["url"],
                    "since": doc.get("preparada") or "",
                }
            )
        return out
