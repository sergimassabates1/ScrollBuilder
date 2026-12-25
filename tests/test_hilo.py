"""Hilo del chat al estilo de Claude Code: resumen de cada herramienta, su resultado y el historial
que se ve al recargar."""

import json
from typing import Any

import pytest

import bandeja.bandeja as bandeja
import bandeja.hilo as hilo
from bandeja.hilo import RECORTE, Pasos, entrada, mensajes, resumen, salida
from bandeja.store import Doc

CWD = "/home/s/repo"
SIN_AUTOR = {"persona": "Claude", "skill": None}


def test_resumen_por_herramienta() -> None:
    assert resumen("Read", {"file_path": "/home/s/repo/src/x.py"}, CWD) == "src/x.py"
    assert resumen("Edit", {"file_path": "/home/s/repo/web/app.js"}, CWD) == "web/app.js"
    assert resumen("Write", {"file_path": "/otra/parte/f.md"}, CWD) == "/otra/parte/f.md"
    assert resumen("Bash", {"command": "git status\ngit log"}, CWD) == "git status"
    assert resumen("Grep", {"pattern": "foo", "path": "src"}, CWD) == '"foo" en src'
    assert resumen("Grep", {"pattern": "foo"}, CWD) == '"foo"'
    assert resumen("Glob", {"pattern": "**/*.py"}, CWD) == "**/*.py"
    assert resumen("WebFetch", {"url": "https://a.b/c", "prompt": "x"}, CWD) == "https://a.b/c"
    assert resumen("WebSearch", {"query": "precio"}, CWD) == "precio"
    assert resumen("Task", {"description": "Revisar", "prompt": "..."}, CWD) == "Revisar"
    assert resumen("Skill", {"skill": "gestionar-tarea"}, CWD) == "gestionar-tarea"
    assert resumen("TodoWrite", {"todos": [{}, {}, {}]}, CWD) == "3 tareas"
    assert resumen("mcp__x__buscar", {"q": "hola", "n": 3}, CWD) == "hola"
    assert resumen("Rara", {}, CWD) == ""
    assert resumen("Read", "no es un objeto", CWD) == ""


def test_resumen_largo_se_corta() -> None:
    r = resumen("Bash", {"command": "echo " + "x" * 500}, CWD)
    assert len(r) <= 100
    assert r.endswith("…")


def test_entrada_bash_es_el_comando_y_el_resto_json() -> None:
    assert entrada("Bash", {"command": "ls -la", "description": "Lista"}) == "ls -la"
    assert entrada("Read", {"file_path": "/a"}) == '{\n  "file_path": "/a"\n}'
    largo = entrada("Write", {"content": "y" * 5000})
    assert len(largo) <= RECORTE + 80
    assert "recortado" in largo


def test_salida_texto_bloques_y_recorte() -> None:
    assert salida("hola") == "hola"
    bloques = [{"type": "text", "text": "a"}, {"type": "image"}, {"type": "text", "text": "b"}]
    assert salida(bloques) == "a\n[imagen]\nb"
    assert salida(None) == ""
    larga = salida("z" * 9000)
    assert larga.startswith("z" * RECORTE)
    assert "recortado" in larga
    assert "9000" in larga


def test_pasos_ordenados_texto_herramienta_resultado() -> None:
    p = Pasos(CWD)
    eventos: list[dict[str, Any]] = []
    eventos += p.texto("Miro ")
    eventos += p.texto("el código")
    eventos += p.herramienta({"id": "t1", "name": "Read", "input": {"file_path": f"{CWD}/a.py"}})
    eventos += p.resultado({"tool_use_id": "t1", "content": "print(1)", "is_error": False})
    eventos += p.texto("Listo")
    assert eventos == [
        {"type": "text", "delta": "Miro "},
        {"type": "text", "delta": "el código"},
        {
            "type": "tool",
            "id": "t1",
            "name": "Read",
            "summary": "a.py",
            "input": '{\n  "file_path": "/home/s/repo/a.py"\n}',
            "parent": None,
        },
        {"type": "tool_result", "id": "t1", "output": "print(1)", "isError": False},
        {"type": "text", "delta": "Listo"},
    ]
    assert p.lista() == [
        {"type": "text", "text": "Miro el código"},
        {
            "type": "tool",
            "id": "t1",
            "name": "Read",
            "summary": "a.py",
            "input": '{\n  "file_path": "/home/s/repo/a.py"\n}',
            "parent": None,
            "output": "print(1)",
            "isError": False,
        },
        {"type": "text", "text": "Listo"},
    ]


def test_pasos_de_subagente_llevan_padre_y_su_texto_no_se_mezcla() -> None:
    p = Pasos(CWD)
    p.herramienta({"id": "t1", "name": "Task", "input": {"description": "Ayuda"}})
    ev = p.herramienta({"id": "t2", "name": "Bash", "input": {"command": "ls"}}, parent="t1")
    assert ev[0]["parent"] == "t1"
    assert p.texto("del subagente", parent="t1") == []
    assert [s["type"] for s in p.lista()] == ["tool", "tool"]


def test_herramienta_repetida_no_se_duplica() -> None:
    p = Pasos(CWD)
    bloque = {"id": "t1", "name": "Bash", "input": {"command": "ls"}}
    assert len(p.herramienta(bloque)) == 1
    assert p.herramienta(bloque) == []
    assert len(p.lista()) == 1


def test_resultado_sin_herramienta_conocida_se_ignora() -> None:
    p = Pasos(CWD)
    assert p.resultado({"tool_use_id": "nadie", "content": "x"}) == []


