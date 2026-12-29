"""Quitar un proyecto, o recuperarlo, desde un chat: la herramienta `quitar_proyecto` de punta a
punta (lo que llama Claude, la tarjeta y lo que hace el botón), con un runner que no gasta nada."""

import asyncio
from pathlib import Path
from typing import Any

import pytest
from test_crear_proyecto_chat import Chat
from test_proyecto_nuevo import Equipo, casa  # noqa: F401

from bandeja.config import cargar_config
from bandeja.hilo import Pasos
from bandeja.proyecto_nuevo import quitar_chat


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
        texto = r["content"][0]["text"]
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
