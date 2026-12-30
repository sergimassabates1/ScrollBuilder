#!/usr/bin/env python3
"""`claude` falso para los tests del núcleo: apunta su argv y emite stream-json de un guion.

Variables: FAKE_CLAUDE_ARGV (fichero donde añade una línea JSON con argv, cwd y env útil),
FAKE_CLAUDE_SLEEP (segundos antes de terminar), FAKE_CLAUDE_FAIL=1 (resultado con error),
FAKE_CLAUDE_HANG=1 (no termina nunca), FAKE_CLAUDE_USO=<0-1> (emite un rate_limit_event con ese
uso de la ventana semanal), FAKE_CLAUDE_TERM_RESULT=1 (al recibir SIGTERM emite un result con
error, como podría hacer `claude` al pararlo), FAKE_CLAUDE_CONTEXTO=<tokens> (un mensaje del hilo
principal con ese uso de contexto y otro de un subagente, que no cuenta). Con «/compact» por stdin
emite solo la compactación, FAKE_CLAUDE_AGENT=1 (lanza un subagente con sus
eventos task_* y su informe en tool_use_result, como Claude Code 2026-11), FAKE_CLAUDE_PREGUNTA=1
(llama a mcp__bandeja__preguntar con una pregunta válida si el prompt dice «elige»; con N, N veces:
toolu_q1…N; FAKE_CLAUDE_PREGUNTA_ID cambia el «toolu_q»), FAKE_CLAUDE_RESULTADO=<texto> (el `result` final en vez de «Hola»), FAKE_CLAUDE_SILENCIO=1
(empieza el turno y se queda callado sin dar `result`: una sesión colgada), FAKE_CLAUDE_API_ERROR=<texto>
(el `result` es un error de la API, como los de los logs reales: subtype `success` con is_error),
FAKE_CLAUDE_LIMITE=<tipo>[:<epoch>] (límite de uso como el de `claude` 2.1.358: `rate_limit_event`
rechazado y `result` con `api_error: usage_limit_reached`),
FAKE_CLAUDE_FONDO=comando|subagente (antes del `result` anuncia una tarea de fondo viva y, tras él,
no termina nunca; con FAKE_CLAUDE_SILENCIO la anuncia y se queda callado sin `result`),
FAKE_CLAUDE_FONDO_DESC=<texto> (el texto del comando de fondo), FAKE_CLAUDE_FINAL=<texto>
(un último párrafo de texto en el hilo, antes del `result`), FAKE_CLAUDE_VERSION=<x.y.z> (la versión
que dice el init), FAKE_CLAUDE_COMPACTANDO=1 (empieza compactando), FAKE_CLAUDE_MUESTRA=<id>
(enseña con mcp__bandeja__mostrar un dibujo con ese id de visual).

Con `--input-format stream-json` habla como `claude`: lee el primer mensaje por stdin, lo
repite (`--replay-user-messages`) y, tras el último `result`, atiende cada mensaje que llegue con
otro turno hasta que se cierra stdin. FAKE_CLAUDE_ESPERA_MENSAJE=<s> espera ese rato, entre
herramientas, un mensaje nuevo y lo contesta dentro del mismo turno; FAKE_CLAUDE_IGNORA_STDIN=1
sale tras el primer `result` sin leer lo que quede; FAKE_CLAUDE_SLEEP_TURNO=<s> tarda eso en
cada turno de después.
"""

import json
import os
import select
import signal
import sys
import time
from pathlib import Path

EN_VIVO = "--input-format" in sys.argv and "stream-json" in sys.argv
_buf = b""


def _linea(espera: float | None) -> str | None:
    """La siguiente línea de stdin; None si se cierra o si en `espera` segundos no llega."""
    global _buf
    while b"\n" not in _buf:
        if espera is not None and not select.select([0], [], [], espera)[0]:
            return None
        trozo = os.read(0, 65536)
        if not trozo:
            linea, _buf = _buf, b""
            return linea.decode() or None
        _buf += trozo
    linea, _buf = _buf.split(b"\n", 1)
    return linea.decode()