def test_mensajes_del_historial() -> None:
    runs: list[Doc] = [
        {
            "id": "r1",
            "version": 3,
            "data": {
                "session": "s1",
                "status": "done",
                "prompt": "largo prompt interno",
                "display": "Responder q1: A",
                "createdAt": "2026-11-20T10:00:00Z",
                "endedAt": "2026-11-20T10:00:12Z",
                "seconds": 12.5,
                "tokens": {"m": {"input": 1, "output": 2, "cacheRead": 0, "cacheWrite": 0}},
                "result": "Hecho",
                "steps": [{"type": "text", "text": "Hecho"}],
            },
        },
        {
            "id": "r0",
            "version": 3,
            "data": {
                "session": "s1",
                "status": "failed",
                "prompt": "antes",
                "createdAt": "2026-11-20T09:00:00Z",
                "error": "tiempo agotado",
                "result": "viejo sin pasos",
            },
        },
    ]
    out = mensajes(runs)
    assert [m["run"] for m in out] == ["r0", "r1"]
    assert out[0]["texto"] == "antes"
    assert out[0]["steps"] == [{"type": "text", "text": "viejo sin pasos"}]
    assert out[0]["error"] == "tiempo agotado"
    assert out[1]["texto"] == "Responder q1: A"
    assert out[1]["prompt"] == "largo prompt interno"
    assert out[1]["seconds"] == 12.5
    assert out[1]["tokens"] == {"m": {"input": 1, "output": 2, "cacheRead": 0, "cacheWrite": 0}}
    assert out[1]["steps"] == [{"type": "text", "text": "Hecho"}]
    # La hora de cada mensaje, al pasar el ratón: la del usuario y la de la respuesta.
    assert out[1]["createdAt"] == "2026-11-20T10:00:00Z"
    assert out[1]["endedAt"] == "2026-11-20T10:00:12Z"
    assert out[0]["endedAt"] is None


def test_pasos_con_tope_de_bytes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(hilo, "BYTES_MAX", 5000)
    p = Pasos(CWD)
    emitidos = 0
    for i in range(40):
        emitidos += len(p.texto("t" * 200))
        emitidos += len(
            p.herramienta({"id": f"t{i}", "name": "Bash", "input": {"command": "x" * 300}})
        )
        emitidos += len(p.resultado({"tool_use_id": f"t{i}", "content": "y" * 300}))
    assert emitidos == 120  # el directo lo emite todo
    pasos = p.lista()
    assert len(json.dumps(pasos, ensure_ascii=False).encode()) <= 5000 + 300
    assert pasos[-1]["type"] == "text"
    assert "recortado" in pasos[-1]["text"]


# --- subagentes ---------------------------------------------------------------------


def _agente(p: Pasos, tid: str = "a1", **entrada_: Any) -> list[dict[str, Any]]:
    datos = {"description": "Revisa el PR", "subagent_type": "critico", **entrada_}
    return p.herramienta({"id": tid, "name": "Agent", "input": datos})


def test_agente_lleva_su_ficha_desde_el_principio() -> None:
    p = Pasos(CWD)
    (ev,) = _agente(p, model="haiku")
    ag = ev["agent"]
    assert ag["type"] == "critico" and ag["description"] == "Revisa el PR"
    assert ag["model"] == "haiku" and ag["status"] == "running" and ag["background"] is False
    assert ag["startedAt"].endswith("Z")
    assert p.lista()[0]["agent"] == ag


def test_inicio_y_fin_del_subagente_salen_de_la_hora_del_evento() -> None:
    """Al releer el log tras un reinicio, el reloj es el de la relectura: valen las del log."""
    p = Pasos(CWD)
    p.hora({"type": "assistant", "timestamp": "2026-12-23T22:54:59.731Z"})
    _agente(p)
    base = {"type": "system", "task_id": "k1", "tool_use_id": "a1"}
    p.hora({"written_at": "2026-12-23T22:55:02.530Z"})
    (vivo,) = p.tarea({**base, "subtype": "task_progress", "description": "Lee"})
    assert "endedAt" not in vivo["agent"]
    p.hora({"written_at": "2026-12-23T22:58:46.851Z"})
    p.tarea({**base, "subtype": "task_updated", "patch": {"status": "completed"}})
    p.hora({"written_at": "2026-12-23T22:59:00.000Z"})  # el aviso repetido no alarga el tramo
    (fin,) = p.tarea({**base, "subtype": "task_notification", "status": "completed"})
    assert fin["agent"]["startedAt"] == "2026-12-23T22:54:59.731Z"
    assert fin["agent"]["endedAt"] == "2026-12-23T22:58:46.851Z"


def test_un_subagente_retomado_vuelve_a_estar_en_marcha() -> None:
    p = Pasos(CWD)
    _agente(p)
    base = {"type": "system", "task_id": "k1", "tool_use_id": "a1"}
    p.tarea({**base, "subtype": "task_started"})
    p.hora({"written_at": "2026-12-23T22:58:00.000Z"})
    p.tarea({**base, "subtype": "task_notification", "status": "completed"})
    # Un progreso que llega tarde no lo resucita: solo que empiece otra vez.
    (tarde,) = p.tarea({**base, "subtype": "task_progress", "description": "Lee"})
    assert tarde["agent"]["status"] == "completed" and p.activos() == 0
    base["tool_use_id"] = "s1"  # se retoma con SendMessage: el aviso lleva el id de esa llamada
    (otra,) = p.tarea({**base, "subtype": "task_started"})
    assert otra["id"] == "a1"
    assert otra["agent"]["status"] == "running" and "endedAt" not in otra["agent"]
    assert p.activos() == 1
    p.hora({"written_at": "2026-12-23T23:10:00.000Z"})
    (fin,) = p.tarea({**base, "subtype": "task_notification", "status": "completed"})
    assert fin["agent"]["endedAt"] == "2026-12-23T23:10:00.000Z" and p.activos() == 0


def test_sin_hora_en_el_evento_o_con_una_rota_vale_la_del_reloj() -> None:
    p = Pasos(CWD)
    p.hora({"timestamp": "2026-12-23T22:54:59.731Z"})
    p.hora({"timestamp": "ayer"})
    (ev,) = _agente(p)
    assert ev["agent"]["startedAt"] not in ("ayer", "2026-12-23T22:54:59.731Z")
    assert hilo.datetime.fromisoformat(ev["agent"]["startedAt"].replace("Z", "+00:00"))


def test_herramienta_normal_no_lleva_ficha_de_agente() -> None:
    p = Pasos(CWD)
    (ev,) = p.herramienta({"id": "t1", "name": "Bash", "input": {"command": "ls"}})
    assert "agent" not in ev


def test_progreso_del_subagente_actualiza_su_ficha() -> None:
    p = Pasos(CWD)
    _agente(p)
    base = {"type": "system", "task_id": "k1", "tool_use_id": "a1"}
    p.tarea({**base, "subtype": "task_started", "description": "Revisa el PR"})
    (ev,) = p.tarea(
        {
            **base,
            "subtype": "task_progress",
            "description": "Running git diff",
            "usage": {"total_tokens": 21472, "tool_uses": 3, "duration_ms": 1302},
            "last_tool_name": "Bash",
        }
    )
    assert ev["type"] == "agent" and ev["id"] == "a1"
    ag = ev["agent"]
    assert ag["activity"] == "Running git diff"
    assert (ag["tokens"], ag["tools"], ag["ms"]) == (21472, 3, 1302)
    assert p.lista()[0]["agent"]["activity"] == "Running git diff"
    # task_updated no trae tool_use_id: se encuentra por el task_id de task_started.
    (ev2,) = p.tarea(
        {
            "type": "system",
            "subtype": "task_updated",
            "task_id": "k1",
            "patch": {"status": "completed"},
        }
    )
    assert ev2["agent"]["status"] == "completed"


