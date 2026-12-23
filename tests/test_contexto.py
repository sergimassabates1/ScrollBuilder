from typing import Any

from bandeja.contexto import Contexto


def _msg(entrada: int, salida: int = 0) -> dict[str, Any]:
    return {
        "id": "m",
        "usage": {
            "input_tokens": 1,
            "cache_read_input_tokens": entrada - 1,
            "cache_creation_input_tokens": 0,
            "output_tokens": salida,
        },
    }


def test_mensaje_del_hilo_principal_cuenta_y_el_del_subagente_no() -> None:
    c = Contexto()
    ev = c.mensaje(_msg(1000, 50), None)
    assert ev is not None and ev["type"] == "contexto" and ev["tokens"] == 1050
    assert c.mensaje(_msg(900_000), "toolu_1") is None
    assert c.tokens == 1050 and c.cambiado
    assert c.mensaje(_msg(1000, 50), None) is None  # sin cambio: nada que emitir


def test_ventana_del_modelo_principal_o_la_mayor() -> None:
    c = Contexto()
    c.init({"model": "claude-opus-5-5"})
    uso = {
        "claude-opus-5-5": {"contextWindow": 1_000_000},
        "claude-haiku-5-5": {"contextWindow": 200_000},
    }
    assert c.resultado({"modelUsage": uso})["ventana"] == 1_000_000  # type: ignore[index]
    otro = Contexto()
    assert otro.resultado({"modelUsage": uso})["ventana"] == 1_000_000  # type: ignore[index]
    assert Contexto().resultado({"modelUsage": {"x": {}}}) is None


def test_compactar() -> None:
    c = Contexto({"tokens": 150_000, "ventana": 200_000})
    ev, nota = c.compactar({"trigger": "manual", "pre_tokens": 150_000, "post_tokens": 4000})
    assert ev["tokens"] == 4000 and ev["ventana"] == 200_000
    assert ev["compactado"]["antes"] == 150_000 and ev["compactado"]["auto"] is False
    assert "Conversación compactada" in nota and "150,0 k" in nota and "4,0 k" in nota
    _, auto = Contexto().compactar({"trigger": "auto", "pre_tokens": 10, "post_tokens": 5})
    assert "Claude compactó" in auto


def test_previo_se_conserva_y_datos_raros_no_rompen() -> None:
    c = Contexto({"tokens": 10, "ventana": 100, "compactado": {"antes": 1}})
    assert c.doc()["compactado"] == {"antes": 1} and not c.cambiado
    raro = Contexto({"tokens": "x", "ventana": True})  # type: ignore[dict-item]
    assert raro.doc()["tokens"] == 0 and raro.doc()["ventana"] is None
    assert raro.mensaje("no", None) is None
    assert raro.mensaje({"usage": {"input_tokens": -5}}, None) is None


def test_la_salida_final_llega_en_el_delta_y_no_se_rebaja() -> None:
    c = Contexto()
    c.mensaje({"id": "a", "usage": {"input_tokens": 1000, "output_tokens": 1}}, None)
    ev = c.delta({"output_tokens": 3000}, None)
    assert ev is not None and c.tokens == 4000
    assert c.mensaje({"id": "a", "usage": {"input_tokens": 1000, "output_tokens": 1}}, None) is None
    assert c.tokens == 4000
    assert c.delta({"output_tokens": 9}, "toolu_1") is None  # el de un subagente no cuenta
    c.mensaje({"id": "b", "usage": {"input_tokens": 4100, "output_tokens": 2}}, None)
    assert c.tokens == 4102  # cada llamada nueva es el contexto entero, no se suma a la anterior


def test_model_usage_mal_formado_no_rompe() -> None:
    c = Contexto()
    c.resultado({"modelUsage": {"x": "raro", "y": {"contextWindow": 5}}})
    assert c.ventana == 5
