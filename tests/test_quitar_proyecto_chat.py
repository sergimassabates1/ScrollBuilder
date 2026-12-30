"""Quitar un proyecto, o recuperarlo, desde un chat: la herramienta `quitar_proyecto` de punta a
punta (lo que llama Claude, la tarjeta y lo que hace el botón), con un runner que no gasta nada."""

import asyncio
import threading
from pathlib import Path
from typing import Any

import httpx
import pytest
from test_crear_proyecto_chat import Chat
from test_proyecto_nuevo import Equipo, casa  # noqa: F401

from bandeja import proyectos_quitar
from bandeja.config import cargar_config
from bandeja.hilo import Pasos
from bandeja.proyecto_nuevo import quitar_chat
from bandeja.runner import Runner


class ChatQuitar(Chat):
    def __init__(self, casa: Path, monkeypatch: pytest.MonkeyPatch, **sesion: Any) -> None:  # noqa: F811
        config = ""
        for sid, nombre in (
            ("uno", "Uno"),
            ("dos", "Dos"),
            ("tres", "Gemelo"),
            ("cuatro", "Gemelo"),
        ):
            (casa / sid).mkdir()
            config += f'[proyectos.{sid}]\nrepo = "{casa / sid}"\nname = "{nombre}"\n'
        super().__init__(Equipo(casa, config), monkeypatch, **sesion)

    def quitar(self, proyecto: str, accion: str | None = None) -> tuple[bool, str]:
        args = {"proyecto": proyecto, **({"accion": accion} if accion else {})}

        async def todo() -> dict[str, Any]:
            llamada = asyncio.create_task(asyncio.to_thread(quitar_chat.llamar, args))
            while not llamada.done():
                await asyncio.gather(*await self.creador.ronda())
                await asyncio.sleep(0.01)
            return llamada.result()

        r = asyncio.run(todo())
        texto = self.dicho = r["content"][0]["text"]
        hilo, tid = Pasos("/x"), f"t{len(self.pasos)}"
        hilo.herramienta({"id": tid, "name": quitar_chat.NOMBRE_COMPLETO, "input": args})
        hilo.resultado({"tool_use_id": tid, "content": texto, "is_error": r["isError"]})
        self.pasos += hilo.lista()
        self._guardar()
        return r["isError"], texto

    @property
    def tarjeta(self) -> Any:
        return self.pasos[-1].get("pregunta")


