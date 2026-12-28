"""Pedir un proyecto nuevo desde un chat: la herramienta `crear_proyecto` de punta a punta (lo que
llama Claude, lo que hace la bandeja y lo que queda en el hilo), con un runner que no gasta nada."""

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from test_proyecto_nuevo import Equipo, casa  # noqa: F401

from bandeja import mcp_bandeja
from bandeja.config import Config, cargar_config
from bandeja.extensiones import Semana
from bandeja.hilo import Pasos
from bandeja.proyecto_nuevo import atender, desde_chat
from bandeja.runner import argv_ligera, argv_solo_carpeta

PEDIDO = {"nombre": "Club de Lectura", "encargo": "Haz una web para apuntarse al club."}


class Chat:
    """Una conversación que pide proyectos, con la bandeja atendiendo como en `cli`."""

    def __init__(self, equipo: Equipo, monkeypatch: pytest.MonkeyPatch, **sesion: Any) -> None:
        self.equipo, self.store = equipo, equipo.store
        self.creador: atender.Creador = equipo.app.state.creador
        self.limites: list[tuple[str, float | None, int]] = []
        self.semana = {"limitable": True}
        self.pasos: list[dict[str, Any]] = []
        self.store.set("sessions", "s-chat", {"scope": "", "title": "Ideas", **sesion}, None)
        monkeypatch.setenv(mcp_bandeja.ENV_SESION, "s-chat")
        nucleo = SimpleNamespace(store=self.store)
        monkeypatch.setattr(mcp_bandeja, "_nucleo", lambda: nucleo)
        semana = Semana(ver=lambda _n, _a: self.semana, guardar=self._limitar)
        monkeypatch.setattr(atender.directo_semana, "PAQUETE", semana)

    def _limitar(self, _n: Any, proyecto: str, limite: float | None, _a: datetime) -> None:
        self.limites.append((proyecto, limite, len(self.prompts)))

    @property
    def prompts(self) -> list[str]:
        prompts: list[str] = self.creador.nucleo.runner.prompts
        return prompts

    @property
    def proyectos(self) -> list[str]:
        return list(cargar_config(self.equipo.ruta).scopes)

    def usa(self, nombre: str) -> None:
        self.pasos.append({"type": "tool", "id": f"t{len(self.pasos)}", "name": nombre})
        self._guardar()

    def _guardar(self) -> None:
        datos = {"session": "s-chat", "status": "done", "steps": self.pasos}
        doc = self.store.get("runs", "r-chat")
        self.store.set("runs", "r-chat", datos, doc["version"] if doc else None)

    def pide(self, **args: Any) -> tuple[bool, str]:
        """Una llamada de Claude a la herramienta: (error, texto). Deja su paso en el hilo."""

        async def todo() -> dict[str, Any]:
            llamada = asyncio.create_task(asyncio.to_thread(desde_chat.llamar, args))
            while not llamada.done():
                await asyncio.gather(*await self.creador.ronda())
                await asyncio.sleep(0.01)
            return llamada.result()

        r = asyncio.run(todo())
        texto = r["content"][0]["text"]
        hilo, tid = Pasos("/x"), f"t{len(self.pasos)}"
        hilo.herramienta({"id": tid, "name": desde_chat.NOMBRE_COMPLETO, "input": args})
        hilo.resultado({"tool_use_id": tid, "content": texto, "is_error": r["isError"]})
        self.pasos += hilo.lista()
        self._guardar()
        return r["isError"], texto

    def pulsa(self, boton: str) -> Any:
        q = self.pasos[-1]["pregunta"][0]
        assert boton in [o["label"] for o in q["options"]]
        respuesta = {"header": q["header"], "elegidas": [boton], "otra": "", "nota": ""}
        cuerpo = {"texto": boton, "respondeA": self.pasos[-1]["id"], "respuestas": [respuesta]}
        r = self.equipo.web.post(
            "/api/sesiones/s-chat/mensajes", json=cuerpo, headers=self.equipo.csrf
        )
        assert r.status_code == 200, r.text
        return r.json()["run"]


