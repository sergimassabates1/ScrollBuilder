import re
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
ENLACE = re.compile(r"(?<!!)\[([^\]]*)\]\(([^)\s]+)\)")


def _sin_codigo(texto: str) -> str:
    return re.sub(r"^ *```.*?^ *```", "", texto, flags=re.S | re.M)


def _anclas(ruta: Path) -> set[str]:
    """Las anclas que GitHub crea con los títulos de una página."""
    titulos = re.findall(r"^#{1,6} +(.+)$", _sin_codigo(ruta.read_text(encoding="utf-8")), re.M)
    return {re.sub(r"[^\w\- ]", "", t.strip().lower()).replace(" ", "-") for t in titulos}


def test_las_paginas_en_ingles_no_mandan_al_espanol_ni_a_titulos_que_no_existen():
    """Si quien lee en inglés pulsa un enlace y cae en una guía en español, o en el principio de una
    página porque el título al que apuntaba no existe."""
    # El aviso de privacidad y la guía en inglés no llevan `.en` en el nombre.
    paginas = [RAIZ / "README.md", RAIZ / "docs/guide.md", RAIZ / "docs/privacy.md"]
    paginas += sorted(RAIZ.glob("docs/*.en.md"))
    fallos = []
    for pagina in paginas:
        for texto, destino in ENLACE.findall(_sin_codigo(pagina.read_text(encoding="utf-8"))):
            fichero, _, ancla = destino.partition("#")
            if "://" in fichero or (fichero and not fichero.endswith(".md")):
                continue
            ruta = (pagina.parent / fichero).resolve() if fichero else pagina
            donde = f"{pagina.relative_to(RAIZ)} → {destino}"
            if not ruta.is_file():
                fallos.append(f"{donde}: no existe")
                continue
            con_ingles = (
                ruta.name in ("guia.md", "privacidad.md") or ruta.with_suffix(".en.md").is_file()
            )
            if texto != "Español" and (con_ingles or ruta.name == "README.es.md"):
                fallos.append(f"{donde}: está en español")
            if ancla and ancla not in _anclas(ruta):
                fallos.append(f"{donde}: no hay ese título")
    assert not fallos, "\n".join(fallos)