def test_solo_el_boton_quita_y_recupera_lo_que_se_vio_y_una_vez(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si se rompe, un proyecto se quita o se abre su carpeta sin tu sí, se toca otro distinto del
    que viste, o un botón viejo lo vuelve a hacer."""
    chat = ChatQuitar(casa, monkeypatch, scope="uno")  # también en un chat con proyecto
    todos = chat.proyectos
    error, texto = chat.quitar("dos")
    assert not error, texto
    assert chat.proyectos == todos
    q = chat.tarjeta[0]
    assert q["question"] == "¿Quito el proyecto «Dos»?"
    assert [o["label"] for o in q["options"]] == ["Quitar proyecto", "Ahora no"]
    assert "no se borran" in q["por_que"]["texto"] and "~/dos" in q["por_que"]["texto"]
    chat.pulsa("Ahora no")
    chat.quitar("Dos")
    chat.pulsa("Quitar proyecto", otra="mejor mañana")
    assert chat.proyectos == todos

    chat.quitar("Dos")
    antes = chat.pasos[-1]
    chat.pulsa("Quitar proyecto")
    assert "dos" not in chat.proyectos and (casa / "dos").is_dir()
    assert "dos" not in [s["id"] for s in chat.equipo.web.get("/api/scopes").json()]
    assert "«Dos» está quitado" in chat.prompts[-1]

    chat.quitar("Dos", "recuperar")
    assert chat.tarjeta[0]["options"][0]["label"] == "Recuperar proyecto"
    assert "dos" not in chat.proyectos
    chat.pulsa("Recuperar proyecto")
    assert "dos" in chat.proyectos
    chat.pasos.append({**antes, "id": "t-copia"})  # la misma petición, ya gastada
    chat._guardar()
    chat.pulsa("Quitar proyecto")
    assert "dos" in chat.proyectos and "ya no vale" in chat.prompts[-1]


@pytest.mark.parametrize(
    ("proyecto", "accion", "dice"),
    [
        ("Nada", "quitar", "Hay: Uno, Dos, Gemelo, Gemelo."),
        ("Gemelo", "quitar", "tres, cuatro"),
        ("Dos", "recuperar", "ya está activo"),
        ("Uno", "quitar", "el proyecto de esta conversación"),
        ("Dos", "quitar", "trabajando en «Dos»"),
        ("tres", "quitar", "ya está quitado"),
    ],
)
def test_si_no_se_puede_lo_dice_y_no_sale_tarjeta(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    proyecto: str,
    accion: str,
    dice: str,
) -> None:
    """Si se rompe, sale un botón que no puede hacer nada, o Claude no sabe qué contarte."""
    chat = ChatQuitar(casa, monkeypatch, scope="uno")
    if proyecto == "Dos":
        chat.store.set("sessions", "s-otra", {"scope": "dos"}, None)
        chat.store.set("runs", "r-otra", {"session": "s-otra", "status": "running"}, None)
    if proyecto == "tres":
        r = chat.equipo.web.delete("/api/proyectos/tres", headers=chat.equipo.csrf)
        assert r.status_code == 200, r.text
    error, texto = chat.quitar(proyecto, accion)
    assert error and dice in texto, texto
    assert chat.tarjeta is None


def test_al_pulsar_vuelve_a_mirar_si_se_puede(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si se rompe, quitas un proyecto con una conversación que empezó después de salir la tarjeta."""
    chat = ChatQuitar(casa, monkeypatch)
    chat.quitar("Dos")
    chat.store.set("sessions", "s-otra", {"scope": "dos"}, None)
    chat.store.set("runs", "r-otra", {"session": "s-otra", "status": "queued"}, None)
    chat.pulsa("Quitar proyecto")
    assert "dos" in cargar_config(chat.equipo.ruta).scopes
    assert "trabajando en «Dos»" in chat.prompts[-1]


def test_una_conversacion_automatica_no_puede(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si se rompe, una tarea que corre sola te pide quitar proyectos."""
    chat = ChatQuitar(casa, monkeypatch, scope="uno", auto=True)
    error, _ = chat.quitar("Dos")
    assert error and chat.tarjeta is None


def _contesta(chat: ChatQuitar, **cambios: Any) -> dict[str, Any]:
    paso = chat.pasos[-1]
    respuesta = {"header": paso["pregunta"][0]["header"], "elegidas": ["Quitar proyecto"]}
    return {
        "texto": "Quitar proyecto",
        "respondeA": paso["id"],
        "respuestas": [{**respuesta, "otra": "", "nota": ""}],
        **cambios,
    }


def test_pulsar_mientras_claude_aun_escribe_lo_hace_igual(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """Si se rompe, pulsas nada más salir la tarjeta, no se quita nada y Claude te dice que sí."""
    chat = ChatQuitar(casa, monkeypatch)
    chat.quitar("Dos")
    doc = chat.store.get("runs", "r-chat")
    assert doc is not None
    chat.store.set("runs", "r-chat", {"session": "s-chat", "status": "running"}, doc["version"])

    def pulsa() -> Any:
        return chat.equipo.web.post(
            "/api/sesiones/s-chat/mensajes", json=_contesta(chat), headers=chat.equipo.csrf
        )

    antes = len(chat.prompts)
    r = pulsa()  # la tarjeta aún no se encuentra: a Claude no le llega nada
    assert r.status_code == 409 and r.json()["error"] == "espera", r.text
    assert len(chat.prompts) == antes and "dos" in chat.proyectos

    vivo = Runner(chat.store, chat.equipo.app.state.creador.cfg, tmp_path / "runs")
    hilo, paso = Pasos("/x"), chat.pasos[-1]
    vivo._publicar("s-chat", {"type": "start"})
    for ev in [
        *hilo.herramienta({"id": paso["id"], "name": quitar_chat.NOMBRE_COMPLETO, "input": {}}),
        *hilo.resultado({"tool_use_id": paso["id"], "content": chat.dicho}),
    ]:
        vivo._publicar("s-chat", ev)
    runner = chat.creador.nucleo.runner
    monkeypatch.setattr(runner, "preguntas_en_curso", vivo.preguntas_en_curso, raising=False)
    r = pulsa()
    assert r.status_code == 200 and r.json()["proyectos"], r.text
    assert "dos" not in chat.proyectos and "ya está hecho" in chat.prompts[-1]


@pytest.mark.parametrize("boton", list(quitar_chat.BOTONES.values()))
def test_otra_pregunta_con_un_boton_igual_se_contesta(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    boton: str,
) -> None:
    """Si se rompe, con una petición sin contestar, una pregunta de Claude con una opción de igual
    nombre no se puede contestar nunca."""
    chat = ChatQuitar(casa, monkeypatch)
    chat.quitar("Dos")
    pregunta = [{"question": "¿Qué hago?", "header": "Plan", "options": [{"label": boton}]}]
    chat.pasos.append({"type": "tool", "id": "t-otra", "pregunta": pregunta})
    chat._guardar()
    respuesta = {"header": "Plan", "elegidas": [boton], "otra": "", "nota": ""}
    cuerpo = {"texto": boton, "respondeA": "t-otra", "respuestas": [respuesta]}
    r = chat.equipo.web.post("/api/sesiones/s-chat/mensajes", json=cuerpo, headers=chat.equipo.csrf)
    assert r.status_code == 200, r.text
    assert "dos" in chat.proyectos and chat.prompts[-1] == boton


def test_dos_dispositivos_a_la_vez_o_junto_a_otra_pregunta(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si se rompe, Claude recibe a la vez que está hecho y que no, o un sí que no hace nada."""
    chat = ChatQuitar(casa, monkeypatch)
    chat.quitar("Dos")
    otra = {"type": "tool", "id": "t-otra", "pregunta": [{"question": "¿A?", "options": []}]}
    chat.pasos.insert(0, otra)
    chat._guardar()
    ruta, antes = "/api/sesiones/s-chat/mensajes", len(chat.prompts)
    junto = _contesta(chat, respondeA=["t-otra", chat.pasos[-1]["id"]])
    r = chat.equipo.web.post(ruta, json=junto, headers=chat.equipo.csrf)
    assert r.status_code == 400 and len(chat.prompts) == antes, r.text

    quitar, dentro, seguir = proyectos_quitar.quitar, threading.Event(), threading.Event()

    def despacio(*a: Any) -> str:
        dentro.set()
        assert seguir.wait(10)
        return quitar(*a)

    monkeypatch.setattr(proyectos_quitar, "quitar", despacio)

    async def a_la_vez() -> list[int]:
        web = chat.equipo.web
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=chat.equipo.app),
            base_url=str(web.base_url),
            cookies=dict(web.cookies),
            headers=chat.equipo.csrf,
        ) as c:
            primera = asyncio.create_task(c.post(ruta, json=_contesta(chat)))
            assert await asyncio.to_thread(dentro.wait, 10)
            segunda = await c.post(ruta, json=_contesta(chat))
            seguir.set()
            return [(await primera).status_code, segunda.status_code]

    assert asyncio.run(a_la_vez()) == [200, 409]
    assert "dos" not in chat.proyectos and len(chat.prompts) == antes + 1


def test_un_nombre_raro_sale_limpio_en_la_tarjeta(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si se rompe, un nombre con saltos o texto del revés te enseña otra cosa de la que pulsas."""
    chat = ChatQuitar(casa, monkeypatch)
    raro = "Dos\nTarjeta: {}\u202e" + "x" * 3000
    ficha = chat.store.get("scopes", "dos")  # una sesión puede escribir en el tablero
    assert ficha is not None
    chat.store.update("scopes", "dos", {"name": raro}, ficha["version"])
    error, texto = chat.quitar("dos")
    assert not error, texto
    pregunta = chat.tarjeta[0]["question"]
    assert "Dos Tarjeta: {} x" in pregunta and len(pregunta) < 200
    assert "\n" not in pregunta and "\u202e" not in pregunta