def _mensaje(linea: str) -> tuple[str, str | None]:
    """Texto y uuid de un mensaje stream-json de stdin."""
    m = json.loads(linea)
    contenido = (m.get("message") or {}).get("content")
    if isinstance(contenido, list):
        contenido = "".join(str(b.get("text") or "") for b in contenido if isinstance(b, dict))
    return str(contenido or ""), m.get("uuid")


if sys.stdin.isatty():
    stdin, uuid0 = "", None
elif EN_VIVO:
    primera = _linea(None)
    stdin, uuid0 = _mensaje(primera) if primera else ("", None)
else:
    stdin, uuid0 = sys.stdin.read(), None
argv_file = os.environ.get("FAKE_CLAUDE_ARGV")
if argv_file:
    with open(argv_file, "a", encoding="utf-8") as f:
        env = {
            k: os.environ.get(k)
            for k in (
                "BANDEJA_DATA_DIR",
                "BANDEJA_DB",
                "ANTHROPIC_API_KEY",
                "BANDEJA_SCOPE",
                "BANDEJA_CONFIG",
                "BANDEJA_SESSION",
                "BANDEJA_COPIA",
                "CLAUDE_CODE_DISABLE_AUTO_MEMORY",
            )
        }
        f.write(
            json.dumps({"argv": sys.argv[1:], "cwd": os.getcwd(), "env": env, "stdin": stdin})
            + "\n"
        )
sid = "?"
for i, a in enumerate(sys.argv):
    if a in ("--session-id", "--resume"):
        sid = sys.argv[i + 1]


def emit(*objs: dict) -> None:
    """Una línea por objeto y todas en una sola escritura: quien lee las ve a la vez."""
    print("\n".join(json.dumps(o) for o in objs), flush=True)


def eco(texto: str, uuid: str | None) -> None:
    """Como `--replay-user-messages`: el mensaje de stdin cuando entra en la conversación."""
    emit(
        {
            "type": "user",
            "message": {"role": "user", "content": texto},
            "session_id": sid,
            "parent_tool_use_id": None,
            "uuid": uuid,
            "isReplay": True,
        }
    )


def decir(texto: str) -> None:
    emit(
        {
            "type": "stream_event",
            "event": {
                "type": "content_block_delta",
                "delta": {"type": "text_delta", "text": texto},
            },
            "session_id": sid,
        }
    )


def turnos_guardados() -> int:
    """Como Claude Code 2.1.354: con `--resume`, el total recupera los turnos anteriores."""
    if "--resume" not in sys.argv or not ACUMULADO.is_file():
        return 0
    return int(ACUMULADO.read_text())


ACUMULADO = Path(os.environ.get("BANDEJA_DB", "/dev/null")).parent / f"fake-claude-{sid}.turnos"
ANTES = turnos_guardados()
# Una copia parada con SIGTERM deja guardado lo heredado aunque no llegue a su `result`.
if "--fork-session" in sys.argv:
    if os.environ.get("FAKE_CLAUDE_IGNORE_TERM"):  # acaba con SIGKILL: no deja nada guardado
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    else:
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))  # como `claude`: sale por su pie
        if "BANDEJA_DB" in os.environ and ACUMULADO.parent.is_dir():
            ACUMULADO.write_text("1")


def uso_acumulado(turnos: int) -> dict:
    """El `modelUsage` de cada `result` suma todo lo de la conversación, como en `claude`."""
    turnos += ANTES + ("--fork-session" in sys.argv)  # una copia hereda lo de su sesión base
    if ACUMULADO.parent.is_dir() and "BANDEJA_DB" in os.environ:
        ACUMULADO.write_text(str(turnos))
    return {
        "claude-sonnet-5-5": {
            "inputTokens": 10 * turnos,
            "outputTokens": 20 * turnos,
            "cacheReadInputTokens": 30 * turnos,
            "cacheCreationInputTokens": 40 * turnos,
            "contextWindow": 200000,
        }
    }


