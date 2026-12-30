"""«Acción en tu PC»: lo que solo el usuario puede hacer en su PC sale como un tipo de aviso
propio de la bandeja (tarjeta, Bandeja, push y prompt de los runs)."""

import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from bandeja import bandeja, bloqueo_pc, mcp_bandeja, webpush
from bandeja.config import Config
from bandeja.hilo import Pasos
from bandeja.permisos import reglas_nucleo
from bandeja.runner import REGLA_BLOQUEO_PC, argv_claude
from bandeja.store import Store

NOMBRE = bloqueo_pc.NOMBRE_COMPLETO
AHORA = datetime(2026, 12, 3, 12, 0, tzinfo=UTC)


def _entrada(**cambios: Any) -> dict[str, Any]:
    e: dict[str, Any] = {
        "accion": "Reiniciar el servicio de la demo con sudo",
        "pasos": "sudo systemctl restart mi-demo",
        "por_que": "La sesión no tiene sudo.",
        "desbloquea": "El despliegue del PR #300.",
        "si_no": "El PR está fusionado pero la demo sigue con la versión vieja.",
    }
    e.update(cambios)
    return e


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    repo = tmp_path / "web"
    repo.mkdir()
    return Config.model_validate(
        {
            "proyectos": {"web": {"repo": str(repo), "name": "Mi web"}},
            "adjuntos_dir": str(tmp_path / "adjuntos"),
            "runs_dir": str(tmp_path / "runs"),
        }
    )


@pytest.fixture
def store(tmp_path: Path) -> Store:
    return Store(tmp_path / "t.db")


# --- la entrada y la tarjeta --------------------------------------------------------------------


@pytest.mark.parametrize(
    "cambio",
    [
        {"accion": ""},
        {"accion": "x" * (bloqueo_pc.ACCION_MAX + 1)},
        {"por_que": None},
        {"desbloquea": "dos\nlíneas"},
        {"si_no": "Hazlo cuanto antes o se rompe todo."},
        {"pasos": "y" * (bloqueo_pc.PASOS_MAX + 1)},
        {"pasos": [{"comando": "z" * (bloqueo_pc.COMANDO_MAX + 1)}]},
        {"pasos": [{"comando": "ls\nrm x"}]},
        {"pasos": [{}]},
        {"pasos": [{"comando": "ls", "valor": "x"}]},
        {"pasos": ["ls"]},
        {"pasos": [{"texto": "a"}] * (bloqueo_pc.PASOS_N_MAX + 1)},
    ],
)
def test_un_bloqueo_con_textos_invalidos_se_rechaza(cambio: dict[str, Any]) -> None:
    with pytest.raises(bloqueo_pc.BloqueoInvalido):
        bloqueo_pc.validar(_entrada(**cambio))


def test_la_tarjeta_lleva_el_sello_los_pasos_y_dos_botones_sin_recomendada() -> None:
    (q,) = bloqueo_pc.pregunta_web(_entrada())
    assert q["question"] == (
        "Reiniciar el servicio de la demo con sudo · Cómo: sudo systemctl restart mi-demo"
    )
    assert q["por_que"] == {"tipo": "pc", "texto": "La sesión no tiene sudo."}
    assert q["desbloquea"] == "El despliegue del PR #300."
    assert [o["label"] for o in q["options"]] == ["Hecho", "Ahora no"]
    assert not any("recomendada" in o["label"].casefold() for o in q["options"])
    assert q["bloqueoPc"] is True and len(q["header"]) <= 12
    assert bandeja.calidad_chat([q])["ok"]  # pasa el control de calidad de la Bandeja


def test_los_pasos_en_lista_viajan_enteros_y_en_prosa_para_el_push() -> None:
    pasos = [
        {"texto": "Abre la terminal"},
        {"texto": "Entra", "comando": "cd ~/demo"},
        {"valor": "K"},
    ]
    (q,) = bloqueo_pc.pregunta_web(_entrada(pasos=pasos))
    assert q["pasos"] == pasos
    assert q["question"].endswith(" · Cómo: 1) Abre la terminal 2) Entra: cd ~/demo 3) K")
    assert bandeja.calidad_chat([q])["ok"]


def test_sin_pasos_la_pregunta_es_solo_la_accion() -> None:
    (q,) = bloqueo_pc.pregunta_web(_entrada(pasos=""))
    assert q["question"] == "Reiniciar el servicio de la demo con sudo"


