"""GitHub y `gh` de mentira para las pruebas de plugins: nada sale del equipo."""

import base64
import hashlib
import json
import subprocess
import urllib.error
import zlib
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from bandeja.plugins import ICONOS, ErrorPlugin, Manifiesto, leer_manifiesto

SHA = "a" * 40
OTRO_SHA = "b" * 40


def manifiesto(id_: str = "notas", **cambios: Any) -> dict[str, Any]:
    return {
        "formato": 1,
        "id": id_,
        "nombre": "Notas",
        "descripcion": "Apunta cosas.",
        "version": "1.0.0",
        "autor": "Ana",
        "licencia": "MIT",
        "permisos": [],
        **cambios,
    }


def png(ancho: int = 64, alto: int = 64, extra: bytes = b"") -> bytes:
    """Un PNG con su cabecera, un trozo de datos y, si se pide, un comentario escondido."""

    def trozo(tipo: bytes, datos: bytes) -> bytes:
        crc = zlib.crc32(tipo + datos).to_bytes(4, "big")
        return len(datos).to_bytes(4, "big") + tipo + datos + crc

    medidas = ancho.to_bytes(4, "big") + alto.to_bytes(4, "big")
    pixeles = zlib.compress((b"\0" + b"\x10\x20\x30" * ancho) * alto)
    return (
        b"\x89PNG\r\n\x1a\n"
        + trozo(b"IHDR", medidas + b"\x08\x02\0\0\0")
        + (trozo(b"tEXt", extra) if extra else b"")
        + trozo(b"IDAT", pixeles)
        + trozo(b"IEND", b"")
    )


def skill(nombre: str, descripcion: str = "Úsala si toca.", cuerpo: str = "Haz esto.") -> bytes:
    return f"---\nname: {nombre}\ndescription: {descripcion}\n---\n\n{cuerpo}\n".encode()


def ficheros(id_: str = "notas", **cambios: Any) -> dict[str, bytes]:
    """Con `skills=[…]` lleva también sus ficheros y el permiso."""
    if "skills" in cambios:
        cambios = {"permisos": ["chat.skills"], **cambios}
    return {
        **{f"skills/{n}/SKILL.md": skill(n) for n in cambios.get("skills", [])},
        "bandeja-plugin.json": json.dumps(manifiesto(id_, **cambios)).encode(),
        "index.html": b"<!doctype html><html><head><title>n</title></head><body>hola</body></html>",
        "LICENSE": b"MIT License",
    }


def carpeta(donde: Path, id_: str = "notas", **cambios: Any) -> Path:
    donde.mkdir(parents=True, exist_ok=True)
    for nombre, crudo in ficheros(id_, **cambios).items():
        (donde / nombre).parent.mkdir(parents=True, exist_ok=True)
        (donde / nombre).write_bytes(crudo)
    return donde.resolve()


class GitHubFalso:
    def __init__(self) -> None:
        self.repos: dict[str, tuple[str, dict[str, bytes]]] = {}
        self.items: list[dict[str, Any]] = []
        self.error: ErrorPlugin | None = None
        self.pedidos: list[str] = []
        self.catalogos = 0
        self.bajadas: dict[str, int] = {}
        self.sin_cupo: set[str] = set()  # los que no dicen sus descargas
        self.consultas: list[str] = []

    def commit(self, dueno: str, repo: str) -> str:
        if self.error:
            raise self.error
        if f"{dueno}/{repo}" not in self.repos:
            raise ErrorPlugin(404, "no_existe", "no existe")
        return self.repos[f"{dueno}/{repo}"][0]

    def fichero(self, dueno: str, repo: str, sha: str, nombre: str, tope: int) -> bytes | None:
        self.pedidos.append(nombre)
        return self.repos[f"{dueno}/{repo}"][1].get(nombre)

    def icono(self, dueno: str, repo: str) -> tuple[str, bytes] | None:
        self.consultas.append(f"icono {dueno}/{repo}")
        if self.error:
            raise self.error
        _, suyos = self.repos.get(f"{dueno}/{repo}", ("", {}))
        return next(((n, suyos[n]) for n in ICONOS if n in suyos), None)

    def catalogo(self) -> list[dict[str, Any]]:
        if self.error:
            raise self.error
        self.catalogos += 1
        return self.items

    def ficha(self, dueno: str, repo: str) -> Manifiesto | None:
        visto = self.repos.get(f"{dueno}/{repo}")
        return leer_manifiesto(visto[1]["bandeja-plugin.json"]) if visto else None

    def descargas(self, dueno: str, repo: str) -> int | None:
        self.consultas.append(f"{dueno}/{repo}")
        if f"{dueno}/{repo}" in self.sin_cupo:
            raise ErrorPlugin(503, "sin_cupo", "x")
        return self.bajadas.get(f"{dueno}/{repo}")

    def contar(self, dueno: str, repo: str) -> None:
        if f"{dueno}/{repo}" in self.sin_cupo:
            raise ErrorPlugin(503, "sin_cupo", "x")
        self.bajadas[f"{dueno}/{repo}"] = self.bajadas.get(f"{dueno}/{repo}", 0) + 1


