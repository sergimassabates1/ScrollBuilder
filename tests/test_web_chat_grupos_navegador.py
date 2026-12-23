"""El chat agrupa las conversaciones por lo que piden: «Te necesita», «Trabajando» y «Terminado».

Playwright para Node (`PLAYWRIGHT_NODE`); sin él, se salta."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from navegador import RunnerFalso, carpeta_capturas, guion, requiere_playwright, servidor

from bandeja.store import Store

pytestmark = requiere_playwright


def _sesion(store: Store, sid: str, titulo: str, minutos: int, estado: str, **mas: Any) -> None:
    at = (datetime.now(UTC) - timedelta(minutes=minutos)).isoformat(timespec="milliseconds")
    at = at.replace("+00:00", "Z")
    run = {"id": f"r-{sid}", "status": estado, **({"endedAt": at} if estado == "done" else {})}
    datos = {"scope": "demo", "title": titulo, "task": None, "owner": "ana", "started": True}
    fechas = {"createdAt": at, "lastMessageAt": at, "usuarioAt": at, "lastRun": run}
    store.set("sessions", sid, {**datos, **fechas, **mas}, None)


def test_chat_agrupa_por_lo_que_pide_cada_conversacion(tmp_path: Path) -> None:
    store = Store(tmp_path / "t.db")
    ahora = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    pend = {"preguntaPendiente": {"run": "r-q", "tool": "t", "at": ahora}}
    paso = {"id": "t", "pregunta": [{"question": "¿A o B?", "header": "A", "options": []}]}
    store.set("runs", "r-q", {"session": "q", "status": "done", "steps": [paso]}, None)
    _sesion(store, "w", "Subir la portada", 1, "running")
    _sesion(store, "c", "Espera su turno", 2, "done", seenAt=ahora)
    _sesion(store, "t", "Informe de ventas", 3, "done")
    _sesion(store, "q", "Revisar los permisos", 90, "done", pinnedAt=ahora, **pend)
    _sesion(store, "f", "Ideas fijadas", 95, "done", pinnedAt=ahora, seenAt=ahora)
    _sesion(store, "g", "Fijada sin leer", 96, "done", pinnedAt=ahora)
    _sesion(store, "v", "Ya leída", 5, "done", seenAt=ahora)
    _sesion(store, "o", "Oculta que pregunta", 4, "done", hiddenAt=ahora, **pend)
    runner = RunnerFalso(store)
    runner.esperando_plaza = {"c"}  # type: ignore[attr-defined]
    with servidor(tmp_path, store, runner) as url:
        res: dict[str, Any] = guion(
            "chat_grupos_navegador.js", url, carpeta_capturas(tmp_path), timeout=60
        )
    assert res["antes"][:4] == [
        ["Te necesita", "Revisar los permisos"],
        ["Trabajando", "Subir la portada", "Espera su turno"],
        ["Terminado", "Informe de ventas"],
        ["Fijadas", "Ideas fijadas", "Fijada sin leer"],
    ]
    assert "Ya leída" in [t for g in res["antes"][4:] for t in g]
    assert res["etiquetas"] == ["Te pregunta", "Terminó", "Terminó"]
    assert "Terminado" not in [g[0] for g in res["despues"]]  # al abrirla deja de avisar
    assert res["errores"] == []
