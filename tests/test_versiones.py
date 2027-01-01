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


def test_volver_a_hoy_dos_veces_no_lleva_a_ayer(v: versiones.Versiones, carpeta: Path) -> None:
    _, de_hoy = _dos_cambios(v, carpeta)
    assert v.vuelta() is None
    v.volver("ayer", ahora=AHORA)
    v.volver("hoy", ahora=AHORA)
    assert v.vuelta() is None
    with pytest.raises(versiones.SinVersiones):
        v.volver("hoy", ahora=AHORA)
    assert _huellas(carpeta) == de_hoy


def test_deshacer_varias_vueltas_lleva_a_lo_de_antes_de_la_primera(
    v: versiones.Versiones, carpeta: Path
) -> None:
    _poner(carpeta, {"a": "26"})
    vieja = v.foto(ahora=AHORA - timedelta(days=4))
    _poner(carpeta, {"a": "ayer"})
    v.foto(ahora=AYER)
    _poner(carpeta, {"a": "hoy"})
    v.foto(ahora=AHORA)
    v.volver("ayer", ahora=AHORA)
    v.volver(vieja or "", ahora=AHORA)
    vuelta = v.vuelta()
    assert vuelta and vuelta["a"]["id"] == vieja
    v.volver(vuelta["deshacer"]["id"], ahora=AHORA)
    assert (carpeta / "a").read_text() == "hoy" and v.vuelta() is None
    v.volver("ayer", ahora=AHORA)
    _poner(carpeta, {"a": "nuevo"})  # después de volver se sigue trabajando
    v.foto(ahora=AHORA)
    assert v.vuelta() is None