def test_es_bloqueo_solo_con_la_marca_del_codigo() -> None:
    assert bloqueo_pc.es_bloqueo(bloqueo_pc.pregunta_web(_entrada()))
    assert not bloqueo_pc.es_bloqueo([{"question": "¿Sí?", "bloqueoPc": "true"}])
    assert not bloqueo_pc.es_bloqueo(None)


# --- el hilo y el servidor MCP ------------------------------------------------------------------


def test_el_hilo_deja_el_bloqueo_como_pregunta_salvo_si_es_invalido_o_de_un_subagente() -> None:
    p = Pasos("/tmp/x")
    (ev,) = p.herramienta({"type": "tool_use", "id": "b1", "name": NOMBRE, "input": _entrada()})
    assert ev["pregunta"][0]["bloqueoPc"] is True
    assert p.ultima_pregunta() == "b1"
    p2 = Pasos("/tmp/x")
    (ev,) = p2.herramienta({"id": "b2", "name": NOMBRE, "input": _entrada(accion="")})
    assert "pregunta" not in ev
    (ev,) = p2.herramienta({"id": "b3", "name": NOMBRE, "input": _entrada()}, "agente-1")
    assert "pregunta" not in ev
    assert p2.ultima_pregunta() is None


def _llamar(args: Any) -> dict[str, Any]:
    r = mcp_bandeja.responder(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "bloqueo_pc", "arguments": args},
        }
    )
    assert r is not None and "error" not in r
    return dict(r["result"])


