"""Campos opcionales `hicimos` y `prueba` de `preguntar`."""

from typing import Any

import pytest

from bandeja import preguntas


def _pregunta_valida(**extra: Any) -> dict[str, Any]:
    p: dict[str, Any] = {
        "question": "¿Seguimos con el visor nuevo?",
        "header": "Visor",
        "por_que": {"tipo": "gusto", "texto": "Cómo se ve lo decides tú."},
        "desbloquea": "El visor sale a producción.",
        "si_no": "Nada se rompe: el visor sigue como está.",
        "multiSelect": False,
        "options": [
            {"label": "Seguir (Recomendada)", "description": "Es lo que ya probaste"},
            {"label": "Parar", "description": "Se queda como está"},
        ],
    }
    p.update(extra)
    return p


def test_hicimos_y_prueba_pasan_a_la_web() -> None:
    q = _pregunta_valida(
        hicimos="Desplegamos la demo con el visor nuevo.", prueba="https://demo.example/?c=1"
    )
    [v] = preguntas.validar({"questions": [q]}, exigir_contexto=True, avisos=[])
    assert v["hicimos"].startswith("Desplegamos") and v["prueba"] == "https://demo.example/?c=1"
    web = preguntas.para_web([v])[0]
    assert web["prueba"] == "https://demo.example/?c=1"
    assert web["hicimos"] == v["hicimos"]


def test_sin_hicimos_ni_prueba_no_salen_las_claves() -> None:
    [v] = preguntas.validar({"questions": [_pregunta_valida(hicimos="  ")]}, exigir_contexto=True)
    assert "hicimos" not in v and "prueba" not in v


@pytest.mark.parametrize("prueba", ["", "   "])
def test_prueba_en_blanco_es_ausente(prueba: str) -> None:
    [v] = preguntas.validar({"questions": [_pregunta_valida(prueba=prueba)]}, exigir_contexto=True)
    assert "prueba" not in v


def test_las_preguntas_antiguas_sin_contexto_tambien_los_admiten() -> None:
    q = {k: v for k, v in _pregunta_valida().items() if k in ("question", "header", "options")}
    q.update(hicimos="Hecho.", prueba="http://localhost:8080/x")
    [v] = preguntas.validar({"questions": [q]})
    assert v["hicimos"] == "Hecho." and v["prueba"] == "http://localhost:8080/x"


@pytest.mark.parametrize(
    "prueba",
    [
        "/tmp/captura.png",
        "ftp://x.example/a",
        "https://",
        "https://a b",
        5,
        "https://demo.example/\u202egnp.exe",  # RTL override
        "https://a\x00b",
        "https://a\x1b[31m",
        "https://a\u200bb",  # ancho cero
    ],
)
def test_prueba_debe_ser_url(prueba: Any) -> None:
    with pytest.raises(preguntas.PreguntaInvalida, match="prueba"):
        preguntas.validar(
            {"questions": [_pregunta_valida(prueba=prueba)]}, exigir_contexto=True, avisos=[]
        )


def test_prueba_demasiado_larga_se_rechaza() -> None:
    url = "https://demo.example/" + "a" * preguntas.PRUEBA_MAX
    with pytest.raises(preguntas.PreguntaInvalida, match="prueba"):
        preguntas.validar({"questions": [_pregunta_valida(prueba=url)]}, exigir_contexto=True)


def test_hicimos_largo_se_acorta_con_aviso() -> None:
    avisos: list[str] = []
    [v] = preguntas.validar(
        {"questions": [_pregunta_valida(hicimos="palabra " * 25)]},
        exigir_contexto=True,
        avisos=avisos,
    )
    assert avisos and "hicimos" in avisos[0]
    assert len(v["hicimos"]) <= preguntas.HICIMOS_MAX


def test_hicimos_muy_largo_se_rechaza() -> None:
    with pytest.raises(preguntas.PreguntaInvalida, match="hicimos"):
        preguntas.validar(
            {"questions": [_pregunta_valida(hicimos="x" * 300)]}, exigir_contexto=True, avisos=[]
        )


def test_hicimos_con_salto_de_linea_se_rechaza() -> None:
    with pytest.raises(preguntas.PreguntaInvalida, match="hicimos"):
        preguntas.validar({"questions": [_pregunta_valida(hicimos="uno\ndos")]})


def test_el_esquema_y_la_descripcion_los_anuncian() -> None:
    props = preguntas.ESQUEMA["properties"]["questions"]["items"]["properties"]
    assert "hicimos" in props and "prueba" in props
    assert "`hicimos`" in preguntas.DESCRIPCION and "`prueba`" in preguntas.DESCRIPCION


def test_un_proceso_va_en_los_pasos_de_la_tarjeta():
    """Los pasos y el texto a pegar viajan con la pregunta, con sus saltos de línea."""
    correo = "ASUNTO: Hola\n\nHello,\nThank you."
    q = {
        "question": "¿Envías la consulta?",
        "header": "Consulta",
        "options": [{"label": "Sí"}, {"label": "No"}],
        "pasos": [{"texto": "Abre el formulario"}, {"texto": "Pega", "valor": correo}],
    }
    validada = preguntas.validar({"questions": [q]})
    assert preguntas.para_web(validada)[0]["pasos"][1]["valor"] == correo
    for malo in ([{}], [{"valor": "a\u202eb"}], [{"comando": "ls\nrm x"}], "texto"):
        with pytest.raises(preguntas.PreguntaInvalida):
            preguntas.validar({"questions": [{**q, "pasos": malo}]})