def test_progreso_de_una_tarea_desconocida_se_ignora() -> None:
    p = Pasos(CWD)
    assert p.tarea({"type": "system", "subtype": "task_progress", "tool_use_id": "x"}) == []


def test_resultado_del_subagente_es_su_informe_con_metricas() -> None:
    p = Pasos(CWD)
    _agente(p)
    informe = "Todo correcto. " * 300  # más largo que el recorte normal
    meta = {
        "status": "completed",
        "agentType": "critico",
        "content": [{"type": "text", "text": informe}],
        "resolvedModel": "claude-haiku-5-5",
        "totalDurationMs": 2932,
        "totalTokens": 24514,
        "totalToolUseCount": 1,
    }
    envoltorio = [{"type": "text", "text": "[Subagent hand-back] The text below is…"}]
    (ev,) = p.resultado({"tool_use_id": "a1", "content": envoltorio}, meta)
    assert ev["output"].startswith("Todo correcto.") and len(ev["output"]) > RECORTE
    ag = ev["agent"]
    assert ag["status"] == "completed" and ag["model"] == "claude-haiku-5-5"
    assert (ag["tokens"], ag["tools"], ag["ms"]) == (24514, 1, 2932)
    guardado = p.lista()[0]
    assert guardado["output"] == ev["output"] and guardado["agent"] == ag


def test_resultado_de_herramienta_normal_ignora_la_meta() -> None:
    p = Pasos(CWD)
    p.herramienta({"id": "t1", "name": "Bash", "input": {"command": "ls"}})
    (ev,) = p.resultado({"tool_use_id": "t1", "content": "a"}, {"stdout": "a"})
    assert ev == {"type": "tool_result", "id": "t1", "output": "a", "isError": False}


def test_subagente_en_segundo_plano_trae_su_resumen_al_acabar() -> None:
    p = Pasos(CWD)
    _agente(p, run_in_background=True)
    p.resultado(
        {"tool_use_id": "a1", "content": "Async agent launched"},
        {"status": "async_launched", "agentId": "k1"},
    )
    assert p.lista()[0]["agent"]["status"] == "async_launched"
    (ev,) = p.tarea(
        {
            "type": "system",
            "subtype": "task_notification",
            "task_id": "k1",
            "tool_use_id": "a1",
            "status": "completed",
            "summary": "Hecho: 3 fallos",
            "usage": {"total_tokens": 900, "tool_uses": 4, "duration_ms": 8000},
        }
    )
    ag = ev["agent"]
    assert ag["background"] is True and ag["status"] == "completed"
    assert ag["summary"] == "Hecho: 3 fallos" and ag["tokens"] == 900


def test_informe_por_hand_back_sustituye_al_aviso_del_resultado() -> None:
    p = Pasos(CWD)
    _agente(p)
    ev = p.herramienta(
        {"id": "h1", "name": "SubagentHandback", "input": {"message": "Informe real"}}, parent="a1"
    )
    assert ev[-1]["type"] == "agent" and ev[-1]["id"] == "a1"
    assert ev[-1]["agent"]["report"] == "Informe real"
    aviso = "This agent's report was delivered to you as a message from …"
    (fin,) = p.resultado(
        {"tool_use_id": "a1", "content": aviso},
        {"status": "completed", "content": [{"type": "text", "text": aviso}]},
    )
    assert fin["output"] == "Informe real"
    p.tarea(
        {
            "type": "system",
            "subtype": "task_notification",
            "tool_use_id": "a1",
            "status": "completed",
            "summary": aviso,
        }
    )
    assert "summary" not in p.lista()[0]["agent"]


def test_hand_back_fuera_de_un_subagente_es_una_herramienta_normal() -> None:
    p = Pasos(CWD)
    ev = p.herramienta({"id": "h1", "name": "SubagentHandback", "input": {"message": "x"}})
    assert [e["type"] for e in ev] == ["tool"]


def test_aviso_de_lanzamiento_en_segundo_plano_no_es_el_informe() -> None:
    # La tarjeta enseñaba «Async agent launched» en vez del resumen final.
    p = Pasos(CWD)
    _agente(p, run_in_background=True)
    (ev,) = p.resultado(
        {"tool_use_id": "a1", "content": "Async agent launched successfully. agentId: k1"},
        {"status": "async_launched", "agentId": "k1"},
    )
    assert ev["output"] == "" and ev["agent"]["status"] == "async_launched"
    assert p.lista()[0]["output"] == ""


def test_informe_del_subagente_cuenta_en_el_tope_y_no_se_guarda_dos_veces(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hilo, "BYTES_MAX", 5000)
    p = Pasos(CWD)
    for i in range(10):
        tid = f"a{i}"
        _agente(p, tid)
        p.herramienta(
            {"id": f"h{i}", "name": "SubagentHandback", "input": {"message": "ñ" * 2000}},
            parent=tid,
        )
        p.resultado({"tool_use_id": tid, "content": "delivered"}, {"status": "completed"})
    guardado = json.dumps(p.lista(), ensure_ascii=False).encode()
    assert len(guardado) < 5000 + 2000  # el tope, más el aviso y las claves
    con_informe = [s for s in p.lista() if s.get("agent", {}).get("report")]
    assert con_informe and all(s.get("output") == "" for s in con_informe)


