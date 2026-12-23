"""El vocabulario de quien dicta (`voz_vocabulario.py`)."""

import time
from pathlib import Path

import pytest

from bandeja import voz_vocabulario as vv

VOC = [
    {"termino": "mini PC", "alias": ["Minecraft", "mini pez"]},
    {"termino": "Codex", "alias": ["códex"]},
    {"termino": "C Sharp", "alias": ["C#"]},
    {"termino": "cien", "alias": ["100%"]},
]


@pytest.mark.parametrize(
    ("oido", "escrito"),
    [
        ("desde el propio minecraft.", "desde el propio mini PC."),
        ("¿El Mini Pez, o no?", "¿El mini PC, o no?"),
        ("mini, pez", "mini, pez"),  # con una coma en medio no es el mismo término
        ("minecrafters y códexes", "minecrafters y códexes"),  # solo palabras completas
        ("vitamina c y C#, al 100 y al 100%.", "vitamina c y C Sharp, al 100 y al cien."),
        ("(Códex)\ny otra línea", "(Codex)\ny otra línea"),
    ],
)
def test_sale_como_cambia_solo_esa_escritura(oido: str, escrito: str) -> None:
    """Si casara trozos de palabra o se comiera la puntuación, estropearía lo bien dictado."""
    assert vv.corregir(oido, VOC) == escrito


def test_en_vivo_el_termino_ocupa_el_tiempo_de_todas_sus_palabras() -> None:
    """Si perdiera el final, la web cortaría el audio a media palabra."""
    pal = [
        {"ini": 0.0, "fin": 0.4, "texto": "el"},
        {"ini": 0.5, "fin": 0.8, "texto": "mini"},
        {"ini": 0.9, "fin": 1.3, "texto": "pez."},
    ]
    assert vv.corregir_palabras(pal, VOC)[1:] == [{"ini": 0.5, "fin": 1.3, "texto": "mini PC."}]


def test_las_pistas_van_partidas_como_las_parte_el_modelo(tmp_path: Path) -> None:
    """Si se partieran por la pieza más larga, el modelo no las reconocería y no servirían."""
    tokens = tmp_path / "tokens.txt"
    # «ab» se une antes que «bc»: «abc» es ab+c, no a+bc.
    tokens.write_text("\n".join(f"{p} {i}" for i, p in enumerate(["▁a", "▁ab", "bc", *"▁abcd:"])))
    piezas = vv.cargar_piezas(tokens)
    assert vv.en_piezas("abc", piezas) == ["▁ab", "c"]
    assert (
        vv.pistas(["abc", "ñ", "a/b", "a:b", "d"], piezas) == "▁ab c/▁ d"
    )  # lo que rompería la lista, fuera


def test_no_se_guarda_un_vocabulario_que_se_contradice() -> None:
    """Dos términos con la misma forma: el dictado elegiría uno al azar."""
    with pytest.raises(ValueError, match="ya se corrige como «A1»"):
        vv.validar([{"termino": "A1", "alias": ["x"]}, {"termino": "B1", "alias": ["X"]}])
    with pytest.raises(ValueError, match="falta el término"):
        vv.validar([{"termino": "  "}])
    limpio = vv.validar([{"termino": " mini  PC ", "alias": ["", "MINI PC", " mini pez "]}])
    assert limpio == [{"termino": "mini PC", "alias": ["mini pez"]}]


def test_los_nombres_de_la_conversacion_salen_solos_y_sin_palabras_corrientes() -> None:
    """Una palabra corriente de pista cambia lo que se dicta; un error del propio dictado, además,
    se repetiría para siempre."""
    asistente = [
        "Hecho. Probé **Parakeet** y `codigo_raro` en la Bandeja; la bandeja va bien con T3 Code.",
        "Ahora mido Parakeet frente a T3 Code y ComfyUI. Mira https://ejemplo.com/Ruta/Larga.",
        "Dijiste «Parkit Uve» y luego «Parkit Uve». Una vez Lisboa.",
    ]
    usuario = ["mira MineCraft y MineCraft en la bandeja"]
    assert vv.de_conversacion(asistente, usuario) == ["Parakeet", "T3 Code", "ComfyUI"]
    assert vv.de_conversacion([]) == []


def test_un_nombre_de_la_conversacion_no_tapa_a_uno_conocido() -> None:
    """Medido: con «Cloud» de pista se deja de oír «Claude» y «Cloudflare»."""
    todos = vv.para_modelo([], ("Bandeja",), ("Cloud", "Bandejas", "Parakeet", "GitHub", "T3 Code"))
    assert todos[-2:] == ["Parakeet", "T3 Code"] and todos.count("GitHub") == 1
    assert "Cloud" not in todos and "Bandejas" not in todos


@pytest.mark.parametrize("texto", ["a" * 60_000, "“" * 60_000, "«a " * 20_000, "/a_" * 20_000])
def test_un_texto_raro_no_para_el_servidor(texto: str) -> None:
    """Medido: con expresiones sin tope, 8 s con todo lo demás esperando."""
    antes = time.perf_counter()
    vv.de_conversacion([texto])
    assert time.perf_counter() - antes < 1.5