INIT = {"type": "system", "subtype": "init", "session_id": sid, "model": "claude-sonnet-5-5"}
if os.environ.get("FAKE_CLAUDE_VERSION"):
    INIT["claude_code_version"] = os.environ["FAKE_CLAUDE_VERSION"]
emit(INIT)
if os.environ.get("FAKE_CLAUDE_COMPACTANDO"):
    emit({"type": "system", "subtype": "status", "status": "compacting", "session_id": sid})
if EN_VIVO and stdin:
    eco(stdin, uuid0)
turnos = 1
if os.environ.get("FAKE_CLAUDE_PRETURNO"):
    # Como `claude --resume` cuando la sesión anterior dejó subagentes en segundo plano: avisa de
    # que se cortaron, cierra un `result` vacío sin turnos y luego empieza el turno de verdad.
    emit(
        {
            "type": "system",
            "subtype": "task_notification",
            "task_id": "a1",
            "status": "stopped",
            "summary": "Background agent didn't finish before the previous session ended",
            "session_id": sid,
        }
    )
    vacio = {
        "type": "result",
        "subtype": "success",
        "is_error": False,
        "num_turns": 0,
        "result": "",
        "session_id": sid,
    }
    init = {"type": "system", "subtype": "init", "session_id": sid, "model": "claude-sonnet-5-5"}
    modo = os.environ["FAKE_CLAUDE_PRETURNO"]
    if modo == "compacta":  # el turno empieza con una compactación larga que casi no escribe
        estado = {"type": "system", "subtype": "status", "session_id": sid}
        # Sin pausas fuera de la compactación: las pruebas acortan la espera del turno y una pausa
        # de décimas entre dos líneas la supera si el equipo va cargado.
        emit(vacio, {**estado, "status": "compacting"})
        time.sleep(1.5)
        emit({**estado, "status": None}, init)
    else:
        emit(vacio)
        if modo == "solo":
            sys.exit(0)
        if modo == "colgado":
            time.sleep(3600)
        time.sleep(float(modo) if modo.replace(".", "", 1).isdigit() else 0.3)
        emit(init)
if os.environ.get("FAKE_CLAUDE_TERM_RESULT"):

    def _term(*_: object) -> None:
        emit(
            {
                "type": "result",
                "subtype": "error_during_execution",
                "is_error": True,
                "result": "interrumpido",
                "session_id": sid,
            }
        )
        sys.exit(143)

    signal.signal(signal.SIGTERM, _term)
emit(
    {
        "type": "stream_event",
        "event": {
            "type": "message_start",
            "message": {
                "id": "msg_1",
                "model": "claude-sonnet-5-5",
                "usage": {
                    "input_tokens": 5,
                    "output_tokens": 1,
                    "cache_read_input_tokens": 100,
                    "cache_creation_input_tokens": 50,
                },
            },
        },
        "session_id": sid,
    }
)
if stdin.strip() == "/compact":
    emit(
        {
            "type": "system",
            "subtype": "compact_boundary",
            "compact_metadata": {"trigger": "manual", "pre_tokens": 150000, "post_tokens": 4000},
            "session_id": sid,
        }
    )
    emit(
        {"type": "result", "subtype": "success", "is_error": False, "result": "", "session_id": sid}
    )
    sys.exit(0)
if os.environ.get("FAKE_CLAUDE_CONTEXTO"):
    n = int(os.environ["FAKE_CLAUDE_CONTEXTO"])
    for padre, uso in ((None, n), ("toolu_9", 999_999)):
        emit(
            {
                "type": "assistant",
                "message": {
                    "id": f"msg_{padre}",
                    "model": "claude-sonnet-5-5",
                    "content": [{"type": "text", "text": "."}],
                    "usage": {
                        "input_tokens": 2,
                        "cache_read_input_tokens": uso - 12,
                        "cache_creation_input_tokens": 0,
                        "output_tokens": 10,
                    },
                },
                "parent_tool_use_id": padre,
                "session_id": sid,
            }
        )
