"""«Acción en tu PC» en el Feed, en un navegador real: se distingue de una pregunta, cada comando se
copia tal cual y nada se corta. Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime
from typing import Any

import pytest
from navegador import RunnerFalso, carpeta_capturas, config, guion, requiere_playwright, servidor

from bandeja import bloqueo_pc
from bandeja.extensiones import Registro
from bandeja.mazo_ext import extension
from bandeja.store import Store

pytestmark = requiere_playwright

COMANDOS = [
    "cd ~/proyectos/demo/servicio",
    "cp ops/systemd/demo-metricas.service ops/systemd/demo-metricas.timer ~/.config/systemd/user/",
    "systemctl --user enable --now demo-metricas.timer",
]


# La misma hora para todas: el Feed pone lo más nuevo arriba y el montón lo más viejo, y a igualdad
# los dos van por clave (s1, s2…). Con la hora de cada una, cambiar de segundo entre dos las reordenaba.
AT = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
PEGA = "git clone https://www.example.com/una/ruta/larga/"


def _accion(
    store: Store, sid: str, accion: str, pasos: Any, visual: dict[str, str] | None = None
) -> None:
    entrada = {
        "accion": accion,
        "pasos": pasos,
        "por_que": "La sesión no puede tocar los servicios.",
        "desbloquea": "El conteo diario.",
        "si_no": "El conteo sigue a mano.",
    }
    store.set("sessions", sid, {"scope": "demo", "title": accion}, None)
    pregunta = bloqueo_pc.pregunta_web(entrada)
    if visual:
        pregunta[0]["visual"] = visual
    paso = {"id": f"t-{sid}", "pregunta": pregunta}
    store.set("runs", f"r-{sid}", {"session": sid, "status": "done", "steps": [paso]}, None)
    doc = store.get("sessions", sid)
    assert doc is not None
    pend = {"run": f"r-{sid}", "tool": f"t-{sid}", "at": AT}
    store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])


@pytest.fixture(scope="module")
def res(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    tmp = tmp_path_factory.mktemp("accion")
    store = Store(tmp / "t.db")
    _accion(store, "s1", "Activa el conteo diario del repo", [{"comando": c} for c in COMANDOS])
    prosa = "1) Abre los ajustes de la web. 2) Entra: gh auth status"
    _accion(store, "s2", "Revisa la cuenta de GitHub", prosa)
    # el caso largo: título, pasos y textos al límite, con direcciones
    largo = [{"texto": "Abre https://github.com/settings/tokens?type=beta y crea uno nuevo"}]
    largo += [
        {"texto": f"Paso {i}, con su explicación " + "larga " * 15, "comando": COMANDOS[1]}
        for i in range(6)
    ]
    largo += [{"valor": PEGA}]
    titulo = (
        "Renueva el token de GitHub y vuelve a activar el servicio que cuenta las visitas al repo"
    )
    _accion(store, "s3", titulo, largo, {"clase": "imagen", "id": "a" * 32})
    _accion(store, "s4", "Reinicia el servicio", [{"comando": "sudo systemctl restart demo"}])
    _accion(store, "s5", "Enchufa el disco", [{"texto": "Enchufa el disco de copias"}])
    with servidor(
        tmp, store, RunnerFalso(store), registro=Registro([extension(config(tmp))])
    ) as url:
        return guion("accion_pc_navegador.js", url, carpeta_capturas(tmp))


def test_es_un_tipo_propio_con_hecho_y_ahora_no(res: dict[str, Any]) -> None:
    assert res["errores"] == []
    assert len(res["posts"]) == 5
    for p in res["posts"]:
        assert p["pastilla"] == "Acción en tu PC"
        assert p["respuestas"] == ["Hecho", "Ahora no"] and p["decide"] is False
    assert [p["comandos"] for p in res["posts"]][:2] == [COMANDOS, ["gh auth status"]]


def test_copiar_deja_el_comando_exacto_tambien_sin_permiso(res: dict[str, Any]) -> None:
    assert res["uno"] == COMANDOS[1] and res["dice"] == "Copiado"
    assert res["todo"] == " &&\n".join(COMANDOS)
    assert res["sinPermiso"] == COMANDOS[0]


def test_ningun_post_pasa_del_noventa_por_ciento_y_la_lista_se_desliza(res: dict[str, Any]) -> None:
    for ancho, m in res["altos"].items():
        assert m["pasan"] == [], (ancho, m)
        assert m["listaLarga"] is True, ancho  # lo que no cabe se ve deslizando
        assert m["fundidas"] == [False, False, True, False, False], ancho
        assert m["huecos"] <= 1 and m["deLado"] is False, ancho
        assert m["adjunto"] is False, ancho  # el adjunto, solo con «Ver más»
        assert m["linea"] <= 34, ancho


def test_con_el_movil_tumbado_la_lista_conserva_su_tope(res: dict[str, Any]) -> None:
    assert res["tumbado"] <= 125


def test_las_direcciones_son_enlaces(res: dict[str, Any]) -> None:
    assert res["enlaces"] == [
        [
            "https://github.com/settings/tokens?type=beta",
            "https://github.com/settings/tokens?type=beta",
            "_blank",
        ],
        [PEGA.removeprefix("git clone "), "https://www.example.com/una/ruta/larga/", "_blank"],
    ]


def test_seleccionar_la_tarjeta_copia_lo_escrito(res: dict[str, Any]) -> None:
    primero = "Abre https://github.com/settings/tokens?type=beta y crea uno nuevo"
    assert res["seleccion"] == [primero, PEGA]


def test_nada_se_corta_y_hecho_contesta(res: dict[str, Any]) -> None:
    assert res["anchos"] == {"375": True, "390": True, "1280": True}
    assert res["aviso"]


def test_en_la_bandeja_y_en_la_carta_abierta_tambien(res: dict[str, Any]) -> None:
    assert ["Activa el conteo diario del repo", 3] in res["bandeja"]
    assert ["Revisa la cuenta de GitHub", 1] in res["bandeja"]
    assert res["carta"] == {"pastilla": "Acción en tu PC", "cabe": True}
