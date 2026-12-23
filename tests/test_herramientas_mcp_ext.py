"""Herramientas MCP que aportan las extensiones (`Extension.herramientas_mcp`)."""

from typing import Any, ClassVar

import pytest

from bandeja import mcp_bandeja
from bandeja.extensiones import Extension, Registro


class Propias:
    definiciones: ClassVar[list[dict[str, Any]]] = [
        {"name": "ext_una", "description": "d", "inputSchema": {"type": "object"}},
        {"name": "preguntar", "description": "repetida", "inputSchema": {"type": "object"}},
    ]

    def llamar(self, nombre: str, argumentos: Any) -> dict[str, Any] | None:
        if nombre != "ext_una":
            return None
        return {"content": [{"type": "text", "text": f"hecho {argumentos}"}], "isError": False}


class Rota:
    @property
    def definiciones(self) -> list[dict[str, Any]]:
        raise RuntimeError("rota")

    def llamar(self, nombre: str, argumentos: Any) -> dict[str, Any] | None:
        raise RuntimeError("rota")


OBJETO = Propias()
ROTA = Rota()


@pytest.fixture
def registro(monkeypatch: pytest.MonkeyPatch) -> Registro:
    r = Registro(
        [
            Extension(
                nombre="prueba",
                herramientas_mcp=[
                    f"{__name__}:OBJETO",
                    f"{__name__}:ROTA",
                    f"{__name__}:NO_EXISTE",
                    "modulo.que.no.existe:X",
                ],
            )
        ]
    )
    monkeypatch.setattr(mcp_bandeja, "_registro", lambda: r)
    monkeypatch.setattr(mcp_bandeja, "_proveedor_imagen", lambda: None)
    return r


def test_las_que_no_cargan_se_saltan(registro: Registro) -> None:
    assert registro.herramientas_mcp() == [OBJETO, ROTA]


def test_se_listan_sin_repetir_las_del_servidor_y_una_rota_no_lo_tumba(registro: Registro) -> None:
    nombres = [h["name"] for h in mcp_bandeja._herramientas()]
    assert nombres.count("preguntar") == 1 and "ext_una" in nombres
    assert nombres.index("preguntar") == 0  # las del servidor mandan


def test_se_llaman_y_una_rota_se_cuenta_como_error_de_la_herramienta(
    registro: Registro,
) -> None:
    r = mcp_bandeja._llamar({"name": "ext_una", "arguments": {"a": 1}})
    assert r["isError"] is False and "hecho" in r["content"][0]["text"]
    # una extensión rota (la última en el orden) no cuelga la llamada: el modelo lo lee y sigue
    rota = mcp_bandeja._llamar({"name": "otra", "arguments": {}})
    assert rota["isError"] is True and "error inesperado" in rota["content"][0]["text"]


def test_sin_extensiones_todo_sigue_igual(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp_bandeja, "_registro", lambda: None)
    monkeypatch.setattr(mcp_bandeja, "_proveedor_imagen", lambda: None)
    assert next(h["name"] for h in mcp_bandeja._herramientas()) == "preguntar"
    with pytest.raises(ValueError, match="desconocida"):
        mcp_bandeja._llamar({"name": "ext_una"})