if os.environ.get("FAKE_CLAUDE_USO_Y_CUELGA"):  # el modelo empieza a contestar y no acaba
    uso_cortado = {
        "input_tokens": 40,
        "output_tokens": 1,
        "cache_read_input_tokens": 900,
        "cache_creation_input_tokens": 60,
    }
    emit(
        {
            "type": "stream_event",
            "event": {
                "type": "message_start",
                "message": {"id": "msg_c", "model": "claude-sonnet-5-5", "usage": uso_cortado},
            },
            "session_id": sid,
        }
    )
    time.sleep(3600)
if os.environ.get("FAKE_CLAUDE_BADLINE"):
    print("123", flush=True)  # stream-json válido pero no es un objeto
if os.environ.get("FAKE_CLAUDE_CHILD"):
    import subprocess

    subprocess.Popen(["sleep", "60"])  # hereda stdout: sin matar el grupo, la tubería no se cierra
    time.sleep(3600)
if os.environ.get("FAKE_CLAUDE_NOLOGIN"):
    emit(
        {
            "type": "result",
            "subtype": "success",
            "is_error": True,
            "result": "Not logged in · Please run /login",
            "session_id": sid,
        }
    )
    sys.exit(1)
if os.environ.get("FAKE_CLAUDE_HANG") or os.environ.get("FAKE_CLAUDE_SILENCIO"):
    if os.environ.get("FAKE_CLAUDE_FONDO"):  # trabajo de fondo vivo y la sesión callada
        emit(
            {
                "type": "system",
                "subtype": "background_tasks_changed",
                "tasks": [
                    {
                        "task_id": "c1",
                        "task_type": "local_agent"
                        if os.environ["FAKE_CLAUDE_FONDO"] == "subagente"
                        else "local_bash",
                        "description": os.environ.get("FAKE_CLAUDE_FONDO_DESC", "trabajo de fondo"),
                    }
                ],
                "session_id": sid,
            }
        )
    time.sleep(3600)
if os.environ.get("FAKE_CLAUDE_USO"):
    emit(
        {
            "type": "rate_limit_event",
            "rate_limit_info": {
                "status": "allowed",
                "resetsAt": 4102444800,
                "rateLimitType": "seven_day",
                "unifiedWindows": {
                    "seven_day": {
                        "utilization": float(os.environ["FAKE_CLAUDE_USO"]),
                        "resetsAt": 4102444800,
                    }
                },
            },
            "session_id": sid,
        }
    )
emit(
    {
        "type": "stream_event",
        "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hola "}},
        "session_id": sid,
    }
)
emit(
    {
        "type": "assistant",
        "message": {
            "content": [
                {
                    "type": "tool_use",
                    "id": "toolu_1",
                    "name": "Bash",
                    "input": {"command": "bandeja tablero get"},
                }
            ]
        },
        "parent_tool_use_id": None,
        "session_id": sid,
    }
)
# Un subagente: su herramienta cuelga de toolu_1 y su texto no debe salir en el hilo principal.
emit(
    {
        "type": "assistant",
        "message": {
            "content": [
                {"type": "tool_use", "id": "toolu_2", "name": "Read", "input": {"file_path": "a"}}
            ]
        },
        "parent_tool_use_id": "toolu_1",
        "session_id": sid,
    }
)
emit(
    {
        "type": "stream_event",
        "event": {
            "type": "content_block_delta",
            "delta": {"type": "text_delta", "text": "texto del subagente"},
        },
        "parent_tool_use_id": "toolu_1",
        "session_id": sid,
    }
)
emit(
    {
        "type": "user",
        "message": {
            "role": "user",
            "content": [
                {
                    "type": "tool_result",
                    "tool_use_id": "toolu_1",
                    "content": [{"type": "text", "text": "T-1 frontier"}],
                    "is_error": False,
                }
            ],
        },
        "parent_tool_use_id": None,
        "session_id": sid,
    }
)
if EN_VIVO and os.environ.get("FAKE_CLAUDE_ESPERA_MENSAJE"):
    # Entre una herramienta y la siguiente, `claude` mete en el turno lo que llegó por stdin.
    linea = _linea(float(os.environ["FAKE_CLAUDE_ESPERA_MENSAJE"]))
    if linea:
        texto, uuid = _mensaje(linea)
        crudo = json.loads(linea)
        if crudo.get("priority") == "now" and crudo.get("origin") == {"kind": "human"}:
            # Como Claude Code 2.1.354 si aún no había escrito nada: corta el turno con un `result`
            # de error y lee el mensaje en otro.
            emit(
                {
                    "type": "result",
                    "subtype": "error_during_execution",
                    "terminal_reason": "aborted_streaming",
                    "is_error": True,
                    "num_turns": 1,
                    "session_id": sid,
                    "modelUsage": uso_acumulado(turnos),
                }
            )
            emit(INIT)
        eco(texto, uuid)
        decir(f"Sobre «{texto}»: entendido. ")
        turnos += 1
