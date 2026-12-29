"""Versiones de un proyecto: volver a la de ayer sin tocar el git de nadie."""

import hashlib
import os
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from bandeja import versiones

AHORA = datetime(2026, 3, 10, 12, 0)
AYER = AHORA - timedelta(days=1)


def _huellas(carpeta: Path) -> dict[str, str]:
    out = {}
    for f in carpeta.rglob("*"):
        rel = f.relative_to(carpeta).as_posix()
        if rel.startswith(".git/") or not (f.is_file() or f.is_symlink()):
            continue
        if f.is_symlink():
            out[rel] = f"enlace:{os.readlink(f)}"
        else:
            out[rel] = f"{f.stat().st_mode & 0o111}:{hashlib.sha256(f.read_bytes()).hexdigest()}"
    return out


def _poner(carpeta: Path, ficheros: dict[str, str]) -> None:
    for ruta, texto in ficheros.items():
        (carpeta / ruta).parent.mkdir(parents=True, exist_ok=True)
        (carpeta / ruta).write_bytes(texto.encode())


@pytest.fixture
def carpeta(tmp_path: Path) -> Path:
    c = tmp_path / "tienda"
    c.mkdir()
    return c


@pytest.fixture
def v(tmp_path: Path, carpeta: Path) -> versiones.Versiones:
    return versiones.Versiones(tmp_path / "datos", "tienda", carpeta)


def _dos_cambios(v: versiones.Versiones, carpeta: Path) -> tuple[dict[str, str], dict[str, str]]:
    _poner(carpeta, {"index.html": "ayer\r\n", "img/a.svg": "a", "run.sh": "echo", "viejo": "x"})
    (carpeta / "run.sh").chmod(0o755)
    (carpeta / "enlace").symlink_to("index.html")
    v.foto(ahora=AYER)
    de_ayer = _huellas(carpeta)
    _poner(carpeta, {"index.html": "primer cambio", "nuevo/b.txt": "b"})
    v.foto(ahora=AHORA)
    (carpeta / "viejo").unlink()
    (carpeta / "img/a.svg").unlink()
    (carpeta / "img").rmdir()
    _poner(carpeta, {"img": "ahora es un fichero", "index.html": "segundo cambio"})
    v.foto(ahora=AHORA)
    return de_ayer, _huellas(carpeta)


def test_volver_a_ayer_y_a_hoy_deja_los_ficheros_identicos(
    v: versiones.Versiones, carpeta: Path
) -> None:
    de_ayer, de_hoy = _dos_cambios(v, carpeta)
    hecho = v.volver("ayer", ahora=AHORA)
    assert hecho["saltados"] == [] and _huellas(carpeta) == de_ayer
    assert not (carpeta / "nuevo").exists()
    v.volver("ayer", ahora=AHORA)  # repetirlo no pierde a dónde volver
    assert v.volver("hoy", ahora=AHORA)["saltados"] == []
    assert _huellas(carpeta) == de_hoy
    assert not (carpeta / ".git").exists()


def test_sin_cambios_no_hay_foto_nueva(v: versiones.Versiones, carpeta: Path) -> None:
    _poner(carpeta, {"a": "1"})
    assert v.foto() and v.foto() is None
    assert len(v.lista()) == 1
    with pytest.raises(versiones.SinVersiones):
        v.volver("ayer")
    with pytest.raises(versiones.SinVersiones):
        v.volver("hoy")
    with pytest.raises(versiones.SinVersiones):
        v.volver("--all")


def _git(carpeta: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(carpeta), "-c", "user.name=a", "-c", "user.email=a@b", *args],
        check=True,
        capture_output=True,
        text=True,
    ).stdout