class GhFalso:
    """Lo justo de `gh api` (incluida la API de Git Data), `repo create` y `repo edit`."""

    def __init__(self, cuenta: str = "ana") -> None:
        self.cuenta = cuenta
        self.llamadas: list[list[str]] = []
        self.cuerpos: list[tuple[str, str, dict[str, Any]]] = []  # lo escrito: método, ruta
        self.repos: dict[str, dict[str, Any]] = {}
        self.blobs: dict[str, bytes] = {}
        self.arboles: dict[str, dict[str, str]] = {}  # sha → nombre → sha del blob
        self.commits: dict[str, dict[str, Any]] = {}
        self.sin_gh = False
        self.falla: str | None = None  # una escritura cuya ruta empiece así contesta 500
        self.avanza = False  # alguien sube un commit antes de que movamos la rama
        self.error_crear = b""  # crear el repo falla con este aviso
        self.sin_permiso = False  # la cuenta no puede crear repos ni poner temas

    def repo(self, nombre: str, privado: bool = False, **ficheros_: bytes) -> dict[str, Any]:
        repo = {"privado": privado, "cabeza": None, "temas": [], "versiones": {}}
        self.repos[nombre] = repo
        if ficheros_:
            self._commit(repo, {n: self._blob(c) for n, c in ficheros_.items()})
        return repo

    def ficheros(self, nombre: str) -> dict[str, bytes]:
        cabeza = self.repos[nombre]["cabeza"]
        arbol = self.arboles[self.commits[cabeza]["tree"]] if cabeza else {}
        return {n: self.blobs[s] for n, s in arbol.items()}

    def historia(self, nombre: str) -> list[dict[str, Any]]:
        """Los commits de la rama, el primero primero."""
        out, sha = [], self.repos[nombre]["cabeza"]
        while sha:
            out.append(self.commits[sha])
            sha = next(iter(self.commits[sha]["parents"]), None)
        return out[::-1]

    def _blob(self, crudo: bytes) -> str:
        sha = _blob(crudo)
        self.blobs[sha] = crudo
        return sha

    def _arbol(self, entradas: dict[str, str]) -> str:
        sha = hashlib.sha1(json.dumps(entradas, sort_keys=True).encode()).hexdigest()
        self.arboles[sha] = entradas
        return sha

    def _crear_commit(self, datos: dict[str, Any]) -> str:
        sha = hashlib.sha1(f"{len(self.commits)}{datos}".encode()).hexdigest()
        self.commits[sha] = datos
        return sha

    def _commit(self, repo: dict[str, Any], entradas: dict[str, str], **datos: Any) -> None:
        padres = [repo["cabeza"]] if repo["cabeza"] else []
        repo["cabeza"] = self._crear_commit(
            {**datos, "tree": self._arbol(entradas), "parents": padres}
        )

    def __call__(
        self, args: Sequence[str], entrada: bytes | None = None
    ) -> subprocess.CompletedProcess[bytes]:
        self.llamadas.append(list(args))
        if self.sin_gh:
            return subprocess.CompletedProcess(args, 127, b"", b"")
        if args[0] == "api":
            return self._api(list(args[1:]), entrada)
        if list(args[:2]) == ["repo", "create"] and self.sin_permiso:
            aviso = b"GraphQL: Resource not accessible by personal access token (createRepository)"
            return subprocess.CompletedProcess(args, 1, b"", aviso)
        if list(args[:2]) == ["repo", "create"] and self.error_crear:
            return subprocess.CompletedProcess(args, 1, b"", self.error_crear)
        if list(args[:2]) == ["repo", "create"]:
            self.repo(args[2].split("/")[1], privado="--private" in args)
            return self._ok({})
        if list(args[:2]) == ["release", "upload"]:
            repo = self.repos[args[args.index("--repo") + 1].split("/")[1]]
            assert args[2] in repo["versiones"]
            repo["versiones"][args[2]] = (Path(args[3]).name, Path(args[3]).read_bytes())
            return self._ok({})
        if list(args[:2]) == ["release", "create"]:
            assert args[args.index("--repo") + 1].split("/")[1] in self.repos
            repo = self.repos[args[args.index("--repo") + 1].split("/")[1]]
            assert args[args.index("--target") + 1] == repo["cabeza"]
            repo["versiones"][args[2]] = (Path(args[3]).name, Path(args[3]).read_bytes())
            return self._ok({})
        if list(args[:2]) == ["repo", "edit"]:
            if self.sin_permiso:
                return self._http(403)
            self.repos[args[2].split("/")[1]]["temas"].append(args[args.index("--add-topic") + 1])
            return self._ok({})
        raise AssertionError(f"orden de gh no prevista: {args}")

    def _ok(self, datos: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess([], 0, json.dumps(datos).encode(), b"")

    def _http(self, codigo: int) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess([], 1, b"{}", f"gh: x (HTTP {codigo})".encode())

    def _api(self, args: list[str], entrada: bytes | None) -> subprocess.CompletedProcess[bytes]:
        metodo = "GET"
        if args[0] == "--method":
            metodo, args = args[1], args[2:]
        cuerpo: dict[str, Any] = {}
        if entrada is not None:
            assert args[1:] == ["--input", "-"]
            cuerpo = json.loads(entrada)
            metodo = "POST" if metodo == "GET" else metodo
        ruta = args[0]
        if ruta == "user":
            return self._ok({"login": self.cuenta, "id": 42})
        assert not ruta.startswith("user/starred"), "las estrellas ya no pasan por GitHub"
        _, dueno, nombre, *resto = ruta.split("/", 3)
        repo = self.repos.get(nombre)
        if repo is None:
            return self._http(404)
        que = resto[0] if resto else ""
        if not que:
            return self._ok(
                {
                    "owner": {"login": dueno},
                    "name": nombre,
                    "private": repo["privado"],
                    "default_branch": "main",
                    "topics": repo["temas"],
                }
            )
        if que.startswith("releases/tags/"):
            version = que.removeprefix("releases/tags/")
            if version not in repo["versiones"]:
                return self._http(404)
            return self._ok({"assets": [{"name": n} for n, _ in [repo["versiones"][version]] if n]})
        if metodo != "GET":
            if self.falla and que.startswith(self.falla):
                return self._http(500)
            self.cuerpos.append((metodo, que, cuerpo))
        if metodo == "PUT":  # la API de contenidos, solo para empezar un repo vacío
            assert repo["cabeza"] is None and que == "contents/LICENSE"
            blob = self._blob(base64.b64decode(cuerpo["content"]))
            self._commit(repo, {"LICENSE": blob}, message=cuerpo["message"])
            return self._ok({})
        if repo["cabeza"] is None:
            return self._http(409)
        if que == "git/ref/heads/main":
            return self._ok({"object": {"sha": repo["cabeza"]}})
        if metodo == "PATCH":
            assert que == "git/refs/heads/main" and cuerpo["force"] is False
            if self.avanza:
                arbol = self.arboles[self.commits[repo["cabeza"]]["tree"]]
                self._commit(repo, {**arbol, "otro": self._blob(b"x")})
            if repo["cabeza"] not in self.commits[cuerpo["sha"]]["parents"]:
                return self._http(422)
            repo["cabeza"] = cuerpo["sha"]
            return self._ok({})
        if metodo == "POST":
            if que == "git/blobs":
                assert cuerpo["encoding"] == "base64"
                return self._ok({"sha": self._blob(base64.b64decode(cuerpo["content"]))})
            if que == "git/trees":
                entradas = dict(self.arboles[cuerpo["base_tree"]])
                for e in cuerpo["tree"]:
                    assert (e["mode"], e["type"]) == ("100644", "blob")
                    if e["sha"] is None:
                        del entradas[e["path"]]
                    else:
                        assert e["sha"] in self.blobs
                        entradas[e["path"]] = e["sha"]
                return self._ok({"sha": self._arbol(entradas)})
            assert que == "git/commits" and cuerpo["tree"] in self.arboles
            return self._ok({"sha": self._crear_commit(cuerpo)})
        _, clase, sha = que.removesuffix("?recursive=1").split("/")
        if clase == "commits":
            return self._ok({"tree": {"sha": self.commits[sha]["tree"]}})
        if clase == "trees":
            return self._ok(
                {
                    "truncated": False,
                    "tree": [
                        {"path": n, "type": "blob", "sha": s} for n, s in self.arboles[sha].items()
                    ],
                }
            )
        assert clase == "blobs"
        return self._ok({"content": base64.b64encode(self.blobs[sha]).decode()})


def _blob(crudo: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(crudo) + crudo).hexdigest()


class ServidorEstrellas:
    """El servidor de estrellas de verdad en pequeño: una marca por estrella."""

    def __init__(self) -> None:
        self.marcas: dict[str, set[str]] = {}
        self.envios: list[dict[str, Any]] = []
        self.sin_red = False
        self.rechaza: set[str] = set()

    def __call__(self, metodo: str, url: str, cuerpo: bytes | None) -> bytes:
        if self.sin_red:
            raise OSError("sin red")
        assert url.endswith("/v1/estrellas")
        if metodo == "GET":
            return json.dumps({"estrellas": {p: len(m) for p, m in self.marcas.items()}}).encode()
        c = json.loads(cuerpo or b"")
        if c["plugin"] in self.rechaza:
            raise urllib.error.HTTPError(url, 400, "plugin", {}, None)  # type: ignore[arg-type]
        self.envios.append(c)
        de = self.marcas.setdefault(c["plugin"], set())
        (de.add if c["puesta"] else de.discard)(c["marca"])
        return json.dumps({"total": len(de)}).encode()


def sellada(c: Any, ruta: str) -> str:
    """La ruta como la pide una pantalla abierta: con el sello de lo que hay ahora en ese id."""
    id_ = ruta.split("/")[3]
    sellos = {p["id"]: p["sello"] for p in c.get("/api/plugins").json()["plugins"]}
    return f"{ruta}{'&' if '?' in ruta else '?'}sello={sellos[id_]}"