if muestra := os.environ.get("FAKE_CLAUDE_MUESTRA"):
    llamada = {
        "type": "tool_use",
        "id": "toolu_v",
        "name": "mcp__bandeja__mostrar",
        "input": {"ruta": "/tmp/a.png", "titulo": "Portada", "para": "mirar", "origen": "dibujo"},
    }
    respuesta = {
        "type": "tool_result",
        "tool_use_id": "toolu_v",
        "content": [{"type": "text", "text": f"Mostrado al usuario (visual {muestra}): lo ve"}],
    }
    for quien, bloque in (("assistant", llamada), ("user", respuesta)):
        emit(
            {
                "type": quien,
                "message": {"role": quien, "content": [bloque]},
                "parent_tool_use_id": None,
                "session_id": sid,
            }
        )
if os.environ.get("FAKE_CLAUDE_PREGUNTA") and "elige" in stdin.lower():
    pregunta = {
        "questions": [
            {
                "question": "¿Qué color?",
                "header": "Color",
                "multiSelect": False,
                "options": [
                    {"label": "Azul (Recomendada)", "description": "Confianza"},
                    {"label": "Verde", "description": "Crecimiento"},
                ],
            }
        ]
    }
    n_preguntas = max(1, int(os.environ["FAKE_CLAUDE_PREGUNTA"] or 1))
    for k in range(n_preguntas):
        emit(
            {
                "type": "assistant",
                "message": {
                    "content": [
                        {
                            "type": "tool_use",
                            "id": f"{os.environ.get('FAKE_CLAUDE_PREGUNTA_ID', 'toolu_q')}{k + 1}",
                            "name": "mcp__bandeja__preguntar",
                            "input": pregunta,
                        }
                    ]
                },
                "parent_tool_use_id": None,
                "session_id": sid,
            }
        )
        emit(
            {
                "type": "user",
                "message": {
                    "role": "user",
                    "content": [
                        {
                            "type": "tool_result",
                            "tool_use_id": f"{os.environ.get('FAKE_CLAUDE_PREGUNTA_ID', 'toolu_q')}{k + 1}",
                            "content": [{"type": "text", "text": "Pregunta enviada al usuario."}],
                        }
                    ],
                },
                "parent_tool_use_id": None,
                "session_id": sid,
            }
        )
if os.environ.get("FAKE_CLAUDE_AGENT"):
    agente = {"description": "Revisa el PR", "subagent_type": "critico", "prompt": "…"}
    emit(
        {
            "type": "assistant",
            "message": {
                "content": [{"type": "tool_use", "id": "toolu_a", "name": "Agent", "input": agente}]
            },
            "parent_tool_use_id": None,
            "session_id": sid,
        }
    )
    tarea = {"type": "system", "task_id": "k1", "tool_use_id": "toolu_a", "session_id": sid}
    emit({**tarea, "subtype": "task_started", "description": "Revisa el PR"})
    emit(
        {
            **tarea,
            "subtype": "task_progress",
            "description": "Running git diff",
            "usage": {"total_tokens": 1000, "tool_uses": 1, "duration_ms": 500},
        }
    )
    emit(
        {
            "type": "user",
            "message": {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": "toolu_a",
                        "content": [{"type": "text", "text": "[Subagent hand-back] …"}],
                    }
                ],
            },
            "tool_use_result": {
                "status": "completed",
                "agentId": "k1",
                "content": [{"type": "text", "text": "APROBADO sin hallazgos"}],
                "resolvedModel": "claude-opus-5-5",
                "totalDurationMs": 900,
                "totalTokens": 2000,
                "totalToolUseCount": 2,
            },
            "parent_tool_use_id": None,
            "session_id": sid,
        }
    )