def test_con_git_propio_no_se_tocan_ramas_indice_ni_registro(
    v: versiones.Versiones, carpeta: Path
) -> None:
    _git(carpeta, "init", "-q", "-b", "main")
    _poner(carpeta, {"a.txt": "uno", ".gitignore": "ignorado.txt\n", "ignorado.txt": "no"})
    _git(carpeta, "add", "a.txt", ".gitignore")
    _git(carpeta, "commit", "-q", "-m", "uno")
    _poner(carpeta, {"preparado.txt": "p"})
    _git(carpeta, "add", "preparado.txt")

    def suyo() -> tuple[str, ...]:
        indice = hashlib.sha256((carpeta / ".git/index").read_bytes()).hexdigest()
        objetos = str(sorted(p.name for p in (carpeta / ".git/objects").rglob("*")))
        return (
            _git(carpeta, "for-each-ref"),
            _git(carpeta, "log", "--all", "--format=%H"),
            _git(carpeta, "stash", "list"),
            indice,
            objetos,
        )

    antes = suyo()
    v.foto(ahora=AYER)
    _poner(carpeta, {"a.txt": "dos", "ignorado.txt": "cambiado"})
    v.foto(ahora=AHORA)
    v.volver("ayer", ahora=AHORA)
    assert suyo() == antes
    assert (carpeta / "a.txt").read_text() == "uno"
    assert (carpeta / "ignorado.txt").read_text() == "cambiado"  # lo ignorado no se toca


FUERA = (
    ".env",
    "api/.env.production",
    "Server.PEM",
    "id_ed25519",
    "credentials.json",
    "node_modules/x/i.js",
    ".venv/bin/python",
    "data/app.sqlite3",
    "grande.bin",
)


def test_claves_dependencias_bases_y_grandes_no_entran_en_ninguna_foto(
    v: versiones.Versiones, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(versiones, "TOPE_FICHERO", 100)
    _poner(carpeta, {r: "secreto" for r in FUERA} | {".env.example": "A=", "a": "1"})
    _poner(carpeta, {"grande.bin": "x" * 101, ".gitignore": "!.env\n"})  # ni pidiéndolo
    v.foto(ahora=AYER)
    _poner(carpeta, {"a": "2"})
    v.foto(ahora=AHORA)
    dentro = v._git("log", "--all", "--name-only", "--format=").decode().split()
    assert set(dentro) == {".env.example", ".gitignore", "a"}


def test_volver_no_pisa_lo_que_no_esta_guardado(
    v: versiones.Versiones, carpeta: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(versiones, "TOPE_FICHERO", 100)
    _poner(carpeta, {"video": "corto", "dentro/f": "f", "a": "1"})
    v.foto(ahora=AYER)
    fuera = tmp_path / "otra"
    fuera.mkdir()
    (carpeta / "dentro/f").unlink()
    (carpeta / "dentro").rmdir()
    (carpeta / "dentro").symlink_to(fuera)
    _poner(carpeta, {"video": "x" * 500, "a": "2"})  # ahora es grande: no entra en la de hoy
    hecho = v.volver("ayer", ahora=AHORA)
    assert hecho["saltados"] == ["video"]
    assert (carpeta / "video").read_text() == "x" * 500 and (carpeta / "a").read_text() == "1"
    assert (carpeta / "dentro/f").read_text() == "f" and not list(fuera.iterdir())


def test_copia_fuera_solo_donde_se_pide(
    v: versiones.Versiones, carpeta: Path, tmp_path: Path
) -> None:
    _poner(carpeta, {"a": "1", ".env": "CLAVE=x"})
    with pytest.raises(versiones.SinVersiones):
        v.poner_copia(str(carpeta))
    nube = tmp_path / "nube"
    nube.mkdir()
    v.foto()
    assert not list(nube.iterdir())
    assert v.poner_copia(str(nube))["hecha"]
    [paquete] = nube.iterdir()
    _git(tmp_path, "clone", "-q", "-b", "fotos", str(paquete), "recuperada")
    assert _huellas(tmp_path / "recuperada").keys() == {"a"}
    assert v.poner_copia(None) == {} and paquete.exists()


def test_un_fichero_ilegible_no_deja_sin_version_a_los_demas(
    v: versiones.Versiones, carpeta: Path
) -> None:
    _poner(carpeta, {"a": "1", "cerrado": "x"})
    (carpeta / "cerrado").chmod(0)
    assert v.foto()
    assert v._git("ls-files").split() == [b"a"]


def test_sin_git_se_reconoce_tambien_con_git_en_espanol(
    carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LC_ALL", "es_ES.UTF-8")
    monkeypatch.setenv("LANGUAGE", "es")
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(carpeta.parent))
    assert versiones.sin_remoto(carpeta) == "sin-git"
