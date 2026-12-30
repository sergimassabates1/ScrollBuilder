"""Visuales que Claude enseña al usuario en la bandeja: validación de `mostrar`, copia al
almacén propio del núcleo y carpetas permitidas."""

import json
import os
import shutil
from pathlib import Path
from typing import Any

import pytest

from bandeja import visuales as mod
from bandeja.config import Config
from bandeja.visuales import Visuales, VisualInvalido, validar

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _alm(tmp_path: Path, *raices: Path) -> Visuales:
    trabajo = tmp_path / "trabajo"
    trabajo.mkdir(exist_ok=True)
    return Visuales(tmp_path / "visuales", raices or (trabajo,))


def _fichero(tmp_path: Path, nombre: str, datos: bytes = PNG) -> Path:
    ruta = tmp_path / "trabajo" / nombre
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_bytes(datos)
    return ruta


# --- validar -------------------------------------------------------------------------------


def test_validar_normaliza_titulo_y_nota() -> None:
    v = validar({"ruta": "/tmp/x.png", "titulo": "  Portada  ", "nota": " mira el logo "})
    assert v == {"ruta": "/tmp/x.png", "titulo": "Portada", "nota": "mira el logo"}
    v = validar({"url": "https://demo.example.com/a?b=1", "titulo": "Demo"})
    assert v == {"url": "https://demo.example.com/a?b=1", "titulo": "Demo", "nota": ""}


@pytest.mark.parametrize(
    ("args", "fragmento"),
    [
        (None, "objeto"),
        ({"titulo": "x"}, "ruta o url"),
        ({"ruta": "/tmp/x.png", "url": "https://a.b", "titulo": "x"}, "ruta o url"),
        ({"ruta": "/tmp/x.png"}, "titulo"),
        ({"ruta": "/tmp/x.png", "titulo": "  "}, "titulo"),
        ({"ruta": "/tmp/x.png", "titulo": "x" * 81}, "titulo"),
        ({"ruta": "/tmp/x.png", "titulo": "a\nb"}, "control"),
        ({"ruta": "/tmp/x.png", "titulo": "a‮b"}, "control"),
        ({"ruta": "/tmp/x.png", "titulo": "x", "nota": "a\nb"}, "control"),
        ({"ruta": "/tmp/x.png", "titulo": "x", "nota": "n" * 301}, "nota"),
        ({"ruta": "/tmp/x.exe", "titulo": "x"}, "extensión"),
        ({"ruta": "/tmp/sin-extension", "titulo": "x"}, "extensión"),
        ({"ruta": "", "titulo": "x"}, "ruta"),
        ({"ruta": "/tmp/a\x00.png", "titulo": "x"}, "ruta"),
        ({"ruta": 3, "titulo": "x"}, "ruta"),
        ({"url": "javascript:alert(1)", "titulo": "x"}, "http"),
        ({"url": "file:///etc/passwd", "titulo": "x"}, "http"),
        ({"url": "data:text/html,<script>", "titulo": "x"}, "http"),
        ({"url": "https://", "titulo": "x"}, "http"),
        ({"url": "https://a.b/ c", "titulo": "x"}, "url"),
        ({"url": "https://a.b/" + "c" * 2100, "titulo": "x"}, "url"),
    ],
)
def test_validar_rechaza_lo_malo_con_el_motivo(args: Any, fragmento: str) -> None:
    with pytest.raises(VisualInvalido, match=fragmento):
        validar(args)