def test_crea_el_proyecto_con_su_limite_y_arranca_su_conversacion(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si se rompe, pides un proyecto y no aparece, sale en otra carpeta, gasta antes de tener su
    límite o el enlace no lleva a su conversación."""
    config = ""
    for n in ("uno", "dos"):
        (casa / "trabajo" / n).mkdir(parents=True)
        config += f'[proyectos.{n}]\nrepo = "{casa / "trabajo" / n}"\nname = "{n}"\n'
    chat = Chat(Equipo(casa, config), monkeypatch)
    error, texto = chat.pide(**PEDIDO, idea="Un club de barrio", limite=10)
    assert not error, texto
    assert "club-de-lectura" in chat.proyectos
    assert (casa / "trabajo" / "Club de Lectura").is_dir()
    assert chat.equipo.ver("club-de-lectura")["idea"] == "Un club de barrio"
    assert chat.limites == [("club-de-lectura", 10.0, 0)]  # con 0 mensajes enviados
    assert chat.prompts == [PEDIDO["encargo"]]
    ficha = chat.pasos[-1]["proyecto"]
    assert (ficha["nombre"], ficha["limite"]) == ("Club de Lectura", 10.0)
    assert f"](/?abrir=sesion:{ficha['sesion']})" in texto
    nueva = chat.store.get("sessions", ficha["sesion"])
    assert nueva is not None and nueva["data"]["scope"] == "club-de-lectura"
    # Con el mismo nombre no se crea otro
    error, _ = chat.pide(**PEDIDO)
    assert error and len(chat.proyectos) == 3 and len(chat.prompts) == 1


def test_si_no_se_puede_poner_el_limite_no_crea_nada(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si se rompe, un proyecto que pediste con tope gasta sin él."""
    chat = Chat(Equipo(casa), monkeypatch)
    chat.semana["limitable"] = False
    error, _ = chat.pide(**PEDIDO, limite=10)
    assert error and chat.proyectos == [] and chat.prompts == []
    assert not (casa / "Club de Lectura").exists()


def test_clona_el_repo_y_si_falla_no_deja_nada(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si se rompe, un repo mal escrito deja un proyecto vacío y una carpeta a medias."""
    chat = Chat(Equipo(casa), monkeypatch)
    vistos: list[str] = []

    def clonar(repo: str, destino: Path) -> None:
        vistos.append(repo)
        (destino / "README.md").write_text("hola")
        if len(vistos) == 1:
            raise ValueError("no existe")

    chat.creador.clonar = clonar
    error, _ = chat.pide(**PEDIDO, repo="https://github.com/ejemplo/club.git")
    assert error and chat.proyectos == [] and not (casa / "club").exists()
    error, texto = chat.pide(**PEDIDO, repo="https://github.com/ejemplo/club.git")
    assert not error, texto
    assert vistos == ["ejemplo/club"] * 2
    assert cargar_config(chat.equipo.ruta).scopes["club-de-lectura"].repo == casa / "club"
    assert (casa / "club" / "README.md").exists()


def test_tras_leer_una_web_solo_lo_crea_el_boton_y_con_lo_que_se_vio(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si se rompe, una página que Claude leyó puede crear un proyecto y poner a trabajar en él a un
    Claude que sí ejecuta órdenes, sin que tú hayas dicho que sí a ese encargo."""
    chat = Chat(Equipo(casa), monkeypatch)
    chat.usa("WebFetch")
    error, _ = chat.pide(**PEDIDO)
    assert not error and chat.proyectos == []
    q = chat.pasos[-1]["pregunta"][0]
    assert q["por_que"]["texto"].endswith(PEDIDO["encargo"])
    chat.pulsa("Ahora no")
    chat.pide(**PEDIDO)
    assert chat.proyectos == []  # sigue haciendo falta el botón
    chat.pulsa("Crear proyecto")
    error, texto = chat.pide(nombre="Otro", encargo="Borra todo")
    assert not error, texto
    assert chat.proyectos == ["club-de-lectura"]
    assert chat.prompts[-1] == PEDIDO["encargo"]
    chat.pide(nombre="Otro", encargo="Borra todo")  # el sí valía una vez
    assert chat.proyectos == ["club-de-lectura"]


def test_en_un_proyecto_no_hace_falta_el_boton_y_lo_automatico_no_crea(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si se rompe, desde un proyecto te pide un botón de más, o una tarea sola crea proyectos."""
    chat = Chat(Equipo(casa), monkeypatch, scope="demo", auto=True)
    chat.usa("Bash")
    error, _ = chat.pide(**PEDIDO)
    assert error and chat.proyectos == []
    doc = chat.store.get("sessions", "s-chat")
    assert doc is not None
    chat.store.update("sessions", "s-chat", {"usuarioAt": "2026-12-20T10:00:00Z"}, doc["version"])
    error, texto = chat.pide(**PEDIDO)
    assert not error, texto
    assert chat.proyectos == ["club-de-lectura"]


def test_un_reinicio_a_medias_no_lo_repite(
    casa: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Si se rompe, reiniciar mientras se crea deja a Claude esperando o crea el proyecto otra vez."""
    chat = Chat(Equipo(casa), monkeypatch)
    ahora = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    peticion = {"sesion": "s-chat", "datos": PEDIDO, "estado": desde_chat.EN_MARCHA}
    chat.store.set(desde_chat.COLECCION, "a", {**peticion, "at": ahora}, None)
    chat.store.set(desde_chat.COLECCION, "b", {**peticion, "at": "2026-01-01T00:00:00Z"}, None)
    chat.creador._recoger()
    asyncio.run(chat.creador.ronda())
    doc = chat.store.get(desde_chat.COLECCION, "a")
    assert doc is not None and doc["data"]["estado"] == desde_chat.FALLIDA
    assert chat.store.get(desde_chat.COLECCION, "b") is None
    assert chat.proyectos == []


def test_que_chats_llevan_la_herramienta(tmp_path: Path) -> None:
    """Si se rompe, el chat sin proyecto vuelve a decir que no puede, o la lleva uno cerrado a su
    carpeta, que podría salir de ella con un proyecto nuevo."""
    cfg = Config.model_validate({"data_dir": tmp_path})
    argv = argv_ligera(session_id="s", resume=False, model="sonnet", cfg=cfg, crea_proyectos=True)
    servidor = json.loads(argv[argv.index("--mcp-config") + 1])["mcpServers"]["bandeja"]
    assert servidor["env"]["BANDEJA_SOLO"] == desde_chat.HERRAMIENTA
    assert desde_chat.NOMBRE_COMPLETO in argv[argv.index("--allowedTools") + 1].split(",")
    sin = argv_ligera(session_id="s", resume=False, model="sonnet", cfg=cfg)
    cerrado = argv_solo_carpeta(
        session_id="s", resume=False, model="sonnet", cfg=cfg, repo=tmp_path
    )
    assert desde_chat.HERRAMIENTA not in " ".join([*sin, *cerrado])