emit(
    {
        "type": "stream_event",
        "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Mundo"}},
        "session_id": sid,
    }
)
if os.environ.get("FAKE_CLAUDE_FINAL"):  # un último párrafo de texto, tras el resto
    decir("\n\n" + os.environ["FAKE_CLAUDE_FINAL"])
time.sleep(float(os.environ.get("FAKE_CLAUDE_SLEEP", "0")))
api_error = os.environ.get("FAKE_CLAUDE_API_ERROR")
limite = os.environ.get("FAKE_CLAUDE_LIMITE")  # «tipo» o «tipo:epoch de renovación»
if limite:
    tipo_limite, _, hasta = limite.partition(":")
    info = {"status": "rejected", "rateLimitType": tipo_limite, "isUsingOverage": False}
    if hasta:
        info["resetsAt"] = int(hasta)
    emit({"type": "rate_limit_event", "rate_limit_info": info, "session_id": sid})
    nombres = {"five_hour": "5-hour limit", "seven_day": "weekly limit",
               "seven_day_opus": "Opus limit"}  # fmt: skip
    api_error = (
        "You're out of usage credits"
        if tipo_limite == "overage"
        else f"You've hit your {nombres.get(tipo_limite, 'limit')}"
    )
fail = bool(os.environ.get("FAKE_CLAUDE_FAIL")) or bool(api_error)
fondo = os.environ.get("FAKE_CLAUDE_FONDO")
if fondo:
    emit(
        {
            "type": "system",
            "subtype": "background_tasks_changed",
            "tasks": [
                {
                    "task_id": "c1",
                    "task_type": "local_agent" if fondo == "subagente" else "local_bash",
                    "description": os.environ.get("FAKE_CLAUDE_FONDO_DESC", "servidor de pruebas"),
                }
            ],
            "session_id": sid,
        }
    )
emit(
    {
        "type": "result",
        "subtype": "error_during_execution" if fail and not api_error else "success",
        "is_error": fail,
        "result": api_error
        or ("fallo simulado" if fail else os.environ.get("FAKE_CLAUDE_RESULTADO", "Hola")),
        **({"api_error": "usage_limit_reached"} if limite else {}),
        "duration_ms": 1234,
        "session_id": sid,
        "modelUsage": uso_acumulado(turnos),
        "permission_denials": [{"tool_name": "WebFetch"}] if fail else [],
    }
)
if os.environ.get("FAKE_CLAUDE_RESULT_HANG") or fondo:
    time.sleep(3600)  # resultado emitido, pero ni cierra la salida ni termina
if os.environ.get("FAKE_CLAUDE_SLOW_EXIT"):
    sys.stdout.flush()
    os.close(1)  # resultado ya emitido y salida cerrada; tarda en salir (p. ej. hooks)
    time.sleep(float(os.environ["FAKE_CLAUDE_SLOW_EXIT"]))
while EN_VIVO and not os.environ.get("FAKE_CLAUDE_IGNORA_STDIN"):
    linea = _linea(None)  # tras el `result`, cada mensaje que llegue es otro turno
    if not linea:
        break
    texto, uuid = _mensaje(linea)
    turnos += 1
    emit({"type": "system", "subtype": "init", "session_id": sid, "model": "claude-sonnet-5-5"})
    eco(texto, uuid)
    decir(f"Respuesta a «{texto}»")
    time.sleep(float(os.environ.get("FAKE_CLAUDE_SLEEP_TURNO", "0")))
    emit(
        {
            "type": "result",
            "subtype": "success",
            "is_error": False,
            "result": f"Respuesta a «{texto}»",
            "session_id": sid,
            "modelUsage": uso_acumulado(turnos),
        }
    )
sys.exit(1 if fail else 0)
