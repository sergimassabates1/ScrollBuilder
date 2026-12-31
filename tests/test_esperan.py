"""Lo que espera algo de la persona sale en el Feed: sin esto, sus tareas solo se ven en «En
directo» y no se entera de que Claude está parado por ellas."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import automaticas, bandeja, correo, esperan, esperan_ayuda
from bandeja.config import Config
from bandeja.esperan_ayuda import Ayudante
from bandeja.extensiones import Nucleo
from bandeja.store import Store, VersionConflict

AHORA = datetime(2026, 12, 20, 12, tzinfo=UTC)
VIEJA = "2026-12-01T00:00:00Z"


def _mundo(tmp_path: Path) -> tuple[Store, Config]:
    store = Store(tmp_path / "t.db")
    cfg = Config.model_validate(
        {
            "data_dir": str(tmp_path),
            "proyectos": {
                "web": {"repo": str(tmp_path), "name": "Web"},
                "blog": {"repo": str(tmp_path), "name": "Blog"},
            },
        }
    )
    for pid in ("web", "blog"):
        store.set("scopes", pid, {"name": pid, "type": "company"}, None)
    store.set("config", "main", {"focus": ["web"]}, None)
    return store, cfg


def _tarea(store: Store, tid: str, scope: str = "web", **datos: Any) -> None:
    base = {"scope": scope, "title": f"Tarea {tid}", "owner": "yo", "status": "frontier"}
    store.set("tasks", tid, {**base, "createdAt": VIEJA, **datos}, None)


def test_una_carta_por_tarea_y_pocas_a_la_vez(tmp_path: Path) -> None:
    store, cfg = _mundo(tmp_path)
    for n in range(1, 9):
        _tarea(store, f"T-{n}")
    _tarea(store, "T-8B", desc="Elige el nombre.\n\nSin él no sale la web.")
    _tarea(store, "IA-1", owner="web-cto", status="pending", blockedBy=["T-8B"])
    _tarea(store, "T-9", due="2026-12-21")
    cartas = esperan.tarjetas(store, cfg, None, AHORA)
    assert {c["id"] for c in cartas[:2]} == {"T-8B", "T-9"}  # lo que frena o vence, delante
    assert len(cartas) == esperan.A_LA_VEZ
    primera = next(c for c in cartas if c["id"] == "T-8B")
    assert primera["texto"] == "Elige el nombre." and "no sale la web" in primera["detalle"]
    assert primera["bloquea"] == primera["esperan"] == 1 and primera["claude"] is True
    store.update("tasks", "T-9", {"status": "done"}, 1)  # al resolver una, entra otra
    otras = esperan.tarjetas(store, cfg, None, AHORA)
    assert len(otras) == esperan.A_LA_VEZ and "T-9" not in {c["id"] for c in otras}


def test_lo_que_puede_hacer_claude_se_le_pasa_y_no_sale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg = _mundo(tmp_path)
    for tid in ("DE-CLAUDE", "PREPARANDO", "SIN-AYUDA", "SUYA"):
        _tarea(store, tid)
    base = {"titulo": "Paga el dominio", "porque": "Sin él no hay web.", "tipo": "pasos"}
    ayudas = {
        "SUYA": (False, {**base, "quien": "persona"}),
        "DE-CLAUDE": (False, {**base, "quien": "claude"}),
        "PREPARANDO": (True, None),
    }
    monkeypatch.setattr(Ayudante, "de", lambda _s, tid, _t, _f: ayudas.get(tid, (False, None)))
    pasadas: list[str] = []
    ayudante = Ayudante()
    ayudante.pasar = pasadas.append
    monkeypatch.setattr(esperan, "_AYUDANTE", [ayudante])
    cartas = esperan.tarjetas(store, cfg, None, AHORA)
    assert [c["id"] for c in cartas] == ["SUYA", "SIN-AYUDA"] and pasadas == ["DE-CLAUDE"]
    assert (cartas[0]["title"], cartas[0]["original"]) == ("Paga el dominio", "Tarea SUYA")


ENTRADA = {
    "titulo": "Pedir presupuesto",
    "descripcion": "Escribir a hola@gestoria.example. Su web: https://gestoria.example/precios.",
}
CORREO = {"para": ["hola@gestoria.example"], "asunto": "Presupuesto", "texto": "Hola, gracias."}


def _salida(**cambios: Any) -> str:
    base = {"quien": "persona", "tipo": "correo", "titulo": "Pide precio", "correo": CORREO}
    return json.dumps({**base, **cambios})


def test_la_ayuda_no_puede_inventar_a_quien_escribir_ni_datos() -> None:
    buena = esperan_ayuda.validar(_salida(), ENTRADA)
    assert buena and buena["correo"]["para"] == ["hola@gestoria.example"]
    otra = esperan_ayuda.validar(
        _salida(correo={**CORREO, "para": ["otra@gestoria.example"]}), ENTRADA
    )
    assert otra and otra["correo"]["para"] == [] and otra["falta"]
    for mala in (
        _salida(porque="Cuesta 40 € al mes."),
        _salida(porque="Entra en www.otra-web.com."),
        _salida(correo={**CORREO, "texto": "Hola, soy [tu nombre]."}),
        _salida(tipo="pasos", pasos=[{"texto": "Pega esto:", "copiar": "sudo rm -rf datos"}]),
        _salida(tipo="decision", opciones=[{"label": "Sí"}]),
        "no es JSON",
    ):
        assert esperan_ayuda.validar(mala, ENTRADA) is None, mala


def _correr(store: Store, cfg: Config, cuerpo: dict[str, Any], version: int = 1) -> dict[str, Any]:
    return asyncio.run(esperan.enviar_correo(store, cfg, "T-1", cuerpo, version, AHORA))


def test_el_correo_sale_una_sola_vez_y_si_falla_la_tarea_sigue_abierta(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store, cfg = _mundo(tmp_path)
    _tarea(store, "T-1")
    monkeypatch.setattr(esperan, "_cuenta", lambda _cfg: ("ana@example.com", "x"))
    enviados: list[dict[str, Any]] = []

    def falla(*_: Any) -> None:
        raise correo.ErrorCorreo("sin red")

    monkeypatch.setattr(correo, "enviar", falla)
    with pytest.raises(ValueError, match="sin red"):
        _correr(store, cfg, CORREO)
    doc = store.get("tasks", "T-1")
    assert doc and doc["data"]["status"] == "frontier" and "correoEnviado" not in doc["data"]
    monkeypatch.setattr(correo, "enviar", lambda _e, _c, b: enviados.append(b))
    assert _correr(store, cfg, CORREO, doc["version"])["data"]["status"] == "done"
    with pytest.raises((VersionConflict, ValueError)):  # el reintento de la web tras un corte
        _correr(store, cfg, CORREO, doc["version"])
    assert len(enviados) == 1


def test_si_claude_no_arranca_la_respuesta_no_deja_la_tarea_a_medias(tmp_path: Path) -> None:
    store, cfg = _mundo(tmp_path)
    _tarea(store, "T-1")

    class Roto:
        def new_session(self, *_: Any, **__: Any) -> str:
            raise KeyError("web")

    with pytest.raises(ValueError):
        asyncio.run(esperan.responder(store, cfg, Roto(), "T-1", "Lumbre", 1, AHORA))
    doc = store.get("tasks", "T-1")
    assert doc and doc["data"]["status"] == "frontier" and "question" not in doc["data"]


def test_lo_que_no_espera_nada_de_la_persona_no_sale(tmp_path: Path) -> None:
    store, cfg = _mundo(tmp_path)
    _tarea(store, "IA", owner="web-cto")
    _tarea(store, "HECHA", status="done")
    contestada = {"to": "yo", "text": "¿Sí?", "answer": "Sí"}
    _tarea(store, "CONTESTADA", owner="", status="running", question=contestada)
    _tarea(store, "DESPUES", status="pending")
    _tarea(store, "ESPERA", blockedBy=["IA"])
    _tarea(store, "LUEGO", later=True)
    _tarea(store, "POSPUESTA", snoozeUntil="2026-12-22T00:00:00Z")
    lane = {"by": "web-cto", "beatAt": VIEJA}
    _tarea(store, "CON-AGENTE", status="running", lane=lane)
    pregunta = {"to": "yo", "text": "¿Cuál?"}
    _tarea(store, "PREGUNTA", status="blocked-question", question=pregunta)  # tiene su carta
    _tarea(store, "REC", kind="recordatorio")  # y esta la suya
    assert esperan.tarjetas(store, cfg, None, AHORA) == []


def test_un_proyecto_fuera_del_foco_cuenta_si_claude_trabaja_en_el(tmp_path: Path) -> None:
    store, cfg = _mundo(tmp_path)
    _tarea(store, "B-1", "blog")
    assert esperan.tarjetas(store, cfg, None, AHORA) == []
    automaticas.guardar(
        store,
        proyectos=["blog"],
        a_la_vez=1,
        limite=70,
        if_version=0,
        conocidos=cfg.scopes,
    )
    assert [c["id"] for c in esperan.tarjetas(store, cfg, None, AHORA)] == ["B-1"]


@pytest.mark.parametrize(
    ("datos", "se_da"),
    [
        ({"prompt": "Haz además esto otro."}, True),
        ({"desc": "Mira [la guía](https://ejemplo.example/guia)."}, True),
        ({"desc": "Abre https://ejemplo.example/pagina#paso-2 y sigue."}, True),
        ({"desc": "palabra " * 3000}, False),
    ],
)
def test_solo_se_ofrece_a_claude_lo_que_la_carta_ensena_entero(
    tmp_path: Path, datos: dict[str, str], se_da: bool
) -> None:
    store, cfg = _mundo(tmp_path)
    _tarea(store, "T-1", **datos)
    [carta] = esperan.tarjetas(store, cfg, None, AHORA)
    assert carta["claude"] is se_da
    visto = f"{carta['texto']} {carta['detalle']}"
    if se_da:
        assert any(x in visto for x in ("esto otro", "/guia", "pagina#paso-2"))


def test_apartada_no_vuelve_hasta_su_hora(tmp_path: Path) -> None:
    store, cfg = _mundo(tmp_path)
    _tarea(store, "T-1")
    [carta] = esperan.tarjetas(store, cfg, None, AHORA)
    hasta = datetime(2026, 12, 21, 12, tzinfo=UTC)
    bandeja.posponer_mazo(store, carta["key"], hasta=hasta, ahora=AHORA)
    assert esperan.tarjetas(store, cfg, None, AHORA) == []
    assert len(esperan.tarjetas(store, cfg, None, datetime(2026, 12, 22, tzinfo=UTC))) == 1


def test_lo_que_puede_hacer_claude_no_se_queda_a_nombre_de_la_persona(tmp_path: Path) -> None:
    """Si no pasa, el trabajo se para hasta que ella dé permiso; si pasa de más, se le quita lo que
    se quedó o se relanza sin tope lo que ya falló."""
    store, cfg = _mundo(tmp_path)
    automaticas.guardar(
        store, proyectos=["web"], a_la_vez=1, limite=70, if_version=0, conocidos=cfg.scopes
    )
    _tarea(store, "CODIGO", source="ia:web-cto")
    _tarea(store, "PEDIDA", source="usuario", lastAction={"by": "yo"})
    _tarea(store, "DEVUELTA", source="usuario", qlog=[{"answer": "Sí"}])
    store.set("sessions", "s", {"task": "DEVUELTA"}, None)
    _tarea(store, "SE-LA-QUEDO", owner="web-cto")
    automaticas.cambiar_de_manos(store, cfg, "SE-LA-QUEDO", claude=False, if_version=1, ahora=AHORA)
    _tarea(store, "PARADA")
    store.set("pausas", "PARADA", {}, None)
    _tarea(store, "APAGADO", "blog")  # nadie la arrancaría
    tids = ("CODIGO", "PEDIDA", "DEVUELTA", "SE-LA-QUEDO", "PARADA", "APAGADO")
    pasan = [t for t in tids if esperan.pasar_a_claude(store, cfg, t, AHORA)]
    assert pasan == ["CODIGO", "PEDIDA", "DEVUELTA"]
    doc = store.get("tasks", "DEVUELTA")
    assert doc and doc["data"]["owner"] == cfg.owner_de("web")
    assert "dadaAt" not in doc["data"]  # con él, sus intentos empezarían de cero


def test_lo_que_se_quedo_la_persona_no_vuelve_solo_a_claude(tmp_path: Path) -> None:
    """Parar algo, contestar un tope o cogerlo antes de `laHagoYo` y que se relance solo sería
    saltarse a la persona."""
    store, cfg = _mundo(tmp_path)
    automaticas.guardar(
        store, proyectos=["web"], a_la_vez=1, limite=70, if_version=0, conocidos=cfg.scopes
    )
    tope = {"id": automaticas.PREGUNTA + "trabajo", "answeredAt": "2026-12-20T10:00:00Z"}
    _tarea(store, "DE-ANTES", lastAction={"by": "yo", "summary": "La haces tú"})
    _tarea(store, "DEVUELTA", lastAction={"by": "web-cos", "summary": "Te la devuelve"})
    _tarea(store, "TOPE", qlog=[tope])
    _tarea(store, "DADA-DESPUES", qlog=[tope], dadaAt="2026-12-21T10:00:00Z")
    tids = ("DE-ANTES", "DEVUELTA", "TOPE", "DADA-DESPUES")
    assert [t for t in tids if esperan.pasar_a_claude(store, cfg, t, AHORA)] == ["DADA-DESPUES"]


def test_con_muchas_a_la_vez_ninguna_sale_sin_preparar_y_las_de_claude_se_pasan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si las que no caben salen en crudo, tapan a las que sí esperan algo de la persona."""
    store, _ = _mundo(tmp_path)
    pasadas: list[str] = []
    salida = json.dumps({"quien": "claude", "tipo": "pasos", "titulo": "Arregla la web"})

    async def responde(*_: Any, **__: Any) -> str:
        return salida

    monkeypatch.setattr("bandeja.titulos.preguntar", responde)

    async def prueba() -> None:
        ayudante = Ayudante()
        ayudante.pasar = pasadas.append
        await ayudante.al_arrancar(Nucleo(store, Config.model_validate({})))
        tids = [f"T-{i}" for i in range(esperan_ayuda.EN_VUELO + 1)]
        assert [ayudante.de(t, {"title": t}, []) for t in tids] == [(True, None)] * len(tids)
        await asyncio.sleep(0)  # arrancan las que caben
        await asyncio.gather(*ayudante.tareas)
        assert sorted(pasadas) == tids[:-1]
        assert ayudante.de(tids[-1], {"title": tids[-1]}, []) == (True, None)
        await ayudante.al_parar(Nucleo(store, Config.model_validate({})))

    asyncio.run(prueba())


def test_la_tarea_entera_conserva_sus_lineas():
    """Unos pasos o un correo en la descripción se copian como están escritos."""
    desc = "1. **Abre** el [formulario](https://example.com)\n2. Pega:\n\n\n\nHello,\nThank you."
    assert esperan._entera({"desc": desc}) == (
        "1. Abre el formulario (https://example.com)\n2. Pega:\n\nHello,\nThank you."
    )


@pytest.mark.parametrize(
    "texto",
    [
        "sudo apt install ./pontella_*.deb",
        "Configuración > Red e Internet > Wi-Fi",
        "cp src/**/*.py /tmp/* && ls a* b* > salida.txt",
        "   sudo apt update  # primero",
        "Mínimo >=3 GB; #42 y C#",
    ],
)
def test_lo_que_se_copia_llega_como_esta_escrito(texto):
    assert esperan._entera({"desc": texto}) == texto


def test_el_markdown_se_quita_sin_tocar_el_codigo():
    desc = "## Pasos\n> Con **ojo**: `rm *.log`\n* uno\n```sh\n# comentario\n  ls **x**\n```"
    assert esperan._entera({"desc": desc}) == (
        "Pasos\nCon ojo: rm *.log\n- uno\n# comentario\n  ls **x**"
    )
