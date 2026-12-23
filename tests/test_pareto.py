"""Calidad frente a precio (`bandeja.pareto`): la frontera la calcula el código."""

from pathlib import Path

from navegador import CLAVE, USUARIO, WEB, config
from starlette.testclient import TestClient

from bandeja import pareto
from bandeja.app import crear_app
from bandeja.auth import Auth, crear_usuario
from bandeja.imagen.proveedores import MODELOS
from bandeja.store import Store


def test_la_frontera_deja_fuera_lo_que_otro_mejora_en_precio_y_calidad() -> None:
    """Si la comparación se invierte o un empate cuenta mal, se recomienda un modelo peor y más
    caro que otro."""
    puntos = [("barato", 1.0, 10.0), ("caro-peor", 2.0, 9.0), ("caro-mejor", 2.0, 20.0),
              ("igual-precio-peor", 1.0, 8.0), ("gemelo", 2.0, 20.0)]  # fmt: skip
    assert pareto.frontera(puntos) == {"barato", "caro-mejor", "gemelo"}


def test_la_vista_calcula_la_frontera_y_deja_fuera_lo_que_no_tiene_medida() -> None:
    """Si un modelo sin puntuación entra en la frontera, se recomienda sin saber si es bueno."""
    imagen = {m["id"]: m for m in pareto.vista()["imagen"]["modelos"]}
    assert imagen["meta/muse-image-2"]["enFrontera"]
    sin_medida = imagen["black-forest-labs/flux-3-1-image"]
    assert sin_medida["calidad"] is None and not sin_medida["enFrontera"]


def test_lo_elegible_existe_de_verdad_en_los_adaptadores() -> None:
    """Si un modelo marcado como elegible ya no está en los adaptadores, tocarlo en el gráfico
    deja la elección en un valor que al guardar da error."""
    elegibles = [o for m in pareto.vista()["imagen"]["modelos"] for o in m["opciones"]]
    assert elegibles
    assert all(
        o["proveedor"] == "local" or o["modelo"] in MODELOS[o["proveedor"]] for o in elegibles
    )


def test_la_api_pide_sesion_y_da_fuente_y_fecha_de_cada_grafico(tmp_path: Path) -> None:
    """Si la ruta no se monta o queda abierta sin sesión."""
    crear_usuario(tmp_path / "auth.json", USUARIO, CLAVE)
    app = crear_app(
        Store(tmp_path / "t.db"), None, Auth(tmp_path / "auth.json"), config(tmp_path),
        static_dir=WEB, usuario=USUARIO,
    )  # fmt: skip
    with TestClient(app, base_url="http://127.0.0.1") as c:
        assert c.get("/api/pareto").status_code == 401
        assert c.post("/login", json={"usuario": USUARIO, "password": CLAVE}).status_code == 200
        d = c.get("/api/pareto").json()
    assert set(d) == {"imagen", "codigo"}
    assert all(g["fuente"].startswith("https://") and g["publicado"] for g in d.values())


def test_lo_que_sirve_opencode_go_se_puede_elegir_con_su_precio() -> None:
    """Si sale «solo de referencia» o con el precio de otro sitio, la persona no sabe que lo tiene
    en su suscripción ni lo que le gasta."""
    codigo = {m["id"]: m for m in pareto.vista()["codigo"]["modelos"]}
    deepseek = codigo["opencode-go/deepseek-v4.1-flash"]
    assert deepseek["precio"] == 0.2625  # (3 x 0,15 + 0,60) / 4
    assert deepseek["opciones"] == [{"proveedor": "opencode-go", "modelo": deepseek["id"]}]
    luna = codigo["openai/gpt-6-luna"]["opciones"]
    assert {"proveedor": "opencode-go", "modelo": "opencode-go/gpt-6-luna"} in luna