def test_la_de_ayer_igual_que_ahora_y_el_proyecto_demasiado_grande(
    v: versiones.Versiones, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _poner(carpeta, {"a": "1"})
    v.foto(ahora=AYER)
    ayer, ultima = v.ayer(AHORA), v.lista()[0]["id"]
    assert ayer and v.iguales(ayer, ultima) and v.problema() is None
    monkeypatch.setattr(versiones, "TOPE_FICHEROS", 0)
    with pytest.raises(versiones.SinVersiones):
        v.foto()
    assert v.problema() and v.lista()[0]["id"] == ultima
    monkeypatch.setattr(versiones, "TOPE_FICHEROS", 10)
    v.foto()
    assert v.problema() is None


def test_deshacer_no_borra_lo_que_la_version_de_hoy_ignoraba(
    v: versiones.Versiones, carpeta: Path
) -> None:
    _poner(carpeta, {"a": "ayer"})
    v.foto(ahora=AYER)
    _poner(carpeta, {"a": "hoy", ".gitignore": "subidas/\n", "subidas/foto.jpg": "foto"})
    v.foto(ahora=AHORA)
    v.volver("ayer", ahora=AHORA)  # sin el .gitignore de hoy, `subidas/` entra en la foto
    hecho = v.volver("hoy", ahora=AHORA)
    assert (carpeta / "subidas/foto.jpg").read_text() == "foto"
    assert hecho["saltados"] == ["subidas/foto.jpg"] and (carpeta / "a").read_text() == "hoy"


def test_un_fichero_que_no_se_puede_escribir_no_deja_sin_deshacer(
    v: versiones.Versiones, carpeta: Path
) -> None:
    _poner(carpeta, {"a": "ayer", "cerrada/b": "ayer"})
    v.foto(ahora=AYER)
    _poner(carpeta, {"a": "hoy", "cerrada/b": "hoy"})
    (carpeta / "cerrada").chmod(0o500)
    try:
        hecho = v.volver("ayer", ahora=AHORA)
        assert hecho["saltados"] == ["cerrada/b"] and (carpeta / "a").read_text() == "ayer"
        v.volver("hoy", ahora=AHORA)
    finally:
        (carpeta / "cerrada").chmod(0o700)
    assert (carpeta / "a").read_text() == "hoy"


def test_una_vuelta_cortada_a_medias_se_puede_deshacer(
    v: versiones.Versiones, carpeta: Path
) -> None:
    _poner(carpeta, {"a": "hoy"})
    v.foto(ahora=AHORA)
    antes = v.foto(versiones.ANTES_DE_VOLVER, forzar=True, ahora=AHORA)
    assert v.vuelta() is None  # no llegó a tocar nada
    _poner(carpeta, {"a": "a medias"})
    vuelta = v.vuelta()
    assert vuelta and vuelta["a"] is None and vuelta["deshacer"]["id"] == antes


def _cortar(v: versiones.Versiones, monkeypatch: pytest.MonkeyPatch, a: str, n: int = 1) -> None:
    """Vuelve a `a` y se corta tras escribir `n` ficheros (como si se apagara el equipo)."""
    escribir, hechos = v._escribir, []

    def corta(destino: Path, modo: str, contenido: bytes) -> None:
        if len(hechos) == n:
            raise KeyboardInterrupt
        hechos.append(destino)
        escribir(destino, modo, contenido)

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(v, "_escribir", corta)
        v.volver(a, ahora=AHORA)


@pytest.mark.parametrize("como", ["hoy", "id"])
def test_deshacer_una_vuelta_cortada_deja_el_estado_normal(
    v: versiones.Versiones, carpeta: Path, monkeypatch: pytest.MonkeyPatch, como: str
) -> None:
    _poner(carpeta, {"a": "ayer", "b": "ayer"})
    v.foto(ahora=AYER)
    _poner(carpeta, {"a": "hoy", "b": "hoy"})
    v.foto(ahora=AHORA)
    _cortar(v, monkeypatch, "ayer")
    assert (carpeta / "b").read_text() == "hoy" and (carpeta / "a").read_text() == "ayer"
    vuelta = v.vuelta()
    assert vuelta and vuelta["a"] is None
    v.volver("hoy" if como == "hoy" else vuelta["deshacer"]["id"], ahora=AHORA)
    assert (carpeta / "a").read_text() == "hoy" and (carpeta / "b").read_text() == "hoy"
    assert v.vuelta() is None


def test_si_se_corta_tambien_el_deshacer_se_ofrece_lo_de_antes_de_todo(
    v: versiones.Versiones, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _poner(carpeta, {"a": "ayer", "b": "ayer", "c": "ayer"})
    v.foto(ahora=AYER)
    _poner(carpeta, {"a": "hoy", "b": "hoy", "c": "hoy"})
    v.foto(ahora=AHORA)
    _cortar(v, monkeypatch, "ayer", n=2)
    antes = v.vuelta()
    assert antes
    _cortar(v, monkeypatch, antes["deshacer"]["id"])
    vuelta = v.vuelta()
    assert vuelta and vuelta["deshacer"]["id"] == antes["deshacer"]["id"]
    v.volver("hoy", ahora=AHORA)
    assert {(carpeta / n).read_text() for n in "abc"} == {"hoy"} and v.vuelta() is None


def test_elegir_otra_vez_ayer_tras_cortarse_con_todo_escrito_se_ve_ayer(
    v: versiones.Versiones, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _poner(carpeta, {"a": "ayer"})
    v.foto(ahora=AYER)
    _poner(carpeta, {"a": "hoy"})
    v.foto(ahora=AHORA)
    foto = v._foto

    def sin_la_final(tipo: str, forzar: bool, ahora: datetime) -> str | None:
        if tipo.startswith("vuelta:"):
            raise KeyboardInterrupt
        return foto(tipo, forzar, ahora)

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(v, "_foto", sin_la_final)
        v.volver("ayer", ahora=AHORA)
    v.volver("ayer", ahora=AHORA)
    vuelta = v.vuelta()
    assert vuelta and vuelta["a"] and vuelta["a"]["id"] == v.ayer(AHORA)
    v.foto(ahora=AHORA)  # un turno sin cambios
    v.volver("hoy", ahora=AHORA)
    assert (carpeta / "a").read_text() == "hoy" and v.vuelta() is None


def test_cortada_justo_tras_guardar_lo_que_quedo_a_medias_se_puede_deshacer(
    v: versiones.Versiones, carpeta: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _poner(carpeta, {"a": "ayer", "b": "ayer"})
    v.foto(ahora=AYER)
    _poner(carpeta, {"a": "hoy", "b": "hoy"})
    v.foto(ahora=AHORA)
    _cortar(v, monkeypatch, "ayer")
    antes = v.vuelta()
    assert antes
    foto = v._foto

    def sin_la_de_antes(tipo: str, forzar: bool, ahora: datetime) -> str | None:
        if tipo == versiones.ANTES_DE_VOLVER:
            raise KeyboardInterrupt
        return foto(tipo, forzar, ahora)

    with monkeypatch.context() as m, pytest.raises(KeyboardInterrupt):
        m.setattr(v, "_foto", sin_la_de_antes)
        v.volver("ayer", ahora=AHORA)
    assert v.lista()[0]["tipo"] == versiones.A_MEDIAS
    v.foto(ahora=AHORA)  # un turno sin cambios
    vuelta = v.vuelta()
    assert vuelta and vuelta["a"] is None and vuelta["deshacer"]["id"] == antes["deshacer"]["id"]
    v.volver("hoy", ahora=AHORA)
    assert {(carpeta / n).read_text() for n in "ab"} == {"hoy"} and v.vuelta() is None


def test_lo_tocado_a_mano_no_cuenta_como_igual_que_ayer(
    v: versiones.Versiones, carpeta: Path
) -> None:
    _poner(carpeta, {"a": "1"})
    ident = v.foto(ahora=AYER)
    assert ident and v.igual_que_ahora(ident) == [True]
    _poner(carpeta, {"a": "2"})
    assert v.igual_que_ahora(ident) == [False] and len(v.lista()) == 1