def test_con_el_historial_lleno_el_directo_sigue_trayendo_el_informe(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(hilo, "BYTES_MAX", 300)
    p = Pasos(CWD)
    _agente(p)
    ev = p.herramienta(
        {"id": "h1", "name": "SubagentHandback", "input": {"message": "x" * 1000}}, parent="a1"
    )
    assert ev[-1]["agent"]["report"] == "x" * 1000
    assert "report" not in p.lista()[0]["agent"]


# --- preguntas con botones -------------------------------------------------------

PREGUNTAR = "mcp__bandeja__preguntar"


def _entrada_pregunta(**cambios: Any) -> dict[str, Any]:
    q: dict[str, Any] = {
        "question": " ¿Qué color? ",
        "header": "Color",
        "multiSelect": False,
        "options": [
            {"label": "Azul (Recomendada)", "description": "Confianza"},
            {"label": "Verde", "description": "Crecimiento"},
        ],
    }
    q.update(cambios)
    return {"questions": [q]}


def test_pregunta_valida_lleva_sus_datos_estructurados_en_evento_y_paso() -> None:
    p = Pasos(CWD)
    (ev,) = p.herramienta(
        {"type": "tool_use", "id": "q1", "name": PREGUNTAR, "input": _entrada_pregunta()}
    )
    assert ev["pregunta"][0]["question"] == "¿Qué color?"  # normalizada
    assert ev["pregunta"][0]["options"][0]["label"] == "Azul (Recomendada)"
    assert ev["summary"] == "¿Qué color?"
    p.resultado({"tool_use_id": "q1", "content": "Pregunta enviada al usuario en la bandeja."})
    (paso,) = p.lista()
    assert paso["pregunta"] == ev["pregunta"] and paso["id"] == "q1"
    assert p.ultima_pregunta() == "q1"


def test_pregunta_invalida_o_de_un_subagente_es_una_fila_normal() -> None:
    p = Pasos(CWD)
    (ev,) = p.herramienta(
        {"id": "q1", "name": PREGUNTAR, "input": _entrada_pregunta(header="x" * 20)}
    )
    assert "pregunta" not in ev
    (ev,) = p.herramienta({"id": "q2", "name": PREGUNTAR, "input": _entrada_pregunta()}, "agente-1")
    assert "pregunta" not in ev
    (ev,) = p.herramienta(
        {"id": "q3", "name": "mcp__otro__preguntar", "input": _entrada_pregunta()}
    )
    assert "pregunta" not in ev
    assert p.ultima_pregunta() is None


def test_ultima_pregunta_es_la_ultima_del_hilo() -> None:
    p = Pasos(CWD)
    for n in (1, 2):
        p.herramienta({"id": f"q{n}", "name": PREGUNTAR, "input": _entrada_pregunta()})
    assert p.ultima_pregunta() == "q2"


def test_mensajes_conservan_a_que_pregunta_contesta_un_mensaje() -> None:
    docs: list[Doc] = [
        {
            "id": "r1",
            "version": 1,
            "data": {
                "session": "s",
                "status": "done",
                "prompt": "elige",
                "createdAt": "2026-11-20T10:00:00Z",
                "steps": [{"type": "tool", "id": "q1", "name": PREGUNTAR, "pregunta": []}],
            },
        },
        {
            "id": "r2",
            "version": 1,
            "data": {
                "session": "s",
                "status": "done",
                "prompt": "Respuestas del usuario:\n- Color: Azul",
                "createdAt": "2026-11-20T10:05:00Z",
                "respondeA": "q1",
                "respuestas": [{"header": "Color", "elegidas": ["Azul"], "nota": ""}],
            },
        },
    ]
    r1, r2 = mensajes(docs)
    assert r1["respondeA"] is None and r1["respuestas"] is None
    assert r2["respondeA"] == "q1"
    assert r2["respuestas"] == [{"header": "Color", "elegidas": ["Azul"], "nota": ""}]


# --- Subagentes activos y tareas en segundo plano --------------------------------


def test_activos_cuenta_los_subagentes_en_marcha_a_cualquier_profundidad() -> None:
    p = Pasos(CWD)
    assert p.activos() == 0
    _agente(p, "a1")
    _agente(p, "a2", run_in_background=True)
    p.herramienta({"id": "a3", "name": "Agent", "input": {"description": "Nieto"}}, parent="a1")
    p.herramienta({"id": "b1", "name": "Bash", "input": {"command": "ls"}})
    assert p.activos() == 3
    p.resultado({"tool_use_id": "a2", "content": "x"}, {"status": "async_launched"})
    assert p.activos() == 3  # lanzado en segundo plano sigue en marcha
    p.resultado({"tool_use_id": "a3", "content": "hecho"})
    p.resultado({"tool_use_id": "a1", "content": "", "is_error": True})
    assert p.activos() == 1
    p.tarea(
        {
            "type": "system",
            "subtype": "task_notification",
            "task_id": "k2",
            "tool_use_id": "a2",
            "status": "completed",
        }
    )
    assert p.activos() == 0


def _tarea(p: Pasos, **ev: Any) -> list[dict[str, Any]]:
    return p.tarea({"type": "system", "task_id": "t1", "tool_use_id": "b1", **ev})


def test_bash_en_segundo_plano_sale_como_tarea_y_se_cierra() -> None:
    p = Pasos(CWD)
    (ev,) = _tarea(
        p,
        subtype="task_started",
        task_type="local_bash",
        is_backgrounded=True,
        description="Servidor de prueba",
    )
    assert ev["type"] == "fondo" and ev["id"] == "t1"
    t = ev["tarea"]
    assert (t["kind"], t["description"], t["status"]) == (
        "local_bash",
        "Servidor de prueba",
        "running",
    )
    assert p.lista()[0]["type"] == "fondo"
    assert p.activos() == 0  # una tarea no es un subagente
    (fin,) = _tarea(p, subtype="task_notification", status="completed")
    assert fin["tarea"]["status"] == "completed"
    assert p.lista()[0]["status"] == "completed"


def test_bash_en_primer_plano_no_sale_salvo_si_pasa_a_segundo_plano() -> None:
    p = Pasos(CWD)
    assert _tarea(p, subtype="task_started", task_type="local_bash", description="ls") == []
    assert _tarea(p, subtype="task_notification", status="completed") == []
    assert p.lista() == []
    p2 = Pasos(CWD)
    _tarea(p2, subtype="task_started", task_type="local_bash", description="tests largos")
    (ev,) = _tarea(p2, subtype="task_updated", patch={"is_backgrounded": True})
    assert ev["tarea"]["description"] == "tests largos"


def test_monitor_y_otras_tareas_salen_aunque_no_digan_segundo_plano() -> None:
    p = Pasos(CWD)
    (ev,) = _tarea(p, subtype="task_started", task_type="monitor", description="live updates")
    assert ev["tarea"]["kind"] == "monitor"
    (upd,) = p.tarea(
        {
            "type": "system",
            "subtype": "task_updated",
            "task_id": "t1",
            "patch": {"status": "stopped", "end_time": 0},
        }
    )
    assert upd["tarea"]["status"] == "stopped" and "ms" not in upd["tarea"]


def test_task_started_de_un_subagente_sin_su_agent_no_es_una_tarea() -> None:
    p = Pasos(CWD)
    assert _tarea(p, subtype="task_started", task_type="local_agent", description="x") == []


def test_duracion_de_la_tarea_con_hora_de_fin_real_y_sin_ella_si_es_anterior() -> None:
    p = Pasos(CWD)
    _tarea(p, subtype="task_started", task_type="monitor", description="vigila")
    inicio = hilo.datetime.fromisoformat(p.lista()[0]["startedAt"].replace("Z", "+00:00"))
    fin_ms = inicio.timestamp() * 1000 + 90_000
    (ev,) = _tarea(p, subtype="task_updated", patch={"status": "completed", "end_time": fin_ms})
    assert ev["tarea"]["ms"] == 90_000
    p2 = Pasos(CWD)  # al releer un log viejo, el fin es anterior al «inicio» de la relectura
    _tarea(p2, subtype="task_started", task_type="monitor", description="vigila")
    (ev2,) = _tarea(p2, subtype="task_updated", patch={"status": "completed", "end_time": 1000})
    assert "ms" not in ev2["tarea"]


def test_bash_de_primer_plano_acabado_no_se_guarda() -> None:
    p = Pasos(CWD)
    _tarea(p, subtype="task_started", task_type="local_bash", description="ls")
    _tarea(p, subtype="task_notification", status="completed")
    assert p._otras == {}


# --- visuales --------------------------------------------------------------------

MOSTRAR = "mcp__bandeja__mostrar"
VID = "0123456789abcdef0123456789abcdef"


def _respuesta_visual(vid: str = VID, extra: str = "") -> list[dict[str, str]]:
    texto = f"Mostrado al usuario en la bandeja (visual {vid}): lo ve…{extra}"
    return [{"type": "text", "text": texto}]


def test_mostrar_es_una_tarjeta_visual_en_evento_y_paso() -> None:
    p = Pasos(CWD)
    entrada_ = {"ruta": "/tmp/c.png", "titulo": " Portada ", "nota": "el logo"}
    (ev,) = p.herramienta({"id": "v1", "name": MOSTRAR, "input": entrada_})
    assert ev["visual"] == {
        "clase": "imagen",
        "titulo": "Portada",
        "nota": "el logo",
        "autor": SIN_AUTOR,
    }
    assert ev["summary"] == "Portada"
    (res,) = p.resultado({"tool_use_id": "v1", "content": _respuesta_visual()})
    assert res["visual"] == {
        "clase": "imagen",
        "titulo": "Portada",
        "nota": "el logo",
        "autor": SIN_AUTOR,
        "id": VID,
    }
    (paso,) = p.lista()
    assert paso["visual"] == res["visual"]  # queda en el historial guardado


def test_mostrar_una_url_no_necesita_id() -> None:
    p = Pasos(CWD)
    p.herramienta({"id": "v1", "name": MOSTRAR, "input": {"url": "https://a.b/c", "titulo": "X"}})
    (res,) = p.resultado({"tool_use_id": "v1", "content": "Enlace enviado al usuario"})
    assert res["visual"] == {
        "clase": "url",
        "titulo": "X",
        "nota": "",
        "url": "https://a.b/c",
        "autor": SIN_AUTOR,
    }


def test_mostrar_que_llega_tras_un_corte_va_al_run_en_curso() -> None:
    """El usuario escribe a mitad de un `mostrar`; el run se corta y el resultado llega ya
    en el siguiente. La tarjeta no se pierde: el run en curso la lleva."""
    p = Pasos(CWD)
    p.herramienta({"id": "v1", "name": MOSTRAR, "input": {"ruta": "/tmp/c.png", "titulo": "Logo"}})
    p.cortar()
    assert p.lista() == []
    (res,) = p.resultado({"tool_use_id": "v1", "content": _respuesta_visual()})
    assert res["visual"]["id"] == VID
    (paso,) = p.lista()
    assert paso["visual"]["id"] == VID and paso["name"] == MOSTRAR
    assert paso["output"].startswith("Mostrado al usuario")


def test_mostrar_sin_corte_no_se_duplica_y_una_url_tampoco() -> None:
    p = Pasos(CWD)
    p.herramienta({"id": "v1", "name": MOSTRAR, "input": {"ruta": "/tmp/c.png", "titulo": "Logo"}})
    p.resultado({"tool_use_id": "v1", "content": _respuesta_visual()})
    assert len(p.lista()) == 1
    p.herramienta({"id": "v2", "name": MOSTRAR, "input": {"url": "https://a.b/c", "titulo": "X"}})
    p.cortar()
    p.resultado({"tool_use_id": "v2", "content": "Enlace enviado al usuario"})
    assert p.lista() == []  # el enlace ya estaba entero en el run cortado


def test_mostrar_con_error_tras_un_corte_no_añade_nada() -> None:
    p = Pasos(CWD)
    p.herramienta({"id": "v1", "name": MOSTRAR, "input": {"ruta": "/tmp/c.png", "titulo": "Logo"}})
    p.cortar()
    p.resultado({"tool_use_id": "v1", "content": "No se pudo mostrar", "is_error": True})
    assert p.lista() == []


def test_mostrar_con_error_o_sin_id_no_trae_visual() -> None:
    p = Pasos(CWD)
    p.herramienta({"id": "v1", "name": MOSTRAR, "input": {"ruta": "/x.png", "titulo": "X"}})
    (res,) = p.resultado({"tool_use_id": "v1", "content": "No se pudo mostrar", "is_error": True})
    assert "visual" not in res
    p.herramienta({"id": "v2", "name": MOSTRAR, "input": {"ruta": "/x.png", "titulo": "X"}})
    (res,) = p.resultado({"tool_use_id": "v2", "content": "(visual ../../etc/passwd)"})
    assert "visual" not in res
    assert all("id" not in (paso.get("visual") or {}) for paso in p.lista())


def test_mostrar_con_entrada_invalida_es_una_fila_normal() -> None:
    p = Pasos(CWD)
    (ev,) = p.herramienta(
        {"id": "v1", "name": MOSTRAR, "input": {"url": "javascript:alert(1)", "titulo": "X"}}
    )
    assert "visual" not in ev
    (ev,) = p.herramienta(
        {"id": "v2", "name": "mcp__otro__mostrar", "input": {"ruta": "/a.png", "titulo": "X"}}
    )
    assert "visual" not in ev


def test_mostrar_desde_un_subagente_tambien_se_ve() -> None:
    p = Pasos(CWD)
    _agente(p)
    (ev,) = p.herramienta(
        {"id": "v1", "name": MOSTRAR, "input": {"ruta": "/tmp/d.html", "titulo": "Demo"}},
        parent="a1",
    )
    assert ev["visual"]["clase"] == "html" and ev["parent"] == "a1"
    (res,) = p.resultado({"tool_use_id": "v1", "content": _respuesta_visual()})
    assert res["visual"]["id"] == VID


# --- imágenes concepto y preguntas con imagen ------------------------------------------

IMAGINAR = "mcp__bandeja__imaginar"
VID2 = "fedcba9876543210fedcba9876543210"


def _entrada_imaginar(**cambios: Any) -> dict[str, Any]:
    return {"prompt": "casa junto al lago", "titulo": "Casa", "n": 2, **cambios}


def test_imaginar_saca_una_tarjeta_por_imagen() -> None:
    p = Pasos(CWD)
    (ev,) = p.herramienta({"id": "i1", "name": IMAGINAR, "input": _entrada_imaginar()})
    assert ev["visuales"] == [
        {"clase": "imagen", "titulo": "Casa (1/2)", "nota": "", "autor": SIN_AUTOR},
        {"clase": "imagen", "titulo": "Casa (2/2)", "nota": "", "autor": SIN_AUTOR},
    ]
    assert ev["summary"] == "Casa"
    texto = f"1. (visual {VID}) /tmp/a-1.png\n2. (visual {VID2}) /tmp/a-2.png"
    (res,) = p.resultado({"tool_use_id": "i1", "content": [{"type": "text", "text": texto}]})
    assert [v["id"] for v in res["visuales"]] == [VID, VID2]
    (paso,) = p.lista()
    assert paso["visuales"] == res["visuales"]  # queda en el historial guardado
    assert ev["visuales"][0].get("id") is None  # el evento ya emitido no cambia


def test_imaginar_con_menos_imagenes_que_las_pedidas_no_pinta_fallos_de_mas() -> None:
    # `n` es un máximo para el proveedor. Si da 2 de 3, salen 2 tarjetas
    # numeradas sobre 2, también en el historial guardado.
    p = Pasos(CWD)
    p.herramienta({"id": "i1", "name": IMAGINAR, "input": _entrada_imaginar(n=3)})
    texto = f"1. (visual {VID}) /tmp/a-1.png\n2. (visual {VID2}) /tmp/a-2.png"
    (res,) = p.resultado({"tool_use_id": "i1", "content": [{"type": "text", "text": texto}]})
    assert [(v["id"], v["titulo"]) for v in res["visuales"]] == [
        (VID, "Casa (1/2)"),
        (VID2, "Casa (2/2)"),
    ]
    (paso,) = p.lista()
    assert paso["visuales"] == res["visuales"]
    p2 = Pasos(CWD)
    p2.herramienta({"id": "i2", "name": IMAGINAR, "input": _entrada_imaginar(n=3)})
    uno = f"1. (visual {VID}) /tmp/a-1.png"
    (res,) = p2.resultado({"tool_use_id": "i2", "content": [{"type": "text", "text": uno}]})
    assert [v["titulo"] for v in res["visuales"]] == ["Casa"]


def test_imaginar_con_prompts_una_tarjeta_por_direccion_con_sus_segundos() -> None:
    # 3 direcciones en una llamada; cada tarjeta dice cuánto tardó su imagen.
    p = Pasos(CWD)
    entrada = {"prompts": ["piedra", "pergamino", "terminal"], "titulo": "Diálogo"}
    (ev,) = p.herramienta({"id": "i1", "name": IMAGINAR, "input": entrada})
    assert [v["titulo"] for v in ev["visuales"]] == [
        "Diálogo (1/3)",
        "Diálogo (2/3)",
        "Diálogo (3/3)",
    ]
    vid3 = "c" * 32
    texto = (
        "3 imágenes en 14 s con falso (bandas), calidad media, unos 0.00 USD.\n"
        f"1. (visual {VID}) /tmp/a-1.png · 12 s\n"
        f"2. (visual {VID2}) /tmp/b-1.png · 14 s\n"
        f"3. (visual {vid3}) /tmp/c-1.png · 9 s"
    )
    (res,) = p.resultado({"tool_use_id": "i1", "content": [{"type": "text", "text": texto}]})
    assert [(v["id"], v["nota"]) for v in res["visuales"]] == [
        (VID, "En 12 s"),
        (VID2, "En 14 s"),
        (vid3, "En 9 s"),
    ]


def test_imaginar_con_prompts_y_una_caida_numera_por_direccion() -> None:
    # Si falla la 2, la tarjeta de la 3 sigue siendo la «(3/3)».
    p = Pasos(CWD)
    entrada = {"prompts": ["a", "b", "c"], "titulo": "Diálogo"}
    p.herramienta({"id": "i1", "name": IMAGINAR, "input": entrada})
    texto = (
        "2 imágenes (2 de 3 pedidas) en 9 s con falso (bandas), calidad media, unos 0.00 USD.\n"
        f"1. (visual {VID}) /tmp/a-1.png · 9 s\n"
        f"3. (visual {VID2}) /tmp/c-1.png · 8 s\n"
        "No salió: la dirección 2 (contenido rechazado)"
    )
    (res,) = p.resultado({"tool_use_id": "i1", "content": [{"type": "text", "text": texto}]})
    assert [(v["id"], v["titulo"], v["nota"]) for v in res["visuales"]] == [
        (VID, "Diálogo (1/3)", "En 9 s"),
        (VID2, "Diálogo (3/3)", "En 8 s"),
    ]
    (paso,) = p.lista()
    assert paso["visuales"] == res["visuales"]


def test_imaginar_una_sola_no_numera_el_titulo() -> None:
    p = Pasos(CWD)
    (ev,) = p.herramienta({"id": "i1", "name": IMAGINAR, "input": _entrada_imaginar(n=1)})
    assert ev["visuales"] == [{"clase": "imagen", "titulo": "Casa", "nota": "", "autor": SIN_AUTOR}]


def test_imaginar_con_error_no_trae_ids_y_la_invalida_es_una_fila() -> None:
    p = Pasos(CWD)
    p.herramienta({"id": "i1", "name": IMAGINAR, "input": _entrada_imaginar()})
    (res,) = p.resultado({"tool_use_id": "i1", "content": "Tope alcanzado", "is_error": True})
    assert "visuales" not in res
    (ev,) = p.herramienta({"id": "i2", "name": IMAGINAR, "input": _entrada_imaginar(n=9)})
    assert "visuales" not in ev


def _con_imagenes() -> dict[str, Any]:
    e = _entrada_pregunta()
    e["questions"][0]["options"][0]["image"] = "/tmp/azul.png"
    e["questions"][0]["options"][1]["image"] = "/tmp/rojo.png"
    return e


def test_pregunta_con_imagen_no_ensena_la_ruta_y_recibe_los_ids() -> None:
    p = Pasos(CWD)
    (ev,) = p.herramienta({"id": "q1", "name": PREGUNTAR, "input": _con_imagenes()})
    ops = ev["pregunta"][0]["options"]
    assert all("image" not in o and o["imagen"] is None for o in ops)
    texto = f"Pregunta enviada… Imágenes: [1.1] (visual {VID}); [1.2] (visual {VID2})"
    (res,) = p.resultado({"tool_use_id": "q1", "content": texto})
    assert [o["imagen"] for o in res["pregunta"][0]["options"]] == [VID, VID2]
    (paso,) = p.lista()
    assert paso["pregunta"] == res["pregunta"]  # la bandeja y el historial las ven
    assert ev["pregunta"][0]["options"][0]["imagen"] is None


def test_pregunta_sin_imagen_sigue_igual() -> None:
    p = Pasos(CWD)
    (ev,) = p.herramienta({"id": "q1", "name": PREGUNTAR, "input": _entrada_pregunta()})
    assert all("imagen" not in o for o in ev["pregunta"][0]["options"])
    (res,) = p.resultado({"tool_use_id": "q1", "content": "Pregunta enviada al usuario"})
    assert "pregunta" not in res


def test_pregunta_con_imagen_que_falla_deja_de_ser_tarjeta() -> None:
    p = Pasos(CWD)
    p.herramienta({"id": "q1", "name": PREGUNTAR, "input": _con_imagenes()})
    (res,) = p.resultado(
        {"tool_use_id": "q1", "content": "Pregunta inválida: imagen…", "is_error": True}
    )
    assert res["preguntaFallida"] is True
    assert p.ultima_pregunta() is None
    assert "pregunta" not in p.lista()[0]


# --- Quién produjo lo que se enseña y la nota que Claude pide ---------------------------


def _etiqueta(valor: str | None) -> str:
    """Etiqueta de persona de prueba: `equipo-cpo` o `plugin:cto` → `CPO`/`CTO`; el resto, «Claude»."""
    ultimo = (valor or "").replace(":", "-").rsplit("-", 1)[-1]
    return ultimo.upper() if ultimo in {"cpo", "cto", "cmo", "cos"} else "Claude"


def test_el_autor_de_una_tarjeta_sale_de_la_sesion_y_de_la_skill_cargada() -> None:
    p = Pasos(CWD, "equipo-cpo", _etiqueta)
    p.herramienta({"id": "s1", "name": "Skill", "input": {"skill": "plugin:diseno"}})
    (ev,) = p.herramienta(
        {"id": "v1", "name": MOSTRAR, "input": {"ruta": "/tmp/c.png", "titulo": "Logo"}}
    )
    assert ev["visual"]["autor"] == {"persona": "CPO", "skill": "diseno"}


def test_el_autor_de_lo_que_ensena_un_subagente_es_el_del_subagente() -> None:
    p = Pasos(CWD, "equipo-cos", _etiqueta)
    p.herramienta({"id": "a1", "name": "Agent", "input": {"subagent_type": "plugin:cto"}})
    p.herramienta({"id": "s1", "name": "Skill", "input": {"skill": "turno"}}, parent="a1")
    (ev,) = p.herramienta(
        {"id": "v1", "name": MOSTRAR, "input": {"ruta": "/tmp/c.png", "titulo": "Logo"}},
        parent="a1",
    )
    assert ev["visual"]["autor"] == {"persona": "CTO", "skill": "turno"}
    # un subagente genérico no inventa persona: vale la de la sesión
    p.herramienta({"id": "a2", "name": "Agent", "input": {"subagent_type": "general-purpose"}})
    (ev2,) = p.herramienta(
        {"id": "v2", "name": MOSTRAR, "input": {"ruta": "/tmp/d.png", "titulo": "Otro"}},
        parent="a2",
    )
    assert ev2["visual"]["autor"] == {"persona": "COS", "skill": None}


def test_imaginar_lleva_el_autor_en_cada_imagen() -> None:
    p = Pasos(CWD, "equipo-cmo", _etiqueta)
    (ev,) = p.herramienta({"id": "i1", "name": IMAGINAR, "input": _entrada_imaginar()})
    assert {f["autor"]["persona"] for f in ev["visuales"]} == {"CMO"}


def test_la_nota_pedida_solo_sale_si_la_herramienta_la_acepto() -> None:
    p = Pasos(CWD)
    p.herramienta({"id": "v1", "name": MOSTRAR, "input": {"ruta": "/tmp/c.png", "titulo": "A"}})
    (res,) = p.resultado(
        {
            "tool_use_id": "v1",
            "content": _respuesta_visual(extra="\nNota pedida al usuario: formato nuevo"),
        }
    )
    assert res["visual"]["pideNota"] == "formato nuevo"
    p.herramienta(
        {
            "id": "v2",
            "name": MOSTRAR,
            "input": {"ruta": "/tmp/c.png", "titulo": "B", "pedir_nota": "quiero saber"},
        }
    )
    (res2,) = p.resultado(
        {
            "tool_use_id": "v2",
            "content": _respuesta_visual(
                extra="\nNo se pidió la nota: ya pediste. Se ha enseñado igual."
            ),
        }
    )
    assert "pideNota" not in res2["visual"]


def test_el_historial_lleva_el_autor_de_cada_turno() -> None:
    pasos = [
        {"type": "tool", "name": "Skill", "summary": "plugin:diseno", "parent": None},
        {"type": "text", "text": "hecho"},
    ]
    run = {"id": "r1", "version": 1, "data": {"status": "done", "steps": pasos}}
    (turno,) = mensajes([run], persona="equipo-cpo", etiqueta=_etiqueta)
    assert turno["autor"] == {"persona": "CPO", "skill": "diseno"}
    (sin,) = mensajes([{"id": "r2", "version": 1, "data": {"status": "done"}}])
    assert sin["autor"] == {"persona": "Claude", "skill": None}


# --- pregunta escrita en texto plano: también va al mazo ---------------------------------------


def _con_texto(texto: str) -> Pasos:
    p = Pasos(CWD)
    p.texto(texto)
    return p


def test_pregunta_en_texto_plano_se_vuelve_tarjeta_con_respuestas() -> None:
    p = _con_texto("Tarea creada.\n\nLa tarea está lista. ¿Arranco ya o no?")
    assert p.pregunta_en_texto("r1") == "texto-r1"
    assert p.ultima_pregunta() == "texto-r1"
    paso = p.lista()[-1]
    q = paso["pregunta"][0]
    assert q["question"] == "La tarea está lista. ¿Arranco ya o no?" and "informativo" not in q
    assert [o["label"] for o in q["options"]] == ["Sí", "No"]
    assert paso["enTexto"] is True


@pytest.mark.parametrize(
    ("texto", "respuestas"),
    [
        ("¿Empiezo con el script de exportación y la limpieza?", ["Sí", "No"]),
        ("¿Quieres que la redacte y abra las tareas?", ["Sí", "No"]),
        ("¿Quieres que mire qué tamaños tienen los modelos?", ["Sí", "No"]),
        ("Done. Should I deploy it?", ["Sí", "No"]),
        (
            "¿Quieres que monte el test o que primero mire el repo?",
            ["Lo que recomiendes", "Ahora no"],
        ),
        ("¿Qué nombre le pongo al proyecto?", ["Lo que recomiendes", "Ahora no"]),
        ("¿Con cuál de los dos sigo?", ["Lo que recomiendes", "Ahora no"]),
        ("All set. Which one do you prefer?", ["Lo que recomiendes", "Ahora no"]),
    ],
)
def test_las_respuestas_contestan_a_la_pregunta(texto: str, respuestas: list[str]) -> None:
    p = _con_texto(texto)
    p.pregunta_en_texto("r1")
    opciones = p.lista()[-1]["pregunta"][0]["options"]
    assert [o["label"] for o in opciones] == respuestas
    assert all(o["description"] for o in opciones)


@pytest.mark.parametrize(
    "texto",
    [
        "Hecho. Todo desplegado.",  # sin pregunta
        "?",  # sin pregunta real
        "¿Arranco ya?\n\nListo, lo he arrancado yo.",  # la pregunta no es lo último
        "",
    ],
)
def test_sin_pregunta_al_final_no_se_crea_tarjeta(texto: str) -> None:
    p = _con_texto(texto)
    assert p.pregunta_en_texto("r1") is None
    assert p.ultima_pregunta() is None


def test_pregunta_en_texto_no_pisa_una_pregunta_con_botones() -> None:
    p = Pasos(CWD)
    p.herramienta({"id": "q1", "name": PREGUNTAR, "input": _entrada_pregunta()})
    p.texto("¿Quieres que siga con lo demás?")
    assert p.pregunta_en_texto("r1") is None
    assert p.ultima_pregunta() == "q1"


@pytest.mark.parametrize(
    ("texto", "titulo"),
    [
        ("Plan listo.\n\n¿Lo lanzo?", "¿Lo lanzo?"),
        ("Todo preparado. ¿Procedo?", "Todo preparado. ¿Procedo?"),
        ("Hecho.\n\n¿Sigo?", "¿Sigo?"),
        (
            "Aviso largo. ¿Arranco ya con la tarea de la bandeja?",
            "¿Arranco ya con la tarea de la bandeja?",
        ),
    ],
)
def test_pregunta_corta_en_texto_tambien_es_tarjeta(texto: str, titulo: str) -> None:
    p = _con_texto(texto)
    assert p.pregunta_en_texto("r1") == "texto-r1"
    assert p.lista()[-1]["pregunta"][0]["question"] == titulo


@pytest.mark.parametrize(
    "texto",
    ["Respondo a tu duda «¿por qué falla el build en CI?»", "Arreglado el bug (¿era el caché?)"],
)
def test_pregunta_citada_o_entre_parentesis_no_es_tarjeta(texto: str) -> None:
    assert _con_texto(texto).pregunta_en_texto("r1") is None


def test_pregunta_en_texto_no_actua_si_el_turno_enseno_imagenes() -> None:
    p = Pasos(CWD)
    p.herramienta({"id": "m1", "name": MOSTRAR, "input": {"ruta": "/tmp/a.png", "titulo": "Logo"}})
    p.texto("Aquí tienes. ¿Cuál te gusta más?")
    assert p.lista()[0].get("visual")
    assert p.pregunta_en_texto("r1") is None


def test_pregunta_en_texto_si_el_turno_solo_enseno_pruebas() -> None:
    p = Pasos(CWD)
    entrada = {"ruta": "/tmp/a.png", "titulo": "Logo", "para": "prueba"}
    p.herramienta({"id": "m1", "name": MOSTRAR, "input": entrada})
    p.texto("Ya está en producción. ¿Lo dejo así?")
    assert p.lista()[0]["visual"]["para"] == "prueba"
    assert p.pregunta_en_texto("r1") == "texto-r1"


def test_pregunta_en_texto_con_negrita_sin_asteriscos_en_el_titulo() -> None:
    p = _con_texto("Listo.\n\n**¿Sigo con la tarea de la bandeja?**")
    p.pregunta_en_texto("r1")
    assert p.lista()[-1]["pregunta"][0]["question"] == "¿Sigo con la tarea de la bandeja?"


def test_un_mostrar_rechazado_ni_llega_al_feed_ni_tapa_la_pregunta_en_texto() -> None:
    p = Pasos(CWD)
    entrada_ = {"url": "https://example.com", "titulo": "ABC-12 r2", "para": "mirar"}
    p.herramienta({"id": "m1", "name": MOSTRAR, "input": entrada_})
    p.resultado({"tool_use_id": "m1", "content": "`titulo` lleva un código", "is_error": True})
    p.texto("Ya está en producción. ¿Lo dejo así?")
    assert bandeja.fichas_de_run("r1", {"steps": p.lista()}) == []
    assert p.pregunta_en_texto("r1") == "texto-r1"