def test_el_servidor_ofrece_la_herramienta_y_valida_la_entrada() -> None:
    r = mcp_bandeja.responder({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert r is not None
    herr = {t["name"]: t for t in r["result"]["tools"]}
    assert herr["bloqueo_pc"]["inputSchema"]["required"] == [
        "accion",
        "por_que",
        "desbloquea",
        "si_no",
    ]
    ok = _llamar(_entrada())
    assert not ok.get("isError") and "Acción en tu PC" in ok["content"][0]["text"]
    mal = _llamar(_entrada(accion=""))
    assert mal["isError"] is True and "accion" in mal["content"][0]["text"]


# --- permisos y prompt de los runs --------------------------------------------------------------


def test_la_herramienta_esta_permitida_y_el_prompt_la_explica(cfg: Config, tmp_path: Path) -> None:
    allow = reglas_nucleo(cfg, tmp_path / "datos", cfg.scope("web").repo)["allow"]
    assert NOMBRE == "mcp__bandeja__bloqueo_pc" and NOMBRE in allow
    argv = argv_claude(
        session_id="s-1",
        resume=False,
        model="sonnet",
        agent=None,
        cfg=cfg,
        data=tmp_path,
        repo=cfg.scope("web").repo,
    )
    prompt = argv[argv.index("--append-system-prompt") + 1]
    assert REGLA_BLOQUEO_PC in prompt and NOMBRE in REGLA_BLOQUEO_PC
    assert "Acción en tu PC" in REGLA_BLOQUEO_PC and "UNA vez" in REGLA_BLOQUEO_PC


# --- la Bandeja y el push -----------------------------------------------------------------------


def _bloqueo_pendiente(store: Store, sid: str, tool: str) -> None:
    store.set("sessions", sid, {"scope": "web", "title": "Despliegue PR 300"}, None)
    store.set(
        "runs",
        f"run-{sid}",
        {
            "session": sid,
            "status": "done",
            "steps": [{"id": tool, "pregunta": bloqueo_pc.pregunta_web(_entrada())}],
        },
        None,
    )
    doc = store.get("sessions", sid)
    assert doc is not None
    pend = {"run": f"run-{sid}", "tool": tool, "at": "2026-12-03T11:59:00Z"}
    store.update("sessions", sid, {"preguntaPendiente": pend}, doc["version"])


def test_la_bandeja_lo_marca_y_el_push_lo_avisa_con_su_nombre(store: Store) -> None:
    _bloqueo_pendiente(store, "s1", "b1")
    (it,) = bandeja.items(store, None, AHORA)["preguntas_chat"]
    assert it["bloqueoPc"] is True and it["conImagen"] is False
    aviso = webpush.urgentes(store, AHORA)["c:b1"]
    assert aviso == "Acción en tu PC: Despliegue PR 300"


def test_una_pregunta_normal_no_es_un_bloqueo(store: Store) -> None:
    store.set("sessions", "s2", {"scope": "web", "title": "Precio"}, None)
    tarjeta = [{"question": "¿9 o 12 €?", "header": "Precio", "options": [{"label": "9 €"}]}]
    store.set(
        "runs",
        "run-s2",
        {"session": "s2", "status": "done", "steps": [{"id": "q1", "pregunta": tarjeta}]},
        None,
    )
    doc = store.get("sessions", "s2")
    assert doc is not None
    pend = {"run": "run-s2", "tool": "q1", "at": "2026-12-03T11:59:00Z"}
    store.update("sessions", "s2", {"preguntaPendiente": pend}, doc["version"])
    (it,) = bandeja.items(store, None, AHORA)["preguntas_chat"]
    assert it["bloqueoPc"] is False
    assert webpush.urgentes(store, AHORA)["c:q1"] == "Pregunta en «Precio»"


# --- un paso suyo escrito solo en el texto ------------------------------------------------------

_EN_TEXTO = """**Falta un paso tuyo: subir los instaladores a GitHub.** Ya están construidos. Pega esto \
en tu terminal:

```bash
cd ~/instaladores && gh release create v1.0.0 app.exe
```

| Qué | Estado |
|---|---|
| Subir los ficheros | **Te toca a ti** |"""


def test_un_paso_escrito_en_el_chat_sale_en_el_feed_y_no_tapa_la_imagen(store: Store) -> None:
    """Si un chat acaba en «Pega esto en tu terminal» sin tarjeta, o la tarjeta esconde la imagen
    que enseñó el mismo turno, el usuario no se entera de una de las dos cosas."""
    p = Pasos("/tmp")
    p._pasos.append(
        {
            "type": "tool",
            "id": "m1",
            "visual": {"clase": "imagen", "id": "a" * 32, "titulo": "Web", "para": "mirar"},
        }
    )
    p.texto(_EN_TEXTO)
    assert p.accion_en_texto("r1") == "texto-pc-r1"
    fin = "2026-12-03T11:59:00Z"
    store.set(
        "sessions",
        "s1",
        {
            "scope": "web",
            "title": "Versión",
            "lastRun": {"id": "r1", "status": "done", "endedAt": fin},
            "preguntaPendiente": {"run": "r1", "tool": "texto-pc-r1", "at": fin},
        },
        None,
    )
    run = {"session": "s1", "status": "done", "endedAt": fin, "steps": p.lista()}
    store.set("runs", "r1", run, None)
    b = bandeja.items(store, None, AHORA)
    (carta,) = b["preguntas_chat"]
    (q,) = carta["questions"]
    assert carta["bloqueoPc"] is True and carta["visuales"] == []
    assert q["question"].startswith("Subir los instaladores a GitHub · ")
    (paso,) = q["pasos"]
    assert paso["texto"] == "Ya están construidos. Pega esto en tu terminal"
    assert paso["comando"] in _EN_TEXTO and paso["comando"].startswith("cd ~/instaladores && gh ")
    assert [v["id"] for v in b["visuales_por_juzgar"]] == ["a" * 32]


@pytest.mark.parametrize(
    ("texto", "accion", "pasos"),
    [
        (
            "Listo. Ejecuta esto en tu PC:\n\n```\n# nota\n$ sudo a\n```",
            "Pega un comando en tu terminal",
            [{"comando": "sudo a"}],
        ),
        (
            "Ejecuta `gh auth login` en tu terminal.",
            "Pega un comando en tu terminal",
            [{"comando": "gh auth login"}],
        ),
        (
            "Falta un paso tuyo:\n\n1. Borra `*.log` y MI_CLAVE_A (p. ej. a mano). Gracias.",
            "Borra *.log y MI_CLAVE_A (p. ej. a mano)",
            None,
        ),
        (
            "Your turn: sign in to GitHub.\n\nRun this in your terminal:\n```sh\ngh auth login\n```",
            "Sign in to GitHub",
            [{"comando": "gh auth login"}],
        ),
        ("Te toca a ti: enchufar el micrófono.", "Enchufar el micrófono", None),
        (  # opcional, pero solo lo puede hacer el usuario
            "- **Si no quieres esperar,** ejecuta esto en una terminal del PC. Reinicia la app y "
            "corta los chats en marcha:\n\n```bash\nuv tool install --force app\n```\n\nMientras "
            "tanto puedes probar la foto.",
            "Pega un comando en tu terminal",
            [
                {
                    "texto": "Si no quieres esperar, ejecuta esto en una terminal del PC. "
                    "Reinicia la app y corta los chats en marcha",  # antes de pegarlo, hay que saberlo
                    "comando": "uv tool install --force app",
                }
            ],
        ),
        (
            "If you don't want to wait, run `uv tool upgrade app` in your terminal.",
            "Pega un comando en tu terminal",
            [
                {
                    "texto": "If you don't want to wait, run … in your terminal",
                    "comando": "uv tool upgrade app",
                }
            ],
        ),
    ],
)
def test_el_paso_escrito_da_una_tarjeta_que_se_puede_seguir(
    texto: str, accion: str, pasos: list[dict[str, str]] | None
) -> None:
    """Si el comando sale partido o mezclado con otra cosa, el usuario pega algo que no es."""
    e = bloqueo_pc.desde_texto(texto)
    assert e is not None and e["accion"] == accion
    if pasos is None:
        assert [list(x) for x in e["pasos"]] == [["texto"]]
    else:
        assert e["pasos"] == pasos


@pytest.mark.parametrize(
    "bloque",
    [
        "```bash\nssh servidor\nsudo reboot\n```",  # la segunda es para el servidor
        "```bash\nfor f in *; do\n  echo $f\ndone\n```",  # partir un bucle lo rompería
        "```\na\n```\nSaldrá:\n```json\n{}\n```",  # varios bloques: no se sabe cuál es el paso
        "```bash\ncurl https://example.com/a\\\nb\n```",
        "```bash\n# nota \\\nrm x\nls\n```",
        "```powershell\nSet-X a `\n -B c\n```",
        "```\n$ gh auth status\nLogged in\n```",  # la segunda línea es la salida
        "```bash\ncat a | # nota\nsudo tee b\n```",
        "```bash\nprintf 'a\tb'\n```",
        "```powershell\nPS C:\\> dir\n```",  # con el prompt delante no se puede pegar
    ],
)
def test_si_no_es_seguro_partir_el_bloque_manda_a_la_conversacion(bloque: str) -> None:
    """Si la tarjeta da un comando distinto del que Claude escribió, el usuario ejecuta otra cosa."""
    e = bloqueo_pc.desde_texto(f"Pega esto en tu terminal:\n{bloque}")
    assert e is not None and [list(x) for x in e["pasos"]] == [["texto"]]


@pytest.mark.parametrize(
    "texto",
    [
        "Este es el resultado:\n```json\n" + "x" * 20_000 + "\n```",
        "Dice:\n> " + "x" * 20_000,
        "Falta un paso tuyo:" + " " * 20_000,
        "```\na\n" * 3_000,
        "pega " * 4_000,
        ". " * 10_000,
    ],
)
def test_un_mensaje_largo_no_para_la_app(texto: str) -> None:
    """Si leer un mensaje cuesta segundos, la app entera se queda parada al acabar el turno."""
    antes = time.perf_counter()
    bloqueo_pc.desde_texto(texto)
    assert time.perf_counter() - antes < 1  # tarda unos milisegundos


@pytest.mark.parametrize(
    "texto",
    [
        "Si algo va mal, ejecuta `git revert HEAD` en tu terminal.",
        "- **Para volver atrás:** ejecuta esto en tu terminal:\n```bash\ngit revert HEAD\n```",
        "**Para deshacerlo.** Ejecuta `git revert HEAD` en tu terminal.",
        "**Si algo va mal:**\nEjecuta esto en tu terminal:\n```bash\ngit revert HEAD\n```",
        "**Rollback:** run this in your terminal:\n```bash\ngit revert HEAD\n```",
        "### Si algo va mal\n\nEjecuta esto en tu terminal:\n```bash\ngit revert HEAD\n```",
        "**Si algo va mal.**\n\nEjecuta esto en tu terminal:\n```bash\ngit revert HEAD\n```",
        "Si algo va mal, haz esto:\n\nEjecuta esto en tu terminal:\n```\ngit revert HEAD\n```",
        "**Para volver atrás**\n\n1. Ejecuta esto en tu terminal:\n```\ngit revert HEAD\n```",
        "## Rollback\n\nRun this in your terminal:\n```bash\ngit revert HEAD\n```",
        "**Cuando algo falle,** ejecuta esto en tu terminal:\n```bash\ngit revert HEAD\n```",
        "**Si algo va mal,** ejecuta esto en tu terminal:\n```bash\ngit revert HEAD\n```",
        "Si quieres volver atrás, ejecuta esto en tu terminal:\n```bash\ngit revert HEAD\n```",
        "Te toca a ti: nada, está todo hecho.",
        "Te toca a ti: ¿publico la web ahora o espero?",  # es una pregunta: tiene su tarjeta
        "El guion se ejecuta en tu PC:\n```bash\nls\n```",
        "Ejecuté esto en la terminal:\n```bash\npytest\n```\nTodo en verde.",
        "> Pega esto en tu terminal:\n\nEso decía el correo:\n```\nls\n```",
        "Puedes pegarlo cuando quieras. Pega el texto en tu ordenador y listo.",
        "| Subir | Te toca a ti |",
        "Desplegado.\n```python\nprint(1)\n```",
    ],
)
def test_contar_algo_no_es_pedir_un_paso(texto: str) -> None:
    """Si cualquier bloque de código se vuelve tarjeta, el Feed se llena de avisos que no lo son."""
    assert bloqueo_pc.desde_texto(texto) is None


@pytest.mark.parametrize(
    "texto",
    [
        "Esto reinicia la app. Ejecuta esto en tu terminal:\n```\nx\n```",
        "**Reinicia la app:** ejecuta esto en tu terminal:\n```\nx\n```",
        "Te toca a ti: actualizar. Ejecuta esto en tu PC (reinicia la app):\n```\nx\n```",
        "Ejecuta `" + "a" * 150 + "` en tu terminal. Reinicia la app.",
        "Hoy " + "nada " * 40 + ". Esto reinicia la app. Pega esto en tu terminal:\n```\nx\n```",
    ],
)
def test_la_tarjeta_dice_lo_que_hace_el_comando(texto: str) -> None:
    """Si el aviso se queda en el chat, el usuario pega desde el Feed algo que le corta el trabajo."""
    e = bloqueo_pc.desde_texto(texto)
    assert e is not None and "reinicia la app" in e["pasos"][0]["texto"].lower()


@pytest.mark.parametrize(
    "antes",
    [
        "He guardado una copia para deshacerlo.\n\n",
        "He añadido un botón para volver atrás. ",
        "Ya avisa cuando una tarea falla. ",
        "Rollback terminado. ",
        "Para deshacerlo, pulsa ↶.\n\n",
        "Cuando una tarea falla, sale un aviso.\n\n",
        "- Si algo falla, te aviso\n\n",
    ],
)
def test_hablar_de_volver_atras_no_calla_el_paso(antes: str) -> None:
    """Si contar lo hecho calla el paso, el usuario no se entera de que le toca algo."""
    e = bloqueo_pc.desde_texto(f"{antes}Ejecuta esto en tu terminal:\n```\nactualiza\n```")
    assert e is not None and e["pasos"][0]["comando"] == "actualiza"


@pytest.mark.parametrize(
    "detras",
    [
        "\n\nSi algo va mal, ejecuta esto en tu terminal:\n\n```bash\ngit revert HEAD\n```",
        " Si algo va mal, ejecuta esto en tu terminal:\n```bash\ngit revert HEAD\n```",
        "\n\n**Para volver atrás:**\n```bash\ngit revert HEAD\n```",
        "\n\nLos tests, en verde:\n```\n120 passed in 3.2s\n```",
        "\n\n**Si algo va mal:**\n\n1. Cierra la app.\n2. Ejecuta esto en tu terminal:\n```\nx\n```",
        "\n\n### Plan B\n\nEjecuta esto en tu terminal:\n```bash\ngit revert HEAD\n```",
    ],
)
def test_el_comando_de_volver_atras_no_se_da_como_el_paso(detras: str) -> None:
    """Si la tarjeta lo da, el usuario deshace lo recién hecho creyendo que era su paso."""
    e = bloqueo_pc.desde_texto(f"Falta un paso tuyo: probar la web en el móvil.{detras}")
    assert e is not None and e["accion"] == "Probar la web en el móvil"
    assert [list(x) for x in e["pasos"]] == [["texto"]]


@pytest.mark.parametrize(
    "texto",
    [
        "**Si algo va mal:**\n\n1. Cierra la app.\n2. Ejecuta esto en tu terminal:\n```\nx\n```",
        "### ⚠️ Si algo va mal, vuelve\n\nCierra la app.\n\nEjecuta esto en tu terminal:\n```\nx\n```",
        "Ejecuta esto en tu terminal:\n```\nx\n```\nFalta un paso tuyo: probar la web.",
    ],
)
def test_en_la_duda_el_comando_se_lee_en_la_conversacion(texto: str) -> None:
    e = bloqueo_pc.desde_texto(texto)
    assert e is None or [list(x) for x in e["pasos"]] == [["texto"]]


def test_un_por_si_acaso_no_tapa_el_paso_de_verdad() -> None:
    e = bloqueo_pc.desde_texto(
        "**Si algo va mal,** ejecuta `git revert HEAD` en tu terminal.\n\n"
        "Ejecuta `gh auth login` en tu terminal."
    )
    assert e is not None and e["pasos"] == [{"comando": "gh auth login"}]


def test_si_ya_lo_pidio_con_la_herramienta_no_sale_dos_veces() -> None:
    p = Pasos("/tmp")
    p.herramienta({"id": "b1", "name": NOMBRE, "input": _entrada()})
    p.texto(_EN_TEXTO)
    assert p.accion_en_texto("r1") is None
    assert p.preguntas() == ["b1"]


_PIDE = "Ejecuta esto en tu terminal:\n```\nx\n```"


@pytest.mark.parametrize(
    "texto",
    [
        f"Esto borra tus datos locales.\n{_PIDE}",
        f"Esto borra tus datos locales.\n\n{_PIDE}",
        f"{_PIDE}\n\nEsto borra tus datos locales.",
        "Ejecuta `xx` en tu terminal.\n\nOjo: borra tus datos locales.",
        "Falta un paso tuyo: limpiar.\n\n```\nx\n```\nEsto borra tus datos locales.",
        f"{_PIDE[:-9]}\nAntes de nada: "
        + "muy " * 35
        + "esto borra tus datos locales.\n```\nx\n```",
    ],
)
def test_el_aviso_llega_a_la_tarjeta_entero_este_donde_este(texto: str) -> None:
    """Si el aviso se queda en el chat, o cortado, el usuario borra algo sin saberlo."""
    e = bloqueo_pc.desde_texto(texto)
    assert e is not None and e["pasos"][-1]["comando"] in ("x", "xx")
    assert "borra tus datos locales" in " ".join(p.get("texto", "") for p in e["pasos"])


def test_el_aviso_de_un_por_si_acaso_no_se_mezcla_con_el_paso() -> None:
    e = bloqueo_pc.desde_texto(f"{_PIDE}\n\nSi algo va mal, esto borra la copia: `y`.")
    assert e is not None and e["pasos"] == [{"comando": "x"}]


@pytest.mark.parametrize(
    "antes", ["**Si algo va mal:**\n\n1. Cierra la app.\n", "### Para volver atrás\n\nCierra.\n\n"]
)
def test_bajo_un_por_si_acaso_el_comando_en_linea_no_se_da(antes: str) -> None:
    e = bloqueo_pc.desde_texto(f"{antes}2. Ejecuta `git revert HEAD` en tu terminal.")
    assert e is not None and [list(x) for x in e["pasos"]] == [["texto"]]


def test_revertir_algo_pendiente_es_un_paso_de_verdad() -> None:
    e = bloqueo_pc.desde_texto(f"## Para revertir la migración pendiente\n\n{_PIDE}")
    assert e is not None and e["pasos"][-1]["comando"] == "x"


@pytest.mark.parametrize(
    "titulo",
    [
        "### Para deshacer los cambios pendientes",
        "### Para volver atrás y dejar la migración pendiente:",
        "### Cómo volver atrás (con cambios pendientes)",
        "## Para revertir la migración pendiente si algo va mal:",
        "## Para revertir la migración pendiente en caso de fallo:",
    ],
)
def test_un_por_si_acaso_que_habla_de_algo_pendiente_no_da_el_comando(titulo: str) -> None:
    assert bloqueo_pc.desde_texto(f"{titulo}\n\n{_PIDE}") is None


def test_un_por_si_falla_detras_del_aviso_no_lo_tapa() -> None:
    e = bloqueo_pc.desde_texto(f"Vas a perder los datos. Si falla, avísame.\n\n{_PIDE}")
    assert e is not None and e["pasos"][0]["texto"] == "Vas a perder los datos"