@pytest.mark.parametrize(
    ("nombre", "clase", "tipo"),
    [
        ("a.png", "imagen", "image/png"),
        ("a.JPG", "imagen", "image/jpeg"),
        ("a.jpeg", "imagen", "image/jpeg"),
        ("a.gif", "imagen", "image/gif"),
        ("a.webp", "imagen", "image/webp"),
        ("a.svg", "imagen", "image/svg+xml"),
        ("a.mp4", "video", "video/mp4"),
        ("a.webm", "video", "video/webm"),
        ("a.pdf", "pdf", "application/pdf"),
        ("a.html", "html", "text/html"),
        ("a.htm", "html", "text/html"),
    ],
)
def test_tipos_permitidos(tmp_path: Path, nombre: str, clase: str, tipo: str) -> None:
    alm = _alm(tmp_path)
    meta = alm.guardar({"ruta": str(_fichero(tmp_path, nombre)), "titulo": "x"})
    assert (meta["clase"], meta["tipo"]) == (clase, tipo)


# --- guardar -------------------------------------------------------------------------------


def test_guardar_copia_al_almacen_y_no_depende_del_original(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    original = _fichero(tmp_path, "captura.png")
    meta = alm.guardar({"ruta": str(original), "titulo": "Portada", "nota": "el logo"})
    assert set(meta) >= {"id", "clase", "tipo", "titulo", "nota", "nombre", "tamano"}
    assert "ruta" not in meta  # lo que ve la web no lleva rutas del PC
    assert meta["nombre"] == "captura.png" and meta["tamano"] == len(PNG)
    original.write_bytes(b"otra cosa")
    original.unlink()
    leido = alm.meta(meta["id"])
    assert Path(leido["ruta"]).read_bytes() == PNG  # el visual sigue igual
    assert Path(leido["ruta"]).parent == tmp_path / "visuales"
    assert (tmp_path / "visuales").stat().st_mode & 0o777 == 0o700
    assert leido["titulo"] == "Portada" and leido["nota"] == "el logo"


def test_ids_aleatorios_y_no_se_pisan(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    ruta = str(_fichero(tmp_path, "a.png"))
    a = alm.guardar({"ruta": ruta, "titulo": "x"})
    b = alm.guardar({"ruta": ruta, "titulo": "x"})
    assert a["id"] != b["id"] and len(a["id"]) == 32


def test_ruta_relativa_se_resuelve_desde_el_cwd(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    _fichero(tmp_path, "sub/a.png")
    meta = alm.guardar({"ruta": "sub/a.png", "titulo": "x"}, cwd=tmp_path / "trabajo")
    assert meta["clase"] == "imagen"


def test_fuera_de_las_carpetas_permitidas_no(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    secreto = tmp_path / "ssh" / "id.png"
    secreto.parent.mkdir()
    secreto.write_bytes(PNG)
    with pytest.raises(VisualInvalido, match="carpetas permitidas"):
        alm.guardar({"ruta": str(secreto), "titulo": "x"})
    # Fuera de las carpetas, ni se dice si existe.
    with pytest.raises(VisualInvalido, match="carpetas permitidas"):
        alm.guardar({"ruta": str(tmp_path / "ssh" / "no-esta.png"), "titulo": "x"})
    # Ni con «..» desde una carpeta permitida.
    with pytest.raises(VisualInvalido, match="carpetas permitidas"):
        alm.guardar({"ruta": str(tmp_path / "trabajo" / ".." / "ssh" / "id.png"), "titulo": "x"})
    assert not (tmp_path / "visuales").exists() or not list((tmp_path / "visuales").iterdir())


def test_un_enlace_simbolico_hacia_fuera_no_cuela(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    fuera = tmp_path / "fuera.png"
    fuera.write_bytes(PNG)
    enlace = tmp_path / "trabajo" / "trampa.png"
    enlace.symlink_to(fuera)
    with pytest.raises(VisualInvalido, match="carpetas permitidas"):
        alm.guardar({"ruta": str(enlace), "titulo": "x"})


def test_un_enlace_que_cambia_la_extension_manda_la_del_destino(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    destino = _fichero(tmp_path, "clave.txt", b"secreto")
    enlace = tmp_path / "trabajo" / "foto.png"
    enlace.symlink_to(destino)
    with pytest.raises(VisualInvalido, match="extensión"):
        alm.guardar({"ruta": str(enlace), "titulo": "x"})


def test_no_existe_carpeta_o_vacio(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    with pytest.raises(VisualInvalido, match="no existe"):
        alm.guardar({"ruta": str(tmp_path / "trabajo" / "nada.png"), "titulo": "x"})
    (tmp_path / "trabajo" / "dir.png").mkdir()
    with pytest.raises(VisualInvalido, match="fichero"):
        alm.guardar({"ruta": str(tmp_path / "trabajo" / "dir.png"), "titulo": "x"})
    with pytest.raises(VisualInvalido, match="vacío"):
        alm.guardar({"ruta": str(_fichero(tmp_path, "v.png", b"")), "titulo": "x"})


def test_demasiado_grande(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod, "TAMANO_MAX", 10)
    alm = _alm(tmp_path)
    with pytest.raises(VisualInvalido, match="supera"):
        alm.guardar({"ruta": str(_fichero(tmp_path, "g.png", b"x" * 11)), "titulo": "x"})
    assert not list((tmp_path / "visuales").glob("*"))


def test_cuota_llena(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod, "CUOTA_MAX", len(PNG))
    alm = _alm(tmp_path)
    ruta = str(_fichero(tmp_path, "a.png"))
    alm.guardar({"ruta": ruta, "titulo": "x"})
    with pytest.raises(VisualInvalido, match="lleno"):
        alm.guardar({"ruta": ruta, "titulo": "x"})


def test_un_enlace_duro_hacia_fuera_no_cuela(tmp_path: Path) -> None:
    """Un enlace duro dentro de las carpetas apunta al mismo fichero que uno de fuera."""
    alm = _alm(tmp_path)
    fuera = tmp_path / "secreto.png"
    fuera.write_bytes(PNG)
    os.link(fuera, tmp_path / "trabajo" / "duro.png")
    with pytest.raises(VisualInvalido, match="enlaces duros"):
        alm.guardar({"ruta": str(tmp_path / "trabajo" / "duro.png"), "titulo": "x"})
    assert not list((tmp_path / "visuales").glob("*"))


def test_una_tuberia_o_un_dispositivo_no_son_ficheros(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    os.mkfifo(tmp_path / "trabajo" / "tuberia.png")  # abrirla sin O_NONBLOCK colgaría el núcleo
    with pytest.raises(VisualInvalido, match="fichero"):
        alm.guardar({"ruta": str(tmp_path / "trabajo" / "tuberia.png"), "titulo": "x"})


def test_el_fichero_cambiado_por_un_enlace_tras_validar_no_cuela(tmp_path: Path) -> None:
    """Carrera entre validar y copiar. `fichero` da el visto bueno; justo después el
    fichero se cambia por un enlace a algo de fuera: al copiar se rechaza."""
    alm = _alm(tmp_path)
    real = _fichero(tmp_path, "a.png")
    validado = alm.fichero(str(real))
    fuera = tmp_path / "fuera.png"
    fuera.write_bytes(b"secreto")
    real.unlink()
    real.symlink_to(fuera)
    with pytest.raises(VisualInvalido):
        alm.guardar_fichero(validado, "x", "")
    assert not list((tmp_path / "visuales").glob("*.png"))


def test_lo_que_se_abrio_debe_seguir_dentro_de_las_raices(tmp_path: Path) -> None:
    """Aunque la ruta pase la validación, el descriptor abierto manda (/proc/self/fd)."""
    alm = _alm(tmp_path)
    fuera = tmp_path / "fuera.png"
    fuera.write_bytes(PNG)
    with pytest.raises(VisualInvalido, match="carpetas permitidas"):
        alm.guardar_fichero(fuera, "x", "")  # no es de confianza: se vuelve a mirar
    assert alm.guardar_fichero(fuera, "x", "", de_confianza=True)["clase"] == "imagen"


def test_url_no_se_copia(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    meta = alm.guardar({"url": "https://demo.example.com", "titulo": "Demo"})
    assert meta == {
        "clase": "url",
        "titulo": "Demo",
        "nota": "",
        "url": "https://demo.example.com",
    }
    assert not (tmp_path / "visuales").exists()


def test_meta_de_id_malo_o_inexistente(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    for malo in ("0" * 32, "../x", "ABC", "", None):
        with pytest.raises(KeyError):
            alm.meta(malo)  # type: ignore[arg-type]
    meta = alm.guardar({"ruta": str(_fichero(tmp_path, "a.png")), "titulo": "x"})
    fichero = tmp_path / "visuales" / f"{meta['id']}.meta.json"
    datos = json.loads(fichero.read_text("utf-8"))
    datos["fichero"] = "../../etc/passwd"  # un meta manipulado no saca ficheros de la carpeta
    fichero.write_text(json.dumps(datos), "utf-8")
    with pytest.raises(KeyError):
        alm.meta(meta["id"])


@pytest.mark.skipif(shutil.which("pdftoppm") is None, reason="sin pdftoppm")
def test_pdf_con_vista_previa_de_la_primera_pagina(tmp_path: Path) -> None:
    pdf = (
        b"%PDF-1.1\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
        b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
        b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]>>endobj\n"
        b"trailer<</Root 1 0 R>>\n%%EOF\n"
    )
    alm = _alm(tmp_path)
    meta = alm.guardar({"ruta": str(_fichero(tmp_path, "informe.pdf", pdf)), "titulo": "x"})
    assert meta["vista"] is True
    assert alm.vista(meta["id"]).read_bytes().startswith(b"\x89PNG")


def _pdf(*cajas: str) -> bytes:
    """Un PDF en blanco con una página por `cajas` (lo que va dentro de su /Page)."""
    hijos = " ".join(f"{i + 3} 0 R" for i in range(len(cajas)))
    objs = ["<</Type/Catalog/Pages 2 0 R>>", f"<</Type/Pages/Kids[{hijos}]/Count {len(cajas)}>>"]
    objs += [f"<</Type/Page/Parent 2 0 R{c}>>" for c in cajas]
    cuerpo = "".join(f"{i + 1} 0 obj{o}endobj\n" for i, o in enumerate(objs))
    return f"%PDF-1.4\n{cuerpo}trailer<</Root 1 0 R>>\n%%EOF\n".encode()


@pytest.mark.skipif(shutil.which("pdfinfo") is None, reason="sin pdfinfo")
def test_paginas_de_un_pdf(tmp_path: Path) -> None:
    pdf = _pdf(
        "/MediaBox[0 0 200 100]",
        "/MediaBox[0 0 200 100]/Rotate 90",
        "/MediaBox[0 0 300 300]/CropBox[50 100 250 200]",  # de imprenta: se ve lo recortado
    )
    alm = _alm(tmp_path)
    vid = alm.guardar({"ruta": str(_fichero(tmp_path, "dos.pdf", pdf)), "titulo": "x"})["id"]
    assert alm.paginas(vid) == {"total": 3, "paginas": [[200, 100], [100, 200], [200, 100]]}
    ruta = alm.pagina(vid, 2)
    assert ruta.read_bytes().startswith(b"\xff\xd8")
    assert ruta.stat().st_mode & 0o777 == 0o600
    antes = ruta.stat().st_mtime_ns
    assert alm.pagina(vid, 2).stat().st_mtime_ns == antes  # guardada: no se vuelve a pintar
    # El JPEG de la página recortada tiene su misma forma (alto y ancho, en la cabecera SOF).
    jpg = alm.pagina(vid, 3).read_bytes()
    sof = next(i for i in range(len(jpg)) if jpg[i] == 0xFF and jpg[i + 1] in (0xC0, 0xC2))
    alto, ancho = (int.from_bytes(jpg[sof + k : sof + k + 2]) for k in (5, 7))
    assert ancho == 2 * alto
    for n in (0, 4, mod.PAGINAS_MAX + 1):
        with pytest.raises(KeyError):
            alm.pagina(vid, n)
    assert not [f for f in alm.carpeta.iterdir() if "-" in f.name]  # ni restos a medias


def test_paginas_de_un_pdf_roto_o_de_una_imagen(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    for nombre, datos in (("roto.pdf", b"%PDF roto"), ("a.png", PNG)):
        entrada = {"ruta": str(_fichero(tmp_path, nombre, datos)), "titulo": "x"}
        if nombre.endswith("png"):
            entrada["origen"] = "captura"
        vid = alm.guardar(entrada)["id"]
        with pytest.raises(KeyError):
            alm.paginas(vid)
        with pytest.raises(KeyError):
            alm.pagina(vid, 1)


def test_pdf_sin_vista_si_no_se_puede(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mod.shutil, "which", lambda _: None)
    alm = _alm(tmp_path)
    meta = alm.guardar({"ruta": str(_fichero(tmp_path, "roto.pdf", b"%PDF roto")), "titulo": "x"})
    assert meta["vista"] is False
    with pytest.raises(KeyError):
        alm.vista(meta["id"])


# --- configuración del servidor MCP --------------------------------------------------------


def test_desde_el_entorno(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(mod.ENV_DIR, str(tmp_path / "v"))
    monkeypatch.setenv(mod.ENV_RAICES, json.dumps([str(tmp_path / "a"), str(tmp_path / "b c")]))
    alm = mod.desde_entorno()
    assert alm.carpeta == tmp_path / "v"
    assert alm.raices == (tmp_path / "a", tmp_path / "b c")


def test_sin_entorno_solo_tmp(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(mod.ENV_DIR, raising=False)
    monkeypatch.delenv(mod.ENV_RAICES, raising=False)
    alm = mod.desde_entorno()
    assert alm.carpeta == mod.CARPETA_POR_DEFECTO
    assert alm.raices == (Path("/tmp").resolve(),)


def test_entorno_del_run_lleva_carpeta_y_raices(tmp_path: Path) -> None:
    repo = tmp_path / "Mi Carpeta"
    cfg = Config.model_validate(
        {
            "proyectos": {"s": {"repo": str(repo), "name": "S"}},
            "visuales_dir": str(tmp_path / "vis"),
            "add_dirs": [str(tmp_path / "_worktrees")],
        }
    )
    env = mod.entorno(cfg, tmp_path / "datos", repo)
    assert env[mod.ENV_DIR] == str(tmp_path / "vis")
    raices = json.loads(env[mod.ENV_RAICES])
    assert str(repo) in raices and "/tmp" in raices
    assert str(tmp_path / "_worktrees") in raices
    assert str(Path.home()) not in raices  # nunca el home entero (~/.ssh)
    assert all(isinstance(r, str) and os.path.isabs(r) for r in raices)


def test_la_carpeta_por_defecto_va_fuera_de_los_repos(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("XDG_DATA_HOME")  # el defecto de verdad, no el aislado del conftest
    cfg = Config()
    assert cfg.visuales_dir == cfg.data_dir / "visuales"
    assert mod.CARPETA_POR_DEFECTO.name == "visuales"
    assert ".local/share/bandeja" in str(cfg.visuales_dir)


def test_fichero_valida_como_guardar_y_guardar_fichero_copia(tmp_path: Path) -> None:
    """Las referencias de `imaginar` y las imágenes de `preguntar` pasan la misma
    validación de rutas que `mostrar`; lo que genera el núcleo se copia sin ella."""
    (tmp_path / "ok").mkdir()
    (tmp_path / "ok" / "a.png").write_bytes(PNG)
    v = Visuales(tmp_path / "vis", [tmp_path / "ok"])
    assert v.fichero(str(tmp_path / "ok" / "a.png")) == (tmp_path / "ok" / "a.png").resolve()
    fuera = tmp_path / "fuera.png"
    fuera.write_bytes(PNG)
    with pytest.raises(VisualInvalido, match="carpetas permitidas"):
        v.fichero(str(fuera))
    with pytest.raises(VisualInvalido, match="no existe"):
        v.fichero(str(tmp_path / "ok" / "b.png"))
    meta = v.guardar_fichero(fuera, "Generada", "", de_confianza=True)
    assert meta["clase"] == "imagen" and meta["titulo"] == "Generada"
    assert (tmp_path / "vis" / f"{meta['id']}.png").read_bytes() == PNG


# --- purga del almacén -----------------------------------------------------------


def _envejecer(alm: Visuales, vid: str, horas: float) -> None:
    antes = os.stat(alm.carpeta / f"{vid}.meta.json").st_mtime - horas * 3600
    for f in alm.carpeta.glob(f"{vid}.*"):
        os.utime(f, (antes, antes))


def test_cuota_llena_borra_lo_mas_viejo_primero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alm = _alm(tmp_path)
    ruta = str(_fichero(tmp_path, "a.png"))
    monkeypatch.setattr(mod, "CUOTA_MAX", 3 * len(PNG) + 3 * 200)
    viejo, medio, nuevo = (alm.guardar({"ruta": ruta, "titulo": "x"})["id"] for _ in range(3))
    _envejecer(alm, viejo, 72)
    _envejecer(alm, medio, 48)
    _envejecer(alm, nuevo, 30)
    monkeypatch.setattr(mod, "CUOTA_MAX", sum(f.stat().st_size for f in alm.carpeta.iterdir()))
    meta = alm.guardar({"ruta": ruta, "titulo": "x"})
    ids = {f.name.split(".")[0] for f in alm.carpeta.iterdir()}
    assert viejo not in ids and medio in ids and nuevo in ids and meta["id"] in ids
    assert not list(alm.carpeta.glob(f"{viejo}.*"))  # ni la copia, ni la vista, ni el meta
    with pytest.raises(KeyError):
        alm.meta(viejo)


def test_la_purga_no_toca_lo_de_las_ultimas_24_horas(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    alm = _alm(tmp_path)
    ruta = str(_fichero(tmp_path, "a.png"))
    reciente = alm.guardar({"ruta": ruta, "titulo": "x"})["id"]
    _envejecer(alm, reciente, 23)
    monkeypatch.setattr(mod, "CUOTA_MAX", sum(f.stat().st_size for f in alm.carpeta.iterdir()))
    with pytest.raises(VisualInvalido, match="lleno"):
        alm.guardar({"ruta": ruta, "titulo": "x"})
    assert alm.meta(reciente)["id"] == reciente


def test_la_purga_quita_restos_parciales_viejos(tmp_path: Path) -> None:
    alm = _alm(tmp_path)
    alm.carpeta.mkdir(parents=True)
    resto = alm.carpeta / f"{'a' * 32}.png.parcial"
    resto.write_bytes(b"x")
    os.utime(resto, (1, 1))
    fresco = alm.carpeta / f"{'b' * 32}.png.parcial"
    fresco.write_bytes(b"x")
    alm.guardar({"ruta": str(_fichero(tmp_path, "a.png")), "titulo": "x"})
    assert not resto.exists() and fresco.exists()


def test_opcion_de_es_una_imagen_para_mirar() -> None:
    base = {"titulo": "Azul", "origen": "dibujo", "opcion_de": "¿Qué portada usamos?"}
    v = mod.validar({**base, "ruta": "/tmp/a.png", "para": "mirar"})
    mod.exigir_demo(v)
    assert mod.ficha(v)["opcion_de"] == "¿Qué portada usamos?"
    with pytest.raises(VisualInvalido, match="solo va con una imagen"):
        mod.validar({**base, "ruta": "/tmp/a.html"})
    for extra in ({"para": "prueba"}, {"para": "mirar", "pedir_nota": "probar"}):
        with pytest.raises(VisualInvalido, match="opcion_de"):
            mod.exigir_demo(mod.validar({**base, "ruta": "/tmp/a.png", **extra}))
